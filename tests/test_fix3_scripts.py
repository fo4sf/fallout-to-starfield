"""fix3 scripts lane (owner run 14 Dec 2026): source checks for A6 (console spent after the door, framing), B4 (no
snap-back in view, walk home, insects hidden, release before travel) and B2 (no steel tint, metalness from FO4's _s map,
yard sandbox package). Synthetic checks only: no game data. Run: python -m unittest tests.test_fix3_scripts
Set FO4SF_FIX3_ROOT to check another tree (the installed build's commit fails these)."""
import os
import re
import unittest

ROOT = os.environ.get("FO4SF_FIX3_ROOT") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8", errors="replace") as f:
        return f.read()


def func(src, name):
    m = re.search(r"^(?:[A-Za-z]+[ \t]+)?Function[ \t]+" + name + r"\b.*?^EndFunction", src, re.M | re.S | re.I)
    return re.sub(r"\{[^}]*\}", "", m.group(0)) if m else ""      # the {doc} block is not code


class A6Console(unittest.TestCase):
    def setUp(self):
        self.src = read("scripts", "newgame", "FO4SF_NewGameQuest.psc")

    def test_console_blocked_with_hidden_prompt_after_door(self):
        act = func(self.src, "ActivateGearDoorConsole")
        self.assertIn('BlockConsoleAfterDoor("door_started")', act)
        blk = func(self.src, "BlockConsoleAfterDoor")
        self.assertIn("consoleWatchedRef.BlockActivation(true, true)", blk)
        self.assertIn("portCon.BlockActivation(true, true)", blk)

    def test_press_after_door_refused_and_reload_blocks(self):
        act = func(self.src, "ActivateGearDoorConsole")
        self.assertRegex(act, r"stage >= 30 && consoleSceneDone && ConsoleBlockAfterDoor\s+BlockConsoleAfterDoor\(\"press_after_door\"\)[^\n]*\n\s+return")
        self.assertIn('BlockConsoleAfterDoor("registered_after_door")', self.src)

    def test_face_and_level_before_raise(self):
        act = func(self.src, "ActivateGearDoorConsole")
        i_face = act.find("FaceConsoleLevel(conPlayer")
        i_idle = act.find("conPlayer.PlayIdle(armIdle)")
        self.assertTrue(0 < i_face < i_idle, "face/level must come before the raise idle")
        self.assertIn("player.SetAngle(0.0, 0.0, toZ)", func(self.src, "FaceConsoleLevel"))


class B4Codsworth(unittest.TestCase):
    def setUp(self):
        self.min00 = read("scripts", "mission", "FO4SF_Min00Quest.psc")
        self.c01 = read("scripts", "mission", "FO4SF_Codsworth01Quest.psc")

    def test_no_moveto_while_in_view(self):
        pc = func(self.min00, "PlaceCodsworth")
        i_view = pc.find("CodsworthInView(player)")
        i_place = pc.find("PlaceAt(Codsworth")
        self.assertTrue(0 < i_view < i_place, "the in-view walk-home branch must come before PlaceAt (the MoveTo)")
        view = func(self.min00, "CodsworthInView")
        self.assertIn("Is3DLoaded()", view)
        self.assertIn("CodsworthWalkHomeNear", view)
        self.assertIn("HasDetectionLOS(Codsworth)", view)
        self.assertRegex(self.min00, r"float Property CodsworthWalkHomeNear = 30\.0")

    def test_walk_home_releases_then_package_no_moveto(self):
        w = func(self.min00, "WalkCodsworthHome")
        self.assertNotIn(".MoveTo(", w.replace("mk.MoveTo(", ""))
        i_rel = w.find("Codsworth.SetRestrained(False)")
        i_mode = w.find('SetCodsworthHomeMode(1, "walk_home")')
        self.assertTrue(0 < i_rel < i_mode)

    def test_sandbox_instead_of_restrained_hold(self):
        pc = func(self.min00, "PlaceCodsworth")
        self.assertIn('SetCodsworthHomeMode(2, "at_spot")', pc)
        self.assertIn("SandboxCodsworth(", pc)
        self.assertNotIn("SetRestrained(True)", func(self.min00, "SandboxCodsworth"))

    def test_insects_hidden_while_slot_empty(self):
        h1 = func(self.c01, "StartS3House1Search")
        self.assertNotIn("SetObjectiveDisplayed(32", h1)
        self.assertLess(h1.find("SpawnS3HouseBloatflies(1)"), h1.find("ShowInsectObjective(32)"))
        h2 = func(self.c01, "StartS3House2Search")
        self.assertNotIn("SetObjectiveDisplayed(34", h2)
        self.assertIn("S3HideInsectsWhenEmpty && s3CreatureSlotEmpty", func(self.c01, "InsectObjectiveHidden"))
        up = func(self.c01, "UpdateS3HouseSearchProgress")
        self.assertNotIn("SetObjectiveCompleted(32)", up)
        self.assertNotIn("SetObjectiveCompleted(34)", up)

    def test_release_before_travel(self):
        d = func(self.c01, "DriveCodsworthToS3Marker")
        i_rel = d.find("cods.SetRestrained(False)")
        i_mode = d.find("homeMode.SetValue(0.0)")
        i_link = d.find("cods.SetLinkedRef(marker")
        self.assertTrue(0 < i_rel < i_mode < i_link)
        self.assertIn("cods.EvaluatePackage(True)", d)


class B2Records(unittest.TestCase):
    def test_builder_home_packages(self):
        s = read("dotnet", "Mission", "NextStoryMissionsS2S6.cs")
        for x in ("CodsworthWalkHomePackId = 0xBE6", "CodsworthYardSandboxPackId = 0xBE7",
                  "CodsworthHomeMarkerId = 0xBE8", "CodsworthHomeModeGlobId = 0xBE9", "MaxAllocatedId = 0xBEA",
                  "SfSandboxLinkedRefId = 0x03D5BF", "keeperCodsAlias.PackageData.Add"):
            self.assertIn(x, s)

    def test_no_steel_tint_metal_from_fo4(self):
        s = read("scripts", "actors", "convert_codsworth.py")
        m = re.search(r"^CODSWORTH_STEEL_TINT = \(([^)]*)\)", s, re.M)
        self.assertIsNotNone(m)
        self.assertEqual(float(m.group(1).split(",")[3]), 0.0)
        self.assertIn("def fo4_spec_metalness", s)
        self.assertIn("patch_codsworth_steel_mat(raw_mat, mat_metalness.get(mat_rel))", s)


if __name__ == "__main__":
    unittest.main()
