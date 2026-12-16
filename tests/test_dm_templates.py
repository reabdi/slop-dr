"""The data-model adapter's templates: every stack entry loads and reaches a database only through the scratch
wrapper, the wrapper cleans up and refuses remote servers, and a repo set up from the templates passes the checks
they are meant to close."""
import importlib
import json
import os
import subprocess
import sys
import unittest
import unittest.mock

from slopdr.adapters import ADAPTERS_ROOT, load_component_adapters
from slopdr.check import list_files
from slopdr.config import load_config
from slopdr.maps import parse_map
from tests.helpers import make_repo

DM = ADAPTERS_ROOT / "components" / "data-model"
TEMPLATES = DM / "templates"
STACKS = ("django", "alembic", "prisma", "flask-migrate")
IDS = ("l3.dm_schema_found", "l3.dm_drift", "l3.dm_migrations_apply", "l3.dm_property_tests",
       "l3.dm_compat_fixtures", "l3.dm_stable", "l3.dm_sabotage_caught")


def scratch(*args, env=None):
    return subprocess.run([sys.executable, str(TEMPLATES / "scratch_db.py"), *args], capture_output=True, text=True,
                          env={**os.environ, **(env or {})}, check=False)


class DmTemplatesTest(unittest.TestCase):
    def test_each_stack_entry_loads_and_migrates_only_through_the_wrapper(self):
        for stack in STACKS:
            with self.subTest(stack=stack):
                component = json.loads((TEMPLATES / "stacks" / f"{stack}.json").read_text())
                repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [component]})},
                                 git=False)
                comp = load_config(repo)["components"][0]
                self.assertEqual(comp["kind"], "data-model")
                self.assertIn("scratch_db.py", comp["commands"]["migrate"])
                self.assertTrue(comp["commands"]["drift"])
                self.assertTrue(comp["verify"]["compat_dir"])

    def test_a_repo_set_up_from_the_templates_passes_the_dm_checks(self):
        component = json.loads((TEMPLATES / "stacks" / "django.json").read_text())
        compat = component["verify"]["compat_dir"]
        files = {
            ".slop-dr/config.json": json.dumps({"version": 1, "components": [component]}),
            "store/migrations/0001_initial.py": "from django.db import migrations\n",
            "store/tests/test_order_roundtrip.py": (TEMPLATES / "property" / "test_order_roundtrip.py").read_text(),
            "store/tests/test_compat_fixtures.py": (TEMPLATES / "compat" / "test_compat_fixtures.py").read_text(),
            f"{compat}/orders-v1.json": (TEMPLATES / "compat" / "orders-v1.json").read_text(),
        }
        repo = make_repo(files)
        comp = load_config(repo)["components"][0]
        checks = {c.id: c.result for c in
                  load_component_adapters()["data-model"].module.checks(repo, list_files(repo), comp, "")}
        for cid in IDS[:5]:
            with self.subTest(check=cid):
                self.assertEqual(checks[cid], "pass")

    def test_prisma_entry_covers_the_datasource_and_names_no_fixed_schema_path(self):
        component = json.loads((TEMPLATES / "stacks" / "prisma.json").read_text())
        text = json.dumps(component)
        self.assertNotIn("prisma/", text)
        for key in ("migrate", "drift"):
            self.assertIn("--prisma-schema <schema>", component["commands"][key])
        self.assertIn("<schema>", (DM / "scaffold.md").read_text())

    def test_flask_migrate_entry_names_the_apps_url_variable(self):
        component = json.loads((TEMPLATES / "stacks" / "flask-migrate.json").read_text())
        for key in ("migrate", "drift"):
            self.assertIn("--url-var <URL variable> --", component["commands"][key])

    def test_scaffold_runs_the_canary_before_registering_a_wrapped_command(self):
        text = (DM / "scaffold.md").read_text()
        self.assertIn("--canary", text)
        self.assertIn("could not do", text)
        self.assertIn("Flask-Migrate", text)

    def test_the_fast_check_template_is_a_property_test(self):
        from slopdr import assets
        path = "test/order.property.test.ts"
        repo = make_repo({path: (TEMPLATES / "property" / "order.property.test.ts").read_text()})
        self.assertEqual(assets.scan(repo, [path], "property_tests"), [path])

    def test_compat_fixture_has_the_documented_keys(self):
        fixture = json.loads((TEMPLATES / "compat" / "orders-v1.json").read_text())
        self.assertEqual(set(fixture), {"shape", "stored", "loads_as"})

    def test_scratch_settings_compiles_once_filled(self):
        text = (TEMPLATES / "stacks" / "scratch_settings.py").read_text()
        self.assertIn("{{settings module}}", text)
        compile(text.replace("{{settings module}}", "mysite.settings"), "scratch_settings.py", "exec")

    def test_scratch_settings_points_every_alias_at_the_scratch_db(self):
        remote = {"ENGINE": "django.db.backends.postgresql", "NAME": "app", "HOST": "db.example.com"}
        text = (TEMPLATES / "stacks" / "scratch_settings.py").read_text().replace("{{settings module}}",
                                                                                 "fakeproj_settings")
        repo = make_repo({"fakeproj_settings.py": f"DEBUG = True\nDATABASES = {{'default': {remote!r}, "
                                                  f"'replica': {remote!r}}}\n",
                          "fakeproj_scratch.py": text}, git=False)
        env = {"SCRATCH_DB_ENGINE": "sqlite", "SCRATCH_DB_NAME": "/tmp/scratch.sqlite3"}
        sys.path.insert(0, str(repo))
        try:
            with unittest.mock.patch.dict(os.environ, env):
                ns = vars(importlib.import_module("fakeproj_scratch"))
        finally:
            sys.path.remove(str(repo))
            for name in ("fakeproj_settings", "fakeproj_scratch"):
                sys.modules.pop(name, None)
        self.assertTrue(ns["DEBUG"])
        self.assertEqual(set(ns["DATABASES"]), {"default", "replica"})
        for alias, db in ns["DATABASES"].items():
            with self.subTest(alias=alias):
                self.assertEqual((db["ENGINE"], db["NAME"], db["HOST"]),
                                 ("django.db.backends.sqlite3", "/tmp/scratch.sqlite3", ""))

    def test_django_drift_runs_through_the_wrapper_with_scratch_settings(self):
        drift = json.loads((TEMPLATES / "stacks" / "django.json").read_text())["commands"]["drift"]
        self.assertIn("scratch_db.py --", drift)
        self.assertIn("makemigrations --check --dry-run --settings=scratch_settings", drift)
        self.assertNotIn("writes nothing and needs no database", (DM / "scaffold.md").read_text())

    def test_scratch_db_sqlite_hands_over_a_url_and_removes_it(self):
        code = ("import os, sys; p = os.environ['SCRATCH_DB_NAME']; open(p, 'w').close(); "
                "print(os.environ['MY_URL'] == 'sqlite:///' + p, p); sys.exit(3)")
        r = scratch("--url-var", "MY_URL", "--", sys.executable, "-c", code)
        self.assertEqual(r.returncode, 3)
        ok, path = r.stdout.split()
        self.assertEqual(ok, "True")
        self.assertFalse(os.path.exists(path))

    def test_scratch_db_sets_every_url_var(self):
        code = "import os; print(os.environ['A'] == os.environ['B'] == os.environ['C'] != 'real')"
        r = scratch("--url-var", "A", "--url-var", "B", "--url-var", "C", "--", sys.executable, "-c", code,
                    env={"A": "real", "B": "real", "C": "real"})
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "True"), r.stderr)

    def test_scratch_db_sets_every_datasource_var_of_a_prisma_schema(self):
        schema = make_repo({"schema.prisma": (
            'generator client {\n  provider = "prisma-client-js"\n}\n\n'
            'datasource db {\n  provider = "postgresql"\n  // url = env("COMMENTED")\n'
            '  url = env("NEXT_PRIVATE_DATABASE_URL")\n  directUrl = env( "NEXT_PRIVATE_DIRECT_DATABASE_URL" )\n'
            '  shadowDatabaseUrl = env("SHADOW") // shadow\n}\n')}, git=False) / "schema.prisma"
        names = ["NEXT_PRIVATE_DATABASE_URL", "NEXT_PRIVATE_DIRECT_DATABASE_URL", "SHADOW", "EXTRA"]
        code = ("import os; u = 'sqlite:///' + os.environ['SCRATCH_DB_NAME']; "
                f"print(all(os.environ[n] == u for n in {names!r}), 'COMMENTED' in os.environ)")
        r = scratch("--prisma-schema", str(schema), "--url-var", "EXTRA", "--", sys.executable, "-c", code,
                    env={n: "postgresql://real.example.com/app" for n in names})
        self.assertEqual((r.returncode, r.stdout.split()), (0, ["True", "False"]), r.stderr)

    def test_scratch_db_refuses_a_prisma_schema_it_cannot_cover(self):
        bodies = {"literal": 'datasource db {\n  provider = "postgresql"\n  url = env("DATABASE_URL")\n'
                             '  directUrl = "postgresql://u:p@prod.example.com/app"\n}\n',
                  "nodatasource": 'generator client {\n  provider = "prisma-client-js"\n}\n',
                  "nourl": 'datasource db {\n  provider = "postgresql"\n}\n'}
        repo = make_repo({f"{k}.prisma": v for k, v in bodies.items()}, git=False)
        marker = repo / "ran"
        for path in [*(repo / f"{k}.prisma" for k in bodies), repo / "missing.prisma"]:
            with self.subTest(schema=path.name):
                r = scratch("--prisma-schema", str(path), "--", sys.executable, "-c",
                            f"open({str(marker)!r}, 'w').close()")
                self.assertEqual(r.returncode, 2)
                self.assertIn("scratch_db:", r.stderr)
                self.assertFalse(marker.exists())

    def test_scratch_db_refuses_a_server_off_this_machine(self):
        for url in ("postgresql://u:p@db.example.com:5432/postgres", "", "mysql://localhost/x"):
            with self.subTest(url=url):
                r = scratch("--engine", "postgres", "--", "true", env={"SLOPDR_SCRATCH_PG": url})
                self.assertEqual(r.returncode, 2)

    def test_scratch_db_reports_a_missing_command_as_an_error(self):
        self.assertEqual(scratch("--", "slopdr-no-such-command").returncode, 127)

    def test_canary_passes_a_command_that_reads_the_url_and_fails_on_a_bad_one(self):
        code = ("import os, sqlite3; u = os.environ['DATABASE_URL']; "
                "sqlite3.connect(u.removeprefix('sqlite:///')).execute('create table t (x)')")
        r = scratch("--canary", "--", sys.executable, "-c", code)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("reads", r.stderr)

    def test_canary_refuses_a_command_that_ignores_the_url(self):
        r = scratch("--canary", "--", sys.executable, "-c", "pass")
        self.assertEqual(r.returncode, 3)
        self.assertIn("does not read", r.stderr)

    def test_canary_does_not_count_an_unrelated_failure_as_proof(self):
        # a broken import fails too; only output showing the canary database proves the variable was read
        r = scratch("--canary", "--", sys.executable, "-c", "import slopdr_no_such_module")
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("not known", r.stderr)

    def test_canary_passes_a_postgres_command_whose_error_names_the_canary_host(self):
        code = ("import os, sys; u = os.environ['DATABASE_URL']; "
                "sys.exit(f'could not translate host name {u.split(\"@\")[-1].split(\"/\")[2].split(\":\")[0]!r}')")
        r = scratch("--canary", "--engine", "postgres", "--", sys.executable, "-c", code)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_canary_applies_the_options_like_a_real_run(self):
        # each fake command exits 0 only when every variable holds the canary address, so 3 proves they all did
        schema = make_repo({"schema.prisma": 'datasource db {\n  provider = "postgresql"\n'
                                             '  url = env("PRISMA_URL")\n}\n'}, git=False) / "schema.prisma"
        code = ("import os, sys; v = {os.environ['PRISMA_URL'], os.environ['MY_URL']}; "
                "sys.exit(0 if len(v) == 1 and 'slopdr-canary.invalid' in v.pop() else 1)")
        r = scratch("--canary", "--engine", "postgres", "--prisma-schema", str(schema), "--url-var", "MY_URL",
                    "--", sys.executable, "-c", code, env={"PRISMA_URL": "postgresql://real.example.com/app",
                                                           "MY_URL": "postgresql://real.example.com/app"})
        self.assertEqual(r.returncode, 3, r.stderr)
        code = ("import os, sys; p = os.environ['SCRATCH_DB_NAME']; sys.exit(0 if os.environ['MY_URL'] == "
                "'sqlite:///' + p and 'DATABASE_URL' not in os.environ and not os.path.exists(os.path.dirname(p)) "
                "else 1)")
        env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
        r = subprocess.run([sys.executable, str(TEMPLATES / "scratch_db.py"), "--canary", "--url-var", "MY_URL",
                            "--", sys.executable, "-c", code], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(r.returncode, 3, r.stderr)
        r = scratch("--canary", "--prisma-schema", str(schema.with_name("missing.prisma")), "--", "true")
        self.assertEqual(r.returncode, 2)

    def test_canary_leaves_nothing_behind(self):
        code = ("import os; p = os.environ['SCRATCH_DB_NAME']; print(p); "
                "os.makedirs(os.path.dirname(p), exist_ok=True)")
        r = scratch("--canary", "--", sys.executable, "-c", code)
        self.assertNotEqual(r.returncode, 3)
        self.assertFalse(os.path.exists(os.path.dirname(os.path.dirname(r.stderr.splitlines()[0].strip()))))

    def test_map_template_is_wellformed(self):
        headings = load_component_adapters()["data-model"].meta["map_headings"]
        m = parse_map((TEMPLATES / "entity-map.md").read_text(), "entity-map.md", headings)
        self.assertEqual(m.errors, ())
        self.assertTrue(m.entries)

    def test_skill_template_uses_double_brace_placeholders(self):
        self.assertIn("{{component}}", (TEMPLATES / "SKILL.md").read_text())

    def test_scaffold_and_prove_each_name_every_check(self):
        for doc in ("scaffold.md", "prove.md"):
            text = (DM / doc).read_text()
            for cid in IDS:
                with self.subTest(doc=doc, check=cid):
                    self.assertIn(cid, text)

    def test_scaffold_names_every_template(self):
        text = (DM / "scaffold.md").read_text()
        for p in TEMPLATES.rglob("*"):
            if p.is_file():
                with self.subTest(template=p.name):
                    self.assertIn(p.name, text)


if __name__ == "__main__":
    unittest.main()
