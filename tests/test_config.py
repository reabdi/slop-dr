import json
import unittest

from slopdr import adapters, config
from tests.helpers import make_repo


def component(**extra):
    return {"name": "web", "stack": "typescript", "paths": ["web/**"], **extra}


def load(comp):
    repo = make_repo({".slop-dr/config.json": json.dumps({"version": 1, "components": [comp]})}, git=False)
    return config.load_config(repo)["components"][0]


class ConfigTest(unittest.TestCase):
    def test_load_fills_defaults(self):
        repo = make_repo({".slop-dr/config.json": '{"version":1,"components":[{"name":"web","stack":"typescript","paths":["web/**"]}]}'})
        c = config.load_config(repo)
        self.assertEqual(c["components"][0]["sensitive"], True)
        self.assertEqual(c["components"][0]["trust_level"], 0)
        self.assertEqual(c["components"][0]["kind"], "unclassified")
        self.assertEqual(c["revert_window"], 200)

    def test_tools_default_and_validation(self):
        self.assertEqual(load(component())["tools"], {})
        self.assertEqual(load(component(tools={"linter": "cargo clippy"}))["tools"], {"linter": "cargo clippy"})
        for bad in ([], {"linter": ""}, {"linter": 1}, {"formatter": "x"}):
            with self.assertRaises(config.ConfigError) as ctx:
                load(component(tools=bad))
            self.assertIn('"tools"', str(ctx.exception))

    def test_load_missing_file_names_path(self):
        repo = make_repo({}, git=False)
        with self.assertRaises(config.ConfigError) as ctx:
            config.load_config(repo)
        self.assertIn(".slop-dr/config.json", str(ctx.exception))

    def test_load_invalid_json_raises_config_error(self):
        repo = make_repo({".slop-dr/config.json": '{"version": 1, "components": ['}, git=False)
        with self.assertRaises(config.ConfigError):
            config.load_config(repo)

    def test_load_rejects_comments(self):
        repo = make_repo({".slop-dr/config.json": '{\n // c\n "version":1,"components":[]}'}, git=False)
        with self.assertRaises(config.ConfigError) as ctx:
            config.load_config(repo)
        self.assertIn(".slop-dr/config.json", str(ctx.exception))

    def test_load_component_without_paths_raises(self):
        repo = make_repo({".slop-dr/config.json": '{"version":1,"components":[{"name":"api","stack":"python"}]}'}, git=False)
        with self.assertRaises(config.ConfigError) as ctx:
            config.load_config(repo)
        self.assertIn("api", str(ctx.exception))

    def test_load_bad_paths_raises(self):
        for paths in ('"web/**"', '[]'):
            repo = make_repo({".slop-dr/config.json":
                              '{"version":1,"components":[{"name":"web","stack":"typescript","paths":%s}]}' % paths},
                             git=False)
            with self.subTest(paths=paths):
                with self.assertRaises(config.ConfigError) as ctx:
                    config.load_config(repo)
                self.assertIn("web", str(ctx.exception))

    def test_draft_names_and_paths(self):
        c = config.draft_config([{"root": ".", "stack": "python"}, {"root": "apps/web", "stack": "typescript"}])
        self.assertEqual([(x["name"], x["paths"]) for x in c["components"]], [("root", ["**"]), ("web", ["apps/web/**"])])
        self.assertTrue(all(x["sensitive"] for x in c["components"]))

    def test_draft_duplicate_names_get_stack_suffix(self):
        c = config.draft_config([{"root": "a/web", "stack": "typescript"}, {"root": "b/web", "stack": "python"}])
        self.assertEqual(
            [(x["name"], x["paths"]) for x in c["components"]],
            [("web-python", ["b/web/**"]), ("web-typescript", ["a/web/**"])],
        )

    def test_path_matches(self):
        self.assertTrue(config.path_matches("web/src/a.ts", ["web/**"]))
        self.assertFalse(config.path_matches("webby/a.ts", ["web/**"]))
        self.assertTrue(config.path_matches("a.py", ["**"]))

    def test_wildcard_before_double_star_matches_whole_segments(self):
        g = ["pkg/template-*/**"]
        self.assertTrue(config.path_matches("pkg/template-vue/src/a.ts", g))
        self.assertFalse(config.path_matches("pkg/other/template-vue/a.ts", g))
        self.assertFalse(config.path_matches("pkg/template-vue", g))  # the folder itself is not a file in it
        self.assertTrue(config.path_matches("a/x/b/c.py", ["a/**/b/**"]))
        self.assertTrue(config.path_matches("routes/[[version]]/docs/a.ts", ["routes/[[version]]/docs/**"]))
        from slopdr import check  # the standalone ratchet script must agree
        for path in ("pkg/template-vue/src/a.ts", "pkg/other/template-vue/a.ts", "web/a.ts"):
            for glob in ("pkg/template-*/**", "web/**", "*.ts"):
                self.assertEqual(check._glob_matches(path, glob), config._glob_matches(path, glob), (path, glob))

    def test_component_for_prefers_longest_glob(self):
        root = {"name": "root", "paths": ["**"]}
        web = {"name": "web", "paths": ["web/**"]}
        self.assertIs(config.component_for("web/a.ts", [root, web]), web)
        self.assertIs(config.component_for("web/a.ts", [web, root]), web)


    def test_verify_defaults_filled(self):
        c = load(component())
        self.assertEqual(c["verify"]["threshold"], 1.0)
        self.assertEqual(c["verify"]["live_runs"], 3)
        self.assertEqual(c["verify"]["required_tags"], ["missing_fields", "degraded_input", "contradictory"])

    def test_verify_partial_override_keeps_other_defaults(self):
        c = load(component(verify={"live_runs": 5}))
        self.assertEqual(c["verify"]["live_runs"], 5)
        self.assertEqual(c["verify"]["threshold"], 1.0)

    def test_unknown_kind_raises(self):
        with self.assertRaises(config.ConfigError) as ctx:
            load(component(kind="widget"))
        self.assertIn("web", str(ctx.exception))

    def test_threshold_out_of_range_raises(self):
        for value in (0, 1.5, "high"):
            with self.subTest(value=value):
                with self.assertRaises(config.ConfigError):
                    load(component(verify={"threshold": value}))

    def test_booleans_are_not_numbers(self):
        for key in ("threshold", "live_threshold", "live_runs"):
            with self.subTest(key=key):
                with self.assertRaises(config.ConfigError):
                    load(component(verify={key: True}))

    def test_verify_must_be_object_and_live_runs_at_least_one(self):
        for verify in ([], {"live_runs": 0}, {"live_runs": 2.5}, {"live_threshold": 0}):
            with self.subTest(verify=verify):
                with self.assertRaises(config.ConfigError) as ctx:
                    load(component(verify=verify))
                self.assertIn("web", str(ctx.exception))

    def test_coverage_exclude_must_be_list_of_strings(self):
        for value in ("web/server/**", [1], None):
            with self.subTest(value=value):
                with self.assertRaises(config.ConfigError) as ctx:
                    load(component(verify={"coverage_exclude": value}))
                self.assertIn("coverage_exclude", str(ctx.exception))

    def test_coverage_exclude_defaults_to_empty(self):
        self.assertEqual(load(component())["verify"]["coverage_exclude"], [])

    def test_commands_must_be_strings(self):
        with self.assertRaises(config.ConfigError):
            load(component(commands={"run": 3}))

    def test_draft_is_minimal_and_loads_with_verify_defaults(self):
        c = config.draft_config([{"root": ".", "stack": "python"}])
        self.assertEqual(c["components"][0], {"name": "root", "stack": "python", "kind": "unclassified",
                                              "paths": ["**"], "sensitive": True, "trust_level": 0})
        repo = make_repo({}, git=False)
        config.write_config(repo, c)
        loaded = config.load_config(repo)["components"][0]
        self.assertEqual(loaded["verify"], config.VERIFY_DEFAULTS)
        self.assertEqual(loaded["commands"], {})

    def test_adapter_verify_paths(self):
        ok = {"contract": "api/openapi.yaml", "contract_tests": ["tests/contract", "tests/test_api.py"],
              "property_tests": [], "cases_dir": "tests/cli-cases/", "compat_dir": "tests/compat"}
        self.assertEqual({k: load(component(verify=ok))["verify"][k] for k in ok}, ok)
        self.assertNotIn("contract", load(component())["verify"])  # unset: the adapters read it with .get
        bad = [("contract", ["a.yaml"]), ("contract", ""), ("contract", "/etc/openapi.yaml"), ("contract", "../a.yaml"),
               ("contract", None), ("cases_dir", "a/../../b"), ("compat_dir", 3), ("contract_tests", "tests"),
               ("contract_tests", ["tests", ""]), ("property_tests", ["../x"]), ("property_tests", [1])]
        for key, value in bad:
            with self.subTest(key=key, value=value):
                with self.assertRaises(config.ConfigError) as ctx:
                    load(component(verify={key: value}))
                self.assertIn(f"verify.{key}", str(ctx.exception))

    def test_snapshots_follow_the_runner_rules(self):
        entry = {"name": "openapi.v1", "command": "python3 dump.py", "file": "api/openapi.json"}
        self.assertEqual(load(component(verify={"snapshots": [entry]}))["verify"]["snapshots"], [entry])
        bad = [{"x": 1}, [{"name": "a", "command": "c"}], [{**entry, "command": 3}], [{**entry, "name": "-a"}],
               [{**entry, "name": "a b"}], [entry, {**entry, "file": "b.json"}], [{**entry, "file": "../x"}],
               [{**entry, "file": "/abs"}], ["a"]]
        for value in bad:
            with self.subTest(value=value):
                with self.assertRaises(config.ConfigError) as ctx:
                    load(component(verify={"snapshots": value}))
                self.assertIn("verify.snapshots", str(ctx.exception))

    def test_draft_is_not_reviewed(self):
        self.assertIs(config.draft_config([{"root": ".", "stack": "python"}])["reviewed"], False)

    def test_reviewed_defaults_true_and_must_be_boolean(self):
        def cfg(**extra):
            text = json.dumps({"version": 1, "components": [component()], **extra})
            return config.load_config(make_repo({".slop-dr/config.json": text}, git=False))
        self.assertIs(cfg()["reviewed"], True)
        self.assertIs(cfg(reviewed=False)["reviewed"], False)
        with self.assertRaises(config.ConfigError) as ctx:
            cfg(reviewed="yes")
        self.assertIn("reviewed", str(ctx.exception))

    def test_stack_adapters_declare_source_globs(self):
        loaded = adapters.load_adapters()
        for name in ("generic", "typescript", "python"):
            with self.subTest(name=name):
                globs = loaded[name].meta["source_globs"]
                self.assertIsInstance(globs, list)
                self.assertTrue(globs)


if __name__ == "__main__":
    unittest.main()
