"""The API adapter's templates: the call.py driver against a local server, and the map and skill skeletons."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

from slopdr.adapters import ADAPTERS_ROOT, load_component_adapters
from slopdr.maps import parse_map
from tests.helpers import make_repo

API = ADAPTERS_ROOT / "components" / "api"
DRIVER = API / "templates" / "call.py"
SKILL = Path(".claude/skills/verify-pets")


class Handler(BaseHTTPRequestHandler):
    seen: ClassVar[list] = []

    def log_message(self, *args):
        pass

    def _send(self, status: int, body: bytes, headers: dict):
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        Handler.seen.append((self.command, self.path, dict(self.headers)))
        if self.path.startswith("/old"):
            return self._send(302, b"", {"Location": "/pets/1"})
        if self.path.startswith("/missing"):
            return self._send(404, b'{"error": "no such pet"}', {"Content-Type": "application/json"})
        body = {"id": 7, "name": "Rex", "tags": ["good", 3], "owners": {"ann@example.com": True}}
        self._send(200, json.dumps(body).encode(), {"Content-Type": "application/json", "X-Trace": "abc123"})

    def do_POST(self):
        length = int(self.headers["Content-Length"])
        Handler.seen.append((self.command, self.path, json.loads(self.rfile.read(length))))
        self._send(201, b"created Rex", {"Content-Type": "text/plain"})


class DriverTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def repo(self, sensitive=None, base=None) -> Path:
        component = {"name": "pets", "kind": "api"} | ({} if sensitive is None else {"sensitive": sensitive})
        repo = make_repo({".slop-dr/config.json": json.dumps({"components": [component]})}, git=False)
        (repo / SKILL).mkdir(parents=True)
        shutil.copy(DRIVER, repo / SKILL / "call.py")
        (repo / SKILL / "call.config.json").write_text(json.dumps({"component": "pets", "baseUrl": base or self.base}))
        return repo

    def call(self, repo: Path, request: dict, *extra, env=None):
        (repo / "req.json").write_text(json.dumps(request))
        return subprocess.run([sys.executable, str(SKILL / "call.py"), "req.json", *extra], cwd=repo,
                              capture_output=True, text=True, timeout=30, env=env, check=False)

    def exchange(self, repo: Path, rid: str) -> dict:
        return json.loads((repo / ".slop-dr/evidence/pets/exchanges" / f"{rid}.json").read_text())

    def test_records_values_for_a_non_sensitive_component(self):
        repo = self.repo(sensitive=False)
        env = os.environ | {"PETS_TOKEN": "s3cret"}
        out = self.call(repo, {"id": "get-pet", "method": "get", "path": "/pets/{id}", "params": {"id": "7 x"},
                               "query": {"full": 1}, "headers": {"Authorization": "Bearer ${PETS_TOKEN}"},
                               "expect": 200}, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("pass GET /pets/{id} -> 200", out.stdout)
        self.assertEqual(Handler.seen[-1][:2], ("GET", "/pets/7%20x?full=1"))
        self.assertEqual(Handler.seen[-1][2]["Authorization"], "Bearer s3cret")
        got = self.exchange(repo, "get-pet")
        self.assertEqual((got["method"], got["path"], got["status"], got["sensitive"]), ("GET", "/pets/{id}", 200, False))
        self.assertEqual(got["query_names"], ["full"])
        self.assertEqual(got["request"]["header_names"], ["authorization"])
        self.assertIn("x-trace", got["response"]["header_names"])
        self.assertEqual(got["response"]["body"]["value"]["name"], "Rex")
        text = (repo / ".slop-dr/evidence/pets/exchanges/get-pet.json").read_text()
        self.assertNotIn("s3cret", text)
        self.assertNotIn("abc123", text)

    def test_sensitive_by_default_records_shape_only(self):
        repo = self.repo()
        out = self.call(repo, {"id": "get-pet", "method": "GET", "path": "/pets/7"})
        self.assertEqual(out.returncode, 0, out.stderr)
        got = self.exchange(repo, "get-pet")
        self.assertTrue(got["sensitive"])
        self.assertEqual(got["response"]["body"], {"kind": "json", "shape": {
            "$": "object", "$.id": "integer", "$.name": "string", "$.tags": "array",
            "$.tags[]": "integer|string", "$.owners": "object", "$.owners.*": "boolean"}})
        text = (repo / ".slop-dr/evidence/pets/exchanges/get-pet.json").read_text()
        for value in ("Rex", "good", "ann@example.com"):
            self.assertNotIn(value, text)

    def test_unreadable_config_counts_as_sensitive(self):
        repo = self.repo(sensitive=False)
        (repo / ".slop-dr/config.json").write_text("{")
        self.assertEqual(self.call(repo, {"id": "x", "method": "GET", "path": "/pets/7"}).returncode, 0)
        self.assertIn("shape", self.exchange(repo, "x")["response"]["body"])

    def test_sensitive_request_and_text_bodies_are_shapes(self):
        repo = self.repo(sensitive=True)
        out = self.call(repo, {"id": "add", "method": "POST", "path": "/pets", "body": {"name": "Rex"}, "expect": [200, 201]})
        self.assertEqual(out.returncode, 0, out.stderr)
        got = self.exchange(repo, "add")
        self.assertEqual(Handler.seen[-1], ("POST", "/pets", {"name": "Rex"}))
        self.assertEqual(got["request"]["body"], {"kind": "json", "shape": {"$": "object", "$.name": "string"}})
        self.assertEqual(got["request"]["header_names"], ["content-type"])
        self.assertEqual(got["response"]["body"], {"kind": "text", "bytes": 11})

    def test_unexpected_status_exits_1_and_still_records(self):
        repo = self.repo(sensitive=False)
        out = self.call(repo, {"id": "gone", "method": "GET", "path": "/missing", "expect": 200})
        self.assertEqual(out.returncode, 1)
        self.assertIn("-> 404 (expected 200)", out.stdout)
        self.assertEqual(self.exchange(repo, "gone")["response"]["body"]["value"], {"error": "no such pet"})

    def test_redirect_is_recorded_not_followed(self):
        repo = self.repo(sensitive=False)
        out = self.call(repo, {"id": "old", "method": "GET", "path": "/old", "expect": 302})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.exchange(repo, "old")["status"], 302)

    def test_evidence_outside_the_evidence_folder_is_refused(self):
        repo = self.repo()
        out = self.call(repo, {"id": "x", "method": "GET", "path": "/pets/7"}, "--evidence", "docs")
        self.assertEqual(out.returncode, 2)
        self.assertIn(".slop-dr/evidence", out.stderr)
        self.assertFalse((repo / "docs").exists())

    def test_evidence_dir_inside_the_folder(self):
        repo = self.repo()
        out = self.call(repo, {"id": "x", "method": "GET", "path": "/pets/7"}, "--evidence", ".slop-dr/evidence/br")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue((repo / ".slop-dr/evidence/br/pets/exchanges/x.json").is_file())

    def test_bad_requests_exit_2(self):
        repo = self.repo()
        env = {k: v for k, v in os.environ.items() if k != "NO_SUCH_TOKEN"}
        for request, message in [
            ({"method": "GET"}, '"path"'),
            ({"method": "GET", "path": "/pets/{id}"}, "{id}"),
            ({"id": "../x", "method": "GET", "path": "/p"}, '"id"'),
            ({"method": "GET", "path": "/p", "headers": {"A": "${NO_SUCH_TOKEN}"}}, "NO_SUCH_TOKEN"),
        ]:
            with self.subTest(request=request):
                out = self.call(repo, request, env=env)
                self.assertEqual(out.returncode, 2)
                self.assertIn(message, out.stderr)

    def test_no_server_exits_2_without_printing_the_path(self):
        with HTTPServer(("127.0.0.1", 0), Handler) as s:
            port = s.server_port
        repo = self.repo(base=f"http://127.0.0.1:{port}")
        out = self.call(repo, {"method": "GET", "path": "/pets/{id}", "params": {"id": "private-7"}})
        self.assertEqual(out.returncode, 2)
        self.assertIn("no response", out.stderr)
        self.assertNotIn("private-7", out.stderr)

    def test_help(self):
        out = subprocess.run([sys.executable, str(DRIVER), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(out.returncode, 0)
        self.assertIn("exchanges", out.stdout)

    def test_shape_merges_types_and_hides_value_keys(self):
        spec = importlib.util.spec_from_file_location("call", DRIVER)
        call = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(call)
        self.assertEqual(call.shape([{"a": 1}, {"a": None, "b c": "x"}, True]),
                         {"$": "array", "$[]": "boolean|object", "$[].a": "integer|null", "$[].*": "string"})

    def test_shape_hides_the_keys_of_a_map_keyed_by_data(self):
        spec = importlib.util.spec_from_file_location("call", DRIVER)
        call = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(call)
        users = {f"user{i}": {"id": i} for i in range(11)}
        self.assertEqual(call.shape({"users": users}),
                         {"$": "object", "$.users": "object", "$.users.*": "object", "$.users.*.id": "integer"})
        # Ten keys, or values of more than one type, read as a record: its keys stay.
        ten = {f"k{i}": i for i in range(10)}
        self.assertEqual(sorted(call.shape(ten)), ["$"] + sorted(f"$.k{i}" for i in range(10)))
        mixed = {**{f"k{i}": i for i in range(10)}, "name": "x"}
        self.assertIn("$.name", call.shape(mixed))


class TemplatesTest(unittest.TestCase):
    def test_operation_map_template_parses(self):
        headings = load_component_adapters()["api"].meta["map_headings"]
        text = (API / "templates" / "operation-map.md").read_text()
        unused = parse_map(text, "operation-map.md", headings)
        self.assertEqual(unused.errors, ())
        self.assertEqual(unused.unreachable, {})
        self.assertTrue(all(p.startswith("{{") for p in unused.paths), unused.paths)
        filled = text.replace("{{operation}}", "create-pet").replace(
            "unreachable: []", "unreachable:\n  - create-pet: needs_account")
        used = parse_map(filled, "operation-map.md", headings)
        self.assertEqual(used.errors, ())
        self.assertEqual(used.unreachable, {"create-pet": "needs_account"})

    def test_templates_use_double_brace_placeholders(self):
        for name in ("SKILL.md", "operation-map.md", "call.config.json"):
            with self.subTest(name=name):
                self.assertIn("{{component}}", (API / "templates" / name).read_text())
        self.assertEqual(set(json.loads((API / "templates" / "call.config.json").read_text())), {"component", "baseUrl"})

    def test_scaffold_assesses_wraps_and_declares_unreachable(self):
        text = " ".join((API / "scaffold.md").read_text().split())
        for needle in ["Change nothing", "Never edit, regenerate, or reformat", "commands.drift", "commands.doctor",
                       "verify.contract", "verify.snapshots", "record-sabotage", "git worktree", "What you could not do",
                       "templates/call.py", "templates/operation-map.md", "unreachable: []", "needs_backend",
                       "driver_limit", "out_of_scope", "other", "Keep the list current",
                       "the share of mapped behaviours that can be"]:
            self.assertIn(needle, text)
        for check in ["l3.api_contract_present", "l3.api_contract_drift", "l3.api_contract_tests",
                      "l3.api_contract_complete", "l3.api_stable", "l3.api_sabotage_caught"]:
            self.assertIn(check, text)

    def test_prove_records_declared_entries_and_keeps_bodies_in_the_evidence_folder(self):
        text = " ".join((API / "prove.md").read_text().split())
        self.assertIn("under `unreachable`", text)
        self.assertRegex(text, r"without (driving|attempting|trying to exercise|calling) it")
        for needle in ["unless this machine does have what it needs", "in the same change", "exercised.json",
                       "verify.py ci --component <component> --evidence <evidence dir>", "verify.py doctor",
                       "--evidence <evidence dir>", "Never quote a body", "**Result: not proven.**"]:
            self.assertIn(needle, text)

    def test_skill_template_has_the_proof_bar_and_names_the_driver(self):
        text = (API / "templates" / "SKILL.md").read_text()
        for needle in ["## Proof bar", "call.py", "verify.py doctor", "verify.py ci", "${NAME}", "unreachable"]:
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
