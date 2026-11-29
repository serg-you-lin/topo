# tests/package/test_wheel.py
"""The wheel carries the guide for an AI agent, and the guide cites only what its reader can reach.

`topo/llms.txt` and `topo/LLM.md` are in the wheel; every file they cite is in
the wheel next to them, or a GitHub URL pinned to the tag of this version and
pointing at a file tracked in git. The build runs on a copy of the sources in a
temporary folder, so it never writes `build/` or `*.egg-info` into the
repository. It needs the network: the isolated build environment installs the
setuptools that `pyproject.toml` asks for.
"""

import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
import zipfile
from pathlib import Path
from tests.paths import PROJECT_ROOT

SOURCES = ("pyproject.toml", "README.md", "LICENSE", "NOTICE")
GUIDES = ("topo/llms.txt", "topo/LLM.md")
REPOSITORY = "https://github.com/serg-you-lin/topo/blob/"
# a file cited by name that no route publishes: the guide says it exists only in a clone
NOT_PUBLISHED = {"INDEX.md"}

MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\((\S+?)\)")
CITED_FILE = re.compile(r"(?<![\w./-])(?:(?:docs|scripts|tutorial|tests)/[\w./-]*\w|[\w./-]*\w\.(?:md|txt))(?![\w/-])")


class TestWheel(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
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
            if run.returncode != 0:
                raise AssertionError("wheel build failed:\n" + (run.stdout + run.stderr)[-3000:])
            wheels = list(out.glob("*.whl"))
            if len(wheels) != 1:
                raise AssertionError(f"expected one wheel, found {wheels}")
            with zipfile.ZipFile(wheels[0]) as wheel:
                cls.names = set(wheel.namelist())
                cls.guides = {g: wheel.read(g).decode("utf-8") for g in GUIDES if g in cls.names}

    def test_wheel_contains_the_agent_guide(self):
        for guide in GUIDES:
            self.assertIn(guide, self.names)

    def test_guide_cites_only_reachable_files(self):
        version = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        tracked = set(subprocess.run(["git", "ls-files"], cwd=PROJECT_ROOT, capture_output=True,
                                     text=True, encoding="utf-8", check=True).stdout.splitlines())
        found = []
        for guide, text in self.guides.items():
            folder = guide.rsplit("/", 1)[0]
            for number, line in enumerate(text.splitlines(), 1):
                for target in MARKDOWN_LINK.findall(line):
                    if not target.startswith(REPOSITORY):
                        found.append(f"{guide}:{number}: link outside the repository: {target}")
                        continue
                    ref, _, path = target[len(REPOSITORY):].partition("/")
                    if ref != f"v{version}":
                        found.append(f"{guide}:{number}: link pinned to {ref}, the version is v{version}")
                    if path not in tracked:
                        found.append(f"{guide}:{number}: link to {path}, not tracked in git")
                for cited in CITED_FILE.findall(MARKDOWN_LINK.sub("", line)):
                    if cited not in NOT_PUBLISHED and f"{folder}/{cited}" not in self.names:
                        found.append(f"{guide}:{number}: cites {cited}, not in the wheel next to it")
        self.assertEqual(found, [], "\n".join(found))


if __name__ == "__main__":
    unittest.main()
