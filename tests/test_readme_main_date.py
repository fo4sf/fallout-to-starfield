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

The wider-game row listed doors, scrap and benches as if none of that was
written, and linked the roadmap. The settlement bench and the scrap kit are
FO4SFWorkshop.esm, which is in the player bundle. The quest does not hand
the kits out unless the test switch is on, and this checkout has not run
that plugin in the game. Doors, survival and Warfare stay open.

The power-armor row said the gap was a fade and Starfield's HUD, as if this
tree placed a suit at Concord. The player bundle does include
FO4SFPowerArmor.esm, and it is not on the experimental list. The player
profile stages it with --no-test-cell, which omits the only placed frame.
The climb-in stages run only while the test switch is on. Concord entry
stays as the owner's PC note. This checkout has not run that plugin.

The Pip-Boy row said the wrist menu was simply on the wrist. The default
player build does not fold that menu. It is added only with --with-pipboy.
The Track-1 list does name the probe and travel plugins. The owner's PC
notes stay. This checkout has not run that menu.

The Vault 111 row said the lift lands in Sanctuary, and that the fade takes
20 to 22.5 seconds with the vault's items missing. The player bundle does
include the new-game, gear-door and exit-lift plugins. The ride lands on
the surface anchor, not in Sanctuary. FadeHold is off, so the start enters
the vault. The script's fade call is 0.1 seconds and the load-menu wait is
capped at 15 seconds. The armory plugin is not in the bundle unless
--with-route-loot is set. The new-game plugin can still place one pistol
and 48 rounds. The owner's PC notes stay. This checkout has not run it.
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

    def test_wider_game_row_names_the_workshop(self):
        self.assertNotIn("Doors, scrap, benches", self.text)
        row = next(line for line in self.text.splitlines() if line.startswith("| 8 |"))
        self.assertIn("Sanctuary and Red Rocket can be walked", row)
        self.assertIn("player bundle", row)
        self.assertIn("test switch", row)
        self.assertIn("not run from this checkout", row)
        self.assertIn("docs/workshop/workshop-camps.md", row)
        self.assertNotIn("docs/ROADMAP.md", row)

    def test_power_armor_row_names_the_missing_frame(self):
        row = next(line for line in self.text.splitlines() if line.startswith("| 4 |"))
        self.assertIn("Getting into a suit at Concord", row)
        self.assertIn("--no-test-cell", row)
        self.assertIn("test switch", row)
        self.assertIn("not run from this checkout", row)
        self.assertIn("PC notes", row)
        self.assertIn("docs/powerarmor/power-armor-core.md", row)
        self.assertNotIn("| Fade instead of the climb-in; Starfield HUD |", row)

    def test_pipboy_row_names_the_opt_in(self):
        row = next(line for line in self.text.splitlines() if line.startswith("| 1 |"))
        self.assertIn("Fallout 4's own Pip-Boy on the wrist", row)
        self.assertIn("not in the default player bundle", row)
        self.assertIn("--with-pipboy", row)
        self.assertIn("probe and travel plugins are", row)
        self.assertIn("not run from this checkout", row)
        self.assertIn("PC notes", row)
        self.assertIn("docs/ui/pipboy-c4-fixes.md", row)
        self.assertNotIn("| Wrong tab, font and colour; hint keys dead |", row)

    def test_vault_exit_row_names_the_surface_and_the_bundle(self):
        row = next(line for line in self.text.splitlines() if line.startswith("| 2 |"))
        self.assertIn("New game → vault → lift → surface", row)
        self.assertNotIn("lift → Sanctuary", row)
        self.assertIn("FadeHold", row)
        self.assertIn("0.1 s", row)
        self.assertIn("15 s", row)
        self.assertIn("--with-route-loot", row)
        self.assertIn("48 rounds", row)
        self.assertIn("not run from this checkout", row)
        self.assertIn("PC notes", row)
        self.assertIn("docs/newgame/vault111-start.md", row)
        self.assertNotIn("| About 20 to 22.5 s to fade in; vault items missing |", row)


if __name__ == "__main__":
    unittest.main()
