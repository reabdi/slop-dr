import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

from tests.helpers import commit_all, make_repo

SCRIPT = Path(__file__).resolve().parent.parent / "slopdr" / "tier.py"
CONFIG = ".slop-dr/config.json"
# Base levels for the components the would-be-0 tests touch, so `levels unknown` stays out of their blockers.
GOOD_LEVELS = {".slop-dr/levels.json": json.dumps({"version": 1, "components": {
    n: {"levels": {"1": 3, "2": 3, "3": 3}} for n in ("core", "docs")}})}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def config(tier=None, components=None, **extra) -> str:
    data = dict(extra)
    if tier is not None:
        data["tier"] = tier
    if components is not None:
        data["components"] = components
    return json.dumps(data)


def base_repo(files=None, **cfg) -> Path:
    """A repo whose `main` branch holds `files` (plus a config when `cfg` is given), checked out on `pr`."""
    files = dict(files or {"README": "x\n"})
    if cfg:
        files[CONFIG] = config(**cfg)
    repo = make_repo(files)
    git(repo, "branch", "-M", "main")
    git(repo, "checkout", "-q", "-b", "pr")
    return repo


def change(repo: Path, files: dict[str, str | None], message="change") -> None:
    for rel, text in files.items():
        path = repo / rel
        if text is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
    commit_all(repo, message)


def stamp(repo: Path, result="proven", tree=None) -> None:
    """Amend HEAD with a Slop-Dr-Verified trailer naming its own tree (or `tree`)."""
    tree = tree or git(repo, "rev-parse", "HEAD^{tree}")
    git(repo, "commit", "-q", "--amend", "--allow-empty", "-m", f"change\n\nSlop-Dr-Verified: {result} tree={tree}")


def run(repo: Path, *args: str, env=None) -> subprocess.CompletedProcess:
    full_env = {k: v for k, v in os.environ.items() if not k.startswith("GITHUB_")}
    full_env.update(env or {})
    return subprocess.run([sys.executable, str(SCRIPT), "--base-ref", "main", "--repo", str(repo), *args],
                          capture_output=True, text=True, env=full_env, check=False)


def line(out: str, prefix: str) -> str:
    found = [ln for ln in out.splitlines() if ln.startswith(prefix)]
    assert len(found) == 1, (prefix, out)
    return found[0]


def reasons(out: str) -> list[str]:
    return [ln for ln in out.splitlines() if ln.startswith("reason: ")]


def review(login, state, commit, rid, when, kind="User"):
    return {"id": rid, "user": {"login": login, "type": kind}, "state": state, "commit_id": commit,
            "submitted_at": when}


def reviews_file(reviews) -> str:
    fd, name = tempfile.mkstemp(suffix=".json")
    with os.fdopen(fd, "w") as f:
        json.dump(reviews, f)
    return name


class TierRulesTest(unittest.TestCase):
    def test_any_change_is_tier_one_observed(self):
        repo = base_repo()
        change(repo, {"a.py": "1\n"})
        p = run(repo)
        self.assertEqual(p.returncode, 0, p.stderr)
        lines = p.stdout.splitlines()
        self.assertEqual(lines[0], "slop-dr tier: 1 (observe)")
        self.assertEqual(reasons(p.stdout), ["reason: any change needs one person"])
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: no (no fresh proven trailer)")
        self.assertEqual(lines[-1], "approvals: not counted")

    def test_two_person_path(self):
        repo = base_repo(tier={"two_person": ["auth/**"]})
        change(repo, {"auth/login.py": "1\n", "b.py": "1\n"})
        p = run(repo)
        self.assertEqual(line(p.stdout, "slop-dr tier"), "slop-dr tier: 2 (observe)")
        self.assertEqual(reasons(p.stdout), ["reason: any change needs one person",
                                             "reason: two-person path: auth/login.py"])
        self.assertIn("two-person path", line(p.stdout, "would be 0"))

    def test_at_most_five_paths_per_reason(self):
        repo = base_repo(tier={"two_person": ["*.py"]})
        change(repo, {f"f{i}.py": "1\n" for i in range(7)})
        p = run(repo)
        self.assertIn("reason: two-person path: f0.py, f1.py, f2.py, f3.py, f4.py and 2 more", p.stdout)

    def test_rename_counts_both_names(self):
        repo = base_repo({"auth/x.py": "long enough content\n" * 5}, tier={"two_person": ["auth/**"]})
        git(repo, "mv", "auth/x.py", "y.py")
        commit_all(repo, "move")
        p = run(repo)
        self.assertIn("reason: two-person path: auth/x.py", p.stdout)

    def test_only_changes_since_merge_base_count(self):
        repo = base_repo(tier={"two_person": ["auth/**"]})
        change(repo, {"a.py": "1\n"})
        git(repo, "checkout", "-q", "main")
        change(repo, {"auth/x.py": "1\n"}, "main moves on")
        git(repo, "checkout", "-q", "pr")
        self.assertEqual(line(run(repo).stdout, "slop-dr tier"), "slop-dr tier: 1 (observe)")

    def test_head_ref_option(self):
        repo = base_repo(tier={"two_person": ["auth/**"]})
        change(repo, {"auth/x.py": "1\n"})
        head = git(repo, "rev-parse", "HEAD")
        git(repo, "checkout", "-q", "main")
        self.assertEqual(line(run(repo).stdout, "slop-dr tier"), "slop-dr tier: 1 (observe)")
        self.assertEqual(line(run(repo, "--head-ref", head).stdout, "slop-dr tier"), "slop-dr tier: 2 (observe)")


class SettingsFromBaseTest(unittest.TestCase):
    def test_removing_two_person_glob_in_change_is_still_tiered_by_base(self):
        repo = base_repo(tier={"two_person": ["auth/**"]})
        change(repo, {CONFIG: config(tier={"two_person": [], "mode": "off"}), "auth/x.py": "1\n"})
        p = run(repo)
        self.assertEqual(line(p.stdout, "slop-dr tier"), "slop-dr tier: 2 (observe)")

    def test_change_marking_component_not_sensitive_is_judged_by_base(self):
        comps = [{"name": "core", "paths": ["core/**"]}]
        repo = base_repo(components=comps)
        stamp_ready = {CONFIG: config(components=[{"name": "core", "paths": ["core/**"], "sensitive": False}]),
                       "core/a.py": "1\n"}
        change(repo, stamp_ready)
        stamp(repo)
        self.assertIn("sensitive component", line(run(repo).stdout, "would be 0"))

    def test_first_adoption_uses_head_config(self):
        repo = base_repo()
        change(repo, {CONFIG: config(tier={"two_person": ["auth/**"], "mode": "enforce"}), "auth/x.py": "1\n"})
        p = run(repo)
        self.assertEqual(line(p.stdout, "slop-dr tier"), "slop-dr tier: 2 (enforce)")
        self.assertEqual(p.returncode, 1)

    def test_off_mode_prints_only_off(self):
        repo = base_repo(tier={"mode": "off"})
        change(repo, {"a.py": "1\n"})
        p = run(repo)
        self.assertEqual((p.returncode, p.stdout), (0, "slop-dr tier: off\n"))

    def test_bad_tier_setting_is_an_error(self):
        repo = base_repo(tier={"mode": "loud"})
        change(repo, {"a.py": "1\n"})
        p = run(repo)
        self.assertEqual(p.returncode, 2)
        self.assertIn("mode", p.stderr)

    def test_unknown_base_ref_is_an_error(self):
        repo = base_repo()
        p = subprocess.run([sys.executable, str(SCRIPT), "--base-ref", "nope", "--repo", str(repo)],
                           capture_output=True, text=True, check=False)
        self.assertEqual(p.returncode, 2)
        self.assertIn("nope", p.stderr)


class WouldBeZeroTest(unittest.TestCase):
    def test_fresh_proven_trailer_and_nothing_else_would_be_zero(self):
        repo = base_repo()
        change(repo, {"a.py": "1\n"})
        stamp(repo)
        p = run(repo)
        self.assertEqual(line(p.stdout, "slop-dr tier"), "slop-dr tier: 1 (observe)")
        self.assertEqual(line(p.stdout, "would be 0"), "would be 0: yes")

    def test_stale_tree_does_not_count(self):
        repo = base_repo()
        change(repo, {"a.py": "1\n"})
        stamp(repo, tree=git(repo, "rev-parse", "main^{tree}"))
        self.assertEqual(line(run(repo).stdout, "would be 0"), "would be 0: no (no fresh proven trailer)")

    def test_other_results_do_not_count(self):
        for result in ("partly-proven", "not-proven", "nothing-to-verify"):
            repo = base_repo()
            change(repo, {"a.py": "1\n"})
            stamp(repo, result=result)
            self.assertEqual(line(run(repo).stdout, "would be 0"), "would be 0: no (no fresh proven trailer)")

    def test_last_trailer_line_counts(self):
        repo = base_repo()
        change(repo, {"a.py": "1\n"})
        tree = git(repo, "rev-parse", "HEAD^{tree}")
        git(repo, "commit", "-q", "--amend", "-m",
            f"c\n\nSlop-Dr-Verified: proven tree={tree}\nSlop-Dr-Verified: not-proven tree={tree}")
        self.assertIn("no fresh proven trailer", line(run(repo).stdout, "would be 0"))

    def test_blockers(self):
        cases = {
            ".github/workflows/ci.yml": "workflow or .slop-dr path (.github/workflows/ci.yml)",
            ".slop-dr/bin/x.py": "workflow or .slop-dr path (.slop-dr/bin/x.py)",
            "secret/key.txt": "always-person path (secret/key.txt)",
            "core/a.py": "sensitive component (core)",
        }
        comps = [{"name": "core", "paths": ["core/**"]}, {"name": "docs", "paths": ["docs/**"], "sensitive": False}]
        for path, blocker in cases.items():
            repo = base_repo(GOOD_LEVELS, tier={"always_person": ["secret/*"]}, components=comps)
            change(repo, {path: "1\n"})
            stamp(repo)
            self.assertEqual(line(run(repo).stdout, "would be 0"), f"would be 0: no ({blocker})", path)
        repo = base_repo(GOOD_LEVELS, tier={"always_person": ["secret/*"]}, components=comps)
        change(repo, {"docs/a.md": "1\n"})
        stamp(repo)
        self.assertEqual(line(run(repo).stdout, "would be 0"), "would be 0: yes")

    def test_longest_glob_owns_the_path(self):
        comps = [{"name": "core", "paths": ["**"]}, {"name": "docs", "paths": ["docs/**"], "sensitive": False}]
        repo = base_repo(GOOD_LEVELS, components=comps)
        change(repo, {"docs/a.md": "1\n"})
        stamp(repo)
        self.assertEqual(line(run(repo).stdout, "would be 0"), "would be 0: yes")

    def test_blockers_are_comma_separated_and_sorted(self):
        repo = base_repo(tier={"two_person": ["a.py"]})
        change(repo, {"a.py": "1\n", ".slop-dr/x": "1\n"})
        self.assertEqual(line(run(repo).stdout, "would be 0"),
                         "would be 0: no (no fresh proven trailer, two-person path (a.py), "
                         "workflow or .slop-dr path (.slop-dr/x))")


class CircuitBreakerTest(unittest.TestCase):
    def _history(self, reverted: int, kept: int, **cfg) -> Path:
        comps = [{"name": "core", "paths": ["core/**"]}]
        repo = make_repo({CONFIG: config(components=comps, **cfg)})
        git(repo, "branch", "-M", "main")
        for i in range(kept):
            change(repo, {f"core/k{i}.py": "1\n"}, f"keep {i}")
        for i in range(reverted):
            change(repo, {f"core/r{i}.py": "1\n"}, f"bad {i}")
            sha = git(repo, "rev-parse", "HEAD")
            change(repo, {f"core/r{i}.py": None}, f'Revert "bad {i}"\n\nThis reverts commit {sha[:9]}.')
        git(repo, "checkout", "-q", "-b", "pr")
        change(repo, {"core/new.py": "1\n"})
        return repo

    def test_rate_above_threshold_adds_one(self):
        # 2 of 8 touching commits reverted (the two reverts touch core too): 0.25
        repo = self._history(reverted=2, kept=4)
        p = run(repo)
        self.assertEqual(line(p.stdout, "slop-dr tier"), "slop-dr tier: 2 (observe)")
        self.assertIn("reason: revert rate 0.25 above 0.1 for core", reasons(p.stdout))
        self.assertIn("revert rate", line(p.stdout, "would be 0"))

    def test_rate_at_or_below_threshold_does_not(self):
        repo = self._history(reverted=1, kept=8)  # 1 of 10
        self.assertEqual(line(run(repo).stdout, "slop-dr tier"), "slop-dr tier: 1 (observe)")
        repo = self._history(reverted=2, kept=4, tier={"revert_threshold": 0.25})
        self.assertEqual(line(run(repo).stdout, "slop-dr tier"), "slop-dr tier: 1 (observe)")

    def test_window_limits_history(self):
        # The window holds only the last two commits (a revert and the commit it reverts): 1 of 2.
        repo = self._history(reverted=1, kept=20, revert_window=2)
        self.assertIn("reason: revert rate 0.5 above 0.1 for core", run(repo).stdout)
        # A window that holds the revert but not its target counts nothing reverted.
        repo = self._history(reverted=1, kept=20, revert_window=1)
        self.assertEqual(line(run(repo).stdout, "slop-dr tier"), "slop-dr tier: 1 (observe)")

    def test_breaker_and_two_person_stay_at_two(self):
        repo = self._history(reverted=2, kept=4, tier={"two_person": ["core/**"]})
        self.assertEqual(line(run(repo).stdout, "slop-dr tier"), "slop-dr tier: 2 (observe)")

    def test_untouched_component_has_no_breaker(self):
        repo = self._history(reverted=2, kept=4)
        git(repo, "reset", "-q", "--hard", "main")
        change(repo, {"other.py": "1\n"})
        self.assertEqual(line(run(repo).stdout, "slop-dr tier"), "slop-dr tier: 1 (observe)")


class BlockerSubjectsTest(unittest.TestCase):
    def test_blockers_name_components_and_paths(self):
        comps = [{"name": n, "paths": [f"{n}/**"]} for n in ("web", "agent", "api")]
        repo = base_repo(tier={"always_person": ["secret/*"], "two_person": ["auth/**"]}, components=comps)
        change(repo, {"web/a.py": "1\n", "agent/a.py": "1\n", ".github/workflows/ci.yml": "1\n",
                      "secret/k.txt": "1\n", "auth/x.py": "1\n"})
        stamp(repo)
        self.assertEqual(line(run(repo).stdout, "would be 0"),
                         "would be 0: no (always-person path (secret/k.txt), levels unknown (agent, web), "
                         "sensitive component (agent, web), two-person path (auth/x.py), "
                         "workflow or .slop-dr path (.github/workflows/ci.yml))")

    def test_at_most_three_names(self):
        comps = [{"name": n, "paths": [f"{n}/**"]} for n in "edcba"]
        repo = base_repo(components=comps)
        change(repo, {f"{n}/x.py": "1\n" for n in "abcde"})
        out = line(run(repo).stdout, "would be 0")
        self.assertIn("sensitive component (a, b, c and 2 more)", out)
        self.assertIn("levels unknown (a, b, c and 2 more)", out)

    def test_below_level_names_component(self):
        comps = [{"name": "web", "paths": ["web/**"], "sensitive": False}]
        levels = {".slop-dr/levels.json": json.dumps({"version": 1, "components": {
            "web": {"levels": {"1": 1, "2": 3, "3": 3}}}})}
        repo = base_repo(levels, components=comps)
        change(repo, {"web/a.py": "1\n"})
        stamp(repo)
        self.assertEqual(line(run(repo).stdout, "would be 0"), "would be 0: no (component below level 2 (web))")

    def test_revert_rate_names_component(self):
        repo = CircuitBreakerTest()._history(reverted=2, kept=4)
        self.assertIn("revert rate (core)", line(run(repo).stdout, "would be 0"))


class ApprovalsTest(unittest.TestCase):
    def setUp(self):
        self.repo = base_repo(tier={"mode": "enforce", "two_person": ["auth/**"]})
        change(self.repo, {"auth/x.py": "1\n"})
        self.head = git(self.repo, "rev-parse", "HEAD")
        self.old = git(self.repo, "rev-parse", "main")

    def count(self, reviews) -> subprocess.CompletedProcess:
        return run(self.repo, "--reviews-file", reviews_file(reviews))

    def test_two_reviewers_on_head_pass_enforce(self):
        p = self.count([review("ann", "APPROVED", self.head, 1, "2026-01-01T00:00:00Z"),
                        review("bob", "APPROVED", self.head, 2, "2026-01-02T00:00:00Z")])
        self.assertEqual(line(p.stdout, "approvals"), f"approvals: 2 of 2 on {self.head[:12]}")
        self.assertEqual(p.returncode, 0)

    def test_bot_stale_commit_and_comment_do_not_count(self):
        p = self.count([review("ann", "APPROVED", self.head, 1, "2026-01-01T00:00:00Z"),
                        review("ci[bot]", "APPROVED", self.head, 2, "2026-01-01T00:00:00Z", kind="Bot"),
                        review("cat", "APPROVED", self.old, 3, "2026-01-01T00:00:00Z"),
                        review("dan", "COMMENTED", self.head, 4, "2026-01-01T00:00:00Z")])
        self.assertEqual(line(p.stdout, "approvals"), f"approvals: 1 of 2 on {self.head[:12]}")
        self.assertEqual(p.returncode, 1)

    def test_later_changes_requested_overrides_and_comment_does_not(self):
        p = self.count([review("ann", "CHANGES_REQUESTED", self.head, 5, "2026-01-03T00:00:00Z"),
                        review("ann", "APPROVED", self.head, 1, "2026-01-01T00:00:00Z"),
                        review("bob", "APPROVED", self.head, 2, "2026-01-01T00:00:00Z"),
                        review("bob", "COMMENTED", self.head, 6, "2026-01-04T00:00:00Z")])
        self.assertEqual(line(p.stdout, "approvals"), f"approvals: 1 of 2 on {self.head[:12]}")

    def test_dismissed_does_not_count_and_ties_break_on_id(self):
        p = self.count([review("ann", "DISMISSED", self.head, 1, "2026-01-01T00:00:00Z"),
                        review("bob", "APPROVED", self.head, 3, "2026-01-01T00:00:00Z"),
                        review("bob", "DISMISSED", self.head, 2, "2026-01-01T00:00:00Z"),
                        review("eve", "APPROVED", self.head, 4, None),
                        {"id": 9, "user": None, "state": "APPROVED", "commit_id": self.head}])
        self.assertEqual(line(p.stdout, "approvals"), f"approvals: 2 of 2 on {self.head[:12]}")

    def test_not_counted_fails_enforce_only(self):
        p = run(self.repo)
        self.assertEqual((p.returncode, line(p.stdout, "approvals")), (1, "approvals: not counted"))
        repo = base_repo()
        change(repo, {"a.py": "1\n"})
        self.assertEqual(run(repo).returncode, 0)

    def test_bad_reviews_file_is_an_error(self):
        p = run(self.repo, "--reviews-file", reviews_file({"not": "a list"}))
        self.assertEqual(p.returncode, 2)

    def test_job_summary_is_appended(self):
        summary = Path(tempfile.mkstemp()[1])
        summary.write_text("before\n")
        p = run(self.repo, env={"GITHUB_STEP_SUMMARY": str(summary)})
        text = summary.read_text()
        self.assertTrue(text.startswith("before\n"))
        for ln in p.stdout.splitlines():
            self.assertIn(ln, text)


class _Handler(BaseHTTPRequestHandler):
    pages: ClassVar[dict] = {}
    seen: ClassVar[list] = []

    def do_GET(self):
        type(self).seen.append((self.path, self.headers.get("Authorization"), self.headers.get("Accept")))
        status, body, link = self.pages.get(self.path, (404, [], None))
        self.send_response(status)
        if link:
            self.send_header("Link", link)
        if status in (301, 302, 307, 308):
            self.send_header("Location", type(self).location)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, *a):
        pass


class GithubTest(unittest.TestCase):
    def setUp(self):
        self.repo = base_repo(tier={"mode": "enforce"})
        change(self.repo, {"a.py": "1\n"})
        self.head = git(self.repo, "rev-parse", "HEAD")
        fd, self.event = tempfile.mkstemp(suffix=".json")
        with os.fdopen(fd, "w") as f:
            json.dump({"pull_request": {"number": 7, "head": {"sha": self.head}}}, f)

    def env(self, url, **extra):
        return {"GITHUB_EVENT_PATH": self.event, "GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "sekrit-token",
                "GITHUB_API_URL": url, **extra}

    def test_refused_connection_is_not_counted(self):
        p = run(self.repo, "--github", env=self.env("http://127.0.0.1:9"))
        self.assertEqual(line(p.stdout, "approvals"), "approvals: not counted (URLError)")
        self.assertEqual(p.returncode, 1)
        self.assertNotIn("sekrit", p.stdout + p.stderr)

    def test_missing_environment_is_not_counted(self):
        env = self.env("http://127.0.0.1:9")
        del env["GITHUB_TOKEN"]
        p = run(self.repo, "--github", env=env)
        self.assertEqual(line(p.stdout, "approvals"), "approvals: not counted (no GITHUB_TOKEN)")

    def test_event_head_other_than_head_ref_is_not_counted(self):
        p = run(self.repo, "--github", "--head-ref", "main", env=self.env("http://127.0.0.1:9"))
        self.assertEqual(line(p.stdout, "approvals"), "approvals: not counted (event head is not the head ref)")

    def _serve(self, pages):
        _Handler.pages, _Handler.seen = pages, []
        server = HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"

    def test_pages_are_followed_with_token(self):
        first = "/repos/o/r/pulls/7/reviews?per_page=100"
        url = self._serve({})
        _Handler.pages.update({
            first: (200, [review("ann", "APPROVED", self.head, 1, "2026-01-01T00:00:00Z")],
                    f'<{url}/p2>; rel="next", <{url}/p2>; rel="last"'),
            "/p2": (200, [review("bob", "APPROVED", self.head, 2, "2026-01-01T00:00:00Z")], None),
        })
        p = run(self.repo, "--github", env=self.env(url))
        self.assertEqual(line(p.stdout, "approvals"), f"approvals: 2 of 1 on {self.head[:12]}")
        self.assertEqual(p.returncode, 0)
        self.assertEqual([s[0] for s in _Handler.seen], [first, "/p2"])
        self.assertEqual(_Handler.seen[0][1:], ("Bearer sekrit-token", "application/vnd.github+json"))

    def test_http_error_names_status(self):
        url = self._serve({})
        p = run(self.repo, "--github", env=self.env(url))
        self.assertEqual(line(p.stdout, "approvals"), "approvals: not counted (HTTP 404)")

    def test_next_page_on_another_host_is_not_followed(self):
        url = self._serve({})
        _Handler.pages["/repos/o/r/pulls/7/reviews?per_page=100"] = (
            200, [], '<http://127.0.0.1:9/steal>; rel="next"')
        p = run(self.repo, "--github", env=self.env(url))
        self.assertEqual(line(p.stdout, "approvals"), "approvals: not counted (next page off the API URL)")

    def test_redirect_is_not_followed_so_the_token_stays(self):
        other = self._serve_other()
        url = self._serve({})
        _Handler.pages["/repos/o/r/pulls/7/reviews?per_page=100"] = (302, [], None)
        _Handler.location = f"{other}/steal"
        p = run(self.repo, "--github", env=self.env(url))
        self.assertEqual(line(p.stdout, "approvals"), "approvals: not counted (HTTP 302)")
        self.assertEqual(_Other.seen, [])

    def _serve_other(self):
        _Other.seen = []
        server = HTTPServer(("127.0.0.1", 0), _Other)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}"


class _Other(BaseHTTPRequestHandler):
    seen: ClassVar[list] = []

    def do_GET(self):
        type(self).seen.append(self.headers.get("Authorization"))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"[]")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    unittest.main()
