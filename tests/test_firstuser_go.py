"""First-user round, package go: what the audit says about Go repos. Invented repos only."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of

GOLANGCI = """version: "2"
linters:
  default: none
  enable:
    - depguard
  settings:
    depguard:
      rules:
        handlers:
          files:
            - "**/internal/api/*.go"
          deny:
            - pkg: example.com/shelf/internal/store
              desc: handlers use the repository interface
"""


def wf(*runs: str) -> str:
    steps = "".join(f"      - run: {r}\n" for r in runs)
    return ("on: [push, pull_request]\njobs:\n  j:\n    runs-on: ubuntu-latest\n    steps:\n"
            "      - uses: actions/checkout@v4\n" + steps)


def go_repo(**extra):
    return {"go.mod": "module example.com/shelf\n\ngo 1.22\n",
            "internal/api/handlers.go": "package api\n\nfunc H() {}\n",
            "internal/store/mem.go": "package store\n\nfunc M() {}\n", **extra}


def dry(files, comps=None):
    comps = comps or [{"name": "root", "stack": "go", "paths": ["**"]}]
    cfg = {"version": 1, "components": [dict(c, kind=c.get("kind", "library")) for c in comps]}
    return audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files}), write=False)


def result(r, name, cid):
    c = checks_of(r, name)[cid]
    return c["result"], c["detail"]


class InstallIsNoRunTest(unittest.TestCase):
    """`go install <golangci-lint package>@v` installs the linter; no step runs it."""

    def test_an_install_alone_runs_nothing(self):
        r = dry(go_repo(**{".golangci.yml": GOLANGCI, ".github/workflows/ci.yml": wf(
            "go install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.16.0", "go test ./...")}))
        for cid in ("l2.linter_in_ci", "l1.boundaries_in_ci"):
            got = result(r, "root", cid)
            self.assertNotEqual(got[0], "pass", (cid, got))
        tc = result(r, "root", "l2.typechecker_in_ci")
        self.assertEqual(tc[0], "pass")
        self.assertNotIn("install", tc[1])

    def test_install_then_run_names_the_run(self):
        r = dry(go_repo(**{".golangci.yml": GOLANGCI, ".github/workflows/ci.yml": wf(
            "go install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.16.0", "golangci-lint run ./...")}))
        got = result(r, "root", "l2.linter_in_ci")
        self.assertEqual(got[0], "pass")
        self.assertIn("golangci-lint", got[1])
        self.assertNotIn("install", got[1])

    def test_go_run_of_the_package_still_runs_it(self):
        r = dry(go_repo(**{".golangci.yml": GOLANGCI, ".github/workflows/ci.yml": wf(
            "go run -mod=mod github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.16.0 run ./...")}))
        self.assertEqual(result(r, "root", "l2.linter_in_ci")[0], "pass")


CLI_TEST = """package main

import "testing"

func TestRun(t *testing.T) {
	steps := []struct {
		name     string
		args     []string
		wantCode int
	}{
%s
	}
	for _, st := range steps {
		if code := run(st.args); code != st.wantCode {
			t.Fatalf("exit = %%d, want %%d", code, st.wantCode)
		}
	}
}
"""


class GoTableExitTest(unittest.TestCase):
    """A table-driven Go test asserting the exit code of an in-process `run`."""

    def check(self, rows):
        files = go_repo(**{"cmd/x/main.go": "package main\n\nfunc run(a []string) int { return 0 }\n",
                           "cmd/x/main_test.go": CLI_TEST % rows})
        return result(dry(files, [{"name": "cli", "stack": "go", "kind": "cli", "paths": ["**"]}]),
                      "cli", "l3.cli_error_cases")

    def test_keyed_rows_with_a_non_zero_code_pass(self):
        got = self.check('\t\t{name: "ok", wantCode: 0},\n\t\t{name: "bad", args: []string{"x"}, wantCode: 2},')
        self.assertEqual(got[0], "pass", got)
        self.assertIn("cmd/x/main_test.go", got[1])

    def test_positional_rows_are_unknown_not_fail(self):
        got = self.check('\t\t{"ok", nil, 0},\n\t\t{"bad", []string{"x"}, 2},')
        self.assertEqual(got[0], "unknown", got)

    def test_no_exit_compared_still_fails(self):
        files = go_repo(**{"cmd/x/main.go": "package main\n\nfunc run(a []string) int { return 0 }\n",
                           "cmd/x/main_test.go": "package main\n\nimport \"testing\"\n\nfunc TestRun(t *testing.T) "
                                                 "{\n\tif got := name(); got != \"x\" {\n\t\tt.Fatal(got)\n\t}\n}\n"})
        got = result(dry(files, [{"name": "cli", "stack": "go", "kind": "cli", "paths": ["**"]}]),
                     "cli", "l3.cli_error_cases")
        self.assertEqual(got[0], "fail", got)


V1 = """linters:
  disable-all: true
  enable:
    - govet
    - nolintlint
"""
MAKEFILE = "lint:\n\tgolangci-lint run ./...\n\ntest:\n\tgo test ./...\n"


class DeadConfigTest(unittest.TestCase):
    """A golangci-lint config only a Makefile target CI never calls runs: it lints nothing in CI."""

    def run_it(self, *steps, extra=None):
        files = go_repo(**{".golangci.yml": V1, "Makefile": MAKEFILE, ".github/workflows/ci.yml": wf(*steps),
                           **(extra or {})})
        return dry(files, [{"name": "api", "stack": "go", "paths": ["internal/**"]}])

    def test_a_make_target_ci_never_calls_keeps_nothing_alive(self):
        r = self.run_it("go vet ./...", "go test ./...")
        # a local `make lint` keeps the config configured; no CI workflow runs it, and the finding says so
        self.assertEqual(result(r, "api", "l2.linter_configured"), ("pass", "a linter is configured: golangci-lint"))
        texts = [f["text"] for f in r["findings"]]
        # the config is in v1 format with no version pinned, which the finding also says
        self.assertTrue(any(t.startswith("golangci-lint is configured (.golangci.yml) but no CI workflow runs it")
                            for t in texts), texts)
        self.assertFalse([e for e in r["enforced"] if "nolintlint" in e["text"]], r["enforced"])

    def test_a_v1_config_beside_a_v2_install_is_unloadable(self):
        r = self.run_it("go install github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.16.0", "go vet ./...")
        text = next(f["text"] for f in r["findings"] if f["text"].startswith("golangci-lint is configured"))
        self.assertIn("in golangci-lint v1 format, and .github/workflows/ci.yml names golangci-lint v2, which cannot "
                      "load it", text)

    def test_a_make_target_ci_calls_runs_it(self):
        r = self.run_it("make lint", "go test ./...")
        self.assertEqual(result(r, "api", "l2.linter_configured")[0], "pass")
        self.assertIn("golangci-lint", result(r, "api", "l2.linter_configured")[1])
        self.assertTrue([e for e in r["enforced"] if "nolintlint" in e["text"]], r["enforced"])

    def test_no_recipe_and_no_reaching_vet_fails_with_the_dead_config_reason(self):
        files = go_repo(**{".golangci.yml": V1, ".github/workflows/ci.yml": wf("go test ./...")})
        got = result(dry(files, [{"name": "api", "stack": "go", "paths": ["internal/**"]}]), "api",
                     "l2.linter_configured")
        self.assertEqual(got[0], "fail")
        self.assertIn("no CI command, recipe or script runs it", got[1])


class SpacedNolintTest(unittest.TestCase):
    """golangci-lint v2 honours `// nolint:x` (with a space): it is a suppression comment too."""

    def test_spaced_nolint_counts(self):
        r = dry(go_repo(**{"internal/api/debug.go": 'package api\n\nimport (\n\t_ "example.com/shelf/internal/store" '
                                                    '// nolint:depguard // debug only\n\t_ "fmt" //nolint:depguard\n)\n'
                                                    '\nvar nolintable = 1\n'}))
        self.assertEqual(r["metrics"]["suppressions"], 2)


class NestedModuleRatchetTest(unittest.TestCase):
    """A golangci-lint check entry run at the root (`./...`) does not reach a nested module with its own go.mod."""

    def test_root_entry_does_not_cover_a_nested_module(self):
        entry = {"tool": "golangci-lint", "format": "golangci", "cwd": ".",
                 "command": "golangci-lint run --output.json.path=stdout ./..."}
        files = go_repo(**{"tools/lc/go.mod": "module example.com/lc\n\ngo 1.22\n",
                           "tools/lc/main.go": "package main\n\nfunc main() {}\n",
                           ".github/workflows/ci.yml": wf("python3 .slop-dr/bin/check.py check", "go test ./...")})
        comps = [{"name": "root", "stack": "go", "paths": ["internal/**", "go.mod"]},
                 {"name": "lc", "stack": "go", "paths": ["tools/lc/**"]}]
        cfg = {"version": 1, "checks": [entry], "components": [dict(c, kind="library") for c in comps]}
        r = audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files}), write=False)
        self.assertEqual(result(r, "root", "l2.ratchet_in_ci")[0], "pass")
        got = result(r, "lc", "l2.ratchet_in_ci")
        self.assertEqual(got[0], "fail")
        self.assertIn("a Go entry run above the component's own go.mod does not reach it", got[1])
        cfg["checks"].append(dict(entry, cwd="tools/lc"))
        r = audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files}), write=False)
        self.assertEqual(result(r, "lc", "l2.ratchet_in_ci")[0], "pass")


class BuildTagsTest(unittest.TestCase):
    """CI builds `-tags integration` files that golangci-lint, given no build tags, never lints."""

    def findings(self, cfg):
        r = dry(go_repo(**{".golangci.yml": cfg, "internal/api/debug.go": "//go:build integration\n\npackage api\n",
                           ".github/workflows/ci.yml": wf("golangci-lint run ./...",
                                                          "go test -tags integration ./...")}))
        return [f for f in r["findings"] if "build-tags" in f["text"]]

    def test_untagged_lint_is_reported_with_file_and_line(self):
        got = self.findings(GOLANGCI)
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0]["evidence"], "internal/api/debug.go:1")
        self.assertIn("set `run.build-tags: [integration]` in .golangci.yml", got[0]["text"])

    def test_config_with_the_tag_is_quiet(self):
        self.assertEqual(self.findings(GOLANGCI + "run:\n  build-tags:\n    - integration\n"), [])


class RelativeDepguardGlobTest(unittest.TestCase):
    """depguard matches `files` on the absolute path: a relative glob reaches no file and credits nothing."""

    def test_relative_files_glob_credits_nothing(self):
        cfg = GOLANGCI.replace('"**/internal/api/*.go"', '"internal/api/*.go"')
        r = dry(go_repo(**{".golangci.yml": cfg, ".github/workflows/ci.yml": wf("golangci-lint run ./...")}))
        self.assertEqual(result(r, "root", "l1.banned_api_list")[0], "fail")
        self.assertNotEqual(result(r, "root", "l1.boundaries_declared")[0], "pass")


LEDGER_ENTRY = {"id": "e1", "tool": "golangci-lint", "rule": "depguard", "component": "root", "rung": 2,
                "correction": "handlers use the repository interface"}


class DepguardSwitchedOffTest(unittest.TestCase):
    """Deleting `- depguard` from `enable` while its rule stays in settings: the boundary fails, and garden names
    the ledger entry whose linter is off."""

    def repo(self, cfg):
        entry = {"tool": "golangci-lint", "format": "golangci", "cwd": ".", "command": "golangci-lint run ./..."}
        conf = {"version": 1, "checks": [entry],
                "components": [{"name": "root", "stack": "go", "kind": "library", "paths": ["**"]}]}
        return make_repo({".slop-dr/config.json": json.dumps(conf), ".slop-dr/ledger/e1.json": json.dumps(LEDGER_ENTRY),
                          ".golangci.yml": cfg, ".github/workflows/ci.yml": wf("golangci-lint run ./..."),
                          **go_repo()})

    def test_boundary_fails_not_na(self):
        off = GOLANGCI.replace("    - depguard\n", "    - govet\n")
        r = audit.run_audit(self.repo(off), write=False)
        got = result(r, "root", "l1.boundaries_declared")
        self.assertEqual(got, ("fail", (".golangci.yml has a depguard rule denying the module's own packages, but "
                                        "depguard is not switched on")))
        r = audit.run_audit(self.repo(GOLANGCI), write=False)
        self.assertEqual(result(r, "root", "l1.boundaries_declared")[0], "pass")

    def test_garden_names_the_linter_switched_off(self):
        from slopdr import check, config, garden
        repo = self.repo(GOLANGCI.replace("    - depguard\n", "    - govet\n"))
        got = garden.ledger_section(repo, check.list_files(repo), config.load_config(repo))
        self.assertEqual(got, [{"entry": "e1", "problem": "rule_off", "tool": "golangci-lint", "rule": "depguard"}])
        repo = self.repo(GOLANGCI)
        self.assertEqual(garden.ledger_section(repo, check.list_files(repo), config.load_config(repo)), [])


class PytestOptionValueTest(unittest.TestCase):
    """`pytest --cov app/` runs the testpaths suite: an option's value is no test path."""

    def run_it(self, cmd):
        files = {"pyproject.toml": '[project]\nname = "a"\n[tool.pytest.ini_options]\ntestpaths = ["tests"]\n',
                 "app/__init__.py": "", "app/m.py": "x = 1\n", "tests/test_m.py": "def test_x():\n    assert 1\n",
                 "tests/test_n.py": "def test_y():\n    assert 1\n", ".github/workflows/ci.yml": wf(cmd)}
        r = dry(files, [{"name": "app", "stack": "python", "paths": ["**"]}])
        return result(r, "app", "l3.verify_in_ci"), [f["text"] for f in r["findings"] if "test files run" in f["text"]]

    def test_valued_options_are_not_paths(self):
        for cmd in ("pytest --cov app/", "pytest --cov app/ --junitxml out/x.xml", "pytest -o cache_dir=x/ -p no:x"):
            got, found = self.run_it(cmd)
            self.assertEqual(got, ("pass", "CI runs this component's existing test suite (ci.yml: pytest)"), cmd)
            self.assertEqual(found, [], cmd)

    def test_a_named_test_file_still_narrows(self):
        got, _ = self.run_it("pytest --cov app/ tests/test_m.py")
        self.assertIn("1 of 2 test files", got[1])


class RootToolConfigTest(unittest.TestCase):
    """A tool's config at the repository root (eslint.config.js) is not unowned source."""

    def test_root_config_is_not_unowned(self):
        r = dry(go_repo(**{"eslint.config.js": "export default [];\n", "scripts/x.js": "console.log(1);\n"}),
                [{"name": "root", "stack": "go", "paths": ["internal/**", "go.mod"]}])
        unowned = [u for u in r["unsupported"] if u["component"] is None]
        self.assertEqual([u["counts"] for u in unowned], [{".js": 1}])


class LinterReasonTextTest(unittest.TestCase):
    """The reasons name what CI runs and what the config says."""

    def nested(self, cfg, *steps):
        files = go_repo(**{".golangci.yml": cfg, "loadgen/go.mod": "module example.com/lg\n\ngo 1.22\n",
                           "loadgen/main.go": "package main\n\nfunc main() {}\n",
                           ".github/workflows/ci.yml": wf(*steps)})
        return dry(files, [{"name": "root", "stack": "go", "paths": ["internal/**", "go.mod"]},
                           {"name": "lg", "stack": "go", "paths": ["loadgen/**"]}])

    def test_an_excluded_module_is_said_to_be_excluded(self):
        cfg = GOLANGCI + "  exclusions:\n    paths:\n      - loadgen\n"
        r = self.nested(cfg, "golangci-lint run ./...", "go vet ./...")
        self.assertEqual(result(r, "lg", "l2.linter_configured"),
                         ("fail", ".golangci.yml excludes every Go file of this component from linting"))

    def test_go_vet_is_not_called_golangci_lint(self):
        hook = "repos:\n  - repo: https://github.com/golangci/golangci-lint\n    hooks:\n      - id: golangci-lint\n"
        r = dry({**go_repo(), ".golangci.yml": GOLANGCI, ".pre-commit-config.yaml": hook,
                 "loadgen/go.mod": "module example.com/lg\n\ngo 1.22\n", "loadgen/main.go": "package main\n",
                 ".github/workflows/ci.yml": wf("go vet ./...")},
                [{"name": "lg", "stack": "go", "paths": ["loadgen/**"]}])
        self.assertEqual(result(r, "lg", "l2.linter_in_ci"),
                         ("fail", "CI runs go vet (ci.yml: go vet ./...), which does not reach this component's files"))

    def test_typechecker_evidence_names_the_run_that_reaches(self):
        files = go_repo(**{"loadgen/go.mod": "module example.com/lg\n\ngo 1.22\n",
                           "loadgen/main.go": "package main\n\nfunc main() {}\n",
                           ".github/workflows/ci.yml": wf("go build ./...", "cd loadgen && go vet ./...")})
        r = dry(files, [{"name": "lg", "stack": "go", "paths": ["loadgen/**"]}])
        self.assertEqual(result(r, "lg", "l2.typechecker_in_ci"), ("pass", "the type checker runs in CI (ci.yml: go vet)"))


class LocalOnlyRulesTest(unittest.TestCase):
    """A config only a local `make lint` runs, as a Rust list only a local runner denies: its ban list counts as
    configured, its custom rules are not credited."""

    def test_ban_list_kept_custom_rules_unknown(self):
        files = go_repo(**{".golangci.yml": GOLANGCI, "Makefile": MAKEFILE, ".github/workflows/ci.yml": wf("go test ./...")})
        r = dry(files)
        self.assertEqual(result(r, "root", "l1.banned_api_list")[0], "pass")
        got = result(r, "root", "l2.custom_rules_present")
        self.assertEqual(got[0], "unknown", got)
        self.assertIn("only a local recipe names it", got[1])
        files[".github/workflows/ci.yml"] = wf("make lint", "go test ./...")
        self.assertEqual(result(dry(files), "root", "l2.custom_rules_present")[0], "pass")


class DepguardNoRulesTest(unittest.TestCase):
    """depguard on with no rules in a v2 config flags every non-stdlib import: said, citing its line."""

    def test_finding(self):
        cfg = 'version: "2"\nlinters:\n  default: none\n  enable:\n    - depguard\n'
        r = dry(go_repo(**{".golangci.yml": cfg, ".github/workflows/ci.yml": wf("golangci-lint run ./...")}))
        got = [f for f in r["findings"] if "depguard in .golangci.yml with no rules" in f["text"]]
        self.assertEqual([f["evidence"] for f in got], [".golangci.yml:5"])
        r = dry(go_repo(**{".golangci.yml": GOLANGCI, ".github/workflows/ci.yml": wf("golangci-lint run ./...")}))
        self.assertFalse([f for f in r["findings"] if "with no rules" in f["text"]])


class GoCallCountTest(unittest.TestCase):
    """"No `fmt.Println` outside `cmd/`": the prose-rule finding counts the Go files that call it outside cmd/."""

    def test_calls_outside_the_exempt_folder_are_counted(self):
        r = dry(go_repo(**{"AGENTS.md": "# Rules\n\n- No `fmt.Println` outside `cmd/`; library code logs with slog.\n",
                           "cmd/shelf/main.go": 'package main\n\nimport "fmt"\n\nfunc main() { fmt.Println("hi") }\n',
                           "internal/api/stats.go": 'package api\n\nimport "fmt"\n\nfunc S() {\n\tfmt.Println("x")\n}\n'}))
        got = [f["text"] for f in r["findings"] if f["kind"] == "prose_rule"]
        self.assertEqual(len(got), 1, got)
        self.assertIn("1 file calls `fmt.Println` now (internal/api/stats.go:6)", got[0])


class HuntRecheckTest(unittest.TestCase):
    """A hunt entry whose cited file changed after the hunt was committed is shown with a re-check, never leading."""

    def test_a_changed_citation_stops_the_entry_leading(self):
        from tests.test_0370_h2 import audit_with, entry, report
        repo, result = audit_with([entry()])
        self.assertIn("Worth doing first (S, under 30 minutes): app: 3 tests cannot fail", report(repo))
        ci = repo / ".github/workflows/ci.yml"
        ci.write_text(ci.read_text() + "      - run: echo more\n")
        result = audit.run_audit(repo)
        f = next(f for f in result["findings"] if f["kind"] == "hunt")
        self.assertIn("(from the hunt; re-check)", f["headline"])
        self.assertIn(".github/workflows/ci.yml changed after the hunt recorded this", f["text"])
        self.assertNotIn("Worth doing first (S, under 30 minutes): app: 3 tests cannot fail", report(repo))


if __name__ == "__main__":
    unittest.main()
