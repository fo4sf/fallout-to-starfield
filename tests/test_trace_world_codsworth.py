"""Codsworth in Sanctuary after the 13 Dec Fallout 4 reference run (trace-world lane; scripts/mission/PARITY.md).

1. He starts the first talk himself inside GreetRadius, and "Talk to Codsworth" replaces "Go home" inside
   TalkObjectiveRadius when the plugin carries that objective.
2. He is started above the ground and put back after a fall, with log lines a game row can read.
3. "Investigate Concord" is given only where the talk or the house search ends.

The production Papyrus bodies run through tests/psc_mini.py against small stand-ins. None of this is the game.
"""
import math
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import psc_mini  # noqa: E402

FLOAT_MAX = 3.4028234663852886e38
SPOT = (-1146.709 - 1200.0, 1293.837 - 2700.0, 111.734)        # CodsworthLocalX/Y/Z + the merge offset
# Our converted land at his x, y, sampled from the installed terrain file on 13 Dec 2026 (bilinear; the two triangle
# readings are 111.7718 and 111.7729; the file's height step is 0.0095 m). His body arrives at 111.776 (keeper log).
GROUND_AT_SPOT = 111.7727
ARRIVES_AT = 111.776


def script():
    return psc_mini.read_script("mission", "FO4SF_Codsworth01Quest.psc")


class Ref:
    def __init__(self, x=0.0, y=0.0, z=0.0, world="W", loaded=True):
        self.x, self.y, self.z, self.world, self.loaded = x, y, z, world, loaded
        self.disabled = self.dead = self.deleted = self.interior = self.combat = False
        self.activated, self.sets = [], []

    def GetPositionX(self): return self.x
    def GetPositionY(self): return self.y
    def GetPositionZ(self): return self.z
    def IsDisabled(self): return self.disabled
    def IsDead(self): return self.dead
    def IsDeleted(self): return self.deleted
    def Is3DLoaded(self): return self.loaded
    def IsInInterior(self): return self.interior
    def IsInCombat(self): return self.combat

    def GetDistance(self, other):
        if other.world != self.world:
            return FLOAT_MAX
        return math.dist((self.x, self.y, self.z), (other.x, other.y, other.z))

    def SetPosition(self, x, y, z):
        self.sets.append((x, y, z))
        self.x, self.y, self.z = x, y, z

    def Activate(self, who, default_only=False):
        self.activated.append(who)
        return True


class Game:
    movement = True

    @classmethod
    def IsMovementControlsEnabled(cls):
        return cls.movement


def harness(**over):
    cods = Ref(*SPOT)
    cods.z = ARRIVES_AT
    log, objectives = [], []
    ns = {
        "completed": False, "concordCleared": False, "dialogueSeen": False, "talkBoxOpen": False,
        "dialogueMenuOpen": False, "sceneTalkPending": False, "s3Stage50Pending": False, "talkProxy": None,
        "approachObjectiveDone": False, "approachGreetDone": False, "talkObjectiveClosed": False,
        "groundLifted": False, "groundFalls": 0, "groundSamples": 0, "s3House1Cleared": False,
        # fix1 (14 Dec): the names the approach and the tick gained; tests/test_fix1_world_codsworth.py covers them
        "talkActivateBusy": False, "nearTickOn": False, "nearTicksLeft": 0, "nearTickCount": 0, "nearTickOnAt": 0.0,
        "NearTickRadius": 30.0, "NearTickSeconds": 0.25,
        "Utility": type("U", (), {"GetCurrentRealTime": staticmethod(lambda: 100.0)}),
        "GreetOnApproach": True, "GreetRadius": 5.0, "TalkObjectiveRadius": 16.6, "TalkObjective": 0,
        "GroundLift": 0.5, "FallDrop": 2.0, "GroundWatchRadius": 150.0, "GroundYardRadius": 30.0,
        "GroundSampleLines": 12, "CodsworthLocalX": -1146.709, "CodsworthLocalY": 1293.837,
        "CodsworthLocalZ": 111.734, "MergeOffsetX": -1200.0, "MergeOffsetY": -2700.0,
        "S3House1X": -2313.44, "S3House1Y": -1372.02, "S3House1Z": 112.66,
        "S3House2X": -2296.17, "S3House2Y": -1424.97, "S3House2Z": 111.77,
        "Game": Game, "stage": 10, "walking": False, "warfare": False,
        "Trace": log.append,
        "SetObjectiveCompleted": lambda i: objectives.append(("done", i)),
        "SetObjectiveDisplayed": lambda i, shown=True, force=False: objectives.append(("shown" if shown else "hidden", i)),
    }
    ns.update(over)
    ns["ResolveCodsworth"] = lambda: cods
    ns["EffectiveStage"] = lambda: ns["stage"]
    ns["IsS3HouseWalkActive"] = lambda: ns["walking"]
    ns["IsWarfareMode"] = lambda: ns["warfare"]
    Game.movement = True
    ns["s3House1Started"] = False
    psc_mini.load(script(), ("CheckCodsworthApproach", "GuardCodsworthGround", "SyncTalkObjective"), ns)
    return ns, cods, log, objectives


def player_at(distance):
    return Ref(SPOT[0] + distance, SPOT[1], ARRIVES_AT)


class ApproachTests(unittest.TestCase):
    def test_nothing_outside_the_objective_radius(self):
        ns, cods, log, objectives = harness(TalkObjective=20)
        ns["CheckCodsworthApproach"](player_at(20.0))
        self.assertEqual((objectives, cods.activated, log), ([], [], []))

    def test_talk_objective_replaces_go_home_at_16_6_m(self):
        ns, cods, log, objectives = harness(TalkObjective=20)
        ns["CheckCodsworthApproach"](player_at(16.7))
        self.assertEqual(objectives, [])
        ns["CheckCodsworthApproach"](player_at(16.5))
        ns["CheckCodsworthApproach"](player_at(12.0))
        self.assertEqual(objectives, [("done", 10), ("shown", 20)])
        self.assertEqual(cods.activated, [])
        self.assertEqual(sum("approach objective" in line for line in log), 1)

    def test_a_plugin_without_the_objective_keeps_go_home(self):
        ns, cods, log, objectives = harness(TalkObjective=0)
        ns["CheckCodsworthApproach"](player_at(10.0))
        self.assertEqual(objectives, [])
        self.assertTrue(ns["approachObjectiveDone"])

    def test_codsworth_starts_the_talk_once_inside_5_m(self):
        ns, cods, log, objectives = harness()
        player = player_at(5.2)
        ns["CheckCodsworthApproach"](player)
        self.assertEqual(cods.activated, [])
        player.x = SPOT[0] + 4.9
        ns["CheckCodsworthApproach"](player)
        ns["CheckCodsworthApproach"](player)
        self.assertEqual(cods.activated, [player])
        self.assertEqual(sum("approach greet" in line and "via=actor" in line for line in log), 1)

    def test_the_talk_object_is_what_gets_activated_when_it_stands(self):
        proxy = Ref(*SPOT)
        ns, cods, log, objectives = harness(talkProxy=proxy)
        player = player_at(3.0)
        ns["CheckCodsworthApproach"](player)
        self.assertEqual((proxy.activated, cods.activated), ([player], []))
        self.assertTrue(any("via=proxy" in line for line in log))

    def test_no_greeting_after_the_player_talked_first(self):
        for over in ({"dialogueSeen": True}, {"stage": 20}):
            ns, cods, log, objectives = harness(**over)
            ns["CheckCodsworthApproach"](player_at(3.0))
            self.assertEqual(cods.activated, [], over)
            self.assertTrue(ns["approachGreetDone"], over)

    def test_greeting_waits_for_an_open_talk_a_fight_or_locked_controls(self):
        for key in ("talkBoxOpen", "dialogueMenuOpen", "sceneTalkPending", "s3Stage50Pending"):
            ns, cods, log, objectives = harness(**{key: True})
            player = player_at(3.0)
            ns["CheckCodsworthApproach"](player)
            self.assertEqual(cods.activated, [], key)
            ns[key] = False
            ns["CheckCodsworthApproach"](player)
            self.assertEqual(cods.activated, [player], key)
        ns, cods, log, objectives = harness()
        player = player_at(3.0)
        player.combat = True
        ns["CheckCodsworthApproach"](player)
        Game.movement = False
        player.combat = False
        ns["CheckCodsworthApproach"](player)
        self.assertEqual(cods.activated, [])
        Game.movement = True
        ns["CheckCodsworthApproach"](player)
        self.assertEqual(cods.activated, [player])

    def test_never_indoors_in_another_world_unloaded_or_done(self):
        cases = []
        ns, cods, log, objectives = harness(); p = player_at(3.0); p.interior = True; cases.append((ns, cods, p))
        ns, cods, log, objectives = harness(); p = player_at(3.0); p.world = "other"; cases.append((ns, cods, p))
        ns, cods, log, objectives = harness(); cods.loaded = False; cases.append((ns, cods, player_at(3.0)))
        ns, cods, log, objectives = harness(completed=True); cases.append((ns, cods, player_at(3.0)))
        ns, cods, log, objectives = harness(concordCleared=True); cases.append((ns, cods, player_at(3.0)))
        ns, cods, log, objectives = harness(warfare=True); cases.append((ns, cods, player_at(3.0)))
        ns, cods, log, objectives = harness(GreetOnApproach=False); cases.append((ns, cods, player_at(3.0)))
        for ns, cods, player in cases:
            ns["CheckCodsworthApproach"](player)
            self.assertEqual(cods.activated, [])

    def test_talk_objective_is_ticked_once_when_the_talk_hands_over(self):
        ns, cods, log, objectives = harness(TalkObjective=20)
        ns["stage"] = 30
        ns["SyncTalkObjective"]()
        self.assertEqual(objectives, [])                      # never shown: nothing to tick
        ns["stage"] = 10
        ns["CheckCodsworthApproach"](player_at(10.0))
        ns["SyncTalkObjective"]()                             # the talk has not handed over yet
        self.assertEqual(objectives, [("done", 10), ("shown", 20)])
        ns["stage"] = 24
        ns["SyncTalkObjective"]()
        self.assertEqual(len(objectives), 2)
        ns["stage"] = 30
        ns["SyncTalkObjective"]()
        ns["SyncTalkObjective"]()
        self.assertEqual(objectives, [("done", 10), ("shown", 20), ("done", 20)])

    def test_talk_objective_leaves_the_list_when_concord_came_first(self):
        ns, cods, log, objectives = harness(TalkObjective=20)
        ns["CheckCodsworthApproach"](player_at(10.0))
        ns["concordCleared"] = True
        ns["SyncTalkObjective"]()
        ns["SyncTalkObjective"]()
        self.assertEqual(objectives[-1], ("hidden", 20))
        self.assertEqual(len(objectives), 3)

    def test_the_lanes_own_tick_runs_the_checks_and_keeps_itself_going(self):
        ns, cods, log, objectives = harness()
        calls, timers = [], []
        player = player_at(40.0)                              # outside NearTickRadius: the plain 1 s cadence (fix1)
        ns["Game"] = type("G", (), {"GetPlayer": staticmethod(lambda: player),
                                    "IsMovementControlsEnabled": staticmethod(lambda: True)})
        ns["StartTimer"] = lambda seconds, timer_id: timers.append((seconds, timer_id))
        for name in ("GuardCodsworthGround", "CheckCodsworthApproach", "SyncTalkObjective"):
            ns[name] = (lambda n: (lambda *a: calls.append(n)))(name)
        psc_mini.load(script(), ("WorldTick", "NearApproachTick", "UpdateNearTick"), ns)
        ns["WorldTick"]()
        self.assertEqual(calls, ["GuardCodsworthGround", "CheckCodsworthApproach", "SyncTalkObjective"])
        self.assertEqual(timers, [(1.0, 7)])
        ns["completed"] = True
        del calls[:]
        ns["WorldTick"]()
        self.assertEqual(calls, ["GuardCodsworthGround", "SyncTalkObjective"])
        self.assertEqual(timers[-1], (5.0, 7))

    def test_the_tick_is_started_with_the_quest_and_at_every_load_and_the_talks_tick_is_untouched(self):
        text = script()
        timer = psc_mini.function_text(text, "OnTimer")[1]
        self.assertRegex(timer, r"elseif aiTimerID == 7\s*\n\s*WorldTick\(\)[^\n]*\n\s*return")
        self.assertNotIn("GuardCodsworthGround", timer)
        self.assertNotIn("CheckCodsworthApproach", timer)
        # BindCodsworthActivation runs when the quest starts and at every load (so a save from before the tick gets it)
        self.assertIn("StartTimer(1.0, 7)", psc_mini.function_text(text, "BindCodsworthActivation")[1])
        self.assertIn("BindCodsworthActivation()", psc_mini.function_text(text, "StartQuestInstance")[1])
        self.assertIn("BindCodsworthActivation()", psc_mini.function_text(text, "Actor.OnPlayerLoadGame")[1])
        for name in ("StartS3House1Search", "SyncProgress", "CompleteS3AndPointToConcord", "ClearObjectiveOnConcordStart"):
            self.assertNotIn("TalkObjective", psc_mini.function_text(text, name)[1], name)

    def test_radii_are_the_reference_runs(self):
        text = script()
        self.assertRegex(text, r"(?m)^float Property GreetRadius = 5\.0 Auto Const")
        self.assertRegex(text, r"(?m)^float Property TalkObjectiveRadius = 16\.6 Auto Const")
        self.assertRegex(text, r"(?m)^bool Property GreetOnApproach = True Auto Const")


class GroundTests(unittest.TestCase):
    def test_written_height_alone_leaves_no_clearance(self):
        """The fault as numbers: his body arrives 4 mm over our land, less than one height step of the terrain file."""
        self.assertLess(ARRIVES_AT - GROUND_AT_SPOT, 0.0095)
        self.assertLess(SPOT[2] - GROUND_AT_SPOT, 0.0)        # the script's own target is under our land

    def test_first_loaded_pass_sets_him_at_least_0_3_m_above_our_land(self):
        ns, cods, log, objectives = harness()
        player = player_at(40.0)
        ns["GuardCodsworthGround"](player)
        self.assertEqual(len(cods.sets), 1)
        self.assertGreaterEqual(cods.z - GROUND_AT_SPOT, 0.3)
        self.assertAlmostEqual(cods.z, SPOT[2] + 0.5, places=4)
        self.assertTrue(any("ground lift" in line and "reason=first_3d" in line for line in log))
        ns["GuardCodsworthGround"](player)
        self.assertEqual(len(cods.sets), 1)                   # once

    def test_not_lifted_before_his_body_is_loaded(self):
        ns, cods, log, objectives = harness()
        cods.loaded = False
        ns["GuardCodsworthGround"](player_at(120.0))
        self.assertEqual((cods.sets, log), ([], []))

    def test_a_fall_is_counted_logged_and_put_back_above_the_ground(self):
        ns, cods, log, objectives = harness(groundLifted=True)
        cods.z = SPOT[2] - 7.5
        ns["GuardCodsworthGround"](player_at(30.0))
        self.assertEqual(cods.sets, [(SPOT[0], SPOT[1], SPOT[2] + 0.5)])
        self.assertEqual(ns["groundFalls"], 1)
        self.assertTrue(any("ground fell" in line and "falls=1" in line for line in log))

    def test_a_fall_during_the_search_goes_back_to_the_house_he_walks_to(self):
        ns, cods, log, objectives = harness(walking=True)
        cods.x, cods.y, cods.z = -2313.0, -1372.0, 100.0
        ns["GuardCodsworthGround"](player_at(30.0))
        self.assertEqual(cods.sets, [(-2313.44, -1372.02, 112.66 + 0.5)])
        ns["s3House1Cleared"] = True
        cods.z = 100.0
        ns["GuardCodsworthGround"](player_at(30.0))
        self.assertEqual(cods.sets[-1], (-2296.17, -1424.97, 111.77 + 0.5))

    def test_left_alone_outside_his_yard_far_from_the_player_or_switched_off(self):
        ns, cods, log, objectives = harness()
        cods.x += 45.0
        cods.z = 100.0                                         # lower ground elsewhere is not a fall
        ns["GuardCodsworthGround"](player_at(30.0))
        self.assertEqual(cods.sets, [])
        ns, cods, log, objectives = harness()
        player = player_at(30.0)
        player.world = "other"
        ns["GuardCodsworthGround"](player)
        self.assertEqual(cods.sets, [])
        ns, cods, log, objectives = harness(GroundLift=0.0)
        ns["GuardCodsworthGround"](player_at(30.0))
        self.assertEqual(cods.sets, [])
        ns, cods, log, objectives = harness()
        player = player_at(30.0)
        player.interior = True
        ns["GuardCodsworthGround"](player)
        self.assertEqual(cods.sets, [])

    def test_sample_lines_are_capped(self):
        ns, cods, log, objectives = harness(groundLifted=True)
        player = player_at(30.0)
        for _ in range(40):
            ns["GuardCodsworthGround"](player)
        samples = [line for line in log if "ground sample" in line]
        self.assertEqual(len(samples), 12)
        self.assertIn("dz=", samples[0])

    def test_a_load_arms_the_lift_again(self):
        body = psc_mini.function_text(script(), "Actor.OnPlayerLoadGame")[1]
        self.assertIn("groundLifted = False", body)
        self.assertIn("groundSamples = 0", body)


class ConcordPointerTests(unittest.TestCase):
    def test_investigate_concord_only_where_the_talk_or_the_search_ends(self):
        text = re.sub(r"\{[^}]*\}", "", script())
        shows = [m.start() for m in re.finditer(r"SetObjectiveDisplayed\(55\b", text)]
        self.assertEqual(len(shows), 1)
        end_fn = psc_mini.function_text(text, "CompleteS3AndPointToConcord")[1]
        self.assertIn("SetObjectiveDisplayed(55, True, True)", end_fn)
        self.assertIn("!s3House1Cleared || !s3House2Cleared", end_fn)
        gives = len(re.findall(r"\.GiveFromCodsworth\(\)", text))
        self.assertEqual(gives, 2)
        self.assertIn("min00.GiveFromCodsworth()", end_fn)
        sync = psc_mini.function_text(text, "SyncProgress")[1]
        give_at = sync.index("min00.GiveFromCodsworth()")
        self.assertLess(sync.index("GetStageDone(100) || GetStage() >= 100"), give_at)

    def test_house_search_default_and_what_the_installed_plugin_sets(self):
        """The script default stays off; the installed FO4SFMission.esm (read 13 Dec) sets EnableS3HouseSearch true,
        because dotnet/Mission writes it for a full-mission build."""
        self.assertRegex(script(), r"(?m)^bool Property EnableS3HouseSearch = False Auto Const")
        with open(os.path.join(psc_mini.source_root(), "dotnet", "Mission", "Program.cs"), encoding="utf-8") as fh:
            builder = fh.read()
        self.assertRegex(builder, r'if \(r11FullMission\)\s*\n\s*(?:\{\s*\n\s*)?cwScript\.Properties\.Add\(new SF\.ScriptBoolProperty '
                                  r'\{ Name = "EnableS3HouseSearch", Flags = SF\.ScriptProperty\.Flag\.Edited, Data = true \}\);')

    def test_the_builder_writes_the_talk_objective_and_its_property_together(self):
        with open(os.path.join(psc_mini.source_root(), "dotnet", "Mission", "Program.cs"), encoding="utf-8") as fh:
            builder = fh.read()
        self.assertIn('public const ushort CodsworthTalkObjective = 20;', builder)
        self.assertIn('(CodsworthTalkObjective, "Talk to Codsworth"),', builder)
        self.assertIn('new SF.ScriptIntProperty { Name = "TalkObjective", Flags = SF.ScriptProperty.Flag.Edited, '
                      'Data = CodsworthTalkObjective }', builder)
        self.assertIn('"Codsworth01 TalkObjective points at no objective"', builder)
        self.assertRegex(script(), r"(?m)^int Property TalkObjective = 0 Auto Const")


if __name__ == "__main__":
    unittest.main()
