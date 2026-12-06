# tests/package/test_readme_images.py
"""Every image of README.md shows on PyPI as on GitHub.

PyPI renders the README without the repository around it, so a relative image
path shows nothing there. Each image is a raw GitHub URL pinned to the tag of
this version, pointing at a file tracked in git; a release that bumps the
version fails here until the URLs follow.
"""

import re
import subprocess
import tomllib
import unittest

from tests.paths import PROJECT_ROOT

RAW = "https://raw.githubusercontent.com/serg-you-lin/topo/"
IMAGE = re.compile(r"!\[[^\]]*\]\((\S+?)\)")


class TestReadmeImages(unittest.TestCase):

    def test_every_image_is_pinned_to_this_version_and_tracked(self):
        version = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        tracked = set(subprocess.run(["git", "ls-files"], cwd=PROJECT_ROOT, capture_output=True,
                                     text=True, encoding="utf-8", check=True).stdout.splitlines())
        text = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
        images = IMAGE.findall(text)
        self.assertTrue(images)
        found = []
        for target in images:
            if not target.startswith(RAW):
                found.append(f"not a raw GitHub URL: {target}")
                continue
            ref, _, path = target[len(RAW):].partition("/")
            if ref != f"v{version}":
                found.append(f"{path}: pinned to {ref}, the version is v{version}")
            if path not in tracked:
                found.append(f"{path}: not tracked in git")
        self.assertEqual(found, [], "\n".join(found))


if __name__ == "__main__":
    unittest.main()
