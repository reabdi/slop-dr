"""Other CI systems, runners and reasons. Invented repos only."""
import json
import unittest

from slopdr import adapters
from tests.helpers import make_repo
from tests.test_runners_tools import checks_of, run

WEB = {"name": "web", "stack": "typescript", "paths": ["web/**"]}
API = {"name": "api", "stack": "go", "paths": ["*.go", "go.mod"]}
DOCS = {"name": "docs", "stack": "typescript", "paths": ["docs/**"]}


def base(**more):
    """A Go module at the root with a TypeScript app in web/ and a TypeScript site in docs/, no CI."""
    ts = {"compilerOptions": {"strict": True}, "include": ["src"]}
    return {"go.mod": "module example.com/m\n\ngo 1.22\n", "main.go": "package main\n\nfunc main() {}\n",
            "main_test.go": "package main\n",
            "web/package.json": json.dumps({"name": "web", "scripts": {"lint": "eslint .", "test": "vitest run"}}),
            "web/eslint.config.js": "export default [{rules: {eqeqeq: 'error'}}]\n",
            "web/tsconfig.json": json.dumps(ts), "web/src/a.ts": "export const a = 1\n",
            "web/src/a.test.ts": "test('a', () => {})\n",
            "docs/package.json": json.dumps({"name": "docs"}), "docs/tsconfig.json": json.dumps(ts),
            "docs/src/b.ts": "export const b = 1\n", **more}


WOODPECKER = """\
variables:
  - &go_image 'golang:1.22'
  - &web_when
    - path: &web_paths
        - 'web/**'
        - '.woodpecker/test.yaml'
      event: [pull_request, push]

when:
  - event: pull_request
  - event: push
    branch: main

steps:
  lint-go:
    image: *go_image
    commands:
      - go vet ./...
      - go test ./...
  web-lint:
    image: node:20
    directory: web/
    commands:
      - npx eslint .
      - npx tsc --noEmit
    when: *web_when
  web-test:
    image: node:20
    directory: web/
    commands: npx vitest run
    when:
      path:
        include: *web_paths
  docs-check:
    image: node:20
    directory: docs/
    commands:
      - npx tsc --noEmit
    when:
      - event: tag
  flaky:
    image: node:20
    directory: docs/
    failure: ignore
    commands:
      - npx tsc --noEmit
  labelled:
    image: node:20
    directory: docs/
    commands:
      - npx tsc --noEmit
    when:
      - event: pull_request
        evaluate: 'CI_COMMIT_PULL_REQUEST_LABELS contains "docs"'
  publish:
    image: plugins/docker
    settings:
      repo: example/app
"""


class WoodpeckerTest(unittest.TestCase):
    """`.woodpecker/*.yaml` steps are CI, under their `when:` conditions."""

    def audit(self, **more):
        files = base(**{".woodpecker/test.yaml": WOODPECKER, ".woodpecker/check.sh": "echo hi\n", **more})
        got = run(files, [WEB, API, DOCS])
        return checks_of(got, "web"), checks_of(got, "api"), checks_of(got, "docs")

    def test_steps_gate_the_components_they_reach(self):
        web, api, _ = self.audit()
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci", "l3.verify_in_ci"):
            self.assertEqual(web[cid]["result"], "pass", (cid, web[cid]["detail"]))
        self.assertIn(".woodpecker/test.yaml", web["l2.linter_in_ci"]["detail"])
        self.assertEqual(api["l3.verify_in_ci"]["result"], "pass", api["l3.verify_in_ci"]["detail"])
        self.assertEqual(api["l2.typechecker_in_ci"]["result"], "pass", api["l2.typechecker_in_ci"]["detail"])

    def test_tag_only_and_soft_steps_are_no_gate_and_evaluate_is_a_condition(self):
        """docs: tsc runs on tags only, in a `failure: ignore` step, and under an `evaluate:` condition, which is
        read as a GitHub job's `if:`."""
        _, _, docs = self.audit()
        self.assertIn("(in a conditional job)", docs["l2.typechecker_in_ci"]["detail"])
        text = WOODPECKER.replace("        evaluate: 'CI_COMMIT_PULL_REQUEST_LABELS contains \"docs\"'\n", "").replace(
            "      - event: pull_request\n", "      - event: cron\n")
        _, _, docs = self.audit(**{".woodpecker/test.yaml": text})
        self.assertEqual(docs["l2.typechecker_in_ci"]["result"], "fail", docs["l2.typechecker_in_ci"]["detail"])

    def test_a_paths_filter_that_misses_the_component_earns_nothing(self):
        text = WOODPECKER.replace("'web/**'", "'other/**'")
        web, _, _ = self.audit(**{".woodpecker/test.yaml": text})
        self.assertEqual(web["l2.linter_in_ci"]["result"], "fail", web["l2.linter_in_ci"]["detail"])

    def test_read_pipelines_are_not_unread_ci(self):
        files = base(**{".woodpecker/test.yaml": WOODPECKER, ".woodpecker/check.sh": "echo hi\n"})
        self.assertIsNone(adapters.other_ci(sorted(files), make_repo(files, git=False)))
        bad = {**files, ".woodpecker/broken.yaml": "steps:\n  - [oops\n"}
        self.assertEqual(adapters.other_ci(sorted(bad), make_repo(bad, git=False)),
                         ".woodpecker/broken.yaml defines CI the audit does not read")

    def test_single_file_pipeline_with_a_steps_list(self):
        text = "steps:\n  - name: lint\n    directory: web\n    commands: [npx eslint .]\n"
        files = base(**{".woodpecker.yml": text})
        self.assertIsNone(adapters.other_ci(sorted(files), make_repo(files, git=False)))
        web = checks_of(run(files, [WEB, API, DOCS]), "web")
        self.assertEqual(web["l2.linter_in_ci"]["result"], "pass", web["l2.linter_in_ci"]["detail"])

    def test_parse(self):
        flows = dict(adapters.parse_woodpecker(WOODPECKER))
        self.assertEqual(len(flows), 2, list(flows))  # every change; web paths (two forms)
        every = next(wf for label, wf in flows.items() if "lint-go" in label)
        self.assertEqual(every["runs"], [("go vet ./...", None), ("go test ./...", None)])
        self.assertEqual(every["continue_on_error"], 1)  # flaky
        web = [wf for label, wf in flows.items() if "web-" in label]
        self.assertEqual({tuple(wf["triggers"]["pull_request"]) for wf in web}, {("web/**", ".woodpecker/test.yaml")})
        cond = next(wf for label, wf in flows.items() if "labelled" in label)
        self.assertEqual(cond["conditional_runs"], [("npx tsc --noEmit", "docs")])


class YamlDocTest(unittest.TestCase):
    def test_anchors_merges_and_scalars(self):
        doc = adapters.yaml_doc("a: &x {k: 1, l: [p, 'q # r']}\nb:\n  <<: *x\n  k: 2\nc:\n  - <<: [s, t]\n  - u\n"
                                "d: |\n  one\n  two\ne: \"x: y\"  # note\n")
        self.assertEqual(doc, {"a": {"k": "1", "l": ["p", "q # r"]}, "b": {"k": "2", "l": ["p", "q # r"]},
                               "c": ["s", "t", "u"], "d": "one\ntwo", "e": "x: y"})
        with self.assertRaises(ValueError):
            adapters.yaml_doc("a: *missing\n")


GITLAB = """\
include:
  - project: 'group/devops/templates'
    file: '.docker-build-push.yml'
  - project: 'group/devops/templates'
    file: '.deploy-helm.yml'
  - local: ci/web.yml

default:
  before_script:
    - cd .

.go:
  image: golang:1.22
  script:
    - go vet ./...

go-check:
  extends: .go
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
    - if: $CI_COMMIT_TAG
      when: never

docs-tag:
  only: [tags]
  script:
    - cd docs && npx tsc --noEmit

deploy:
  extends: .deploy-helm
  only:
    - main
"""
GITLAB_WEB = """\
web-lint:
  script: cd web && npx eslint .
  allow_failure: false
  rules:
    - changes: ['web/**/*']
"""


class GitlabTest(unittest.TestCase):
    """.gitlab-ci.yml jobs are read; build and deploy templates of another project hold nothing."""

    def files(self, text=GITLAB, **more):
        return base(**{".gitlab-ci.yml": text, "ci/web.yml": GITLAB_WEB, **more})

    def test_jobs_are_read(self):
        flows, read = adapters.parse_gitlab(GITLAB, {"ci/web.yml": GITLAB_WEB}.get)
        runs = sorted(r for _, wf in flows for r in wf["runs"])
        self.assertEqual(runs, [("go vet ./...", None), ("npx eslint .", "web")])  # `cd .` read as a cd
        self.assertTrue(read)

    def test_read_jobs_gate_and_no_unread_ci_is_named(self):
        files = self.files()
        self.assertIsNone(adapters.other_ci(sorted(files), make_repo(files, git=False)))
        got = run(files, [WEB, API, DOCS])
        web, api, docs = (checks_of(got, n) for n in ("web", "api", "docs"))
        self.assertEqual(web["l2.linter_in_ci"]["result"], "pass", web["l2.linter_in_ci"]["detail"])
        self.assertIn(".gitlab-ci.yml", web["l2.linter_in_ci"]["detail"])
        self.assertEqual(api["l2.typechecker_in_ci"]["result"], "pass", api["l2.typechecker_in_ci"]["detail"])
        self.assertEqual(docs["l2.typechecker_in_ci"]["result"], "fail", docs["l2.typechecker_in_ci"]["detail"])

    def test_a_template_that_may_run_checks_keeps_the_file_unread(self):
        for text in (GITLAB.replace(".deploy-helm.yml", ".lint.yml"), "x:\n  extends: .nowhere\n",
                     GITLAB + "y:\n  script:\n    - !reference [.go, script]\n",
                     GITLAB.replace("- local: ci/web.yml", "- template: Security/SAST.gitlab-ci.yml")):
            files = self.files(text)
            self.assertEqual(adapters.other_ci(sorted(files), make_repo(files, git=False)),
                             ".gitlab-ci.yml defines CI the audit does not read", text)
        # a fail stays unknown under unread CI; a pass the read CI proves stays a pass
        got = run(self.files(GITLAB.replace(".deploy-helm.yml", ".lint.yml")), [WEB, API, DOCS])
        self.assertEqual(checks_of(got, "docs")["l2.typechecker_in_ci"]["result"], "unknown")
        self.assertEqual(checks_of(got, "web")["l2.linter_in_ci"]["result"], "pass")

    def test_rules_and_only(self):
        when = adapters._gitlab_when
        self.assertEqual(when({"only": ["merge_requests", "tags"]}), ({"pull_request": None}, False))
        self.assertEqual(when({"only": {"refs": ["main"], "changes": ["a/*"]}}), ({"push": ["a/*"]}, False))
        self.assertEqual(when({}), ({"push": None}, False))
        self.assertEqual(when({"rules": [{"if": '$CI_PIPELINE_SOURCE == "schedule"'}]}), ({}, False))
        self.assertEqual(when({"rules": [{"if": "$CI_COMMIT_BRANCH == $CI_DEFAULT_BRANCH"}]}), ({"push": None}, False))
        self.assertTrue(when({"rules": [{"if": '$FOO == "1"'}]})[1])
        self.assertTrue(when({"except": ["main"]})[1])


MAKE_VERSIONED = ("VERSION ?= v2.6.2\nTOOLS_BIN := $(shell mkdir -p build/tools && realpath build/tools)\n"
                  "GOLANGCI = $(TOOLS_BIN)/golangci-lint-$(VERSION)\n\nlint:\n\t$(GOLANGCI) run\n")


class VersionedBinaryTest(unittest.TestCase):
    """`$(TOOLS_BIN)/golangci-lint-$(VERSION) run` from make, TOOLS_BIN set by `$(shell ...)`."""

    def test_make_installs_golangci_lint_under_a_versioned_name(self):
        files = base(**{"Makefile": MAKE_VERSIONED, ".golangci.yml": "version: \"2\"\n",
                        ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  l:\n    steps:\n"
                                                    "      - run: make lint\n"})
        api = checks_of(run(files, [WEB, API, DOCS]), "api")
        self.assertEqual(api["l2.linter_in_ci"]["result"], "pass", api["l2.linter_in_ci"]["detail"])
        self.assertTrue(adapters.versioned("bin/golangci-lint-v2.6.2", "golangci-lint"))
        self.assertFalse(adapters.versioned("bin/golangci-lint-extra", "golangci-lint"))


class InertToolsTest(unittest.TestCase):
    """Workflow-file linters, codegen, license tools, upload
    actions and formatters hold no check, so a component no CI step reaches fails."""

    def assert_fails(self, *commands):
        from tests.test_0340_c2 import web
        got = web(*commands)
        for cid in ("l2.linter_in_ci", "l2.typechecker_in_ci"):
            self.assertEqual(got[cid]["result"], "fail", (commands, got[cid]["detail"]))

    def test_workflow_linters_and_upload_actions(self):
        self.assert_fails("rhysd/actionlint@914e7df", "zizmorcore/zizmor-action@3dc1ecc", "actionlint -color",
                          "zizmor .github/workflows", "svenstaro/upload-release-action@v2", "korandoru/hawkeye@v3")

    def test_codegen_formatters_and_license_tools(self):
        self.assert_fails("cd web && npx react-router typegen", "swagger generate spec -o docs/spec.json",
                          "gofmt -w -l .", "cd web && npx react-router build", "npx docusaurus build",
                          'docker run --rm -v "$(pwd)":/w ghcr.io/korandoru/hawkeye-native format',
                          "pnpx cspell lint --no-progress .", "npx get-pnpm")

    def test_a_license_loop_assignment(self):
        self.assert_fails('for L in $(find vendor -name LICENSE); do DIR=`echo $L | tr "/" _ | sed -e s/x//`; done')

    def test_an_assignment_from_a_checker_still_holds(self):
        from tests.test_0340_c2 import web
        got = web("for L in a; do OUT=`./bin/checker web`; done")
        self.assertEqual(got["l2.typechecker_in_ci"]["result"], "unknown", got["l2.typechecker_in_ci"]["detail"])


PYREPO = {"pyproject.toml": "[project]\nname = 'p'\n", ".flake8": "[flake8]\n", "p/__init__.py": "",
          "p/a.py": "x = 1\n", "tests/test_a.py": "def test_a():\n    pass\n",
          "run_tests.sh": "#!/bin/sh\npytest\n"}
PY = {"name": "py", "stack": "python", "paths": ["p/**", "tests/**", "run_tests.sh", "pyproject.toml"]}


def gha(*steps):
    return "on: [pull_request]\njobs:\n  j:\n    steps:\n" + "".join(f"      - {s}\n" for s in steps)


class RunnersTest(unittest.TestCase):
    """Test runners and the commands that wrap them (cucumber-js, docker, find -exec, python flags)."""

    def py(self, *steps):
        return checks_of(run({**PYREPO, ".github/workflows/ci.yml": gha(*steps)}, [PY]), "py")

    def test_cucumber_js(self):
        files = base(**{"web/features/a.test.js": "x\n", ".github/workflows/ci.yml": gha(
            "run: cd web && npx cucumber-js --format progress")})
        web = checks_of(run(files, [WEB, API, DOCS]), "web")
        self.assertEqual(web["l3.verify_in_ci"]["result"], "pass", web["l3.verify_in_ci"]["detail"])
        self.assertIn("cucumber-js", web["l3.verify_in_ci"]["detail"])

    def test_python_flags_before_m(self):
        got = self.py("run: python3 -B -m unittest discover -s tests")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])

    def test_flake8_action(self):
        got = self.py("uses: julianwachholz/flake8-action@main\n        with:\n          path: p")
        self.assertEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])
        got = checks_of(run({**PYREPO, "tools/x.py": "y = 1\n", ".github/workflows/ci.yml": gha(
            "uses: julianwachholz/flake8-action@main\n        with:\n          path: tools")}, [PY]), "py")
        self.assertNotEqual(got["l2.linter_in_ci"]["result"], "pass", got["l2.linter_in_ci"]["detail"])

    def test_docker_exec_of_an_in_repo_script(self):
        got = self.py("run: docker exec app_test ./run_tests.sh")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "pass", got["l3.verify_in_ci"]["detail"])
        # a path inside the container is relative to its workdir, which the audit does not read: no credit
        got = self.py("run: docker compose -f c.yml run --rm tests pytest -svv test_a.py")
        self.assertEqual(got["l3.verify_in_ci"]["result"], "unknown", got["l3.verify_in_ci"]["detail"])
        self.assertEqual(adapters._container_cmd(["docker", "compose", "run", "--entrypoint", "sh", "s", "./x.sh"]),
                         None)

    def test_svelte_check_tsconfig(self):
        """svelte-check type-checks what its --tsconfig includes."""
        def web(include):
            files = base(**{"web/tsconfig.app.json": json.dumps({"include": include}), "web/other/b.ts": "1\n",
                            ".github/workflows/ci.yml": gha("run: cd web && npx svelte-check --tsconfig "
                                                            "tsconfig.app.json --threshold warning")})
            return checks_of(run(files, [WEB, API, DOCS]), "web")["l2.typechecker_in_ci"]
        self.assertEqual(web(["src"])["result"], "pass", web(["src"])["detail"])
        self.assertNotEqual(web(["../docs/src"])["result"], "pass", web(["../docs/src"])["detail"])

    def test_find_exec_shellcheck_reaches_the_folders_it_names(self):
        sh = {"bin/run.sh": "#!/bin/sh\necho hi\n", "db/sql/t.sh": "#!/bin/sh\necho hi\n",
              ".github/workflows/sh.yml": gha("run: find bin -type f -exec shellcheck {} +")}
        got = run(sh, [{"name": "bin", "stack": "generic", "paths": ["bin/**"]},
                       {"name": "db", "stack": "generic", "paths": ["db/**"]}])
        self.assertEqual(checks_of(got, "bin")["l2.linter_in_ci"]["result"], "pass")
        self.assertEqual(checks_of(got, "db")["l2.linter_configured"]["result"], "fail")
        self.assertEqual(adapters._find_exec(["find", "a", "b", "-name", "*.sh", "-exec", "shellcheck", "{}", ";"]),
                         ["shellcheck", "a", "b"])


class OtherLanguageConfigTest(unittest.TestCase):
    """A lint config whose linter lints none of a shell component's files is never
    named as its possible linter."""

    def shell(self, **more):
        files = {"scripts/a.sh": "#!/bin/sh\necho hi\n", "scripts/b.py": "x = 1\n", **more}
        return checks_of(run(files, [{"name": "sh", "stack": "generic", "paths": ["scripts/**"]}]), "sh")

    def test_eslint_and_flake8_configs_of_other_files(self):
        got = self.shell(**{"eslint.config.js": "export default [{files: ['**/*.ts']}]\n"})
        self.assertEqual(got["l2.linter_configured"]["result"], "unknown", got["l2.linter_configured"]["detail"])
        self.assertNotIn("eslint", got["l2.linter_configured"]["detail"])
        # a .flake8 does lint the component's Python file: still unread
        got = self.shell(**{".flake8": "[flake8]\n"})
        self.assertIn(".flake8", got["l2.linter_configured"]["detail"])
        # an ESLint config naming an extension the component has
        got = self.shell(**{"eslint.config.js": "export default [{files: ['**/*.sh']}]\n"})
        self.assertEqual(got["l2.linter_configured"]["result"], "unknown")


class VersionPrintTest(unittest.TestCase):
    """A `python -c` that prints versions and `uv publish` are inert."""

    def test_inert(self):
        inert = adapters._inert
        self.assertTrue(inert([".venv/bin/python", "-c", "import importlib.metadata as m; print(m.version('x'))"]))
        self.assertTrue(inert(["uv", "publish"]))
        self.assertFalse(inert(["python", "-c", "import subprocess; subprocess.run(['pytest'])"]))
        self.assertFalse(inert(["python", "-c", "import pytest; pytest.main()"]))
        self.assertFalse(inert(["python", "-c", "import os; os.system('mypy .')"]))


if __name__ == "__main__":
    unittest.main()
