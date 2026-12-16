import json
import unittest

from slopdr import audit
from slopdr.adapters import load_component_adapters
from slopdr.config import load_config
from tests.helpers import fixture, make_repo

SKILL = ".claude/skills/verify-web"


def files_of(repo):
    return sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts)


def ui_details(repo, component=None, files=None):
    adapter = load_component_adapters()["ui"]
    component = component or load_config(repo)["components"][0]
    files = files_of(repo) if files is None else files
    return {c.id: c.detail for c in adapter.module.checks(repo, files, component, "")}


def checks_of(result, name):
    comp = next(c for c in result["components"] if c["name"] == name)
    return {c["id"]: c for c in comp["checks"]}


class UiFailDetailsTest(unittest.TestCase):  # J8
    def test_failing_ui_checks_name_what_was_looked_for(self):
        repo = fixture("ui_repo", git=False)
        (repo / SKILL / "control.mjs").unlink()
        (repo / SKILL / "SKILL.md").unlink()
        component = load_config(repo)["components"][0]
        component["commands"] = {}
        got = ui_details(repo, component)
        self.assertEqual(got["l3.ui_driver_present"],
                         f"no browser driver in {SKILL}/ (looked for control.mjs, control.js, control.ts, control.py)")
        self.assertEqual(got["l3.ui_proof_bar"], f"no {SKILL}/SKILL.md")
        self.assertEqual(got["l3.ui_verify_command"], "commands.verify is not set")
        self.assertEqual(got["l3.ui_verify_e2e"], "verify.e2e is not true in this component's config")

    def test_proof_bar_missing_section(self):
        repo = fixture("ui_repo", git=False)
        path = repo / SKILL / "SKILL.md"
        path.write_text(path.read_text().replace("## Proof bar", "## Evidence"))
        self.assertEqual(ui_details(repo)["l3.ui_proof_bar"], f"{SKILL}/SKILL.md has no \"## Proof bar\" section")


class ToolNamesInPassDetailTest(unittest.TestCase):  # J9
    def test_detected_and_declared_tools_are_named(self):
        repo = make_repo({
            "app/src/a.kt": "fun a() = 1\n",
            "sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/no-x.yml": "id: no-x\nlanguage: kotlin\nrule:\n  pattern: x()\n",
            ".slop-dr/config.json": json.dumps({"version": 1, "components": [{
                "name": "app", "stack": "generic", "paths": ["app/**"],
                "tools": {"linter": "gradlew lintDebug", "typechecker": "gradlew compileKotlin",
                          "boundary": "gradlew checkModules"}}]}),
        })
        got = checks_of(audit.run_audit(repo), "app")
        self.assertEqual(got["l2.linter_configured"]["detail"],
                         "a linter is configured: ast-grep; declared in config: gradlew lintDebug")
        self.assertEqual(got["l2.typechecker_configured"]["detail"],
                         "a type checker is declared in config: gradlew compileKotlin")
        self.assertEqual(got["l1.boundaries_declared"]["detail"],
                         "a boundary check is declared in config: gradlew checkModules")

    def test_detected_tool_only(self):
        got = checks_of(audit.run_audit(fixture("mixed_repo")), "web")
        self.assertEqual(got["l2.linter_configured"]["detail"], "a linter is configured: eslint")
        self.assertEqual(got["l2.typechecker_configured"]["detail"], "a type checker is configured: tsc")

    def test_detected_boundary_tool_is_named(self):
        from slopdr import adapters
        facts = {"linter": None, "typechecker": None, "strict": False, "boundaries": "import-linter",
                 "banned_api": False, "custom_rules": False,
                 "ci_tokens": {"linter": [], "typechecker": [], "boundary": []}}
        got = {c.id: c for c in adapters.standard_checks({"name": "svc", "paths": ["svc/**"],
                                                          "tools": {"boundary": "make deps"}}, facts, "")}
        self.assertEqual(got["l1.boundaries_declared"].detail,
                         "module boundaries are declared: import-linter; declared in config: make deps")


class BannedApiMarkerTest(unittest.TestCase):  # J3
    def run_generic(self, rule):
        cfg = {"version": 1, "components": [{"name": "app", "stack": "generic", "paths": ["app/**"]}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/r.yml": rule,
                          "app/A.swift": "let a = 1\n"})
        return checks_of(audit.run_audit(repo), "app")

    def test_unmarked_rule_is_not_a_banned_api_list(self):
        got = self.run_generic("id: test-names\nlanguage: swift\nrule:\n  pattern: func $X()\n")
        self.assertEqual(got["l1.banned_api_list"]["result"], "fail")
        self.assertEqual(got["l1.banned_api_list"]["detail"],
                         "no banned-API list found for this component (an ast-grep rule counts as one only when its "
                         "file has the top-level block `metadata:` with `  slop-dr: banned-api`)")
        self.assertEqual(got["l2.custom_rules_present"]["result"], "pass")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")

    def test_marked_rule_is_a_banned_api_list(self):
        for marker in ("metadata:\n  slop-dr: banned-api\n", "metadata:  # why\n  other: 1\n  slop-dr: 'banned-api'\n"):
            got = self.run_generic("id: no-print\nlanguage: swift\n" + marker + "rule:\n  pattern: print($$$)\n")
            self.assertEqual(got["l1.banned_api_list"]["result"], "pass", marker)

    def test_marker_must_be_inside_top_level_metadata(self):
        got = self.run_generic("id: x\nlanguage: swift\nrule:\n  slop-dr: banned-api\n"
                               "metadata:\n  note: 1\nother:\n  slop-dr: banned-api\n")
        self.assertEqual(got["l1.banned_api_list"]["result"], "fail")

    def test_python_unmarked_rule_with_ruff_banned_api_still_passes(self):
        from slopdr.check import list_files
        repo = make_repo({"pyproject.toml": '[tool.ruff.lint]\nselect = ["TID"]\n[tool.ruff.lint.flake8-tidy-imports.banned-api]\n'
                                            '"os.system".msg = "no"\n',
                          "sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/r.yml": "id: r\nlanguage: python\n", "a.py": "x = 1\n"})
        from slopdr.adapters import load_adapters
        f = load_adapters()["python"].module.facts(repo, list_files(repo), {"name": "root", "paths": ["**"]})
        self.assertTrue(f["banned_api"])

    def test_typescript_unmarked_rule_is_custom_but_not_banned(self):
        from slopdr.check import list_files
        from slopdr.adapters import load_adapters
        repo = make_repo({"tsconfig.json": "{}", "sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/r.yml": "id: r\nlanguage: typescript\n",
                          "a.ts": "let a = 1\n"})
        f = load_adapters()["typescript"].module.facts(repo, list_files(repo), {"name": "root", "paths": ["**"]})
        self.assertEqual((f["banned_api"], f["custom_rules"]), (False, True))


class CheckEntryPathsTest(unittest.TestCase):  # J5
    def coverage(self, entry):
        cfg = {"version": 1, "checks": [entry], "components": [
            {"name": "app", "stack": "generic", "paths": ["app/**"]},
            {"name": "scripts", "stack": "generic", "paths": ["scripts/**"]}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), "app/A.kt": "fun a() = 1\n",
                          "scripts/run.sh": "echo hi\n",
                          ".github/workflows/ci.yml": "on: [push]\njobs:\n  s:\n    steps:\n"
                                                     "      - run: python3 .slop-dr/bin/check.py check\n"})
        result = audit.run_audit(repo)
        return {n: checks_of(result, n)["l2.ratchet_in_ci"]["result"] for n in ("app", "scripts")}

    def test_unknown_tool_without_paths_is_not_credited(self):
        # nothing says which files a custom checker reads, so it is credited to no component
        entry = {"tool": "kotlin-checker", "cwd": ".", "command": "python3 tools/kc.py", "format": "generic"}
        self.assertEqual(self.coverage(entry), {"app": "fail", "scripts": "fail"})

    def test_entry_with_paths_covers_only_components_owning_a_match(self):
        entry = {"tool": "kotlin-checker", "cwd": ".", "command": "python3 tools/kc.py", "format": "generic",
                 "paths": ["**/*.kt", "app/**/*.kts"]}
        self.assertEqual(self.coverage(entry), {"app": "pass", "scripts": "fail"})

    def test_paths_is_validated(self):
        from slopdr import config
        for bad in ("app/**", [], [""], ["ok", 1]):
            cfg = {"version": 1, "components": [], "checks": [{"tool": "t", "format": "generic", "command": "true", "cwd": ".", "paths": bad}]}
            repo = make_repo({".slop-dr/config.json": json.dumps(cfg)}, git=False)
            with self.assertRaises(config.ConfigError) as ctx:
                config.load_config(repo)
            self.assertIn('"paths" must be a non-empty list of non-empty strings', str(ctx.exception))

    def test_shellcheck_disable_is_a_generic_suppression(self):
        cfg = {"version": 1, "components": [{"name": "scripts", "stack": "generic", "paths": ["scripts/**"]}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg),
                          "scripts/a.sh": "# shellcheck disable=SC2086\necho $x\n",
                          "scripts/b.bash": "#shellcheck  disable=SC2034\n", "scripts/c.txt": "# shellcheck disable\n"})
        self.assertEqual(audit.run_audit(repo)["metrics"]["suppressions"], 2)


class IgnoredSkillTest(unittest.TestCase):  # J6
    def test_git_ignored_skill_fails_and_warns(self):
        repo = fixture("ui_repo", git=False)
        (repo / ".gitignore").write_text(".claude/\n")
        from tests.helpers import _init
        _init(repo)
        result = audit.run_audit(repo)
        got = checks_of(result, "web")
        path = f"{SKILL}/SKILL.md"
        self.assertEqual((got["l3.verify_skill_present"]["result"], got["l3.verify_skill_present"]["detail"]),
                         ("fail", f"{path} exists but is git-ignored, so it cannot be committed"))
        self.assertEqual(got["l3.ui_proof_bar"]["detail"], f"{path} exists but is git-ignored, so it cannot be committed")
        self.assertEqual(got["l3.ui_driver_present"]["detail"],
                         f"{SKILL}/control.mjs exists but is git-ignored, so it cannot be committed")
        warning = (f"The verification skill {path} is git-ignored, so it cannot be committed. Change .gitignore so "
                   "that it no longer ignores that path.")
        self.assertIn(warning, result["warnings"])
        self.assertIn(f"- {warning}", (repo / ".slop-dr/audit.md").read_text())

    def test_untracked_but_not_ignored_skill_passes(self):
        repo = fixture("ui_repo")
        (repo / ".claude/skills/verify-web/SKILL.md").write_text((repo / SKILL / "SKILL.md").read_text() + "\n")
        result = audit.run_audit(repo)
        self.assertEqual(checks_of(result, "web")["l3.verify_skill_present"]["result"], "pass")
        self.assertFalse([w for w in result["warnings"] if "git-ignored" in w])


class ChangesAcrossConfigChangeTest(unittest.TestCase):  # J7
    def test_commit_is_recorded(self):
        import subprocess
        repo = fixture("mixed_repo")
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        self.assertEqual(audit.run_audit(repo)["commit"], head)
        self.assertIsNone(audit.run_audit(fixture("mixed_repo", git=False))["commit"])
        self.assertIsNone(audit.run_audit(make_repo({"a.py": "x = 1\n"}, git=False))["commit"])

    def test_commit_is_null_with_no_commits(self):
        import subprocess
        repo = make_repo({"a.py": "x = 1\n"}, git=False)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        self.assertIsNone(audit.run_audit(repo)["commit"])

    def test_split_component_is_listed_not_compared(self):
        repo = fixture("mixed_repo")
        first = audit.run_audit(repo, full=True)
        path = repo / ".slop-dr/config.json"
        cfg = json.loads(path.read_text())
        svc = next(c for c in cfg["components"] if c["name"] == "svc")
        cfg["components"].remove(svc)
        cfg["components"] += [{**svc, "name": "svc-a", "paths": ["svc/a/**"]}, {**svc, "name": "svc-b"}]
        path.write_text(json.dumps(cfg))
        result = audit.run_audit(repo, full=True)
        ch = result["changes"]
        self.assertEqual((ch["added"], ch["removed"], ch["since"]), (["svc-a", "svc-b"], ["svc"], first["commit"]))
        self.assertFalse([c for c in ch["cells"] + ch["now_passing"] + ch["now_failing"] if c["component"] != "web"])
        md = (repo / ".slop-dr/audit.md").read_text()
        body = md.split("## Since the last audit\n\n", 1)[1].split("\n## ", 1)[0]
        self.assertTrue(body.startswith(f"Compared with the audit at {first['commit'][:7]}.\n\n"))
        self.assertIn("- new component: svc-a\n- new component: svc-b\n- removed component: svc\n", body)
        self.assertNotIn("now failing: svc", body)

    def test_previous_without_commit_has_no_compared_line(self):
        repo = fixture("mixed_repo")
        prev = audit.run_audit(repo, full=True)
        del prev["commit"]
        prev["components"] = [c for c in prev["components"] if c["name"] != "web"]
        (repo / ".slop-dr/audit.json").write_text(json.dumps(prev))
        result = audit.run_audit(repo, full=True)
        self.assertEqual((result["changes"]["added"], result["changes"]["since"]), (["web"], None))
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertNotIn("Compared with", md)
        self.assertIn("## Since the last audit\n\n- new component: web\n", md)


class JobsThatNeverRunTest(unittest.TestCase):  # J1
    PY = {"pyproject.toml": "[tool.ruff]\n[tool.mypy]\nstrict = true\n[tool.importlinter]\n", "a.py": "x = 1\n"}

    def run_py(self, workflows):
        repo = make_repo({**self.PY, **{f".github/workflows/{n}": t for n, t in workflows.items()}})
        result = audit.run_audit(repo)
        return result, checks_of(result, "root")

    def test_unconditional_job_counts_and_detail_names_file_and_token(self):
        result, got = self.run_py({"lint.yml": "on: [push]\njobs:\n  l:\n    runs-on: x\n    steps:\n"
                                               "      - run: ruff check .\n      - run: mypy .\n"})
        self.assertEqual(got["l2.linter_in_ci"]["detail"], "the linter runs in CI (lint.yml: ruff)")
        self.assertEqual(got["l2.typechecker_in_ci"]["detail"], "the type checker runs in CI (lint.yml: mypy); covers 1 of 1 source files")
        self.assertEqual(result["warnings"], [])

    def test_a_job_that_never_runs_is_not_counted(self):
        for cond in ("false", "github.event_name == 'schedule'", "${{ github.event_name == 'release' }}"):
            wf = ("on:\n  push:\n  pull_request:\njobs:\n  off:\n    if: " + cond + "\n    runs-on: x\n    steps:\n"
                  "      - run: ruff check .\n  on2:\n    runs-on: x\n    steps:\n      - run: mypy .\n")
            result, got = self.run_py({"lint.yml": wf})
            self.assertEqual(got["l2.linter_in_ci"]["result"], "fail", cond)
            self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")
            self.assertIn(audit.CONDITIONAL_WARNING.format(n=1, files="lint.yml"), result["warnings"])

    def test_continue_on_error_step_and_job_are_not_counted(self):
        a = ("on: push\njobs:\n  t:\n    runs-on: x\n    steps:\n      - name: lint\n"
             "        continue-on-error: true\n        run: ruff check .\n      - run: lint-imports\n")
        b = ("on: [pull_request]\njobs:\n  t:\n    continue-on-error: true  # flaky\n    runs-on: x\n"
             "    steps:\n    - run: mypy .\n    - run: lint-imports\n")
        result, got = self.run_py({"a.yml": a, "b.yml": b})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")
        self.assertEqual(got["l1.boundaries_in_ci"]["detail"], "the boundary check runs in CI (a.yml: lint-imports)")
        self.assertIn("2 CI steps or jobs have continue-on-error and are not counted: a.yml, b.yml",
                      result["warnings"])

    def test_step_continue_on_error_with_expression_still_counts(self):
        wf = ("on: push\njobs:\n  t:\n    steps:\n      - run: ruff check .\n"
              "        continue-on-error: ${{ matrix.experimental }}\n")
        _, got = self.run_py({"a.yml": wf})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_manual_or_scheduled_workflow_counts_for_nothing(self):
        result, got = self.run_py({
            "nightly.yml": "on:\n  schedule:\n    - cron: '0 0 * * *'\n  workflow_dispatch:\n"
                           "jobs:\n  l:\n    steps:\n      - run: ruff check .\n",
            "manual.yml": "on: workflow_dispatch\njobs:\n  l:\n    if: true\n    steps:\n      - run: mypy .\n"})
        self.assertEqual(got["l2.linter_in_ci"]["result"], "fail")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")
        self.assertEqual(result["warnings"], [
            "2 workflows run only on manual or scheduled triggers and are not counted: manual.yml, nightly.yml"])

    def test_declared_tool_in_conditional_job_passes_marked(self):
        cfg = {"version": 1, "components": [{"name": "core", "stack": "generic", "paths": ["core/**"],
                                             "tools": {"typechecker": "cargo check"}}]}
        wf = ("on: [push]\njobs:\n  build:\n    if: github.repository == 'x/y'\n    steps:\n"
              "      - run: cargo check\n")
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), ".github/workflows/build.yml": wf,
                          "core/a.rs": "fn main() {}\n"})
        got = checks_of(audit.run_audit(repo), "core")["l2.typechecker_in_ci"]
        self.assertEqual((got["result"], got["detail"]), (
            "pass", "the type checker runs in CI (build.yml: cargo check) (in a conditional job)"))

    def test_ratchet_and_verify_details_name_the_workflow(self):
        cfg = {"version": 1, "checks": [{"tool": "x", "format": "generic", "cwd": ".", "command": "x", "paths": ["**"]}],
               "components": [{"name": "app", "stack": "generic", "paths": ["app/**"], "kind": "ui",
                               "commands": {"verify": "true"}}]}
        wf = ("on: [push]\njobs:\n  s:\n    steps:\n      - run: python3 .slop-dr/bin/check.py check\n"
              "      - run: python3 .slop-dr/bin/verify.py ci\n")
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), ".github/workflows/slop.yml": wf,
                          "app/a.txt": "a\n"})
        got = checks_of(audit.run_audit(repo), "app")
        self.assertEqual(got["l2.ratchet_in_ci"]["detail"], "the Slop Doctor ratchet runs in CI and a check entry "
                                                            "covers this component (slop.yml: .slop-dr/bin/check.py)")
        self.assertEqual(got["l3.verify_in_ci"]["detail"],
                         "the verification runner runs in CI and this component registers something for it to run "
                         "(slop.yml: .slop-dr/bin/verify.py)")
        self.assertEqual(got["l1.suppressions_ratcheted"]["detail"],
                         "suppression comments are ratcheted in CI (slop.yml: .slop-dr/bin/check.py)")


def drafted(files):
    from slopdr import config
    repo = make_repo(files)
    audit.run_audit(repo)
    cfg = config.load_config(repo)
    return {c["name"]: (c["stack"], c["paths"]) for c in cfg["components"]}, cfg


def many(prefix, ext, n=5):
    return {f"{prefix}/f{i}{ext}": "x\n" for i in range(n)}


class DraftOtherLanguagesTest(unittest.TestCase):  # J2
    def test_rust_gradle_swift_beside_python_root(self):
        files = {"pyproject.toml": "[project]\nname='x'\n", "tools/gen.py": "x = 1\n", "Cargo.toml": "[workspace]\n",
                 **many("crates/core/src", ".rs", 3), **many("crates/cli/src", ".rs", 2),
                 **many("android/app/src/main/kotlin", ".kt", 5), **many("android/app/src/main/java", ".java", 2),
                 **many("ios/App", ".swift", 6), **many("scripts", ".sh", 4)}
        comps, cfg = drafted(files)
        # no catch-all beside other components: the root owns the directories with code nobody else owns
        self.assertEqual(comps, {"root": ("python", ["scripts/**", "tools/**"]), "rust": ("generic", ["crates/**"]),
                                 "kotlin": ("generic", ["android/**"]), "swift": ("generic", ["ios/**"])})
        self.assertIs(cfg["reviewed"], False)

    def test_kotlin_and_java_in_different_dirs_are_separate(self):
        comps, _ = drafted({**many("app", ".kt"), **many("lib", ".java")})
        self.assertEqual(comps, {"kotlin": ("generic", ["app/**"]), "java": ("generic", ["lib/**"])})

    def test_dirs_holding_python_sources_are_not_used(self):
        files = {"pyproject.toml": "", "src/a.py": "x = 1\n", **many("src/native", ".go", 3),
                 **many("cmd/tool", ".go", 2), "src/b.go": "x\n"}
        comps, _ = drafted(files)
        # src/ holds Python, so the shallowest clean directories are src/native and cmd; src/b.go gets src/*.go
        self.assertEqual(comps["go"], ("go", ["cmd/**", "src/*.go", "src/native/**"]))

    def test_below_threshold_or_root_only_or_too_many_dirs_is_not_drafted(self):
        self.assertEqual(drafted({**many("a", ".rs", 4)})[0], {})
        self.assertEqual(drafted({**{f"f{i}.rs": "" for i in range(6)}})[0], {})
        self.assertEqual(drafted({f"d{i}/a.rs": "" for i in range(9)})[0], {})
        self.assertEqual(drafted({f"d{i}/a.rs": "" for i in range(8)})[0]["rust"][1], [f"d{i}/**" for i in range(8)])

    def test_two_languages_never_share_a_glob(self):
        comps, _ = drafted({**many("apps/ios", ".swift", 6), **many("apps/android", ".kt", 5)})
        self.assertEqual(comps, {"swift": ("generic", ["apps/**"])})

    def test_every_code_extension_has_a_language_or_a_stack(self):
        for ext in audit.CODE_EXTENSIONS:
            self.assertTrue(ext in audit.LANGUAGES or ext in audit.STACK_EXTENSIONS, ext)

    def test_existing_config_is_not_redrafted(self):
        cfg = {"version": 1, "components": [{"name": "root", "stack": "python", "paths": ["**"]}]}
        repo = make_repo({".slop-dr/config.json": json.dumps(cfg), **many("crates", ".rs", 6)})
        result = audit.run_audit(repo)
        self.assertEqual([c["name"] for c in result["components"]], ["root"])


if __name__ == "__main__":
    unittest.main()
