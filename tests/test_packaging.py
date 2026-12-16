"""The CLI builds as a wheel, installs without Claude Code, and finds its adapters and templates inside the package."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from slopdr import VERSION, adapters, data, vendor
from tests.helpers import fixture

ROOT = Path(__file__).resolve().parent.parent
UV = shutil.which("uv") or shutil.which("uv", path=str(Path.home() / ".local/bin"))
UVX = UV and str(Path(UV).with_name("uvx"))
# Virtualenvs and wheels go on the home disk, not /tmp.
WORK = Path.home() / ".cache/slop-dr-trials"


def run(*cmd: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=600, **kw)


class SourceCheckoutTest(unittest.TestCase):
    def test_data_dirs_are_next_to_the_package(self):
        self.assertEqual(data.data_dir("adapters"), ROOT / "adapters")
        self.assertEqual(adapters.ADAPTERS_ROOT, ROOT / "adapters")
        self.assertEqual(vendor.TEMPLATE, ROOT / "templates/slop-dr.yml")
        for path in (vendor.TEMPLATE, vendor.TIER_TEMPLATE, vendor.SECTION, vendor.PR_TEMPLATE):
            self.assertTrue(path.is_file(), path)


@unittest.skipUnless(UV, "uv not found")
class WheelTest(unittest.TestCase):
    def setUp(self):
        WORK.mkdir(parents=True, exist_ok=True)
        self.tmp = Path(tempfile.mkdtemp(prefix="packaging-", dir=WORK))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.env = {"PATH": "/usr/bin:/bin", "HOME": str(Path.home()), "UV_CACHE_DIR": str(self.tmp / "cache")}

    def test_wheel_installs_and_runs(self):
        out = run(UV, "build", "--wheel", "--out-dir", str(self.tmp / "dist"), str(ROOT), env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        (wheel,) = (self.tmp / "dist").glob("*.whl")
        venv = self.tmp / "venv"
        self.assertEqual(run(UV, "venv", "-q", str(venv), env=self.env).returncode, 0)
        out = run(UV, "pip", "install", "-q", "--python", str(venv / "bin/python"), str(wheel), env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)

        slopdr = str(venv / "bin/slopdr")
        out = run(slopdr, "version", cwd=self.tmp)  # cwd away from the checkout, so only the wheel is importable
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(VERSION, out.stdout)

        repo = fixture("mixed_repo")
        out = run(slopdr, "audit", "--dry-run", "--repo", str(repo), cwd=self.tmp)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith("# Slop Doctor audit\n"), out.stdout[:200])
        self.assertIn("## Top gaps", out.stdout)
        self.assertFalse((repo / ".slop-dr").exists())
        where = run(str(venv / "bin/python"), "-c", "import slopdr.adapters as a; print(a.ADAPTERS_ROOT)",
                    cwd=self.tmp)
        self.assertIn("site-packages/slopdr/_data/adapters", where.stdout)

    def test_uvx_from_the_checkout(self):
        out = run(UVX, "--from", str(ROOT), "slopdr", "version", cwd=self.tmp, env=self.env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn(VERSION, out.stdout)


if __name__ == "__main__":
    unittest.main()
