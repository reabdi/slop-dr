"""Findings. Never-run Go tests, `gofmt -d` that gates nothing, golangci-lint
limited to new code, `cargo clippy` without `--workspace`, "only at release" wording,
Could not tell naming each unread command once, and Go boundaries."""
import json
import unittest

from slopdr import audit
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of, run

GO_MOD = "module example.com/app\n\ngo 1.22\n"
GO = [{"name": "app", "stack": "go", "paths": ["**"], "kind": "unclassified"}]


def wf(*commands, on="[push, pull_request]", name="ci"):
    steps = "".join(f"      - run: {c}\n" for c in commands)
    return {f".github/workflows/{name}.yml": f"on: {on}\njobs:\n  check:\n    runs-on: x\n    steps:\n{steps}"}


def go_repo(**extra):
    return {"go.mod": GO_MOD, "main.go": "package main\n\nfunc main() {}\n", **extra}


def texts(result, kind=None):
    return [f["text"] for f in result["findings"] if kind is None or f["kind"] == kind]


class TestsNeverRun(unittest.TestCase):
    def test_go_test_files_no_ci_go_test(self):
        # A test file holds a test
        test = "package main\n\nimport \"testing\"\n\nfunc TestA(t *testing.T) {}\n"
        result = run(go_repo(**{"a_test.go": test, "b_test.go": test}, **wf("go vet ./...")), GO)
        self.assertEqual(checks_of(result, "app")["l3.verify_in_ci"]["result"], "fail")
        hit = [t for t in texts(result, "not_in_ci") if "test files" in t]
        self.assertEqual(hit, ["app: 2 test files (a_test.go, b_test.go) and no CI workflow runs them"], texts(result))

    def test_ci_runs_the_tests_no_finding(self):
        result = run(go_repo(**{"a_test.go": "package main\n"}, **wf("go test ./...")), GO)
        self.assertFalse([t for t in texts(result) if "test file" in t])

    def test_no_ci_at_all_no_finding(self):
        result = run(go_repo(**{"a_test.go": "package main\n"}), GO)
        self.assertFalse([t for t in texts(result) if "test file" in t])

    def test_ui_kind_makes_no_claim(self):
        # a ui component's verify_in_ci counts verify.py, so its fail says nothing about the tests
        ui = [{"name": "web", "stack": "typescript", "paths": ["**"], "kind": "ui"}]
        result = run({"package.json": '{"scripts": {"test": "vitest"}}', "src/a.ts": "export const a = 1\n",
                      "src/a.test.ts": "test('a', () => {})\n", **wf("npm run ${{ matrix.command }}")}, ui)
        self.assertFalse([t for t in texts(result) if "test file" in t], texts(result))


class GofmtGatesNothing(unittest.TestCase):
    def test_bare_gofmt_d(self):
        result = run(go_repo(**wf("go test ./...", "gofmt -d -e .")), GO)
        hit = [f for f in result["findings"] if "gofmt" in f["text"]]
        self.assertEqual(len(hit), 1, texts(result))
        self.assertIn("gates nothing", hit[0]["text"])
        self.assertEqual(hit[0]["evidence"], ".github/workflows/ci.yml:7")
        self.assertFalse(hit[0].get("informational"))

    def test_output_tested_or_written_is_no_finding(self):
        for cmd in ('test -z "$(gofmt -l .)"', "gofmt -l . | grep . && exit 1", "gofmt -w -l ."):
            result = run(go_repo(**wf("go test ./...", cmd)), GO)
            self.assertFalse([t for t in texts(result) if "gofmt" in t], cmd)


class GolangciNewOnly(unittest.TestCase):
    def test_new_from_rev_head_can_never_fail(self):
        for flag in ("--new-from-rev HEAD", "--new-from-rev=HEAD", "--new"):
            result = run(go_repo(**wf("go test ./...", f"golangci-lint run {flag} ./...")), GO)
            hit = [f for f in result["findings"] if f["text"].startswith("golangci-lint")]
            self.assertEqual(len(hit), 1, (flag, texts(result)))
            self.assertIn("can never fail", hit[0]["text"])
            self.assertFalse(hit[0].get("informational"))

    def test_base_branch_is_changed_lines_only(self):
        result = run(go_repo(**wf("go test ./...", "golangci-lint run --new-from-rev origin/main")), GO)
        hit = [f for f in result["findings"] if f["text"].startswith("golangci-lint")]
        self.assertEqual(len(hit), 1, texts(result))
        self.assertIn("changed lines only", hit[0]["text"])
        self.assertTrue(hit[0]["informational"])

    def test_plain_run_no_finding(self):
        result = run(go_repo(**wf("go test ./...", "golangci-lint run ./...")), GO)
        self.assertFalse([t for t in texts(result) if t.startswith("golangci-lint")])

    def test_action_only_new_issues(self):
        flow = ("on: [pull_request]\njobs:\n  lint:\n    runs-on: x\n    steps:\n      - run: go test ./...\n"
                "      - uses: golangci/golangci-lint-action@v6\n        with:\n          only-new-issues: true\n")
        result = run(go_repo(**{".github/workflows/lint.yml": flow}), GO)
        hit = [f for f in result["findings"] if f["text"].startswith("golangci-lint")]
        self.assertEqual([f["evidence"] for f in hit], [".github/workflows/lint.yml:9"], texts(result))
        self.assertTrue(hit[0]["informational"])

    def test_pre_commit_hook_script(self):
        hooks = ("repos:\n  - repo: local\n    hooks:\n      - id: golangci-lint\n        name: lint\n"
                 "        entry: bash hack/lint.sh\n        language: system\n")
        script = "#!/usr/bin/env bash\nset -e\nexec golangci-lint run --new-from-rev HEAD --fix \"$@\"\n"
        flow = ("on: [pull_request]\njobs:\n  lint:\n    runs-on: x\n    steps:\n      - run: go test ./...\n"
                "      - uses: pre-commit/action@v3.0.1\n")
        result = run(go_repo(**{".pre-commit-config.yaml": hooks, "hack/lint.sh": script,
                                ".github/workflows/lint.yml": flow}), GO)
        hit = [f for f in result["findings"] if f["text"].startswith("golangci-lint")]
        self.assertEqual(len(hit), 1, texts(result))
        self.assertIn("pre-commit hook `golangci-lint`", hit[0]["text"])
        self.assertEqual(hit[0]["evidence"], ".pre-commit-config.yaml:6")

    def test_hook_skipped_no_finding(self):
        hooks = ("repos:\n  - repo: local\n    hooks:\n      - id: golangci-lint\n"
                 "        entry: golangci-lint run --new\n        language: system\n")
        flow = ("on: [pull_request]\njobs:\n  lint:\n    runs-on: x\n    steps:\n      - run: go test ./...\n"
                "      - run: SKIP=golangci-lint pre-commit run --all-files\n")
        result = run(go_repo(**{".pre-commit-config.yaml": hooks, ".github/workflows/lint.yml": flow}), GO)
        self.assertFalse([t for t in texts(result) if t.startswith("golangci-lint")])


ROOT_CARGO = ('[package]\nname = "server"\nversion = "0.1.0"\n\n[workspace]\nmembers = ["libs/core", "worker"]\n\n'
              '[dependencies]\ncore = { path = "libs/core" }\n')
RUST = [{"name": "server", "stack": "generic", "paths": ["src/**", "Cargo.toml"]},
        {"name": "libs", "stack": "generic", "paths": ["libs/**"]},
        {"name": "worker", "stack": "generic", "paths": ["worker/**"]}]


def rust_repo(*commands):
    return {"Cargo.toml": ROOT_CARGO, "src/main.rs": "fn main() {}\n",
            "libs/core/Cargo.toml": '[package]\nname = "core"\nversion = "0.1.0"\n', "libs/core/src/lib.rs": "",
            "worker/Cargo.toml": '[package]\nname = "worker-bin"\nversion = "0.1.0"\n', "worker/src/main.rs": "",
            **wf(*commands)}


class ClippyWithoutWorkspace(unittest.TestCase):
    def test_names_the_members_it_skips(self):
        result = run(rust_repo("cargo clippy --all-targets -- -D warnings"), RUST)
        hit = [f for f in result["findings"] if "cargo clippy" in f["text"]]
        self.assertEqual(len(hit), 1, texts(result))
        self.assertEqual(hit[0]["kind"], "partial_scope")
        self.assertEqual(hit[0]["components"], ["worker"])
        self.assertIn("not worker-bin; add `--workspace`", hit[0]["text"])  # core is a path dependency: linted
        self.assertEqual(hit[0]["evidence"], ".github/workflows/ci.yml:6")

    def test_workspace_or_package_flag_no_finding(self):
        for cmd in ("cargo clippy --workspace", "cargo clippy --all", "cargo clippy -p worker-bin"):
            result = run(rust_repo(cmd), RUST)
            self.assertFalse([t for t in texts(result) if "--workspace" in t], cmd)

    def test_another_run_covers_the_member(self):
        result = run(rust_repo("cargo clippy", "cargo clippy -p worker-bin"), RUST)
        self.assertFalse([t for t in texts(result) if "--workspace" in t])

    def test_virtual_manifest_no_finding(self):
        files = rust_repo("cargo clippy")
        files["Cargo.toml"] = '[workspace]\nmembers = ["libs/core", "worker"]\n'
        result = run(files, RUST[1:])
        self.assertFalse([t for t in texts(result) if "--workspace" in t])


class OnlyAtRelease(unittest.TestCase):
    def test_goreleaser_on_tags(self):
        flow = ("on:\n  push:\n    tags: ['v*']\njobs:\n  release:\n    runs-on: x\n    steps:\n"
                "      - uses: goreleaser/goreleaser-action@v6\n")
        result = run(go_repo(**{".github/workflows/release.yml": flow}), GO)
        check = checks_of(result, "app")["l2.typechecker_in_ci"]
        self.assertEqual(check["result"], "fail")
        self.assertEqual(check["detail"], "go build runs only at release (release.yml, which gates no change)")
        self.assertIn("app: go build runs only at release (release.yml, which gates no change): no CI workflow runs "
                      "it before a merge", texts(result, "not_in_ci"))

    def test_no_release_workflow_keeps_the_wording(self):
        result = run(go_repo(**wf("echo hi")), GO)
        self.assertEqual(checks_of(result, "app")["l2.typechecker_in_ci"]["detail"], "no CI workflow runs go build")


class CouldNotTellOnce(unittest.TestCase):
    def test_one_reason_per_script(self):
        why = "which the audit cannot read (not a shell script)"
        got = audit._one_per_script([f"CI runs bin/x (a.yml: bin/x), {why}", f"CI runs bin/x (b.yml: bin/x), {why}",
                                     f"CI runs bin/y (a.yml: bin/y --z), {why}", "other reason"])
        self.assertEqual(got, [f"CI runs bin/x (a.yml: bin/x; also in b.yml), {why}",
                               f"CI runs bin/y (a.yml: bin/y --z), {why}", "other reason"])
        # the headline still names the first workflow's command
        self.assertEqual(audit._unread_named({"detail": got[0]}), "`bin/x` in a.yml")

    def test_long_command_cut_to_one_line(self):
        long = "docker run " + "-e X=1 " * 30
        self.assertEqual(audit._plain(f"(a.yml: `{long}`)"), f"(a.yml: `{long[:100].rstrip()} ...`)")
        self.assertEqual(audit._plain("(a.yml: `pytest -x\n  tests`)"), "(a.yml: `pytest -x ...`)")
        self.assertEqual(audit._plain("(a.yml: `pytest -x`)"), "(a.yml: `pytest -x`)")

    def test_same_reason_one_line(self):
        comps = [{"name": n, "stack": "python", "kind": "library", "paths": [f"{n}/**"]} for n in ("a", "b")]
        repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": comps}),
                          "a/pyproject.toml": "[tool.ruff]\n", "a/x.py": "", "b/pyproject.toml": "[tool.ruff]\n",
                          "b/y.py": "", "ci/check.sh": "\x00\x01binary", **wf("bash ci/check.sh")})
        result = audit.run_audit(repo)
        unknown = [(c["name"], k["id"]) for c in result["components"] for k in c["checks"] if k["result"] == "unknown"]
        self.assertIn(("a", "l2.linter_in_ci"), unknown)
        self.assertIn(("b", "l2.linter_in_ci"), unknown)
        section = (repo / ".slop-dr/audit.md").read_text().split("## Could not tell", 1)[1].split("\n_The audit", 1)[0]
        self.assertIn("- **a** `l2.linter_in_ci`, **b** `l2.linter_in_ci`: ", section)


class GoBoundaries(unittest.TestCase):
    def test_many_packages_informational(self):
        pkgs = {f"internal/p{i}/p.go": f"package p{i}\n" for i in range(10)}
        result = run(go_repo(**pkgs, **wf("go test ./...")), GO)
        self.assertEqual(checks_of(result, "app")["l1.boundaries_declared"]["result"], "na")
        hit = [f for f in result["findings"] if f["kind"] == "no_boundaries"]
        self.assertEqual(len(hit), 1, texts(result))
        self.assertTrue(hit[0]["informational"])
        self.assertTrue(hit[0]["text"].startswith("app: 11 Go packages and no depguard rule"), hit[0]["text"])

    def test_few_packages_no_finding(self):
        pkgs = {f"internal/p{i}/p.go": f"package p{i}\n" for i in range(3)}
        result = run(go_repo(**pkgs, **wf("go test ./...")), GO)
        self.assertFalse([f for f in result["findings"] if f["kind"] == "no_boundaries"])


if __name__ == "__main__":
    unittest.main()
