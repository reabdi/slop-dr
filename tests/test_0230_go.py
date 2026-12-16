"""The Go stack. golangci-lint (depguard, forbidigo), go vet, the Go compiler as the type checker, and
drafting from go.mod. Invented modules only."""
import unittest

from slopdr import adapters
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of, ci, facts_of, run

GO = adapters.load_adapters()["go"].module
MOD = {"go.mod": "module example.test/shop\n\ngo 1.23\n", "cart/cart.go": "package cart\n",
       "cart/cart_test.go": "package cart\n", "store/db.go": "package store\n"}
V2 = """version: "2"
linters:
  default: none
  enable:
    - govet
    - depguard
    - forbidigo
  settings:
    depguard:
      rules:
        main:
          deny:
            - pkg: io/ioutil
              desc: use os or io
        layers:
          files:
            - "**/cart/*.go"
          deny:
            - pkg: example.test/shop/store
              desc: cart must not reach the store
    forbidigo:
      forbid:
        - pattern: '^fmt\\.Print.*$'
"""
ALL = [{"name": "shop", "stack": "go", "paths": ["**"]}]


class YamlTest(unittest.TestCase):
    def test_block_lists_and_maps(self):
        got = GO.yaml("a:\n  b:\n    - x\n    - k: v  # note\n      j: 'w'\n  c: [p, \"q\"]\nd:\n- y\n")
        self.assertEqual(got, {"a": {"b": ["x", {"k": "v", "j": "w"}], "c": ["p", "q"]}, "d": ["y"]})


class GolangciTest(unittest.TestCase):
    def test_depguard_and_forbidigo(self):
        got = facts_of("go", {**MOD, ".golangci.yml": V2}, ALL[0])
        self.assertEqual(got["linter"], "golangci-lint")
        self.assertEqual(got["boundaries"], "depguard")
        self.assertTrue(got["banned_api"])
        self.assertTrue(got["custom_rules"])
        self.assertEqual(got["typechecker"], "go build")

    def test_depguard_off_or_out_of_scope_bans_nothing(self):
        off = V2.replace("    - depguard\n", "").replace("    - forbidigo\n", "")
        got = facts_of("go", {**MOD, ".golangci.yml": off}, ALL[0])
        self.assertEqual((got["linter"], got["banned_api"], got["custom_rules"], got["boundaries"]),
                         ("golangci-lint", False, False, False))
        # the layers rule's files reach only cart/: the store component has no boundary
        got = facts_of("go", {**MOD, ".golangci.yml": V2}, {"name": "s", "paths": ["store/**"]})
        self.assertEqual(got["boundaries"], False)
        self.assertTrue(got["banned_api"])

    def test_v1_defaults_and_disable_all(self):
        got = facts_of("go", {**MOD, ".golangci.toml": "[linters-settings.depguard.rules.main]\ndeny = [{pkg = 'x'}]\n"},
                       ALL[0])
        self.assertEqual(got["linter"], "golangci-lint")
        self.assertFalse(got["banned_api"])  # depguard is not a v1 default linter
        got = facts_of("go", {**MOD, ".golangci.json": '{"linters": {"disable-all": true, "enable": ["depguard"]},'
                                                        ' "linters-settings": {"depguard": {"rules": {"m": {"deny":'
                                                        ' [{"pkg": "x"}]}}}}}'}, ALL[0])
        self.assertTrue(got["banned_api"])

    def test_no_linter_enabled_is_no_linter(self):
        got = facts_of("go", {**MOD, ".golangci.yml": 'version: "2"\nlinters:\n  default: none\n'}, ALL[0])
        self.assertIsNone(got["linter"])
        self.assertIn("enables no linter", got["linter_miss"])

    def test_commands_that_run_golangci(self):
        self.assertTrue(GO.lints("golangci-lint run ./..."))
        self.assertTrue(GO.lints("go tool golangci-lint run"))
        self.assertTrue(GO.lints("go run github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.1.0 run"))
        self.assertFalse(GO.lints("go run github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.1.0 fmt"))
        self.assertFalse(GO.lints("golangci-lint fmt"))


class AuditTest(unittest.TestCase):
    def test_golangci_action_and_go_test(self):
        wf = ("on: [pull_request]\njobs:\n  lint:\n    steps:\n      - uses: golangci/golangci-lint-action@v8\n"
              "      - run: go test ./...\n")
        got = checks_of(run({**MOD, ".golangci.yml": V2, ".github/workflows/ci.yml": wf}, ALL), "shop")
        for cid in ("l2.linter_configured", "l2.linter_in_ci", "l1.banned_api_list", "l1.boundaries_declared",
                    "l1.boundaries_in_ci", "l2.custom_rules_present", "l2.typechecker_configured",
                    "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(got[cid]["result"], "pass", cid)
        self.assertEqual(got["l2.typechecker_strict"]["result"], "na")

    def test_make_wrapper_runs_golangci(self):
        files = {**MOD, ".golangci.yml": V2,
                 "Makefile": "LINT_PKG ?= github.com/golangci/golangci-lint/v2/cmd/golangci-lint@v2.1.0\n"
                             "lint:\n\tLINT_PKG=$(LINT_PKG) go run ./build/lint.go\n",
                 "build/lint.go": 'package main\nimport ("os"; "os/exec")\nfunc main() {\n'
                                  '\texec.Command("go", "run", os.Getenv("LINT_PKG"), "run").Run()\n}\n',
                 ".github/workflows/ci.yml": ci("make lint")}
        got = checks_of(run(files, ALL), "shop")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")

    def test_golangci_run_with_no_config_lints_with_its_defaults(self):
        # the lint action, with no .golangci.yml, runs golangci-lint's default linters
        wf = ("on: [pull_request]\njobs:\n  lint:\n    steps:\n      - uses: golangci/golangci-lint-action@v8\n"
              "        with:\n          working-directory: .\n")
        got = checks_of(run({**MOD, ".github/workflows/ci.yml": wf}, ALL), "shop")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertNotEqual(got["l1.banned_api_list"]["result"], "pass")
        got = checks_of(run({**MOD, ".github/workflows/ci.yml": ci("golangci-lint run ./...")}, ALL), "shop")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")

    def test_no_ci_compile_and_no_linter(self):
        got = checks_of(run({**MOD, ".github/workflows/ci.yml": ci("echo hi")}, ALL), "shop")
        self.assertEqual(got["l2.linter_configured"]["result"], "fail")
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "fail")
        self.assertEqual(got["l1.boundaries_declared"]["result"], "na")

    def test_go_vet_in_ci_is_the_linter(self):
        got = checks_of(run({**MOD, ".github/workflows/ci.yml": ci("go vet ./...")}, ALL), "shop")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "pass")

    def test_generic_component_with_go_reads_golangci(self):
        got = checks_of(run({**MOD, ".golangci.yml": V2, ".github/workflows/ci.yml": ci("golangci-lint run")},
                            [{"name": "shop", "stack": "generic", "paths": ["**"]}]), "shop")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(got["l1.banned_api_list"]["result"], "pass")

    def test_nolint_counted_once(self):
        files = {**MOD, "cart/cart.go": "package cart\nvar x = 1 //nolint:unused // kept\n"}
        res = run(files, [{"name": "a", "stack": "go", "paths": ["cart/**"]},
                          {"name": "b", "stack": "generic", "paths": ["store/**"]}])
        self.assertEqual(res["metrics"]["suppressions"], 1)


class ExcludeTest(unittest.TestCase):
    """golangci-lint's own path excludes are its scope: a component they leave out entirely has no linter."""
    def test_v2_exclusion_paths(self):
        cfg = V2.replace("  settings:", "  exclusions:\n    paths:\n      - ^store/\n      - third_party$\n  settings:")
        got = facts_of("go", {**MOD, ".golangci.yml": cfg}, {"name": "s", "paths": ["store/**"]})
        self.assertIsNone(got["linter"])
        self.assertIn("excludes every Go file", got["linter_miss"])
        self.assertFalse(got["banned_api"])
        got = facts_of("go", {**MOD, ".golangci.yml": cfg}, {"name": "c", "paths": ["cart/**"]})
        self.assertEqual(got["linter"], "golangci-lint")

    def test_v1_skip_dirs_and_files(self):
        for cfg in ("run:\n  skip-dirs:\n    - store\n", "issues:\n  exclude-dirs: [store]\n",
                    "issues:\n  exclude-files:\n    - store/.*\\.go$\n", "run:\n  skip-files: ['^store/db\\.go$']\n"):
            got = facts_of("go", {**MOD, ".golangci.yml": cfg}, {"name": "s", "paths": ["store/**"]})
            self.assertIsNone(got["linter"], cfg)
            self.assertEqual(facts_of("go", {**MOD, ".golangci.yml": cfg}, ALL[0])["linter"], "golangci-lint", cfg)

    def test_paths_relative_to_a_nested_config(self):
        files = {"svc/go.mod": "module example.test/svc\n", "svc/gen/a.go": "package gen\n", "svc/a.go": "package svc\n",
                 "svc/.golangci.yml": 'version: "2"\nlinters:\n  exclusions:\n    paths: ["^gen/"]\n'}
        self.assertIsNone(facts_of("go", files, {"name": "g", "paths": ["svc/gen/**"]})["linter"])
        self.assertEqual(facts_of("go", files, {"name": "s", "paths": ["svc/**"]})["linter"], "golangci-lint")

    def test_go_vet_still_lints_an_excluded_component(self):
        files = {**MOD, ".golangci.yml": "run:\n  skip-dirs: [store]\n", ".github/workflows/ci.yml": ci("go vet ./...")}
        got = checks_of(run(files, [{"name": "s", "stack": "go", "paths": ["store/**"]}]), "s")
        self.assertEqual(got["l2.linter_configured"]["result"], "pass")

    def test_lint_action_working_directory(self):
        wf = ("on: [pull_request]\njobs:\n  lint:\n    steps:\n      - name: lint\n"
              "        uses: golangci/golangci-lint-action@v8\n        with:\n          working-directory: api\n")
        files = {"api/go.mod": "module example.test/api\n", "api/a.go": "package api\n",
                 "cli/go.mod": "module example.test/cli\n", "cli/a.go": "package cli\n",
                 ".golangci.yml": "linters: {}\n", ".github/workflows/ci.yml": wf}
        res = run(files, [{"name": "api", "stack": "go", "paths": ["api/**"]},
                          {"name": "cli", "stack": "go", "paths": ["cli/**"]}])
        self.assertEqual(checks_of(res, "api")["l2.linter_in_ci"]["result"], "pass")
        self.assertNotEqual(checks_of(res, "cli")["l2.linter_in_ci"]["result"], "pass")


class NormalizerTest(unittest.TestCase):
    def test_golangci_json(self):
        from slopdr.check import load_normalizer
        norm = load_normalizer("golangci", adapters.load_adapters()["go"].path / "normalizers")
        out = ('{"Issues":[{"FromLinter":"depguard","Text":"import \'io/ioutil\' is not allowed",'
               '"Pos":{"Filename":"cart/cart.go","Line":4,"Column":2}}],"Report":{}}\n1 issues:\n* depguard: 1\n')
        self.assertEqual(norm(out), [{"rule": "depguard", "path": "cart/cart.go", "line": 4,
                                      "message": "import 'io/ioutil' is not allowed"}])
        self.assertEqual(norm('{"Issues":null}'), [])
        with self.assertRaises(ValueError):
            norm("level=error msg=\"no go files\"")


class DraftTest(unittest.TestCase):
    def draft(self, files):
        from slopdr import audit
        from slopdr.check import list_files
        repo = make_repo(files, git=False)
        return {c["name"]: (c["stack"], c["paths"])
                for c in audit.draft(repo, list_files(repo), adapters.load_adapters())["components"]}

    def test_go_root_with_a_web_frontend(self):
        files = {"go.mod": "module example.test/forge\n", "main.go": "package main\n", "package.json": "{}",
                 "vite.config.ts": "x\n", "tsconfig.json": "{}",
                 **{f"{d}/f{i}.go": "package x\n" for d in ("cmd", "models", "routers", "services", "modules",
                                                            "build", "tools", "tests", "options") for i in range(3)},
                 **{f"web_src/js/f{i}.ts": "x\n" for i in range(6)}, "web_src/js/App.vue": "<template/>\n"}
        got = self.draft(files)
        go = [v for v in got.values() if v[0] == "go"]
        ts = [v for v in got.values() if v[0] == "typescript"]
        self.assertEqual(len(go), 1)
        self.assertEqual(len(ts), 1)
        self.assertIn("web_src/**", ts[0][1])
        self.assertIn("*.ts", ts[0][1])
        self.assertNotIn("web_src/**", go[0][1])

    def test_nested_go_module(self):
        got = self.draft({"package.json": "{}", "src/a.ts": "x\n", "svc/go.mod": "module example.test/svc\n",
                          "svc/main.go": "package main\n", "svc/api/a.go": "package api\n"})
        self.assertEqual(got["svc"], ("go", ["svc/**"]))


if __name__ == "__main__":
    unittest.main()
