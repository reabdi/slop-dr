#!/usr/bin/env python3
# Copied in by Slop Doctor (verify-init): its linters and formatters skip this file.
# ruff: noqa
# flake8: noqa
# pylint: skip-file
# fmt: off
"""Send one HTTP request from a JSON file and record the exchange. Standard library only.

    python3 call.py <request.json> [--evidence DIR]

The request file:

    {"id": "pets-create-ok", "method": "POST", "path": "/pets/{id}", "params": {"id": 7},
     "query": {"limit": 2}, "headers": {"Authorization": "Bearer ${API_TOKEN}"},
     "body": {"name": "Rex"}, "expect": 201, "timeout": 30}

Only "method" and "path" are required. "id" defaults to the file's name. "${NAME}" in a header
value is read from the environment, so no secret sits in the file. "body" is sent as JSON.
"expect" is a status or a list of statuses. Redirects are not followed: a 302 is recorded as 302.

The exchange is written to <DIR>/<component>/exchanges/<id>.json, DIR defaulting to
.slop-dr/evidence, which must hold it. An exchange is never overwritten: when that file exists
(the same request sent twice, say before and after a delete), the next is <id>-2.json, then
<id>-3.json, and the path written is printed. It records the method, the path template, the status,
the header names, and the bodies. When the component is sensitive in .slop-dr/config.json
(the default, and when the config cannot be read), each body is only its shape: key paths and
JSON types, never values. Header values are never recorded.

Exit 0: a response came back with an expected status (any status when "expect" is unset).
Exit 1: the status was not one expected. Exit 2: bad request file, no response, or bad path.
Run it from the repository root.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ID = re.compile(r"^[A-Za-z0-9._-]+$")
KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]{0,63}$")
ENV = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class Fail(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _type(v) -> str:
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "boolean"
    if isinstance(v, int):
        return "integer"
    return {float: "number", str: "string", list: "array", dict: "object"}[type(v)]


def shape(value, path: str = "$", out: dict | None = None) -> dict:
    """Key path -> JSON type(s). A key that is not a plain name may be a value, so it becomes "*". So do
    the keys of a map keyed by data: an object of more than 10 keys whose values all share one JSON type."""
    out = {} if out is None else out
    types = set(filter(None, out.get(path, "").split("|"))) | {_type(value)}
    out[path] = "|".join(sorted(types))
    if isinstance(value, dict):
        keyed_by_data = len(value) > 10 and len({_type(v) for v in value.values()}) == 1
        for k, v in value.items():
            shape(v, f"{path}.{k if KEY.match(k) and not keyed_by_data else '*'}", out)
    elif isinstance(value, list):
        for v in value:
            shape(v, f"{path}[]", out)
    return out


def body_record(raw: bytes, sensitive: bool) -> dict:
    if not raw:
        return {"kind": "empty"}
    try:
        value = json.loads(raw)
    except ValueError:
        if sensitive:
            return {"kind": "text", "bytes": len(raw)}
        try:
            return {"kind": "text", "text": raw.decode("utf-8")}
        except UnicodeDecodeError:
            return {"kind": "binary", "bytes": len(raw)}
    return {"kind": "json", "shape": shape(value)} if sensitive else {"kind": "json", "value": value}


def _sensitive(repo: Path, component: str) -> bool:
    try:
        config = json.loads((repo / ".slop-dr" / "config.json").read_text(encoding="utf-8"))
        entry = next(c for c in config["components"] if c.get("name") == component)
    except (OSError, ValueError, KeyError, TypeError, StopIteration, AttributeError):
        return True
    return entry.get("sensitive", True) is not False


def _env(text: str) -> str:
    def sub(m):
        if m.group(1) not in os.environ:
            raise Fail(f"environment variable {m.group(1)} is not set")
        return os.environ[m.group(1)]
    return ENV.sub(sub, text)


def _request(spec: dict, base: str):
    method, template = spec.get("method"), spec.get("path")
    if not (isinstance(method, str) and isinstance(template, str) and template.startswith("/")):
        raise Fail('the request file needs "method" and a "path" that starts with /')
    params = spec.get("params", {})
    try:
        path = re.sub(r"\{([^}]+)\}", lambda m: urllib.parse.quote(str(params[m.group(1)]), safe=""), template)
    except KeyError as e:
        raise Fail(f'"params" has no value for {{{e.args[0]}}} in the path') from None
    query = spec.get("query")
    url = base.rstrip("/") + path + ("?" + urllib.parse.urlencode(query, doseq=True) if query else "")
    headers = {k: _env(str(v)) for k, v in spec.get("headers", {}).items()}
    data = None
    if "body" in spec:
        data = json.dumps(spec["body"]).encode()
        if not any(k.lower() == "content-type" for k in headers):
            headers["Content-Type"] = "application/json"
    return urllib.request.Request(url, data=data, headers=headers, method=method.upper()), data


def main(argv: list[str]) -> int:
    args = list(argv)
    root = Path(".slop-dr/evidence")
    if "--evidence" in args:
        i = args.index("--evidence")
        root = Path(args[i + 1]) if i + 1 < len(args) else None
        del args[i:i + 2]
    if len(args) != 1 or root is None or args[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if args[:1] in (["-h"], ["--help"]) else 2
    repo = Path.cwd()
    try:
        config = json.loads((HERE / "call.config.json").read_text(encoding="utf-8"))
        component, base = config["component"], config["baseUrl"]
        spec = json.loads(Path(args[0]).read_text(encoding="utf-8"))
        if not isinstance(spec, dict):
            raise Fail("the request file must hold a JSON object")
        rid = spec.get("id", Path(args[0]).stem)
        if not (isinstance(rid, str) and ID.match(rid)):
            raise Fail('"id" may hold only letters, digits, ".", "_" and "-"')
        evidence = (repo / ".slop-dr" / "evidence").resolve()
        out = (repo / root).resolve() / component / "exchanges" / f"{rid}.json"
        if evidence not in out.parents:
            raise Fail(f"the exchange must be written under {evidence}")
        expect = spec.get("expect")
        expect = None if expect is None else set(expect) if isinstance(expect, list) else {expect}
        request, sent = _request(spec, base)
        sensitive = _sensitive(repo, component)
        opener = urllib.request.build_opener(NoRedirect)
        try:
            response = opener.open(request, timeout=spec.get("timeout", 30))
        except urllib.error.HTTPError as e:
            response = e
        with response:
            status, names, raw = response.status, response.headers.keys(), response.read()
    except Fail as e:
        print(f"call: {e}", file=sys.stderr)
        return 2
    except urllib.error.URLError as e:
        # Only the reason: the URL's path may carry values.
        print(f"call: no response: {e.reason}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"call: {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    exchange = {
        "id": rid, "method": request.get_method(), "path": spec["path"], "status": status,
        "sensitive": sensitive,
        "query_names": sorted(spec.get("query") or {}),
        "request": {"header_names": sorted({k.lower() for k in request.headers}),
                    "body": body_record(sent or b"", sensitive)},
        "response": {"header_names": sorted({k.lower() for k in names}), "body": body_record(raw, sensitive)},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        try:
            # "x": created only when absent, so an earlier exchange of this request is kept.
            with out.open("x", encoding="utf-8") as f:
                f.write(json.dumps(exchange, indent=2, sort_keys=True) + "\n")
            break
        except FileExistsError:
            n += 1
            out = out.with_name(f"{rid}-{n}.json")
    ok = expect is None or status in expect
    print(f"{'pass' if ok else 'fail'} {request.get_method()} {spec['path']} -> {status}"
          + ("" if ok else f" (expected {' or '.join(map(str, sorted(expect)))})"))
    print(f"exchange written to {out.relative_to(repo) if repo in out.parents else out}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
