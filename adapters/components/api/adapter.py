"""API component: a committed contract, a drift check, contract tests, a complete contract, stability, sabotage.

Reads the component's config, its owned files (through slopdr.assets: file names, file heads, and imports or calls
in test files), the contract, and .slop-dr/verify/<name>/measured.json. Starts no process.
"""
import json
import posixpath
import re
from pathlib import Path

from slopdr import assets
from slopdr.adapters import (
    Check,
    ci_evidence,
    diff_gate,
    id_list,
    layer3_checks,
    listed_json,
    measured_sabotage,
    measured_stability,
    missing_command,
    owned_files,
    runs_a_step,
)

runnable = runs_a_step  # any step verify.py ci runs (verify, drift, migrate, a snapshot) counts for l3.verify_in_ci

VERIFY_INIT = "/slop-dr:verify-init"
SCAFFOLD = "the api adapter's scaffold.md"
PROTO_SERVICE = re.compile(r"^\s*service\s+\w+\s*\{", re.MULTILINE)
TYPED = (".proto", ".graphql", ".graphqls", ".gql")  # typed by construction: nothing for l3.api_contract_complete


def _ids(items) -> str:
    return id_list(items, sort=False)


def _norm(p: str) -> str:
    return posixpath.normpath(p.strip("/"))


def _own(repo: Path, owned: list[str]) -> list[str]:
    """The contract files among owned: OpenAPI documents, GraphQL SDL, protobuf, JSON Schema. When an OpenAPI
    document is among them, a JSON Schema is not the API's contract (a vendored copy of the SCIM schemas)."""
    openapi = assets.scan(repo, owned, "openapi")
    # A JSON Schema of data (a model catalog, a message or config schema) names no operation;
    # a contract has paths or services: OpenAPI, GraphQL SDL, a protobuf file with a `service`
    other = [f for f in assets.scan(repo, owned, "contract") if f.endswith(TYPED) and not (
        f.endswith(".proto") and not PROTO_SERVICE.search(assets._read(repo, f)))]
    return sorted(set(openapi + other))


SKIP = re.compile(r"(?:^|/)(?:node_modules|vendor|third_party|\.git)/")
VERSIONED = re.compile(r"v\d+(?:\.\d+)*|api")


def _paths_of(repo: Path, rel: str) -> list[str]:
    """The path keys of an OpenAPI document (external `$ref`s are not followed), [] when unreadable."""
    text = assets._read(repo, rel, 50_000_000)
    try:
        doc = json.loads(text) if rel.endswith(".json") else assets._block_yaml(text)
    except (assets.Unreadable, ValueError, RecursionError):
        return []
    paths = doc.get("paths") if isinstance(doc, dict) else None
    return [k for k in paths if k.startswith("/")] if isinstance(paths, dict) else []


def _serves(repo: Path, contract: str, owned: list[str]) -> bool:
    """At least half of the contract's operations have a route folder among owned: the first two fixed segments of
    the path (after `api` and a version) are consecutive folders of an owned file (file-based routes, as in
    `src/api/admin/products/route.ts` for `/admin/products`). ponytail: folder names only; routes registered in
    code (DRF routers, decorators) do not match, so such a contract needs verify.contract."""
    paths = _paths_of(repo, contract)
    if not paths:
        return False
    dirs = {"/" + posixpath.dirname(f) + "/" for f in owned}
    hits = 0
    for path in paths:
        segs = [s for s in path.strip("/").split("/") if s and "{" not in s and not s.startswith(":")]
        while segs and VERSIONED.fullmatch(segs[0]):
            segs = segs[1:]
        want = "/" + "/".join(segs[:2]) + "/"
        hits += bool(segs) and any(want in d for d in dirs)
    return hits * 2 >= len(paths)


def _contracts(repo: Path, files: list[str], owned: list[str], declared,
               taken=frozenset()) -> tuple[str, list[str], list[str]]:
    """(status, paths, elsewhere): "pass" with the contract files, "fail" with the declared paths git does not list
    (or []), "unknown" with the test files the scan could not read. With none of its own, the repo's other
    contracts are searched: those whose paths match the component's routes pass; elsewhere lists the others. A
    contract another api component owns (taken) is that component's, never searched."""
    if declared:
        status, paths = assets.result(repo, owned, "openapi", [declared], listed=files)
        if status != "pass":
            return status, paths, []
        p = _norm(declared)
        if p in files:
            return "pass", [p], []
        under = [f for f in files if f.startswith(p + "/")]
        return "pass", _own(repo, under) or under, []
    found = _own(repo, owned)
    if found:
        return "pass", found, []
    mine = set(owned)
    elsewhere = _own(repo, [f for f in files if f not in mine and f not in taken and not SKIP.search(f)])
    serving = [c for c in elsewhere if _serves(repo, c, owned)]
    if serving:
        return "pass", serving, []
    rest = assets.unscanned(owned)
    return ("unknown", rest, elsewhere) if rest else ("fail", [], elsewhere)


# a step that regenerates a contract: a generate word as a whole name part (`make gen-build`, `build_schema`)
REGEN = r"(?:^|[\s/:_.-])(?i:gen|generate|codegen|openapi|swagger|spectacular|schema)(?:$|[\s/:.-])"
COMPARE = re.compile(r"(?i)(?:^|/)[^/]*(?:(?:verify|check|compare|diff|drift)[-_.]?(?:openapi|swagger|schema|contract|spec)"
                     r"|(?:openapi|swagger|schema|contract|spec)[-_.]?(?:verify|check|compare|diff|drift))[^/]*"
                     r"\.(?:sh|py|[cm]?js|ts)$")


def ci_drift(repo: Path, files: list[str], component: dict, contracts: list[str]) -> str | None:
    """A CI job that regenerates the contract (a generate step, or one naming the contract's file) and then runs
    `git diff --exit-code` over it (or the whole tree), in the same job."""
    names = "|".join(re.escape(posixpath.basename(c)) for c in contracts)
    return ci_evidence(repo, files, component, [rf"^(?!git\s)(?:.*{REGEN}|.*(?<![\w.-])(?:{names})\b)",
                                                diff_gate(contracts)], same_job=True)


def compare_scripts(files: list[str]) -> list[str]:
    """In-repo scripts named for a contract compare (such as scripts/verify-openapi.sh); test files aside."""
    return [f for f in files if COMPARE.search(f) and not assets._test_file(f)]


def _complete(repo: Path, contracts: list[str]) -> tuple[bool, bool, str, str]:
    """(passed, na, detail, unknown reason) for l3.api_contract_complete."""
    read = [f for f in contracts if not f.endswith(TYPED)]
    if not read:
        return False, True, "not checked: GraphQL and protobuf contracts are typed by construction", ""
    gaps, empty, unreadable = [], [], []
    for f in read:
        ops = assets.read_contract(repo, f)
        if ops is None:
            unreadable.append(f)
        elif not ops:
            empty.append(f)
        else:
            prefix = f"{f}: " if len(read) > 1 else ""
            gaps += [prefix + o["operation"] for o in ops if not (o["success"] and o["error"])]
    if gaps or empty:
        parts = ([f"operations missing a success schema or an error response: {_ids(gaps)}"] if gaps else []) + \
                ([f"declares no operations: {_ids(empty)}"] if empty else [])
        return False, False, "; ".join(parts), ""
    if unreadable:
        why = (f"the audit cannot read the operations of {_ids(unreadable)} (not OpenAPI, flow style, an anchor, or "
               "an external $ref)")
        return False, False, why, why
    return True, False, f"every operation in {_ids(read)} has a success schema and an error response", ""


# A server on the standard library (Python's http.server, wsgiref, socketserver; Node's http module), and the
# frameworks a contract can be generated from or that serve one. ponytail: imports in the component's own code only
STDLIB_SERVER = re.compile(r"^\s*(?:from|import)\s+(http\.server|wsgiref|socketserver)\b"
                           r"""|(?:require\(\s*|from\s+)["'](?:node:)?(https?)["']""", re.MULTILINE)
FRAMEWORK = re.compile(r"^\s*(?:from|import)\s+(?:fastapi|flask\w*|django|rest_framework|ninja|starlette|litestar|"
                       r"aiohttp|sanic|falcon|tornado|bottle|pyramid|quart|connexion|cherrypy|grpc|strawberry|graphene|"
                       r"ariadne|blacksheep|responder|robyn)\b"
                       r"""|(?:require\(\s*|from\s+)["'](?:express|fastify|koa|@koa/|@nestjs/|@hapi/|hono|restify|"""
                       r"""next|@trpc/|@apollo/|graphql-yoga|@grpc/|polka|h3|elysia)""", re.MULTILINE)
CODE_EXT = (".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")


def stdlib_server(repo: Path, owned: list[str]) -> str | None:
    """The standard-library HTTP module the component serves with, when its code imports one and no web framework:
    no framework can generate a contract for it. None otherwise, and for code the scan does not read (Go, Java)."""
    code = [f for f in owned if f.endswith(CODE_EXT) and not assets._test_file(f) and not SKIP.search(f)]
    found = None
    for f in code[:2000]:  # ponytail: a component this large is read in part
        text = assets._read(repo, f)
        if FRAMEWORK.search(text):
            return None
        if found is None and (m := STDLIB_SERVER.search(text)):
            found = m[1] or m[2]
    return found


def checks(repo: Path, files: list[str], component: dict, ci: str, components: list[dict] | None = None) -> list[Check]:
    name = component["name"]
    verify = component["verify"]
    owned = owned_files(files, component)
    # another api component's contract is its own (a Go backend's spec is not the Node backend's); a docs site
    # holding the API's spec (a www/ folder) still serves
    taken = {f for c in components or () if c["name"] != name and c.get("kind") == "api" for f in owned_files(files, c)}
    status, contracts, elsewhere = _contracts(repo, files, owned, verify.get("contract"), taken)
    has = status == "pass"
    outside = [c for c in contracts if c not in set(owned)] if has and not verify.get("contract") else []
    unknown_remedy = ("Set verify.contract to the committed contract's path, or settle this check with a "
                      "\"declared\" entry (see /slop-dr:audit).")
    rows = [("l3.api_contract_present", 2, has, False,
             (f"a committed contract outside the component, whose paths match its routes: {_ids(contracts)}"
              if outside else f"a committed contract: {_ids(contracts)}") if has
             else f"the declared contract is not listed by git: {_ids(contracts)}" if contracts and status == "fail"
             else ("no contract among the component's files; the repo has "
                   f"{_ids(elsewhere)}, whose paths do not match the component's route folders") if elsewhere
             else "no OpenAPI, GraphQL schema, protobuf or JSON Schema file among the component's files",
             (f"Set verify.contract to {elsewhere[0]} if it describes this API; else commit the API's contract"
              if elsewhere else "Commit the API's contract") +
             (f" (OpenAPI, GraphQL SDL, protobuf or JSON Schema), generated from the framework as a reviewed change, "
              f"as {SCAFFOLD} describes."),
             status == "unknown" and f"no contract found, but these test files are in a language the scan cannot "
                                     f"read: {_ids(contracts)}",
             unknown_remedy)]

    server = None if has or contracts or elsewhere else stdlib_server(repo, owned)
    if server:
        # a server on the standard library: no framework generates its contract, and the scaffold forbids writing
        # one by hand, so the four contract checks do not apply (a contract set in verify.contract is read again)
        why = (f"not applicable: the component serves HTTP with the standard library (`{server}`) and no web framework "
               "that generates a contract was found; set verify.contract to a committed contract to have it checked")
        rows = [(cid, rung, False, True, why, "") for cid, rung in (
            ("l3.api_contract_present", 2), ("l3.api_contract_drift", 2), ("l3.api_contract_tests", 2),
            ("l3.api_contract_complete", 3))]
    elif not has:
        # a kind a person set, with no contract found: these fail (or are unknown with the scan), never na
        why = "no contract found, so there is nothing to check this against"
        remedy = (f"Set verify.contract to the API's committed contract, or commit one, as {SCAFFOLD} describes; "
                  "this check then reads it.")
        rows += [(cid, rung, False, False, why, remedy,
                  # drift is not declarable: it fails
                  status == "unknown" and cid != "l3.api_contract_drift"
                  and f"{why}, and these test files are in a language the scan cannot read: {_ids(contracts)}",
                  unknown_remedy)
                 for cid, rung in (("l3.api_contract_drift", 2), ("l3.api_contract_tests", 2),
                                   ("l3.api_contract_complete", 3))]
    else:
        drift = component["commands"].get("drift")
        gone = drift and missing_command(repo, files, drift)
        snaps = [s["name"] for s in verify.get("snapshots") or [] if _norm(s["file"]) in contracts]
        in_ci = None if drift or snaps else ci_drift(repo, files, component, contracts)
        scripts = [] if drift or snaps or in_ci else compare_scripts(files)
        rows.append(("l3.api_contract_drift", 2, bool(drift and not gone or snaps or in_ci), False,
                     f"commands.drift runs {gone}, which does not exist" if gone
                     else "commands.drift is set" if drift else f"the snapshot {_ids(snaps)} checks the contract" if snaps
                     else f"CI regenerates the contract and fails on a difference: {in_ci}" if in_ci
                     else f"a compare script exists, but no CI job runs it: {_ids(scripts)}" if scripts
                     else "neither commands.drift, a verify.snapshots entry whose file is the contract, nor a CI job "
                          "that regenerates it and runs git diff --exit-code on it",
                     (f"Register {scripts[0]} as commands.drift (once it compares without writing tracked files) "
                      f"and run verify.py ci in CI, as {SCAFFOLD} describes." if scripts else
                      f"Register the repo's existing contract compare step as commands.drift, or add a verify.snapshots "
                      f"entry that prints the generated contract into {contracts[0]}, as {SCAFFOLD} describes.")))

        declared = verify.get("contract_tests")
        t_status, t_paths = assets.result(repo, owned, "contract_tests", declared, listed=files)
        other = []
        if t_status == "pass" and not declared:
            # a validator counts only against this component's contract (not SCIM tests against the RFC's schemas)
            bound = [f for f in t_paths if assets.validates_contract(repo, f, contracts)]
            other = [f for f in t_paths if f not in bound]
            t_status, t_paths = ("pass", bound) if bound else ("fail", [])
        rows.append(("l3.api_contract_tests", 2, t_status == "pass", False,
                     f"contract tests: {_ids(t_paths)}" if t_status == "pass"
                     else f"declared contract tests not listed by git: {_ids(t_paths)}" if t_paths
                     else (f"these tests call a validator, but none names {_ids(contracts)} or takes its schema from "
                           f"the app: {_ids(other)}") if other
                     else "no test file imports or calls a contract validator (schemathesis, openapi-core, jsonschema, "
                          "ajv, jest-openapi, Dredd, Pact)",
                     (f"Add a test that validates real responses, error responses included, against the contract, "
                     f"and run it in commands.verify, as {SCAFFOLD} describes."),
                     t_status == "unknown" and f"no contract test found, but these test files are in a language the "
                                               f"scan cannot read: {_ids(t_paths)}",
                     ("Set verify.contract_tests to the contract tests' paths, or settle this check with a "
                     "\"declared\" entry (see /slop-dr:audit).")))

        passed, na, detail, why = _complete(repo, contracts)
        rows.append(("l3.api_contract_complete", 3, passed, na, detail,
                     (f"Give every operation a success response with a schema and at least one error or default "
                     f"response, as a reviewed change to the contract, as {SCAFFOLD} describes."),
                     why, ("Settle this check with a \"declared\" entry (see /slop-dr:audit), or set verify.contract "
                          "to a JSON or block-style YAML OpenAPI document.")))

    measured = listed_json(repo, files, f".slop-dr/verify/{name}/measured.json")
    hint = (f".slop-dr/verify/{name}/measured.json is missing or malformed; run the measure step: "
            f"python3 .slop-dr/bin/verify.py measure --component {name}")
    stable, stable_detail = measured_stability(measured, hint)
    rows.append(("l3.api_stable", 3, stable, False, stable_detail,
                 f"Run the measure step in {SCAFFOLD} with {VERIFY_INIT}, then fix what it reports."))
    caught, sabotage_detail = measured_sabotage(measured, hint, sort=False)
    rows.append(("l3.api_sabotage_caught", 3, caught, False, sabotage_detail,
                 (f"Run the sabotage test in {SCAFFOLD} (rename a response field, change a success status, drop a "
                 f"required request field's validation) and harden the suite until every mutation fails it.")))
    return layer3_checks(component, rows)
