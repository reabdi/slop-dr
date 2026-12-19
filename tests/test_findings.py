"""Findings: specific observations with evidence, ranked ahead of the levels; adoption steps in their own section."""
import json
import unittest

from slopdr import audit, findings
from tests.helpers import commit_all, make_repo, vocab

PYPROJECT = """[project]
name = "app"
version = "1"

[tool.ruff]
line-length = 100

[tool.mypy]
strict = true
warn_return_any = false

[dependency-groups]
dev = ["ruff"]
"""
WORKFLOW = """on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - run: pytest
      # - name: lint
      #   run: ruff check .
"""
BASE = {"pyproject.toml": PYPROJECT, "app/__init__.py": "", "app/core.py": "x = 1\n",
        "tests/test_core.py": "def test_x():\n    assert True\n", ".github/workflows/ci.yml": WORKFLOW}


NOQA = "# no" + "qa"  # built, so the repo's own suppression scan does not count it


def kinds(result) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for f in result["findings"]:
        out.setdefault(f["kind"], []).append(f)
    return out


def section(md: str, heading: str) -> str:
    return md.split(f"\n{heading}\n\n", 1)[1].split("\n## ", 1)[0]


class KindsTest(unittest.TestCase):
    def test_shape_and_order(self):
        result = audit.run_audit(make_repo(BASE), write=False)
        for f in result["findings"]:
            # `covers` names the failing check a finding stands for
            self.assertEqual(sorted(set(f) - {"covers"}), ["component", "components", "evidence", "headline", "kind",
                                                           "sources", "text"])
        # Shown in the order of the groups
        self.assertEqual(result["findings"], findings.rank(result["findings"], {
            c["name"]: c["code_files"] for c in result["components"]}))

    def test_commented_out_step_is_the_evidence(self):
        found = kinds(audit.run_audit(make_repo(BASE), write=False))["not_in_ci"]
        self.assertEqual(found[0]["evidence"], ".github/workflows/ci.yml:8")
        self.assertIn("ruff", found[0]["text"])
        self.assertIn("commented out", found[0]["text"])

    def test_not_in_ci_names_the_config(self):
        repo = make_repo({**BASE, ".github/workflows/ci.yml": WORKFLOW.split("      #")[0]})
        found = kinds(audit.run_audit(repo, write=False))["not_in_ci"]
        self.assertEqual({f["evidence"] for f in found}, {"pyproject.toml"})
        self.assertIn("ruff", " ".join(f["text"] for f in found))

    def test_strict_holes_named_with_line(self):
        # only for a type checker CI runs (a strict hole in a checker CI never runs is no finding)
        repo = make_repo({**BASE, ".github/workflows/ci.yml": WORKFLOW.replace("pytest", "pytest && mypy app")})
        found = kinds(audit.run_audit(repo, write=False))["strict_holes"]
        self.assertEqual(found[0]["evidence"], "pyproject.toml:10")
        self.assertIn("warn_return_any", found[0]["text"])

    def test_unowned_package(self):
        repo = make_repo({**BASE, "lib/pyproject.toml": "[project]\nname = 'lib'\n[tool.ruff]\n",
                          "lib/lib/__init__.py": "", ".github/CODEOWNERS": "/app/ @team\n"})
        found = kinds(audit.run_audit(repo, write=False))["unowned_package"]
        self.assertEqual([f["evidence"] for f in found], [".github/CODEOWNERS"] * len(found))
        texts = " ".join(f["text"] for f in found)
        self.assertIn("lib", texts)
        self.assertNotIn("app/", texts)

    def test_a_few_owned_files_leave_a_package_unowned(self):
        repo = make_repo({**BASE, **{f"lib/lib/m{i}.py": "" for i in range(3)}, "lib/lib/scripts/run.py": "",
                          "lib/pyproject.toml": "[project]\nname = 'lib'\n[tool.ruff]\n",
                          ".github/CODEOWNERS": "/app/ @team\nscripts/ @ops\n"})
        found = kinds(audit.run_audit(repo, write=False))["unowned_package"]
        self.assertIn("lib/ (3 of 4 files)", found[0]["text"])

    def test_no_codeowners_file_is_no_finding(self):
        self.assertNotIn("unowned_package", kinds(audit.run_audit(make_repo(BASE), write=False)))

    def test_workspace_without_boundaries(self):
        repo = make_repo({**BASE, "pyproject.toml": PYPROJECT + "\n[tool.uv.workspace]\nmembers = ['core']\n",
                          "core/pyproject.toml": "[project]\nname = 'core'\n", "core/core/__init__.py": ""})
        found = kinds(audit.run_audit(repo, write=False))["no_boundaries"]
        self.assertEqual(found[0]["evidence"], "pyproject.toml")
        self.assertIn("core", found[0]["text"])

    def test_workspace_with_boundaries_is_no_finding(self):
        repo = make_repo({**BASE, "pyproject.toml": PYPROJECT + "\n[tool.uv.workspace]\nmembers = ['core']\n"
                          "\n[tool.importlinter]\nroot_packages = ['app', 'core']\n",
                          "core/pyproject.toml": "[project]\nname = 'core'\n", "core/core/__init__.py": ""})
        self.assertNotIn("no_boundaries", kinds(audit.run_audit(repo, write=False)))

    def test_every_prose_rule_is_listed_outside_the_caps(self):
        rules = "".join(f"- Never call api{i} directly.\n" for i in range(5))
        found = kinds(audit.run_audit(make_repo(vocab({**BASE, "CLAUDE.md": "# Rules\n\n" + rules})), write=False))
        self.assertEqual([f["evidence"] for f in found["prose_rule"]], [f"CLAUDE.md:{n}" for n in range(3, 8)])
        self.assertIn("Never call api0 directly.", found["prose_rule"][0]["text"])

    def test_suppression_hot_spots(self):
        noisy = "".join(f"x{i} = 1  " + NOQA + ": E501\n" for i in range(4))
        found = kinds(audit.run_audit(make_repo({**BASE, "app/noisy.py": noisy, "app/one.py": "y = 1  " + NOQA + "\n"}),
                                      write=False))["suppressions"]
        self.assertEqual(found[0]["evidence"], "app/noisy.py")
        self.assertIn("app/noisy.py (4)", found[0]["text"])

    def test_at_most_ten(self):
        rules = "".join(f"- Never call api{i} directly.\n" for i in range(5))
        noisy = "".join(f"x{i} = 1  " + NOQA + "\n" for i in range(4))
        files = {**BASE, "CLAUDE.md": rules, ".github/CODEOWNERS": "/nothing/ @team\n"}
        for name in "abcd":
            files.update({f"{name}/pyproject.toml": "[project]\nname = 'x'\n[tool.ruff]\n[tool.mypy]\nstrict = true\n"
                          "warn_return_any = false\n", f"{name}/{name}/__init__.py": noisy})
        result = audit.run_audit(make_repo(files), write=False)
        # A gate that never runs (group 1) is never cut by the caps
        capped = [f for f in result["findings"] if not findings._gate_line(f) and f["kind"] != "prose_rule"]
        self.assertLessEqual(len(capped), 10)
        for kind, found in kinds({"findings": capped}).items():
            self.assertLessEqual(len(found), 3, kind)


class ReportTest(unittest.TestCase):
    def test_findings_follow_the_headline_and_lead_next_steps(self):
        result = audit.run_audit(make_repo(BASE), write=False)
        md = audit._markdown(result, "")
        head, rest = md.split("\n\n", 1)
        self.assertTrue(rest.startswith("## Findings\n"))
        first = result["findings"][0]
        self.assertIn(f"- {first['text']} ({first['evidence']})", section(md, "## Findings"))
        # design C: the top finding is the first line, above Next steps
        step = head.split("Worth doing first (", 1)[1].split("\n", 1)[0]
        self.assertTrue(step.split("): ", 1)[1].startswith(first["headline"]), step)

    def test_no_findings_no_section(self):
        result = audit.run_audit(make_repo(BASE), write=False)
        result["findings"] = []
        self.assertNotIn("## Findings", audit._markdown(result, ""))

    def test_adoption_steps_have_their_own_section(self):
        repo = make_repo(BASE)
        result = audit.run_audit(repo, write=False)
        adoption = {g["id"] for g in result["gaps"] if g["adoption"]}
        self.assertTrue({"l1.suppressions_ratcheted", "l2.ratchet_in_ci", "l3.verify_skill_present"} <= adoption)
        self.assertFalse(any(g["adoption"] for g in result["gaps"] if g["id"] == "l2.linter_in_ci"))
        md = audit._markdown(result, "", full=True)
        head = md.split("\n\n", 1)[0]
        for cid in adoption | {"review.tier_in_ci"}:
            self.assertNotIn(cid, section(md, "## Top gaps"))
            self.assertIn(cid, section(md, "## Adopting Slop Doctor"))
        self.assertNotIn("review.tier_in_ci", section(md, "## Review process (observed)"))
        for g in result["gaps"]:
            if g["adoption"]:
                self.assertNotIn(g["detail"][:30], head)

    def test_committed_config_puts_adoption_back_in_top_gaps(self):
        repo = make_repo(BASE)
        audit.run_audit(repo)
        commit_all(repo, "adopt")
        audit.run_audit(repo)
        md = (repo / ".slop-dr/audit.md").read_text()
        self.assertNotIn("## Adopting Slop Doctor", md)
        self.assertIn("l2.ratchet_in_ci", section(md, "## Top gaps"))
        data = json.loads((repo / ".slop-dr/audit.json").read_text())
        self.assertTrue(data["findings"])
        self.assertIn("adoption", data["gaps"][0])


if __name__ == "__main__":
    unittest.main()
