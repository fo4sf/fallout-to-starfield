"""The front page names the renamed repository and does not overclaim two facts.

The 21 Dec front page (#881) said main was last updated on 10 Dec. That was the last
converter and plugin change. main itself moved again when #881 merged. Draft #882
tried to fix the sentence by pointing the links back at the old repository name,
which the owner closed after the rename. This test keeps the new name and the
corrected sentence.

The same page called terminals and locks "a first design spec" and linked the
roadmap. The roadmap does not specify either. The lock decision on main is the
19 Oct owner answer (bobby-pin game, not the digipick). Terminal hacking is
still an open question. This test keeps that row from becoming a spec again.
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

    def test_terminals_row_is_not_a_design_spec(self):
        self.assertNotIn("A first design spec", self.text)
        self.assertNotIn("offline-spec_only", self.text)
        row = next(line for line in self.text.splitlines() if line.startswith("| 3 |"))
        self.assertIn("Bobby-pin locks decided (19 Oct); not built", row)
        self.assertIn("Terminal hack still open", row)
        self.assertIn("docs/research/framework/engine-mechanics.md", row)
        self.assertNotIn("docs/ROADMAP.md", row)


if __name__ == "__main__":
    unittest.main()
