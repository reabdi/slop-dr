import json
import os
import shutil
import signal
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import unittest
from pathlib import Path

from slopdr.adapters import ADAPTERS_ROOT, load_component_adapters
from slopdr.config import load_config
from slopdr.maps import parse_map, skill_dir
from tests.helpers import fixture, make_repo

UI = ADAPTERS_ROOT / "components" / "ui"
DRIVER = UI / "templates" / "control.mjs"
SKILL = skill_dir({"name": "web"})


def files_of(repo: Path) -> list[str]:
    return sorted(p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file() and ".git" not in p.parts)


def checks(repo: Path, component: dict | None = None) -> dict[str, str]:
    adapter = load_component_adapters()["ui"]
    component = component or load_config(repo)["components"][0]
    return {c.id: c.result for c in adapter.module.checks(repo, files_of(repo), component, "")}


def headings() -> list[str]:
    return load_component_adapters()["ui"].meta["map_headings"]


def node(*args, cwd=None):
    return subprocess.run(["node", *map(str, args)], cwd=cwd, capture_output=True, text=True, timeout=60)


class UiChecksTest(unittest.TestCase):
    def test_ui_checks_on_fixture(self):
        got = checks(fixture("ui_repo", git=False))
        self.assertEqual(got, {"l3.ui_driver_present": "pass", "l3.ui_proof_bar": "pass", "l3.ui_verify_command": "pass",
                               "l3.ui_verify_e2e": "fail"})  # the fixture's verify command is a stand-in

    def test_no_driver_fails(self):
        repo = fixture("ui_repo", git=False)
        (repo / SKILL / "control.mjs").unlink()
        self.assertEqual(checks(repo)["l3.ui_driver_present"], "fail")

    def test_no_proof_bar_fails(self):
        repo = fixture("ui_repo", git=False)
        path = repo / SKILL / "SKILL.md"
        path.write_text(path.read_text().replace("## Proof bar", "## Evidence"))
        self.assertEqual(checks(repo)["l3.ui_proof_bar"], "fail")

    def test_no_verify_command_fails(self):
        repo = fixture("ui_repo", git=False)
        component = load_config(repo)["components"][0]
        component["commands"] = {"doctor": "true"}
        self.assertEqual(checks(repo, component)["l3.ui_verify_command"], "fail")

    def test_verify_command_remedy(self):
        repo = fixture("ui_repo", git=False)
        component = load_config(repo)["components"][0]
        component["commands"] = {}
        adapter = load_component_adapters()["ui"]
        got = {c.id: c.remedy for c in adapter.module.checks(repo, files_of(repo), component, "")}
        self.assertEqual(got["l3.ui_verify_command"],
                         "Set commands.verify to the existing end-to-end suite's command, or to a deterministic "
                         "check the team agrees on, with /slop-dr:verify-init.")

    def test_feature_map_template_is_wellformed(self):
        text = (UI / "templates" / "feature-map.md").read_text()
        self.assertEqual(parse_map(text, "feature-map.md", headings()).errors, ())

    def test_templates_use_double_brace_placeholders(self):
        for name in ("SKILL.md", "feature-map.md"):
            with self.subTest(name=name):
                self.assertIn("{{", (UI / "templates" / name).read_text())
        m = parse_map((UI / "templates" / "feature-map.md").read_text(), "feature-map.md", headings())
        self.assertEqual(m.paths, ("{{component root}}/src/{{area}}/**",))

    def test_fixture_skill_has_no_placeholders(self):
        skill = Path(__file__).parent / "fixtures" / "ui_repo" / SKILL
        for name in ("SKILL.md", "references/panel.md"):
            with self.subTest(name=name):
                self.assertNotIn("{{", (skill / name).read_text())

    def test_fixture_map_is_wellformed(self):
        path = Path(__file__).parent / "fixtures" / "ui_repo" / SKILL / "references" / "panel.md"
        m = parse_map(path.read_text(), "panel.md", headings())
        self.assertEqual(m.errors, ())
        self.assertEqual(m.paths, ("web/src/panel/**",))
        self.assertEqual(m.entries, ("reveal-message",))

    def test_fixture_driver_matches_template(self):
        fixture_driver = Path(__file__).parent / "fixtures" / "ui_repo" / SKILL / "control.mjs"
        self.assertEqual(fixture_driver.read_bytes(), DRIVER.read_bytes())

    def test_scaffold_mentions_required_points(self):
        text = (UI / "scaffold.md").read_text()
        for needle in ["commands.verify", "playwright", "doctor", "Proof bar"]:
            self.assertIn(needle, text)


@unittest.skipUnless(shutil.which("node"), "node not installed")
class DriverTest(unittest.TestCase):
    def test_driver_parses_and_prints_help(self):
        self.assertEqual(node("--check", DRIVER).returncode, 0)
        out = node(DRIVER, "--help")
        self.assertEqual(out.returncode, 0, out.stderr)
        for word in ["launch", "doctor", "snapshot", "screenshot"]:
            self.assertIn(word, out.stdout)

    def test_driver_without_browser_exits_2(self):
        repo = make_repo({}, git=False)
        out = node(DRIVER, "snapshot", cwd=repo)
        self.assertEqual(out.returncode, 2)
        self.assertIn("run launch first", out.stderr)

    def test_screenshot_refuses_outside_evidence(self):
        repo = make_repo({".slop-dr/evidence/.driver.json": json.dumps({"endpoint": "http://127.0.0.1:1", "pid": 1})},
                         git=False)
        out = node(DRIVER, "screenshot", "/tmp/x.png", cwd=repo)
        self.assertEqual(out.returncode, 2)
        self.assertIn(".slop-dr/evidence", out.stderr)


    def test_doctor_resolves_relative_base_to_file_url(self):
        repo = make_repo({"web/index.html": "<!doctype html><title>t</title>\n"}, git=False)
        skill = repo / SKILL
        skill.mkdir(parents=True)
        shutil.copy(DRIVER, skill / "control.mjs")
        (skill / "control.config.json").write_text(json.dumps({"baseUrl": "web/index.html", "port": free_port()}))
        out = node(skill / "control.mjs", "doctor", cwd=repo)
        self.assertEqual(out.returncode, 1, out.stderr)
        self.assertRegex(out.stdout, r"baseUrl: file://\S*web/index\.html responds \(file exists\)")
        self.assertIn("browser: not reachable", out.stdout)
        self.assertIn("\nfreshness: fresh (the page is read from disk)\n", out.stdout)

    def freshness_line(self, repo: Path):
        out = node(repo / SKILL / "control.mjs", "doctor", cwd=repo)
        lines = [line for line in out.stdout.splitlines() if line.startswith("freshness: ")]
        self.assertEqual(len(lines), 1, out.stdout + out.stderr)
        return lines[0], out

    def stamp_repo(self, stamp_age: float | None, source_ages: dict[str, float]) -> Path:
        """A repo whose stamp and source files have mtimes the given number of seconds in the past."""
        repo = self.driver_repo(freshness={"mode": "stamp", "file": "web/dist/index.html", "sources": ["web/src"]})
        now = __import__("time").time()
        files = dict(source_ages, **({"web/dist/index.html": stamp_age} if stamp_age is not None else {}))
        for rel, age in files.items():
            path = repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n")
            os.utime(path, (now - age, now - age))
        return repo

    def test_doctor_freshness_not_checked_for_a_server_without_config(self):
        line, _ = self.freshness_line(self.driver_repo())
        self.assertEqual(line, "freshness: not checked; restart the app, or confirm it rebuilt, after the last "
                               "source change")

    def test_doctor_freshness_watch_is_declared(self):
        line, _ = self.freshness_line(self.driver_repo(freshness={"mode": "watch"}))
        self.assertEqual(line, "freshness: not checked (declared: the app rebuilds on change)")

    def test_doctor_freshness_stamp_fresh(self):
        repo = self.stamp_repo(10, {"web/src/a.ts": 100, "web/src/deep/b.ts": 50,
                                    # skipped: dependencies, dot-directories
                                    "web/src/node_modules/x.js": 1, "web/src/.cache/y": 1})
        line, _ = self.freshness_line(repo)
        self.assertEqual(line, "freshness: fresh (web/dist/index.html is newer than every source file)")

    def test_doctor_freshness_stamp_ignores_the_stamp_inside_sources(self):
        repo = self.driver_repo(freshness={"mode": "stamp", "file": "web/.started", "sources": ["web"]})
        (repo / "web").mkdir()
        (repo / "web" / "a.ts").write_text("x\n")
        os.utime(repo / "web" / "a.ts", (1, 1))
        (repo / "web" / ".started").write_text("")
        line, _ = self.freshness_line(repo)
        self.assertTrue(line.startswith("freshness: fresh"), line)

    def test_doctor_freshness_stamp_stale_exits_1_without_file_names(self):
        repo = self.stamp_repo(100, {"web/src/a.ts": 200, "web/src/secret-plan.ts": 10, "web/src/deep/b.ts": 5})
        line, out = self.freshness_line(repo)
        self.assertEqual(line, "freshness: STALE (2 source files changed after web/dist/index.html); "
                               "rebuild or restart the app")
        self.assertEqual(out.returncode, 1)
        self.assertNotIn("secret-plan", out.stdout + out.stderr)

    def test_doctor_freshness_stamp_missing_file_is_stale(self):
        line, out = self.freshness_line(self.stamp_repo(None, {"web/src/a.ts": 10}))
        self.assertEqual(line, "freshness: STALE (web/dist/index.html does not exist); rebuild or restart the app")
        self.assertEqual(out.returncode, 1)

    def test_doctor_freshness_stamp_overrides_file_base(self):
        repo = self.stamp_repo(100, {"web/src/a.ts": 10})
        cfg_path = repo / SKILL / "control.config.json"
        cfg_path.write_text(json.dumps({**json.loads(cfg_path.read_text()), "baseUrl": "web/dist/index.html"}))
        line, _ = self.freshness_line(repo)
        self.assertTrue(line.startswith("freshness: STALE"), line)

    def test_invalid_freshness_is_a_usage_error_naming_the_key(self):
        cases = [
            ("watch", "freshness"),
            ({"mode": "poll"}, "freshness.mode"),
            ({"mode": "watch", "file": "x"}, "freshness.file"),
            ({"mode": "stamp", "sources": ["web"]}, "freshness.file"),
            ({"mode": "stamp", "file": "", "sources": ["web"]}, "freshness.file"),
            ({"mode": "stamp", "file": "x"}, "freshness.sources"),
            ({"mode": "stamp", "file": "x", "sources": []}, "freshness.sources"),
            ({"mode": "stamp", "file": "x", "sources": ["web", 3]}, "freshness.sources"),
            ({"mode": "stamp", "file": "x", "sources": ["web"], "extra": 1}, "freshness.extra"),
        ]
        for bad, key in cases:
            with self.subTest(bad=bad):
                repo = self.driver_repo(freshness=bad)
                out = node(repo / SKILL / "control.mjs", "doctor", cwd=repo)
                self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
                self.assertIn(f'"{key}"', out.stderr)

    def driver_repo(self, **cfg) -> Path:
        repo = make_repo({}, git=False)
        skill = repo / SKILL
        skill.mkdir(parents=True)
        shutil.copy(DRIVER, skill / "control.mjs")
        (skill / "control.config.json").write_text(json.dumps({"baseUrl": "http://127.0.0.1:1/", "port": free_port(),
                                                               **cfg}))
        return repo

    def fake_playwright(self, repo: Path, chromium_js: str) -> None:
        pkg = repo / "client-web"
        (pkg / "node_modules" / "playwright").mkdir(parents=True)
        (pkg / "package.json").write_text('{"name": "x"}\n')
        (pkg / "node_modules" / "playwright" / "index.js").write_text(f"module.exports = {{ chromium: {chromium_js} }};\n")

    def test_launch_finds_playwright_from_sub_package(self):
        repo = self.driver_repo(playwrightFrom="client-web")
        self.fake_playwright(repo, '{ executablePath: () => "/nonexistent/chromium" }')
        out = node(repo / SKILL / "control.mjs", "launch", cwd=repo)
        self.assertNotIn("playwright is not installed", out.stderr)
        self.assertIn("Chromium is not installed", out.stderr)

    def test_launch_names_expected_browser_path_when_missing(self):
        repo = self.driver_repo(playwrightFrom="client-web")
        self.fake_playwright(repo, '{ executablePath: () => "/nonexistent/chromium-1234/chrome" }')
        out = node(repo / SKILL / "control.mjs", "launch", cwd=repo)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        self.assertEqual(len(out.stderr.strip().splitlines()), 1, out.stderr)
        for needle in ["/nonexistent/chromium-1234/chrome", "npx playwright install chromium"]:
            self.assertIn(needle, out.stderr)

    def test_command_that_cannot_connect_fails_fast_naming_the_remedy(self):
        # A browser endpoint that answers /json/version but cannot be driven, as a wedged browser does.
        class Version(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass
        server = HTTPServer(("127.0.0.1", 0), Version)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        endpoint = f"http://127.0.0.1:{server.server_address[1]}"
        repo = self.driver_repo(playwrightFrom="client-web")
        self.fake_playwright(repo, '{ connectOverCDP: async (ep, opts) => { throw new Error(`timeout ${opts.timeout}ms\\nlog`); } }')
        state = repo / ".slop-dr" / "evidence" / ".driver.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"endpoint": endpoint, "pid": os.getpid()}))
        for cmd in (["snapshot"], ["doctor"]):
            with self.subTest(cmd=cmd):
                out = node(repo / SKILL / "control.mjs", *cmd, cwd=repo)
                self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
                text = out.stderr if cmd == ["snapshot"] else out.stdout
                self.assertIn("timeout 10000ms", text)
                self.assertIn("run `control close`, then `control launch`", text)
                if cmd == ["snapshot"]:
                    self.assertEqual(len(out.stderr.strip().splitlines()), 1, out.stderr)

    def test_missing_playwright_names_places_looked(self):
        repo = self.driver_repo(playwrightFrom="client-web")
        out = node(repo / SKILL / "control.mjs", "launch", cwd=repo)
        self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
        for needle in ["not installed", str(repo / "client-web" / "node_modules"), "npm install --save-dev playwright",
                       "npx playwright install chromium"]:
            self.assertIn(needle, out.stderr)

    def test_launch_timeout_must_be_a_positive_integer(self):
        for bad in ("30000", 0, -1, 1.5):
            with self.subTest(bad=bad):
                out = node(self.driver_repo(launchTimeoutMs=bad) / SKILL / "control.mjs", "launch")
                self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
                self.assertIn("launchTimeoutMs", out.stderr)

    @unittest.skipIf(os.name == "nt", "starts a fake browser through a shebang script and kills it with killpg")
    def test_browser_that_never_answers_names_the_sandbox_before_reinstall(self):
        repo = self.driver_repo(playwrightFrom="client-web", launchTimeoutMs=500)
        self.fake_playwright(repo, f'{{ executablePath: () => {json.dumps(shutil.which("true"))} }}')
        out = node(repo / SKILL / "control.mjs", "launch", cwd=repo)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("sandbox", out.stderr)
        self.assertLess(out.stderr.index("sandbox"), out.stderr.index("npx playwright install chromium"))

    @unittest.skipIf(os.name == "nt", "starts a fake browser through a shebang script and kills it with killpg")
    def test_launch_connects_with_the_launch_timeout(self):
        # A fake browser that answers /json/version on the debugging port; connecting then fails, naming its timeout.
        fake = make_repo({"chrome.mjs": (
            "#!/usr/bin/env node\nimport http from 'node:http';\n"
            "const port = process.argv.find((a) => a.startsWith('--remote-debugging-port=')).split('=')[1];\n"
            "http.createServer((q, r) => r.end('{}')).listen(Number(port), '127.0.0.1');\n")}, git=False) / "chrome.mjs"
        fake.chmod(0o755)
        for cfg, want in (({}, "timeout 60000ms"), ({"launchTimeoutMs": 45000}, "timeout 45000ms")):
            with self.subTest(cfg=cfg):
                repo = self.driver_repo(playwrightFrom="client-web", **cfg)
                self.fake_playwright(repo, f'{{ executablePath: () => {json.dumps(str(fake))}, connectOverCDP: async (ep, opts) => '
                                           '{ throw new Error(`timeout ${opts.timeout}ms`); } }')
                out = node(repo / SKILL / "control.mjs", "launch", cwd=repo)
                state = repo / ".slop-dr" / "evidence" / ".driver.json"
                if state.exists():
                    try:
                        os.killpg(json.loads(state.read_text())["pid"], signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
                self.assertIn(want, out.stderr)

    def test_chromium_args_must_be_list_of_strings(self):
        for bad in ("--flag", [1], {"a": "b"}):
            with self.subTest(bad=bad):
                out = node(self.driver_repo(chromiumArgs=bad) / SKILL / "control.mjs", "launch")
                self.assertEqual(out.returncode, 2, out.stdout + out.stderr)
                self.assertIn("chromiumArgs", out.stderr)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@unittest.skipUnless(os.environ.get("SLOPDR_PLAYWRIGHT_DIR"),
                     "set SLOPDR_PLAYWRIGHT_DIR to a directory with node_modules/playwright")
class DriverEndToEndTest(unittest.TestCase):
    def test_driver_end_to_end(self):
        repo = fixture("ui_repo", git=False)
        (repo / "node_modules").symlink_to(Path(os.environ["SLOPDR_PLAYWRIGHT_DIR"]) / "node_modules")
        driver = repo / SKILL / "control.mjs"
        cfg = {"baseUrl": "web/index.html", "port": free_port()}
        (repo / SKILL / "control.config.json").write_text(json.dumps(cfg))
        state = repo / ".slop-dr" / "evidence" / ".driver.json"

        def run(*args):
            out = node(driver, *args, cwd=repo)
            print(f"$ control {' '.join(args)} -> {out.returncode}\n{out.stdout}{out.stderr}", end="")
            return out

        def kill_browser():
            # Always runs, even after a failed assertion, so no Chromium is left behind.
            if not state.exists():
                return
            pid = json.loads(state.read_text())["pid"]
            run("close")
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        self.addCleanup(kill_browser)

        self.assertEqual(run("launch").returncode, 0)
        self.assertTrue(state.exists())
        self.assertEqual(run("doctor").returncode, 0)
        out = run("open", "/")
        self.assertEqual(out.returncode, 0)
        self.assertEqual(out.stdout.strip(), (repo / "web" / "index.html").resolve().as_uri())
        self.assertEqual(run("click", '[data-testid="reveal"]').returncode, 0)
        self.assertEqual(run("wait-settle").returncode, 0)
        out = run("eval", 'document.querySelector("[data-testid=message]").hidden ? null : '
                          'document.querySelector("[data-testid=message]").textContent')
        self.assertEqual(out.returncode, 0)
        self.assertEqual(json.loads(out.stdout), "The lantern is lit.")
        self.assertIn("button", run("snapshot").stdout)
        self.assertEqual(run("screenshot", ".slop-dr/evidence/t.png").returncode, 0)
        shot = repo / ".slop-dr" / "evidence" / "t.png"
        self.assertTrue(shot.exists() and shot.stat().st_size > 0)
        self.assertEqual(run("close").returncode, 0)
        self.assertFalse(state.exists())

    def test_launch_against_a_server_that_is_not_up_leaves_the_browser_usable(self):
        repo = fixture("ui_repo", git=False)
        (repo / "node_modules").symlink_to(Path(os.environ["SLOPDR_PLAYWRIGHT_DIR"]) / "node_modules")
        driver = repo / SKILL / "control.mjs"
        app_port = free_port()
        (repo / SKILL / "control.config.json").write_text(
            json.dumps({"baseUrl": f"http://127.0.0.1:{app_port}/", "port": free_port()}))
        state = repo / ".slop-dr" / "evidence" / ".driver.json"

        def kill_browser():
            if state.exists():
                pid = json.loads(state.read_text())["pid"]
                node(driver, "close", cwd=repo)
                try:
                    os.killpg(pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
        self.addCleanup(kill_browser)

        out = node(driver, "launch", cwd=repo)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertEqual(len(out.stderr.strip().splitlines()), 1, out.stderr)
        self.assertIn("did not load", out.stderr)
        self.assertIn("control open /", out.stderr)
        self.assertTrue(state.exists())
        out = node(driver, "doctor", cwd=repo)
        self.assertEqual(out.returncode, 1)
        self.assertIn("browser: reachable", out.stdout)
        self.assertIn("does not respond", out.stdout)

        app = subprocess.Popen(["python3", "-m", "http.server", str(app_port), "--bind", "127.0.0.1",
                                "--directory", str(repo / "web")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(app.wait)
        self.addCleanup(app.kill)
        for _ in range(50):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", app_port)) == 0:
                    break
            subprocess.run(["sleep", "0.1"])
        out = node(driver, "open", "/", cwd=repo)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertEqual(out.stdout.strip(), f"http://127.0.0.1:{app_port}/")
        self.assertEqual(node(driver, "doctor", cwd=repo).returncode, 0)


if __name__ == "__main__":
    unittest.main()
