"""This repo runs its own ratchet. The vendored copy in .slop-dr/bin/ must match the source it was copied from."""
import unittest
from pathlib import Path
from unittest import mock

from slopdr import vendor

ROOT = Path(__file__).resolve().parent.parent


class DogfoodTest(unittest.TestCase):
    def test_vendored_files_match_the_source(self):
        written = {}
        # Collect what `slopdr vendor` would write, without writing it.
        with mock.patch.object(Path, "write_bytes", lambda self, data: written.__setitem__(self, data)):
            vendor.vendor(ROOT)
        stale = sorted(p.relative_to(ROOT).as_posix() for p, data in written.items()
                       if ".slop-dr/bin/" in p.as_posix() and (not p.is_file() or p.read_bytes() != data))
        self.assertEqual(stale, [], "run `bin/slopdr vendor --repo .` and commit .slop-dr/bin/")


if __name__ == "__main__":
    unittest.main()
