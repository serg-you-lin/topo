# tests/package/test_llms.py
"""topo/llms.txt up to date with the code and topo/LLM.md, and under its size cap (`scripts/gen_llms.py --check`)."""

import subprocess
import sys
import unittest
from tests.paths import PROJECT_ROOT


class TestLlmsTxt(unittest.TestCase):

    def test_llms_txt_updated_and_small(self):
        run = subprocess.run([sys.executable, str(PROJECT_ROOT / "scripts" / "gen_llms.py"), "--check"],
                             capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


if __name__ == "__main__":
    unittest.main()
