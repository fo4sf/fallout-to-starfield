"""The front page names the renamed repository and does not claim main stopped on 10 Dec.

The 21 Dec front page (#881) said main was last updated on 10 Dec. That was the last
converter and plugin change. main itself moved again when #881 merged. Draft #882
tried to fix the sentence by pointing the links back at the old repository name,
which the owner closed after the rename. This test keeps the new name and the
corrected sentence.
"""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ReadmeMainDate(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as handle:
            self.text = handle.read()

    def test_clone_uses_the_renamed_repository(self):
        self.assertIn(
            "git clone https://github.com/fo4sf/fallout-to-starfield.git",
            self.text,
        )
        self.assertNotIn("fo4sf/fo4-to-starfield", self.text)

    def test_main_did_not_stop_on_10_dec(self):
        self.assertNotIn("`main` was last updated on 10 Dec 2026", self.text)
        self.assertIn("`f68dd8a`", self.text)
        self.assertIn("21 Dec 2026", self.text)
        self.assertIn("#881", self.text)


if __name__ == "__main__":
    unittest.main()
