"""Accuracy scorecard: audit results against hand-checked answer keys."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from slopdr import audit, scorecard
from tests.helpers import fixture


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = scorecard.cli(argv)
    return code, out.getvalue(), err.getvalue()


def _results(repo):
    return {f"{c['name']} {k['id']}": k["result"] for c in audit.run_audit(repo)["components"]
            for k in c["checks"] if k["result"] != "na"}


class ScorecardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = fixture("py_repo")
        cls.actual = _results(cls.repo)
        cls.dir = Path(tempfile.mkdtemp(prefix="slopdr-key-"))

    def _key(self, expected, name="key.json", **over):
        path = self.dir / name
        path.write_text(json.dumps({"version": 1, "repo": str(self.repo), "expected": expected, **over}))
        return str(path)

    def test_correct_key(self):
        code, out, _ = _run(["--key", self._key(self.actual)])
        self.assertEqual(code, 0)
        name = self.repo.name
        n = len(self.actual)
        self.assertEqual(out, f"{name}: keyed {n}, false passes 0, false fails 0, missing 0, unkeyed 0, unknown 0\n"
                              f"total: keyed {n}, false passes 0, false fails 0, missing 0, unkeyed 0, unknown 0\n")

    def test_false_pass_fail_missing_unkeyed(self):
        passing = sorted(k for k, v in self.actual.items() if v == "pass")
        failing = sorted(k for k, v in self.actual.items() if v == "fail")
        expected = dict(self.actual)
        expected[passing[0]] = "fail"   # audit pass, key fail
        expected[failing[0]] = "pass"   # audit fail, key pass
        expected["root l9.gone"] = "pass"
        del expected[failing[1]]
        code, out, _ = _run(["--key", self._key(expected), "--list-unkeyed"])
        self.assertEqual(code, 1)
        lines = out.splitlines()
        k = len(expected)
        self.assertEqual(lines[0], f"{self.repo.name}: keyed {k}, false passes 1, false fails 1, missing 1, unkeyed 1, unknown 0")
        self.assertEqual(lines[1:5], [f"  false pass: {passing[0]}", f"  false fail: {failing[0]}",
                                      "  missing: root l9.gone", f"  unkeyed: {failing[1]}"])
        self.assertEqual(lines[5], f"total: keyed {k}, false passes 1, false fails 1, missing 1, unkeyed 1, unknown 0")

    def test_unkeyed_listed_only_on_request(self):
        code, out, _ = _run(["--key", self._key({})])
        self.assertEqual(code, 0)
        self.assertNotIn("unkeyed:", out)
        self.assertIn(f"unkeyed {len(self.actual)}", out)

    def test_two_keys_total(self):
        a = self._key(self.actual, "a.json")
        failing = sorted(k for k, v in self.actual.items() if v == "fail")
        b = self._key({failing[0]: "pass"}, "b.json")
        code, out, _ = _run(["--key", a, "--key", b])
        self.assertEqual(code, 0)
        n = len(self.actual)
        self.assertTrue(out.endswith(f"total: keyed {n + 1}, false passes 0, false fails 1, missing 0, "
                                     f"unkeyed {n - 1}, unknown 0\n"))

    def test_json(self):
        passing = sorted(k for k, v in self.actual.items() if v == "pass")
        code, out, _ = _run(["--key", self._key({passing[0]: "fail"}), "--json"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertEqual(out, json.dumps(data, sort_keys=True, indent=2) + "\n")
        repo = data["repos"][0]
        self.assertEqual(repo["name"], self.repo.name)
        self.assertEqual(repo["false_passes"], [passing[0]])
        self.assertEqual(repo["keyed"], 1)
        self.assertEqual(len(repo["unkeyed"]), len(self.actual) - 1)
        self.assertEqual(data["total"], {"keyed": 1, "false_passes": 1, "false_fails": 0, "missing": 0,
                                         "unkeyed": len(self.actual) - 1, "unknown": 0})

    def test_bad_keys(self):
        bad = self.dir / "garbage.json"
        bad.write_text("{not json")
        cases = [
            (str(bad), "not valid JSON"),
            (str(self.dir / "absent.json"), "cannot read"),
            (self._key({}, "b1.json", version=2), "version must be 1"),
            (self._key({}, "b2.json", repo=3), "repo must be a path"),
            (self._key({}, "b3.json", repo=str(self.dir / "nowhere")), "repo is not a directory"),
            (self._key([], "b4.json"), "expected must be an object"),
            (self._key({"root l1.x": "maybe"}, "b5.json"), "root l1.x: expected pass or fail"),
            (self._key({"nospace": "pass"}, "b6.json"), "nospace: key must be '<component> <check id>'"),
        ]
        for path, reason in cases:
            with self.subTest(reason=reason):
                code, out, err = _run(["--key", path])
                self.assertEqual(code, 2)
                self.assertEqual(out, "")
                self.assertEqual(err, f"slopdr scorecard: {path}: {reason}\n")

    def test_write_key(self):
        path = self.dir / "written.json"
        code, _, _ = _run(["--write-key", str(path), "--repo", str(self.repo)])
        self.assertEqual(code, 0)
        data = json.loads(path.read_text())
        self.assertEqual(data, {"version": 1, "repo": str(self.repo.resolve()), "expected": self.actual})
        self.assertEqual(path.read_text(), json.dumps(data, sort_keys=True, indent=2) + "\n")
        code, out, _ = _run(["--key", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("false passes 0, false fails 0, missing 0, unkeyed 0", out)

    def test_write_key_refuses_overwrite(self):
        path = self.dir / "existing.json"
        path.write_text("keep")
        code, _, err = _run(["--write-key", str(path), "--repo", str(self.repo)])
        self.assertEqual(code, 2)
        self.assertEqual(path.read_text(), "keep")
        self.assertEqual(err, f"slopdr scorecard: {path}: exists; not overwritten\n")

    def test_usage_errors(self):
        for argv in ([], ["--write-key", "x.json"], ["--write-key", "x.json", "--repo", "a", "--repo", "b"],
                     ["--key", "k.json", "--write-key", "x.json", "--repo", "a"], ["--key", "k.json", "--repo", "a"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit) as cm:
                _run(argv)
            self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
