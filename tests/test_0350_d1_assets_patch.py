"""`l3.cli_runs_present` reads exact output compares."""
import unittest

from slopdr import assets
from tests.helpers import make_repo

GO_RUN = ('package cmd\n\nfunc TestVersion(t *testing.T) {\n\tcmd := NewRoot()\n\tbuf := new(bytes.Buffer)\n'
          '\tcmd.SetOut(buf)\n\tassert.Equal(t, "app", cmd.Use)\n\terr := cmd.Execute()\n\tassert.NoError(t, err)\n'
          '\t%s\n}\n')
PY_RUN = ("import json, subprocess, sys\n\n\nclass TestCli:\n    def _run(self, *args):\n"
          "        return subprocess.run([sys.executable, '-m', 'app', *args], capture_output=True, text=True)\n\n"
          "    def test_echo(self):\n        r = self._run('echo', 'x')\n        assert %s\n")


def pinned(path, text):
    repo = make_repo({path: text}, git=False)
    return bool(assets.scan(repo, [path], "cli_output"))


class CliOutputTest(unittest.TestCase):
    def test_go_contains_is_no_pin(self):
        self.assertFalse(pinned("cmd/root_test.go", GO_RUN % 'assert.Contains(t, buf.String(), "1.0")'))

    def test_go_equal_on_the_output_pins(self):
        self.assertTrue(pinned("cmd/root_test.go", GO_RUN % 'assert.Equal(t, "1.0\\n", buf.String())'))

    def test_python_subprocess_through_a_helper(self):
        self.assertTrue(pinned("tests/test_cli.py", PY_RUN % "json.loads(r.stdout) == {'x': 1}"))
        self.assertTrue(pinned("tests/test_cli.py", PY_RUN % "r.stdout.strip() == 'x'"))
        self.assertFalse(pinned("tests/test_cli.py", PY_RUN % "'x' in r.stdout"))


if __name__ == "__main__":
    unittest.main()
