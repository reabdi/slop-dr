"""Round-3 fixes to the agent-pipeline model and version checks and the mypy ignore_errors override."""
import unittest

from tests.test_agent_pipeline_adapter import agent_repo, case, edit_index, run_checks
from tests.test_tool_scope import checks_of, run


def models_check(models):
    repo = agent_repo()
    edit_index(repo, lambda d: d["settings"].update(models=models))
    return run_checks(repo)["l3.ap_models_pinned"]


class ModelsPinnedTest(unittest.TestCase):
    def test_name_without_date_or_version_fails(self):
        got = models_check(["vendor/model-v4-pro", "example-model-2026-01-15"])
        self.assertEqual(got.result, "fail")
        self.assertIn("no date or snapshot version", got.detail)
        self.assertIn("vendor/model-v4-pro", got.detail)
        self.assertNotIn("example-model-2026-01-15", got.detail)

    def test_pinned_forms_pass(self):
        for name in ("model-2024-06-01", "model-20240601", "model@2", "model:2024-06"):
            self.assertEqual(models_check([name]).result, "pass", name)

    def test_eight_digits_that_are_not_a_date_fail(self):
        self.assertEqual(models_check(["model-20241399"]).result, "fail")

    def test_latest_still_fails(self):
        self.assertEqual(models_check(["model:latest"]).result, "fail")
        self.assertEqual(models_check(["model-2024-06-01-latest"]).result, "fail")

    def test_detail_names_at_most_five(self):
        got = models_check([f"model-{c}" for c in "abcdefg"])
        self.assertIn("model-e and 2 more", got.detail)
        self.assertNotIn("model-f", got.detail)

    def test_empty_models_is_na(self):
        got = models_check([])
        self.assertEqual(got.result, "na")
        self.assertEqual(got.detail, "the index declares no model calls")

    def test_missing_models_still_fails(self):
        repo = agent_repo()
        edit_index(repo, lambda d: d["settings"].pop("models"))
        self.assertEqual(run_checks(repo)["l3.ap_models_pinned"].result, "fail")


class CasesVersionedTest(unittest.TestCase):
    def check(self, change):
        repo = agent_repo()
        edit_index(repo, change)
        return run_checks(repo)["l3.ap_cases_versioned"]

    def test_unversioned_pack_and_cases_fail(self):
        def change(d):
            d["pack"]["version"] = "unversioned"
            for c in d["cases"]:
                c["pack_version"] = "unversioned"
        got = self.check(change)
        self.assertEqual(got.result, "fail")
        self.assertIn("the criteria pack has no version", got.detail)
        self.assertIn("structural cases have pack_version unversioned", got.detail)

    def test_empty_pack_version_fails(self):
        def change(d):
            d["pack"]["version"] = ""
            for c in d["cases"]:
                c["pack_version"] = ""
        self.assertEqual(self.check(change).result, "fail")

    def test_one_unversioned_structural_case_fails_with_count(self):
        got = self.check(lambda d: case(d, "case-003").update(pack_version="unversioned"))
        self.assertEqual(got.result, "fail")
        self.assertIn("1 structural cases have pack_version unversioned", got.detail)


IGNORED_PYPROJECT = ("[tool.mypy]\nstrict = true\n\n"
                     "[[tool.mypy.overrides]]\nmodule = [\"legacy.*\", \"other\"]\nignore_errors = true\n")


class MypyIgnoreErrorsTest(unittest.TestCase):
    def typecheck(self, files, paths, name="app"):
        files = {".github/workflows/ci.yml": "on: [push]\njobs:\n  c:\n    steps:\n      - run: mypy .\n", **files}
        return checks_of(run(files, [{"name": name, "stack": "python", "paths": paths}]), name)

    def test_component_fully_ignored_is_not_configured(self):
        got = self.typecheck({"pyproject.toml": IGNORED_PYPROJECT, "src/legacy/__init__.py": "",
                              "src/legacy/a.py": "x = 1\n"}, ["src/legacy/**"])
        self.assertEqual(got["l2.typechecker_configured"]["result"], "fail")
        self.assertEqual(got["l2.typechecker_configured"]["detail"],
                         "mypy is configured in pyproject.toml, but ignore_errors = true covers this component's modules")
        self.assertNotEqual(got["l2.typechecker_strict"]["result"], "pass")

    def test_partly_covered_component_is_unchanged(self):
        got = self.typecheck({"pyproject.toml": IGNORED_PYPROJECT, "src/legacy/a.py": "x = 1\n",
                              "src/app/b.py": "x = 1\n"}, ["src/**"])
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")

    def test_exact_module_names_file_or_folder(self):
        files = {"pyproject.toml": IGNORED_PYPROJECT, "other.py": "x = 1\n", "setup.py": ""}
        got = self.typecheck(files, ["other.py"])
        self.assertEqual(got["l2.typechecker_configured"]["result"], "fail")

    def test_ini_sections(self):
        for name in ("mypy.ini", "setup.cfg"):
            files = {name: "[mypy]\nstrict = True\n\n[mypy-pkg.gen.*, pkg.vendored]\nignore_errors = True\n",
                     "setup.py": "", "pkg/gen/x.py": "x = 1\n", "pkg/vendored.py": "x = 1\n"}
            got = self.typecheck(files, ["pkg/**"])
            self.assertEqual(got["l2.typechecker_configured"]["detail"],
                             f"mypy is configured in {name}, but ignore_errors = true covers this component's modules",
                             name)

    def test_every_file_in_the_scope_ignored_is_not_configured(self):
        # The trial's shape: mypy's `packages` reaches one package of the component, an override ignores it, and the
        # component's other folders are outside mypy's scope, so mypy checks none of its files.
        text = ("[tool.mypy]\npackages = [\"bench\"]\n\n[[tool.mypy.overrides]]\nmodule = \"bench.*\"\n"
                "ignore_errors = true\n")
        files = {"pyproject.toml": text, "bench/__init__.py": "", "bench/run.py": "x = 1\n",
                 "training/fit.py": "x = 1\n"}
        got = self.typecheck(files, ["bench/**", "training/**"])
        self.assertEqual(got["l2.typechecker_configured"]["result"], "fail")

    def test_override_without_ignore_errors_counts(self):
        text = "[tool.mypy]\n\n[[tool.mypy.overrides]]\nmodule = \"legacy.*\"\ndisallow_untyped_defs = false\n"
        got = self.typecheck({"pyproject.toml": text, "legacy/a.py": "x = 1\n"}, ["legacy/**"])
        self.assertEqual(got["l2.typechecker_configured"]["result"], "pass")


if __name__ == "__main__":
    unittest.main()
