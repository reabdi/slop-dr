"""Harvest: reverts and resolved review threads as candidate checks; the reverts-answered metric."""
import contextlib
import io
import json
import subprocess
import unittest
from unittest import mock

from slopdr import audit, gitstats, harvest
from tests.helpers import commit_all, make_repo


def _sha(repo, rev="HEAD"):
    return subprocess.run(["git", "rev-parse", rev], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def _revert(repo):
    subprocess.run(["git", "revert", "--no-edit", "HEAD"], cwd=repo, check=True, capture_output=True)


def _repo_with_reverts():
    """Two reverted commits touching web/, one touching svc/; returns (repo, [(revert, reverted)] newest first)."""
    repo = make_repo({"web/a.ts": "0\n", "svc/b.py": "0\n"})
    pairs = []
    for path, n in (("web/a.ts", 1), ("web/a.ts", 2), ("svc/b.py", 3)):
        (repo / path).write_text(f"{n}\n")
        commit_all(repo, f"change {n}")
        reverted = _sha(repo)
        _revert(repo)
        pairs.append((_sha(repo), reverted))
    return repo, pairs[::-1]


def _run(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = harvest.cli(argv)
    return code, out.getvalue()


class RevertsTest(unittest.TestCase):
    def test_reverts_found_with_files(self):
        repo, pairs = _repo_with_reverts()
        got = gitstats.reverts(repo, 200)
        self.assertEqual([(r["revert"], r["reverts"]) for r in got], pairs)
        self.assertEqual([r["files"] for r in got], [["svc/b.py"], ["web/a.ts"], ["web/a.ts"]])

    def test_window_and_missing_commit(self):
        repo = make_repo({"a.txt": "x\n"})
        (repo / "a.txt").write_text("y\n")
        commit_all(repo, "Revert \"gone\"\n\nThis reverts commit deadbeefcafe.")
        self.assertEqual(gitstats.reverts(repo, 200), [])  # a sha not in this repo reverts nothing on the main line
        self.assertEqual(gitstats.reverts(repo, 0), [])

    def test_no_git(self):
        self.assertEqual(gitstats.reverts(make_repo({"a": ""}, git=False), 200), [])


class AnsweredTest(unittest.TestCase):
    R = ({"revert": "a" * 40, "reverts": "b" * 12, "files": []}, {"revert": "c" * 40, "reverts": "d" * 40, "files": []})

    def test_prefix_of_either_commit(self):
        entries = [{"source_ref": f"revert {'a' * 7}"}, {"source_ref": "see " + "d" * 40}]
        self.assertEqual(gitstats.answered(self.R, entries), {"a" * 40, "c" * 40})

    def test_full_sha_names_an_abbreviated_reverted_commit(self):
        self.assertEqual(gitstats.answered(self.R, [{"source_ref": "b" * 40}]), {"a" * 40})

    def test_short_or_unrelated_tokens_do_not_answer(self):
        entries = [{"source_ref": "a" * 6}, {"source_ref": "x" + "a" * 8}, {"source_ref": None}, {}, "junk",
                   {"source_ref": "e" * 10}]
        self.assertEqual(gitstats.answered(self.R, entries), set())


class MetricTest(unittest.TestCase):
    def test_metric_in_json_and_markdown(self):
        repo, pairs = _repo_with_reverts()
        (repo / ".slop-dr/ledger").mkdir(parents=True)
        (repo / ".slop-dr/ledger/one.json").write_text(json.dumps({"rung": 5, "source_ref": pairs[0][1][:9]}))
        (repo / ".slop-dr/ledger/bad.json").write_text("{")
        result = audit.run_audit(repo, full=True)
        self.assertEqual(result["metrics"]["reverts_answered"], {"reverts": 3, "answered": 1})
        on_disk = json.loads((repo / ".slop-dr/audit.json").read_text())
        self.assertEqual(on_disk["metrics"]["reverts_answered"], {"reverts": 3, "answered": 1})
        self.assertIn("- Reverts answered by a ledger entry (last 200): 1 of 3",
                      (repo / ".slop-dr/audit.md").read_text())


class HarvestRevertsTest(unittest.TestCase):
    def test_reverts_and_areas(self):
        repo, pairs = _repo_with_reverts()
        (repo / ".slop-dr/ledger").mkdir(parents=True)
        (repo / ".slop-dr/ledger/one.json").write_text(json.dumps({"source_ref": pairs[0][0]}))
        code, out = _run(["--repo", str(repo)])
        self.assertEqual(code, 0)
        lines = out.splitlines()
        for (revert, reverted), answer in zip(pairs, ("yes", "no", "no")):
            self.assertIn(f"revert {revert[:12]} reverts {reverted[:12]}: 1 files, answered: {answer}", lines)
        web = sorted(r[:12] for _, r in pairs[1:])
        self.assertIn(f"area web/: 2 reverted commits ({', '.join(web)})", lines)
        self.assertFalse(any(line.startswith("area svc/") for line in lines))
        self.assertNotIn("review threads", out.lower())

    def test_root_directory_is_dot(self):
        repo = make_repo({"a.txt": "0\n"})
        for n in (1, 2):
            (repo / "a.txt").write_text(f"{n}\n")
            commit_all(repo, f"change {n}")
            _revert(repo)
        self.assertIn("area ./: 2 reverted commits", _run(["--repo", str(repo)])[1])


CONFIG = {"version": 1, "components": [
    {"name": "open", "stack": "python", "paths": ["docs/**"], "sensitive": False},
    {"name": "secret", "stack": "python", "paths": ["docs/keys/**"]}]}


def _graphql(threads_by_pr):
    nodes = [{"number": pr, "reviewThreads": {"nodes": [
        {"isResolved": resolved, "path": path, "comments": {"nodes": [{"body": body}]}}
        for path, resolved, body in threads]}} for pr, threads in threads_by_pr.items()]
    return json.dumps({"data": {"repository": {"pullRequests": {"nodes": nodes}}}})


def _fake_gh(graphql):
    calls = []

    def gh(repo, args):
        calls.append(args)
        if args[:2] == ["repo", "view"]:
            return json.dumps({"nameWithOwner": "o/r"})
        return graphql
    return gh, calls


class HarvestThreadsTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo({".slop-dr/config.json": json.dumps(CONFIG)})
        self.data = _graphql({7: [("docs/a.md", True, "say why\nplease"), ("docs/keys/k.md", True, "the key"),
                                  ("src/x.py", True, "unowned"), ("docs/b.md", False, "open thread")],
                              3: [("docs/c.md", True, "again")]})

    def test_threads_with_sensitive_and_open_owners(self):
        gh, calls = _fake_gh(self.data)
        with mock.patch.object(harvest, "gh", gh):
            code, out = _run(["--repo", str(self.repo), "--github", "--prs", "5"])
        self.assertEqual(code, 0)
        self.assertIn("thread #7 docs/a.md\n    say why\n    please\n", out)
        self.assertIn("thread #7 docs/keys/k.md\n    (comment withheld: sensitive component)\n", out)
        self.assertIn("thread #7 src/x.py\n    (comment withheld: sensitive component)\n", out)
        self.assertNotIn("open thread", out)
        self.assertNotIn("the key", out)
        self.assertLess(out.index("thread #3 docs/c.md"), out.index("thread #7 docs/a.md"))
        self.assertIn("area docs/: threads from 2 pull requests (#3, #7)", out)
        self.assertNotIn("area src/", out)
        query = calls[1]
        self.assertEqual(query[:2], ["api", "graphql"])
        self.assertIn("prs=5", query)
        self.assertIn("owner=o", query)

    def test_no_config_withholds_everything(self):
        repo = make_repo({})
        gh, _ = _fake_gh(self.data)
        with mock.patch.object(harvest, "gh", gh):
            out = _run(["--repo", str(repo), "--github"])[1]
        self.assertNotIn("say why", out)
        self.assertEqual(out.count("(comment withheld: sensitive component)"), 4)

    def test_gh_failure(self):
        def broken(repo, args):
            raise harvest.GhError("gh: not logged in")
        with mock.patch.object(harvest, "gh", broken):
            code, out = _run(["--repo", str(self.repo), "--github"])
        self.assertEqual(code, 0)
        self.assertIn("review threads: not read (gh: not logged in)", out)

    def test_bad_gh_output_is_a_failure(self):
        gh, _ = _fake_gh("not json")
        with mock.patch.object(harvest, "gh", gh):
            out = _run(["--repo", str(self.repo), "--github"])[1]
        self.assertIn("review threads: not read (", out)

    def test_json(self):
        gh, _ = _fake_gh(self.data)
        with mock.patch.object(harvest, "gh", gh):
            out = _run(["--repo", str(self.repo), "--github", "--json"])[1]
        data = json.loads(out)
        self.assertEqual(out, json.dumps(data, sort_keys=True, indent=2) + "\n")
        self.assertEqual(data["reverts"], [])
        self.assertEqual(data["thread_areas"], [{"dir": "docs", "pull_requests": [3, 7]}])
        self.assertEqual(data["threads"][1], {"pr": 7, "path": "docs/a.md", "comment": "say why\nplease"})
        self.assertIsNone(data["threads"][2]["comment"])
        self.assertIsNone(data["threads_error"])

    def test_json_without_github(self):
        data = json.loads(_run(["--repo", str(self.repo), "--json"])[1])
        self.assertIsNone(data["threads"])
        self.assertEqual(data["revert_areas"], [])


if __name__ == "__main__":
    unittest.main()


class SameRefAsRevertRateTest(unittest.TestCase):
    def test_reverts_read_origin_head_like_revert_stats(self):
        # A local branch ahead of the default branch must not change which reverts the audit counts.
        repo, pairs = _repo_with_reverts()
        default = _sha(repo)
        subprocess.run(["git", "update-ref", "refs/remotes/origin/main", default], cwd=repo, check=True)
        subprocess.run(["git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main"], cwd=repo,
                       check=True)
        subprocess.run(["git", "reset", "-q", "--hard", "HEAD~2"], cwd=repo, check=True)
        self.assertEqual([r["revert"] for r in gitstats.reverts(repo, 50)], [p[0] for p in pairs])
