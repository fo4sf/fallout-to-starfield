"""The public front page and contributing guide must link the real GitHub repository.

The December 2026 rename is a display name (FOSF) only. The repository is still
fo4sf/fo4-to-starfield. A front-page pass pointed clone, issue and badge URLs at
fo4sf/fallout-to-starfield, which does not exist.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "fo4sf/fo4-to-starfield"
MISSING = "fo4sf/fallout-to-starfield"
GITHUB = re.compile(r"https://github\.com/fo4sf/[A-Za-z0-9_.-]+")
SHIELD = re.compile(r"img\.shields\.io/github/[a-z-]+/fo4sf/[A-Za-z0-9_.-]+")


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as handle:
        return handle.read()


class PublicRepoLinks(unittest.TestCase):
    def test_front_page_and_contributing_use_the_real_repository(self):
        for name in ("README.md", "CONTRIBUTING.md"):
            text = read(name)
            self.assertNotIn(MISSING, text, name)
            for match in GITHUB.findall(text):
                self.assertTrue(
                    match.startswith("https://github.com/" + REPO),
                    f"{name} has {match}",
                )
            for match in SHIELD.findall(text):
                self.assertTrue(match.endswith("/" + REPO), f"{name} has {match}")

    def test_clone_command_uses_the_real_directory(self):
        text = read("README.md")
        self.assertIn("git clone https://github.com/" + REPO + ".git", text)
        self.assertIn("cd fo4-to-starfield", text)
        self.assertNotIn("cd fallout-to-starfield", text)
        self.assertIn("https://github.com/" + REPO + "/issues/32", text)
        self.assertIn("https://github.com/" + REPO + "/issues/40", text)
        self.assertIn("https://github.com/" + REPO + "/actions/workflows/ci.yml", text)


if __name__ == "__main__":
    unittest.main()
