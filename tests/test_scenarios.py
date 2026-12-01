"""Every scenario in tests/scenarios runs in the emulator and passes (see emulator/scenario.py)."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "emulator"), str(ROOT / "tools")]

try:
    import unicorn  # noqa: F401
    HAVE_UNICORN = True
except ImportError:
    HAVE_UNICORN = False


@unittest.skipUnless(HAVE_UNICORN, "needs unicorn")
class Scenarios(unittest.TestCase):
    def test_every_scenario(self):
        import scenario
        files = sorted((ROOT / "tests" / "scenarios").glob("*.json"))
        self.assertTrue(files)
        for f in files:
            with self.subTest(f.name):
                ok, r = scenario.run_file(f, log=lambda line: None)
                fails = [f"{c[1]}: {c[3]}" for c in r.results if not c[2]]
                self.assertTrue(ok, fails)


if __name__ == "__main__":
    unittest.main()
