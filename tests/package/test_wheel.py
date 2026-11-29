# tests/package/test_wheel.py
"""The wheel carries the guide for an AI agent: `topo/llms.txt` and `topo/LLM.md`.

The build runs on a copy of the sources in a temporary folder, so it never
writes `build/` or `*.egg-info` into the repository. It needs the network: the
isolated build environment installs the setuptools that `pyproject.toml` asks for.
"""

import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from tests.paths import PROJECT_ROOT

SOURCES = ("pyproject.toml", "README.md", "LICENSE", "NOTICE")


class TestWheel(unittest.TestCase):

    def test_wheel_contains_the_agent_guide(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "src"
            source.mkdir()
            for name in SOURCES:
                shutil.copy2(PROJECT_ROOT / name, source / name)
            for package in sorted(PROJECT_ROOT.glob("topo*/")):
                if (package / "__init__.py").is_file():
                    shutil.copytree(package, source / package.name,
                                    ignore=shutil.ignore_patterns("__pycache__"))
            out = Path(tmp) / "out"
            run = subprocess.run([sys.executable, "-m", "build", "--wheel", "--outdir", str(out), str(source)],
                                 capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(run.returncode, 0, (run.stdout + run.stderr)[-3000:])
            wheels = list(out.glob("*.whl"))
            self.assertEqual(len(wheels), 1, wheels)
            with zipfile.ZipFile(wheels[0]) as wheel:
                names = set(wheel.namelist())
            self.assertIn("topo/llms.txt", names)
            self.assertIn("topo/LLM.md", names)


if __name__ == "__main__":
    unittest.main()
