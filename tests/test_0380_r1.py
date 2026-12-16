"""Ranking and the lead. Hunt entries rank with computed findings by count, never by effort; the pick is the
top item whatever its effort; one gap across components is one line; example suites never lead; declared fails rank
like computed ones; a condition the workflow explains is no finding (one reader for the audit and the hunt); a repo
with no type checker at all keeps it in the headline; facts the audit held but hid (a label-gated test run, a scanner
that cannot fail, a release with no tests); suppression comments that give no reason. Invented repos only."""
import json
import unittest

from slopdr import audit, bite_rank, findings, hunt
from slopdr.check import list_files
from tests.helpers import make_repo

NQ = "# " + "noqa"  # spelt apart: this repo's own suppression scan reads the source
PY = {"pyproject.toml": "[project]\nname = \"shop\"\nversion = \"1\"\n[tool.ruff.lint]\nselect = [\"E\"]\n",
      "shop/__init__.py": "x = 1\n"}
APP = {"name": "app", "stack": "python", "paths": ["**"], "kind": "library"}


def repo_of(files, comps=(APP,), entries=None):
    cfg = {"version": 1, "components": list(comps)}
    extra = {".slop-dr/hunt.json": json.dumps(entries)} if entries is not None else {}
    return make_repo({".slop-dr/config.json": json.dumps(cfg), **files, **extra})


def entry(claim, evidence, count=None, effort="S", cls="b", component=None):
    return {"class": cls, "component": component, "claim": claim, "evidence": evidence, "count": count,
            "remedy": "run it in CI", "effort": effort, "confidence": "certain"}


def finding(head, kind="not_in_ci", comp="app", **more):
    return {"kind": kind, "component": comp, "components": [comp] if comp else [], "headline": head, "text": head,
            "evidence": "x.py", **more}


class RankByCountTest(unittest.TestCase):
    """Within a group the larger count first, then the more code, effort only last."""

    def test_hunt_entry_never_ahead_of_a_larger_computed_count(self):
        hunted = {**finding("4 example-free suites run in no CI job (from the hunt)", "hunt", None), "count": 4,
                  "effort": "S", "group": 1}
        computed = finding("app: 12 test files, never run in CI")
        self.assertEqual(findings.rank([hunted, computed], {"app": 50}), [computed, hunted])

    def test_effort_only_breaks_ties(self):
        small = {**finding("app: 3 tests skip (from the hunt)", "hunt"), "count": 3, "effort": "S", "group": 1}
        large = {**small, "headline": "app: 30 tests skip (from the hunt)", "count": 30, "effort": "L"}
        tied = {**small, "headline": "app: 3 other tests skip (from the hunt)", "effort": "L"}
        self.assertEqual(findings.rank([tied, small, large], {"app": 50}), [large, small, tied])


class PickTest(unittest.TestCase):
    """The pick is the top item whatever its effort, its cost label kept; an auxiliary tool is group 4."""

    def test_large_effort_top_item_is_the_pick(self):
        files = {**PY, "knip.json": "{\n  \"entry\": []\n}\n", "tests/test_a.py": "def test_a():\n    pass\n",
                 ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  j:\n    steps:\n      - run: ruff check .\n"}
        entries = [entry("knip is configured but no CI step runs it", ["knip.json:1 `{`"], cls="d"),
                   entry("20 tests under tests/ run in no CI job", [".github/workflows/ci.yml:5 `ruff check .`"],
                         count=20, effort="L")]
        result = audit.run_audit(repo_of(files, entries=entries), write=False)
        head = "\n".join(audit._headline(result, None))
        self.assertIn("Worth doing first (L, more than half a day): 20 tests under tests/", head)
        knip = next(f for f in result["findings"] if "knip" in f["headline"])
        self.assertEqual(findings.group(knip), 4)

    def test_auxiliary_tools(self):
        for head in ("knip is configured for the whole repository but no CI step runs it",
                     "commitlint runs only in a local hook; no CI step checks commit messages",
                     "go-ci.yml: `gofmt -l .` gates nothing", "app: prettier configured but not run in CI"):
            self.assertEqual(bite_rank.regroup({"headline": head}), 4, head)
        self.assertIsNone(bite_rank.regroup({"headline": "app: ruff configured but not run in CI"}))

    def test_release_without_tests_is_group_one_never_the_pick(self):
        files = {**PY, ".github/workflows/release.yml": (
            "on:\n  push:\n    tags: ['*']\njobs:\n  p:\n    steps:\n      - run: uv build\n"
            "      - uses: pypa/gh-action-pypi-publish@release/v1\n"),
            ".github/workflows/ci.yml": "on: [pull_request]\njobs:\n  j:\n    steps:\n      - run: ruff check .\n"}
        result = audit.run_audit(repo_of(files), write=False)
        release = next(f for f in result["findings"] if f["kind"] == "untested_release")
        self.assertEqual(findings.group(release), 1)
        self.assertIsNot(audit._first(result), release)


class OneGapOneLineTest(unittest.TestCase):
    """Tests no CI command runs, or one tool not run, across components are one line with the total."""

    def test_test_files_across_components(self):
        parts = [finding(f"{n}: {k} test file{'s' * (k != 1)}, never run in CI", comp=n)
                 for n, k in (("a", 5), ("b", 1), ("c", 9), ("d", 2))]
        got = findings.merge_repeats(parts)
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0]["headline"], "4 components (c, a and more): 17 test files, never run in CI")
        self.assertEqual(findings.count(got[0]), 17)
        self.assertEqual(got[0]["components"], ["c", "a", "d", "b"])

    def test_one_tool_not_run(self):
        parts = [finding(f"{n}: tsc configured but not run in CI", comp=n) for n in ("sdk", "space")]
        parts[0]["text"], parts[1]["text"] = "sdk: tsc is configured (declared: a)", "space: tsc is configured (b)"
        got = findings.merge_repeats(parts)
        self.assertEqual([f["headline"] for f in got], ["sdk, space: tsc configured but not run in CI"])
        self.assertEqual(got[0]["text"], "sdk: tsc is configured (declared: a); space: tsc is configured (b)")

    def test_ones_add_up(self):
        got = findings.merge_repeats([finding(f"{n}: 1 test file, never run in CI", comp=n) for n in "ab"])
        self.assertEqual(got[0]["headline"], "a, b: 2 test files, never run in CI")


class WhatASuiteIsTest(unittest.TestCase):
    """Tests of examples, samples, demos, templates, benchmarks, docs or vendored code are group 5."""

    def test_example_suites(self):
        for head in ("4 example suites under examples/ run in no CI job", "samples: 3 test files, never run in CI",
                     "vendored parser tests run in no CI job; only src/ is selected"):
            self.assertEqual(bite_rank.regroup({"headline": head}), 5, head)
        for head in ("app: 12 test files, never run in CI", "CI runs uv without --locked for the docs build"):
            self.assertIsNone(bite_rank.regroup({"headline": head}), head)

    def test_hunt_entry_about_examples_never_leads(self):
        f = hunt._finding(entry("4 Widget example suites under Widget/ run in no CI job", ["a.py:1 `x`"], count=4))
        self.assertEqual(findings.group(f), 5)


class DeclaredRanksTest(unittest.TestCase):
    """A fail from a declaration ranks like a computed fail."""

    def test_declared_in_ci_fail_is_group_one(self):
        result = {"components": [{"name": "app", "code_files": 40, "checks": []}], "gaps": [], "findings": []}
        for detail in ("fail (declared): ci.yml:3 `tsc --noEmit` is never run", "no CI workflow runs tsc"):
            gap = {"id": "l2.typechecker_in_ci", "component": "app", "detail": detail, "remedy": ""}
            self.assertEqual(audit._group("gap", gap, result), 1, detail)


WORKFLOW = """name: CI
on: [pull_request]
jobs:
  checks:
    name: {name}
    {comment}
    if: contains(github.event.pull_request.labels.*.name, 'run-{label}')
    runs-on: ubuntu-latest
    steps:
      - run: pytest
"""


class DeliberateTest(unittest.TestCase):
    """One reader of why a condition is there, for the computed finding and the hunt."""

    def text(self, name="Run tests", comment="", label="tests"):
        return WORKFLOW.format(name=name, comment=comment, label=label)

    def test_reader(self):
        self.assertIsNone(bite_rank.deliberate(self.text(), 7))
        self.assertIn("cost", bite_rank.deliberate(self.text(comment="# GPU runners cost money: opt in by label"), 7))
        self.assertIsNotNone(bite_rank.deliberate(self.text(name="Run benchmarks"), 7))
        # a comment that only restates the gap is no reason
        self.assertIsNone(bite_rank.deliberate(self.text(comment="# tests run only with the label"), 7))

    def test_computed_and_hunt_agree(self):
        text = self.text(comment="# expensive: maintainers add the label")
        repo = make_repo({".github/workflows/ci.yml": text})
        gate = {"kind": "gate_conditional", "evidence": ".github/workflows/ci.yml:7", "headline": "pytest runs only",
                "text": "1 check run only under a label or by hand, never on every pull request: pytest"}
        self.assertEqual(bite_rank.drop_deliberate(repo, [gate]), [])
        hunted = entry("pytest runs only with a label", [".github/workflows/ci.yml:7 `if: contains(`"], cls="a")
        self.assertIsNotNone(hunt._deliberate(repo, hunted))
        plain = make_repo({".github/workflows/ci.yml": self.text()})
        self.assertEqual(bite_rank.drop_deliberate(plain, [gate]), [gate])
        self.assertIsNone(hunt._deliberate(plain, hunted))


class NoTypeCheckerTest(unittest.TestCase):
    """No type checker on the repo's main code leads over smaller gate holes, else stays in the headline."""

    def result(self, sizes):
        return {"components": [{"name": n, "code_files": k, "checks": []} for n, k in sizes.items()]}

    def test_up(self):
        gap = ("gap", {"id": "l2.typechecker_configured", "component": "core", "detail": audit.NO_CHECKER + " at core"})
        small = [("finding", finding(f"tools: {k} test files, never run in CI", comp="tools")) for k in (9, 8, 7)]
        result = self.result({"core": 200, "tools": 30})
        self.assertIs(audit._config_gap_up(result, [*small, gap])[0], gap)
        same = [("finding", finding(f"core: {k} test files, never run in CI", comp="core")) for k in (9, 8, 7)]
        self.assertIs(audit._config_gap_up(result, [*same, gap])[2], gap)
        side = self.result({"core": 200, "tools": 300})  # a side folder's checker gap: left where it ranks
        self.assertIs(audit._config_gap_up(side, [*small, gap])[3], gap)


LABEL_CI = """name: CI Test
on:
  pull_request:
    types: [synchronize, labeled]
jobs:
  check-changes:
    runs-on: ubuntu-latest
    steps:
      - name: Fail without the label
        if: github.event_name == 'pull_request' && !contains(github.event.pull_request.labels.*.name, 'run-ci')
        run: |
          echo "add the label"
          exit 1
  unit-tests:
    needs: [check-changes]
    uses: ./.github/workflows/unit.yml
  e2e-tests:
    needs: [
      check-changes,
    ]
    runs-on: ubuntu-latest
    steps:
      - run: pytest tests/e2e
  publish-docs:
    needs: check-changes
    runs-on: ubuntu-latest
    steps:
      - run: make docs
"""


class HiddenFactsTest(unittest.TestCase):
    """A test run that waits for a label, and a scanner that cannot fail, are group 1 findings."""

    def test_label_gate(self):
        repo = make_repo({".github/workflows/ci.yml": LABEL_CI})
        got = bite_rank.label_gates(repo, list_files(repo))
        self.assertEqual([f["headline"] for f in got], ["2 test and check jobs in ci.yml run only with the `run-ci` label"])
        self.assertEqual((findings.group(got[0]), got[0]["evidence"]), (1, ".github/workflows/ci.yml:10"))
        said = LABEL_CI.replace("      - name: Fail without", "      # GPU jobs are expensive\n      - name: Fail without")
        said = said.replace("        if: github", "        # expensive runners: maintainers opt in\n        if: github")
        repo = make_repo({".github/workflows/ci.yml": said})
        self.assertEqual(bite_rank.label_gates(repo, list_files(repo)), [])

    def test_scanners(self):
        def scan(run_line, uses=""):
            repo = make_repo({".github/workflows/sec.yml": "on: [pull_request]\njobs:\n  s:\n    steps:\n"
                              f"      - run: {run_line}\n" + uses})
            return [f["headline"] for f in bite_rank.soft_scanners(repo, list_files(repo))]
        self.assertEqual(scan("semgrep scan --config=auto"), ["semgrep (a security scanner) runs in CI but cannot fail"])
        self.assertEqual(scan("semgrep scan --config=auto --error"), [])
        self.assertEqual(scan("semgrep ci"), [])
        action = "      - uses: zizmorcore/zizmor-action@v1\n"
        self.assertEqual(scan("echo", action), ["zizmor (a security scanner) runs in CI but cannot fail"])
        self.assertEqual(scan("echo", action + "        with:\n          advanced-security: false\n"), [])


class UnreasonedTest(unittest.TestCase):
    """Suppression comments that give no reason, with the rule that would ask for one, group 2."""

    def files(self, select='["E"]', comment=NQ):
        code = "".join(f"x{i} = 1  {comment}\n" for i in range(30))
        return {"pyproject.toml": f"[project]\nname = \"shop\"\n[tool.ruff.lint]\nselect = {select}\n",
                "shop/__init__.py": code, "tests/test_a.py": "".join(f"y{i} = 1  {NQ}\n" for i in range(40))}

    def got(self, files):
        result = audit.run_audit(repo_of(files), write=False)
        return [f for f in result["findings"] if f["kind"] == "unreasoned_suppression"]

    def test_bare_noqa(self):
        got = self.got(self.files())
        self.assertEqual(len(got), 1, got)
        self.assertEqual(got[0]["headline"], "30 suppression comments give no reason, and no lint rule asks for one")
        self.assertIn(f"30 bare `{NQ}` (ruff PGH004)", got[0]["text"])  # tests aside
        self.assertEqual(findings.group(got[0]), 2)

    def test_none_when_the_rule_is_on_or_reasons_given(self):
        self.assertEqual(self.got(self.files(select='["E", "PGH"]')), [])
        self.assertEqual(self.got(self.files(comment=NQ + ": E501")), [])


if __name__ == "__main__":
    unittest.main()
