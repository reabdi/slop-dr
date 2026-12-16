"""Usefulness design A (2026-11-24): enforcement and scope gaps become findings."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo


def pkg(**scripts):
    return json.dumps({"name": scripts.pop("name", "x"), "scripts": scripts})


def ci(*commands):
    return "on: [push]\njobs:\n  check:\n    steps:\n" + "".join(f"      - run: {c}\n" for c in commands)


def run(files, comps):
    cfg = {"version": 1, "components": [dict(c, kind="library", stack=c.get("stack", "typescript")) for c in comps]}
    return audit.run_audit(make_repo({".slop-dr/config.json": json.dumps(cfg), **files}), write=False)


def check(result, name, cid):
    return next(k for c in result["components"] if c["name"] == name for k in c["checks"] if k["id"] == cid)


# CI runs `nx affected` over targets each package defines as scripts; package b has no
# test:eslint script, and its own build runs a bundler the audit cannot read.
NX = {
    "package.json": pkg(**{"test:pr": "nx affected --targets=test:eslint,test:types,build"}),
    "packages/a/package.json": pkg(name="a", **{"test:eslint": "eslint ./src", "test:types": "tsc", "build": "tsdown"}),
    "packages/b/package.json": pkg(name="b", **{"test:types": "tsc", "build": "tsdown"}),
    "tsconfig.json": "{}\n", "eslint.config.js": "export default [{rules: {eqeqeq: 2}}]\n",
    "packages/a/src/a.ts": "x\n", "packages/b/src/b.ts": "x\n",
    ".github/workflows/ci.yml": ci("pnpm run test:pr"),
}
COMPS = [{"name": "a", "paths": ["packages/a/**"]}, {"name": "b", "paths": ["packages/b/**"]}]


class DecidableUnknownTest(unittest.TestCase):
    def test_a_package_without_the_runner_target_fails_and_is_a_finding(self):
        result = run(NX, COMPS)
        got = check(result, "b", "l2.linter_in_ci")
        self.assertEqual(got["result"], "fail", got["detail"])
        self.assertIn("test:eslint", got["detail"])
        self.assertEqual(check(result, "a", "l2.linter_in_ci")["result"], "pass")
        self.assertTrue(any(f["kind"] == "not_in_ci" and f["component"] == "b" for f in result["findings"]),
                        result["findings"])

    def test_pnpm_recursive_and_filtered_runs(self):
        for cmd in ("pnpm -r run test:eslint", "pnpm run --recursive --parallel test:eslint",
                    "pnpm run --parallel --filter=./packages/* test:eslint"):
            files = {**NX, ".github/workflows/ci.yml": ci(cmd, "pnpm -r build")}
            got = check(run(files, COMPS), "b", "l2.linter_in_ci")
            self.assertEqual(got["result"], "fail", (cmd, got["detail"]))

    def test_never_from_a_runner_filtered_to_other_projects(self):
        for cmd in ("nx affected -t test:eslint,build -p a", "turbo run test:eslint build --filter=a",
                    "pnpm --filter ./other/* -r test:eslint"):
            files = {**NX, ".github/workflows/ci.yml": ci(cmd, "pnpm -r build")}
            got = check(run(files, COMPS), "b", "l2.linter_in_ci")
            self.assertEqual(got["result"], "unknown", (cmd, got["detail"]))

    def test_never_when_nx_can_define_the_target_elsewhere(self):
        for extra in ({"packages/b/project.json": json.dumps({"targets": {"test:eslint": {}}})},
                      {"nx.json": json.dumps({"plugins": [{"plugin": "@nx/eslint/plugin",
                                                           "options": {"targetName": "test:eslint"}}]})}):
            got = check(run({**NX, **extra}, COMPS), "b", "l2.linter_in_ci")
            self.assertNotEqual(got["result"], "fail", (extra, got["detail"]))

    def test_an_opaque_step_reaching_the_package_still_holds_it(self):
        files = {**NX, ".github/workflows/ci.yml": ci("pnpm run test:pr", "cd packages/b && ./check-all")}
        got = check(run(files, COMPS), "b", "l2.linter_in_ci")
        self.assertEqual(got["result"], "unknown", got["detail"])


PYREPO = {"pyproject.toml": "[project]\nname = 'p'\n[tool.ruff]\n[tool.mypy]\nstrict = true\n",
          "src/p/a.py": "x = 1\n"}
PYCOMP = [{"name": "root", "stack": "python", "paths": ["**"]}]


def not_in_ci(files, comps=PYCOMP):
    return [f for f in run({**PYREPO, **files}, comps)["findings"] if f["kind"] == "not_in_ci"]


class ConfigNotRunTest(unittest.TestCase):
    CI = ci("ruff check .", "mypy src")

    def test_a_known_tools_config_no_ci_job_runs_is_a_finding(self):
        got = not_in_ci({"typos.toml": "[default]\n", ".github/workflows/ci.yml": self.CI})
        self.assertEqual([(f["component"], f["evidence"]) for f in got], [("root", "typos.toml")], got)
        self.assertIn("typos", got[0]["text"])

    def test_no_finding_when_ci_runs_the_tool_or_its_action(self):
        for wf in (ci("ruff check .", "mypy src", "typos"),
                   self.CI + "      - uses: crate-ci/typos@v1\n"):
            self.assertEqual(not_in_ci({"typos.toml": "[default]\n", ".github/workflows/ci.yml": wf}), [], wf)

    def test_a_second_type_checker_config_ci_never_runs(self):
        # pip: a stricter mypy config in tests/typing/pyproject.toml that no CI command reaches
        files = {"tests/typing/pyproject.toml": "[tool.mypy]\nstrict = true\n", ".github/workflows/ci.yml": self.CI}
        got = not_in_ci(files)
        self.assertEqual([f["evidence"] for f in got], ["tests/typing/pyproject.toml"], got)
        for cmd in ("mypy --config-file tests/typing/pyproject.toml tests/typing",
                    "cd tests/typing && mypy ."):
            files[".github/workflows/ci.yml"] = ci("ruff check .", "mypy src", cmd)
            self.assertEqual(not_in_ci(files), [], cmd)

    def test_never_from_a_config_the_repo_does_not_own(self):
        for path in ("vendor/x/typos.toml", "tests/fixtures/typos.toml", "docs/typos.toml"):
            self.assertEqual(not_in_ci({path: "[default]\n", ".github/workflows/ci.yml": self.CI}), [], path)
        generated = {"typos.toml": "# DO NOT EDIT: generated\n", ".github/workflows/ci.yml": self.CI}
        self.assertEqual(not_in_ci(generated), [])

    def test_pre_commit_hooks_no_ci_runs(self):
        hooks = ("repos:\n  - repo: https://github.com/pycqa/isort\n    rev: 5.0.0\n    hooks:\n      - id: isort\n"
                 "  - repo: https://github.com/hadialqattan/pycln\n    rev: v2\n    hooks:\n      - id: pycln\n")
        got = not_in_ci({".pre-commit-config.yaml": hooks, ".github/workflows/ci.yml": self.CI})
        self.assertEqual([f["evidence"] for f in got], [".pre-commit-config.yaml"], got)
        self.assertIn("isort, pycln", got[0]["text"])
        for files in ({".pre-commit-config.yaml": hooks + "ci:\n  autofix_prs: false\n"},
                      {".pre-commit-config.yaml": hooks, ".github/workflows/pc.yml": ci("pre-commit run -a")}):
            self.assertEqual(not_in_ci({".github/workflows/ci.yml": self.CI, **files}), [], files)


SRC = {f"src/p/m{i}.py": "x = 1\n" for i in range(4)} | {"tests/test_a.py": "x = 1\n", "tests/test_b.py": "x = 1\n"}


class PartialScopeTest(unittest.TestCase):
    def found(self, files):
        result = run({**PYREPO, **SRC, **files}, PYCOMP)
        return ([f for f in result["findings"] if f["kind"] == "partial_scope"],
                check(result, "root", "l2.typechecker_in_ci"))

    def test_mypy_files_covering_under_half_is_a_finding(self):
        # mypy's `files` lists a few modules of the package
        pyproject = PYREPO["pyproject.toml"] + "files = [\n  'src/p/m0.py',\n]\n"
        got, k = self.found({"pyproject.toml": pyproject, ".github/workflows/ci.yml": ci("ruff check .", "mypy")})
        self.assertEqual(k["result"], "pass", k["detail"])
        self.assertEqual([f["text"] for f in got], ["root: mypy in CI covers 1 of 5 source files"], got)
        self.assertEqual(got[0]["evidence"], "pyproject.toml:6")
        self.assertIn("covers 1 of 5 source files", k["detail"])

    def test_command_paths_through_a_script(self):
        # scripts/lint.sh runs `ty check` on the package dir and one more file
        files = {"scripts/lint.sh": "ty check src/p/m0.py src/p/m1.py\n", "pyproject.toml": PYREPO["pyproject.toml"],
                 ".github/workflows/ci.yml": ci("ruff check .", "mypy src/p/m0.py", "bash scripts/lint.sh")}
        got, _ = self.found(files)
        self.assertEqual([f["text"] for f in got], ["root: ty and mypy in CI cover 2 of 5 source files"], got)  # the union, most first

    def test_no_finding_when_ci_covers_half_or_more(self):
        for cmd in ("mypy src", "mypy .", "mypy -p p", "mypy src/p/m0.py src/p/m1.py src/p/m2.py"):
            got, _ = self.found({".github/workflows/ci.yml": ci("ruff check .", cmd)})
            self.assertEqual(got, [], cmd)

    def test_never_from_a_scope_it_could_not_read(self):
        got, k = self.found({".github/workflows/ci.yml": ci("ruff check .", "mypy $TARGETS")})
        self.assertEqual(got, [])
        self.assertIn("scope not read", k["detail"])


if __name__ == "__main__":
    unittest.main()
