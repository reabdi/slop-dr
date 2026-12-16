import unittest

from slopdr import adapters
from tests.helpers import make_repo

ABSENT = {"linter": None, "typechecker": None, "strict": False, "boundaries": False, "banned_api": False,
          "custom_rules": False, "ci_tokens": {"linter": [], "typechecker": [], "boundary": []}}
WEB = {"name": "web", "paths": ["web/**"]}


class LoadAdaptersTest(unittest.TestCase):
    def test_load_adapters_finds_generic(self):
        self.assertIn("generic", adapters.load_adapters())

    def test_load_adapters_from_custom_root(self):
        root = make_repo({
            "stacks/fake/adapter.json": '{"name": "fake", "kind": "stack", "tools": [], "suppressions": []}',
            "stacks/fake/adapter.py": "def detect(repo, files):\n    return []\n",
        }, git=False)
        got = adapters.load_adapters(root)
        self.assertEqual(list(got), ["fake"])
        self.assertTrue(callable(got["fake"].module.detect))

    def test_load_component_adapters_keyed_by_kind(self):
        root = make_repo({
            "components/fake-kind/adapter.json": '{"name": "fake-kind", "kind": "component"}',
            "components/fake-kind/adapter.py": "def checks(repo, component):\n    return []\n",
        }, git=False)
        got = adapters.load_component_adapters(root)
        self.assertEqual(list(got), ["fake-kind"])
        self.assertTrue(callable(got["fake-kind"].module.checks))

    def test_load_component_adapters_without_components_dir(self):
        self.assertEqual(adapters.load_component_adapters(make_repo({}, git=False)), {})


class HelpersTest(unittest.TestCase):
    def test_mentions_respects_word_edges(self):
        self.assertTrue(adapters.mentions("run: npx eslint .", ["eslint"]))
        self.assertFalse(adapters.mentions("run: my-eslint-wrapper", ["eslint"]))
        self.assertFalse(adapters.mentions("anything", []))

    def test_ci_text_reads_workflows_sorted(self):
        files = {".github/workflows/b.yml": "jobs:\n  b:\n    steps:\n      - run: echo BBB\n",
                 ".github/workflows/a.yml": "jobs:\n  a:\n    steps:\n      - run: echo AAA\n"}
        repo = make_repo(files, git=False)
        text = adapters.ci_text(repo, sorted(files))
        self.assertIn("AAA", text)
        self.assertIn("BBB", text)
        self.assertLess(text.index("AAA"), text.index("BBB"))

    def test_ci_text_keeps_only_run_and_uses_without_comments_or_installs(self):
        wf = ("name: ci  # ruff is mentioned here\n"
              "on: [push]\n"
              "env:\n  TOOL: mypy\n"
              "jobs:\n  lint:\n    steps:\n"
              "      # - run: pyright\n"
              "      - uses: actions/setup-node@v4  # eslint\n"
              "      - run: pip install ruff mypy && ruff check .\n"
              "      - name: types\n"
              "        run: |\n"
              "          # tsc would go here\n"
              "          uv pip install pylint; npm ci\n"
              "          python -m pip install flake8 || cargo install depcruise\n"
              "          npx biome check\n"
              "      - run: >-\n"
              "          sudo apt-get -y install lint-imports\n"
              "          && brew install import-linter\n"
              "      - run: uv tool install pyright\n"
              "      - run: pnpm add -D eslint; yarn install\n")
        repo = make_repo({".github/workflows/ci.yml": wf}, git=False)
        text = adapters.ci_text(repo, [".github/workflows/ci.yml"])
        self.assertTrue(adapters.mentions(text, ["ruff"]))
        self.assertTrue(adapters.mentions(text, ["biome"]))
        self.assertTrue(adapters.mentions(text, ["actions/setup-node@v4"]))
        for absent in ("mypy", "pyright", "eslint", "tsc", "pylint", "flake8", "depcruise", "lint-imports",
                       "import-linter"):
            self.assertFalse(adapters.mentions(text, [absent]), absent)

    def test_ci_text_honours_paths_filters(self):
        filtered = ("on:\n  push:\n    branches: [main]\n    paths:\n      - 'web/**'\n      - '!web/docs/**'\n"
                    "  pull_request:\n    paths: ['web/**', \"!web/docs/**\"]\n"
                    "jobs:\n  w:\n    steps:\n      - run: npx eslint .\n")
        ignored = ("on:\n  push:\n    paths-ignore:\n      - 'svc/**'\n"
                   "jobs:\n  i:\n    steps:\n      - run: ruff check .\n")
        files = {".github/workflows/web.yml": filtered, ".github/workflows/all.yml": ignored,
                 "web/a.ts": "", "web/docs/b.ts": "", "svc/a.py": ""}
        repo = make_repo(files, git=False)
        listed = sorted(files)
        def ci(paths, owned=None):
            return adapters.ci_text(repo, listed, {"name": "c", "paths": paths}, owned)
        self.assertTrue(adapters.mentions(ci(["web/**"]), ["eslint"]))
        self.assertFalse(adapters.mentions(ci(["svc/**"]), ["eslint"]))
        self.assertFalse(adapters.mentions(ci(["web/docs/**"]), ["eslint"]))  # negated by the later ! glob
        self.assertTrue(adapters.mentions(ci(["svc/**"]), ["ruff"]))  # paths-ignore alone does not restrict
        self.assertTrue(adapters.mentions(adapters.ci_text(repo, listed), ["eslint"]))  # no component: everything
        self.assertFalse(adapters.mentions(ci(["**"], owned=["svc/a.py"]), ["eslint"]))

    def test_github_glob(self):
        self.assertTrue(adapters.github_glob("web/*.ts", "web/a.ts"))
        self.assertFalse(adapters.github_glob("web/*.ts", "web/x/a.ts"))
        self.assertTrue(adapters.github_glob("web/**", "web/x/a.ts"))
        self.assertTrue(adapters.github_glob("**.ts", "web/x/a.ts"))
        self.assertTrue(adapters.github_glob("**/a.ts", "a.ts"))
        self.assertTrue(adapters.github_glob("web/?.ts", "web/a.ts"))
        self.assertFalse(adapters.github_glob("web/?.ts", "web/ab.ts"))

    def test_ast_grep_rules_credit_only_components_they_can_see(self):
        rules = {"sgconfig.yml": "ruleDirs:\n  - .slop-dr/rules\n", ".slop-dr/rules/py.yml": "id: a\nlanguage: Python\nrule:\n  pattern: print($A)\n",
                 ".slop-dr/rules/scoped.yml": "id: b\nlanguage: kotlin\nfiles:\n  - 'app/src/**/*.kt'\nrule: {}\n",
                 ".slop-dr/rules/flow.yml": "id: c\nlanguage: TSX\nfiles: [\"web/**\"]\n",
                 ".slop-dr/rules/nolang.yml": "id: d\nrule:\n  language: python\n",
                 ".slop-dr/rules/odd.yml": "id: e\nlanguage: cobol\n",
                 ".slop-dr/rules/notes.txt": "language: python\n"}
        repo = make_repo(rules, git=False)
        files = sorted(rules)
        got = lambda owned: adapters.ast_grep_rules(repo, files, owned)
        self.assertEqual(got(["svc/a.py"]), [".slop-dr/rules/py.yml"])
        self.assertEqual(got(["ios/A.swift"]), [])
        self.assertEqual(got(["app/src/main/A.kt"]), [".slop-dr/rules/scoped.yml"])
        self.assertEqual(got(["lib/A.kt"]), [])
        self.assertEqual(got(["web/a.tsx", "api/b.tsx"]), [".slop-dr/rules/flow.yml"])
        self.assertEqual(got(["api/b.tsx"]), [])


class StandardChecksTest(unittest.TestCase):
    def test_standard_checks_all_absent(self):
        got = {c.id: c.result for c in adapters.standard_checks(WEB, ABSENT, "")}
        self.assertEqual(got["l2.linter_configured"], "fail")
        self.assertEqual(got["l2.linter_in_ci"], "na")
        self.assertEqual(got["l2.typechecker_strict"], "na")
        self.assertEqual(got["l1.boundaries_in_ci"], "na")
        self.assertEqual(len(got), 9)

    def test_standard_checks_linter_in_ci(self):
        facts = {**ABSENT, "linter": "eslint", "ci_tokens": {"linter": ["eslint"], "typechecker": [], "boundary": []}}
        got = {c.id: c.result for c in adapters.standard_checks(WEB, facts, "npx eslint .")}
        self.assertEqual(got["l2.linter_in_ci"], "pass")

    def test_failing_checks_have_remedy(self):
        checks = adapters.standard_checks(WEB, ABSENT, "")
        failing = [c for c in checks if c.result == "fail"]
        self.assertTrue(failing)
        for c in failing:
            self.assertTrue(c.remedy, c.id)

    def test_details_pass_na_and_fail(self):
        facts = {**ABSENT, "linter": "eslint"}
        checks = {c.id: c for c in adapters.standard_checks(WEB, facts, "")}
        self.assertEqual(checks["l2.linter_configured"].detail, "a linter is configured: eslint")
        self.assertEqual(checks["l2.typechecker_strict"].detail, "not applicable: no type checker is configured")
        self.assertEqual(checks["l1.boundaries_in_ci"].detail, "not applicable: no module boundaries are declared")
        self.assertEqual(checks["l2.typechecker_configured"].detail, "no type checker config found at or above web")
        self.assertEqual(checks["l2.linter_in_ci"].detail, "no CI workflow runs eslint")
        for c in checks.values():
            self.assertTrue(c.detail, c.id)
            self.assertEqual(c.result == "na", c.detail.startswith("not applicable: "), c.id)

    def test_declared_tools_count_as_configured(self):
        comp = {**WEB, "tools": {"linter": "cargo clippy", "typechecker": "cargo check", "boundary": "cargo deny"}}
        ci = "cargo clippy -- -D warnings\ncargo check\n"
        checks = {c.id: c for c in adapters.standard_checks(comp, ABSENT, ci)}
        self.assertEqual(checks["l2.linter_configured"].detail, "a linter is declared in config: cargo clippy")
        self.assertEqual(checks["l2.typechecker_configured"].detail, "a type checker is declared in config: cargo check")
        self.assertEqual(checks["l1.boundaries_declared"].detail, "a boundary check is declared in config: cargo deny")
        got = {k: c.result for k, c in checks.items()}
        self.assertEqual([got["l2.linter_in_ci"], got["l2.typechecker_in_ci"], got["l1.boundaries_in_ci"]],
                         ["pass", "pass", "fail"])
        self.assertEqual(got["l2.typechecker_strict"], "na")
        self.assertTrue(checks["l2.typechecker_strict"].detail.startswith("not applicable: "))

    def test_declared_typechecker_keeps_strict_when_adapter_detected_it(self):
        facts = {**ABSENT, "typechecker": "mypy", "strict": True}
        checks = {c.id: c.result for c in adapters.standard_checks({**WEB, "tools": {"typechecker": "make types"}}, facts, "")}
        self.assertEqual(checks["l2.typechecker_strict"], "pass")

    def test_unknown_tools_are_not_scored(self):
        facts = {**ABSENT, "unknown": ["typechecker", "boundaries"]}
        got = {c.id: c.result for c in adapters.standard_checks(WEB, facts, "")}
        for cid in ("l2.typechecker_configured", "l2.typechecker_in_ci", "l2.typechecker_strict",
                    "l1.boundaries_declared", "l1.boundaries_in_ci"):
            self.assertEqual(got[cid], "na", cid)
        got = {c.id: c.result for c in adapters.standard_checks({**WEB, "tools": {"typechecker": "tsc"}}, facts, "")}
        self.assertEqual(got["l2.typechecker_configured"], "pass")
        self.assertEqual(got["l1.boundaries_declared"], "na")

    def test_linter_configured_remedy_does_not_point_at_encode(self):
        checks = {c.id: c for c in adapters.standard_checks(WEB, ABSENT, "")}
        self.assertNotIn("/slop-dr:encode", checks["l2.linter_configured"].remedy)


class Layer3ChecksTest(unittest.TestCase):
    def test_layer3_checks_results_and_remedies(self):
        rows = [("l3.a", 1, True, False, "a ok", "fix a"),
                ("l3.b", 2, False, True, "b n/a", "fix b"),
                ("l3.c", 3, False, False, "c bad", "fix c")]
        got = adapters.layer3_checks({"name": "web"}, rows)
        self.assertEqual([(c.id, c.layer, c.rung, c.component, c.result, c.remedy, c.detail) for c in got], [
            ("l3.a", 3, 1, "web", "pass", "", "a ok"),
            ("l3.b", 3, 2, "web", "na", "", "b n/a"),
            ("l3.c", 3, 3, "web", "fail", "fix c", "c bad"),
        ])

    def test_layer3_unknown_rows(self):
        rows = [("l3.u", 2, False, False, "u bad", "fix u", "tests in Go were not read"),
                ("l3.v", 2, False, False, "v bad", "fix v", "v unread", "Set verify.contract."),
                ("l3.w", 2, True, False, "w ok", "fix w", "never shown"),
                ("l3.x", 2, False, "x n/a", "x n/a", "fix x", "never shown"),
                ("l3.y", 2, False, False, "y bad", "fix y", None)]
        got = {c.id: (c.result, c.remedy, c.detail) for c in adapters.layer3_checks({"name": "web"}, rows)}
        self.assertEqual(got["l3.u"], ("unknown", adapters.L3_UNKNOWN_REMEDY, "tests in Go were not read"))
        self.assertEqual(got["l3.v"], ("unknown", "Set verify.contract.", "v unread"))
        self.assertEqual(got["l3.w"], ("pass", "", "w ok"))
        self.assertEqual(got["l3.x"][0], "na")
        self.assertEqual(got["l3.y"], ("fail", "fix y", "y bad"))


if __name__ == "__main__":
    unittest.main()
