"""The indexed path_matches and cached github_glob answer exactly as the plain per-glob loop."""
import re
import unittest

from slopdr import adapters, config

GLOBS = ["web/**", "web", "web/a.ts", "pkg/template-*/**", "a/**/b/**", "routes/[[version]]/docs/**", "*.ts",
         "docs/x.md", "/**", "src/gen/**", "a//b/**", "lib/?.py", "x[", "deep/er/**"]
PATHS = ["web/a.ts", "web", "webby/a.ts", "pkg/template-vue/src/a.ts", "pkg/other/template-vue/a.ts",
         "a/x/b/c.py", "routes/[[version]]/docs/a.ts", "docs/x.md", "docs/x.mdx", "/abs/f", "src/gen/a/b.py",
         "src/genx/a.py", "a//b/c", "lib/a.py", "x[", "deep/er/f", "deep/erx/f", "a.ts", ""]


class PathMatchesIndexTest(unittest.TestCase):
    def test_same_as_each_glob_alone(self):
        for n in range(len(GLOBS) + 1):
            globs = GLOBS[:n] + GLOBS[n + 1:]
            for p in PATHS:
                self.assertEqual(config.path_matches(p, globs), any(config._glob_matches(p, g) for g in globs),
                                 (p, globs))
                for g in GLOBS:
                    self.assertEqual(config.path_matches(p, [g]), config._glob_matches(p, g), (p, g))

    def test_component_for_same_as_longest_glob_loop(self):
        def plain(path, comps):
            best, best_len = None, -1
            for comp in comps:
                for g in comp["paths"]:
                    if config._glob_matches(path, g) and len(g) > best_len:
                        best, best_len = comp, len(g)
            return best
        comps = [{"name": str(i), "paths": GLOBS[i:i + 3]} for i in range(0, len(GLOBS), 2)]
        comps += [{"name": "root", "paths": ["**"]}, {"name": "dup", "paths": ["web/**", "web/a.ts"]}]
        for order in (comps, comps[::-1]):
            for p in PATHS:
                self.assertIs(config.component_for(p, order), plain(p, order), p)

    def test_github_glob_unchanged(self):
        def plain(glob, path):
            rx = ""
            for token in re.findall(r"\*\*/|\*\*|\*|\?|[^*?]+", glob):
                rx += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(token) or re.escape(token)
            return re.fullmatch(rx, path) is not None
        for g in ["src/**", "**/*.ts", "*.md", "a/?/b", "docs/**/x"]:
            for p in PATHS:
                self.assertEqual(adapters.github_glob(g, p), plain(g, p), (g, p))


if __name__ == "__main__":
    unittest.main()
