"""Codsworth after the owner's run of 13 Dec 2026, 18:03 (fix1, world lane; scripts/mission/PARITY.md).

What that run showed, as synthetic cases:
  1. the second talk opened with the player on a roof 425 m away, because a house counted as searched when Codsworth
     alone stood at it and the talk started whatever the distance;
  2. the camera guard set the player's position for a 45 cm step (a loading screen);
  3. the 5 m greeting came at 1.85 m because the tick ran 1.67 s apart, and as a second request 0.03 s after the
     player's own E press.

The production Papyrus bodies run through tests/psc_mini.py against small stand-ins. None of this is the game: a
stand-in's GetDistance is plain geometry, and "a loading screen" is only a count of SetPosition calls on the player.
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import psc_mini  # noqa: E402
import test_trace_world_codsworth as base  # noqa: E402

HOUSE1 = (-2313.44, -1372.02, 112.66)
HOUSE2 = (-2296.17, -1424.97, 111.77)
ROOF = (-1990.58, -1724.19, 97.43)                            # a far roof: 425 m from house 2


def script():
    return psc_mini.read_script("mission", "FO4SF_Codsworth01Quest.psc")


class FakeScene:
    def __init__(self):
        self.playing, self.starts, self.stops = False, 0, 0

    def IsPlaying(self): return self.playing

    def Start(self):
        self.starts += 1
        self.playing = True

    def ForceStart(self): self.Start()

    def Stop(self):
        self.stops += 1
        self.playing = False


def search_harness(**over):
    """The house search with the creature slot empty (the installed build's case), house 1 started."""
    cods = base.Ref(*HOUSE1)
    player = base.Ref(*HOUSE1)
    scene = FakeScene()
    log, stages, timers, hidden = [], [], [], []
    ns = {
        "hidden_objectives": hidden,
        "EnableS3HouseSearch": True, "completed": False, "s3ConcordPointed": False, "concordCleared": False,
        "SetObjectiveDisplayed": lambda index, shown=True, force=False: hidden.append((index, shown)),
        "CompleteQuest": lambda: log.append("QUEST COMPLETE"),
        "s3House1Started": True, "s3House1Cleared": False, "s3House1Dead": 0,
        "s3House2Started": False, "s3House2Cleared": False, "s3House2Dead": 0,
        "s3CreatureSlotEmpty": True, "s3Stage": 32, "applied": 32,
        "s3Stage50SceneStarted": False, "s3Stage50Pending": False, "s3Stage50MenuOpened": False,
        "s3Stage50AttemptOpened": False, "s3Stage50Retries": 0, "s3Stage50Phase1": False, "s3Stage50Phase1At": 0.0,
        "s3Stage50AttemptStartedAt": 0.0, "s3Stage50CheckTicks": 0, "s3Stage50Restarting": False,
        "s3WaitLoggedHouse": 0, "s3Stage50WaitLogged": False,
        "S3House1RequiredKills": 3, "S3House2RequiredKills": 3, "S3ArrivalRadius": 10.0,
        "S3House1X": HOUSE1[0], "S3House1Y": HOUSE1[1], "S3House1Z": HOUSE1[2],
        "S3House2X": HOUSE2[0], "S3House2Y": HOUSE2[1], "S3House2Z": HOUSE2[2],
        "S3WitnessRadius": 20.0, "S3TalkRadius": 6.0, "TalkLeaveRadius": 15.0,
        "SceneOpenCheckSeconds": 1.5, "MaxSceneRestarts": 3,
        "S3House1Bloatflies": None, "S3House2Bloatflies": None, "s3SpawnedHouse1": None, "s3SpawnedHouse2": None,
        "Math": type("M", (), {"Sqrt": staticmethod(math.sqrt)}),
        "Utility": type("U", (), {"GetCurrentRealTime": staticmethod(lambda: 500.0)}),
        "Game": type("G", (), {"GetPlayer": staticmethod(lambda: player)}),
        "Trace": log.append, "ResolveCodsworth": lambda: cods,
        "EffectiveStage": lambda: ns["applied"],
        "SetStage": stages.append, "SetObjectiveCompleted": lambda *a: None,
        "ShouldUseMessageBox": lambda: False,
        "ResolveActiveCodsworthScene": lambda *a: scene,
        "RegisterForRemoteEvent": lambda *a: None, "EnsureCodsworthAlias": lambda *a: None,
        "StartTimer": lambda seconds, timer_id: timers.append((seconds, timer_id)),
        "CancelTimer": lambda timer_id: None,
        "CompleteS3AndPointToConcord": lambda: log.append("POINTED"),
        "CountDeadActors": lambda actors: 0,
        "S3HideInsectsWhenEmpty": False,     # fix3: this harness keeps the pre-fix3 objectives (test_fix3_scripts)
    }
    cods.AllowPCDialogue = lambda on: None
    cods.BlockActivation = lambda a, b: None

    def start_house2():
        ns["s3House2Started"] = True
        cods.x, cods.y, cods.z = HOUSE2                        # he walks on and stands at house 2
        return True

    ns["StartS3House2Search"] = start_house2
    ns.update(over)
    text = script()
    # the three helpers are loaded only where the script has them, so the cases below fail on the code before fix1 by
    # what it does (it advances and starts the talk at 425 m), not by a missing name
    names = [name for name in ("IsPlayerWithCodsworth", "PlayerCodsworthDistance", "NoteS3WaitsForPlayer",
                               "CloseSearchForConcordFirst", "InsectObjectiveHidden", "ShowInsectObjective",
                               "CompleteInsectObjective") if "Function " + name + "(" in text]
    psc_mini.load(text, ["IsActorNearS3House", "GetCodsworthHouseDist", "IsArrivedAtS3House"] + names
                  + ["StartS3Stage50Scene", "RestartOrCompleteS3Stage50Scene", "UpdateS3HouseSearchProgress"], ns)
    return ns, cods, player, scene, log, stages


class SecondTalkNeedsThePlayerTests(unittest.TestCase):
    def test_the_13_dec_case_player_on_a_far_roof_nothing_advances_and_no_talk_opens(self):
        ns, cods, player, scene, log, stages = search_harness()
        player.x, player.y, player.z = ROOF
        for _ in range(5):
            ns["UpdateS3HouseSearchProgress"]()
        self.assertEqual(stages, [])
        self.assertFalse(ns["s3House1Cleared"])
        self.assertEqual(scene.starts, 0)
        waits = [line for line in log if "waits_for_player=true" in line]
        self.assertEqual(len(waits), 1, log)                   # one line per decision, not one per pass
        self.assertIn("house=1", waits[0])

    def test_from_indoors_or_with_codsworth_not_loaded_nothing_counts(self):
        ns, cods, player, scene, log, stages = search_harness()
        player.interior = True                                 # in the museum: even standing "at" his coordinates
        ns["UpdateS3HouseSearchProgress"]()
        self.assertEqual((stages, scene.starts), ([], 0))
        ns, cods, player, scene, log, stages = search_harness()
        cods.loaded = False
        ns["UpdateS3HouseSearchProgress"]()
        self.assertEqual((stages, scene.starts), ([], 0))
        ns, cods, player, scene, log, stages = search_harness()
        player.world = "another world"                         # the distance reads float max
        ns["UpdateS3HouseSearchProgress"]()
        self.assertEqual((stages, scene.starts), ([], 0))

    def test_with_the_player_at_the_houses_the_chain_runs_and_the_talk_waits_for_six_metres(self):
        ns, cods, player, scene, log, stages = search_harness()
        player.x = HOUSE1[0] + 12.0                            # with him at house 1
        ns["UpdateS3HouseSearchProgress"]()
        self.assertEqual(stages, [34])
        self.assertTrue(ns["s3House2Started"])
        ns["UpdateS3HouseSearchProgress"]()                    # Codsworth at house 2, the player 54 m back at house 1
        self.assertEqual(stages, [34])
        self.assertTrue(any("house=2 waits_for_player=true" in line for line in log), log)
        player.x, player.y, player.z = HOUSE2[0] + 12.0, HOUSE2[1], HOUSE2[2]     # follows: 12 m from him
        ns["UpdateS3HouseSearchProgress"]()
        self.assertEqual(stages, [34, 40, 50])
        self.assertEqual(scene.starts, 0)                      # 12 m is not "with him" for a talk
        self.assertEqual(sum("stage 50 scene waits_for_player=true" in line for line in log), 1)
        ns["UpdateS3HouseSearchProgress"]()
        self.assertEqual(scene.starts, 0)
        self.assertEqual(sum("stage 50 scene waits_for_player=true" in line for line in log), 1)
        player.x = HOUSE2[0] + 4.0                             # walks up
        ns["UpdateS3HouseSearchProgress"]()
        self.assertEqual(scene.starts, 1)
        started = [line for line in log if "stage 50 scene started" in line]
        self.assertEqual(len(started), 1)
        self.assertIn("player_d=4.0", started[0])
        ns["UpdateS3HouseSearchProgress"]()
        self.assertEqual(scene.starts, 1)                      # once

    def test_a_restart_is_dropped_when_the_player_left_and_the_talk_waits_again(self):
        ns, cods, player, scene, log, stages = search_harness(
            s3House1Cleared=True, s3House2Started=True, s3House2Cleared=True, applied=50,
            s3Stage50SceneStarted=True, s3Stage50Pending=True)
        cods.x, cods.y, cods.z = HOUSE2
        scene.playing = True
        player.x, player.y, player.z = ROOF
        ns["RestartOrCompleteS3Stage50Scene"]("dialogue_menu_timeout")
        self.assertEqual((scene.starts, scene.stops), (0, 1))
        self.assertFalse(ns["s3Stage50Pending"])
        self.assertFalse(ns["s3Stage50SceneStarted"])
        self.assertTrue(any("scene_restart skipped reason=player_away" in line for line in log), log)
        player.x, player.y, player.z = HOUSE2[0] + 3.0, HOUSE2[1], HOUSE2[2]
        ns["UpdateS3HouseSearchProgress"]()                    # back with him: the talk starts
        self.assertEqual(scene.starts, 1)

    def test_concord_first_closes_the_search_without_a_talk(self):
        """13 Dec: the player ran to Concord during the search. Fallout 4 closes the Sanctuary steps there and skips
        Codsworth's pointer; ours must not leave him waiting at a house with the search on the list for good."""
        ns, cods, player, scene, log, stages = search_harness(concordCleared=True)
        player.x, player.y, player.z = ROOF
        for _ in range(3):
            ns["UpdateS3HouseSearchProgress"]()
        self.assertTrue(ns["completed"])
        self.assertEqual(stages, [100])
        self.assertEqual(scene.starts, 0)
        self.assertEqual(ns["hidden_objectives"], [(30, False), (32, False), (34, False)])
        self.assertEqual(sum("search closed by=concord_first" in line for line in log), 1)
        self.assertEqual(log.count("QUEST COMPLETE"), 1)
        self.assertNotIn("POINTED", log)                       # no "Investigate Concord" from him: it was given there

    def test_concord_first_then_the_first_talk_closes_before_the_search_starts(self):
        """Second reader: Concord reached before any talk, then the first talk (stage 30, no search yet). The search must
        not start for one pass (two objectives shown, Codsworth sent to house 1) only to be closed by the next."""
        ns, cods, player, scene, log, stages = search_harness(
            concordCleared=True, s3House1Started=False, applied=30, s3Stage=30,
            StartS3House1Search=lambda: log.append("SEARCH STARTED"))
        for _ in range(3):
            ns["UpdateS3HouseSearchProgress"]()
        self.assertNotIn("SEARCH STARTED", log)
        self.assertTrue(ns["completed"])
        self.assertEqual(stages, [100])
        self.assertEqual(sum("search closed by=concord_first" in line for line in log), 1)
        self.assertEqual(log.count("QUEST COMPLETE"), 1)
        # and before stage 30 (no talk yet) nothing is closed: the first talk stays open to the player
        ns, cods, player, scene, log, stages = search_harness(
            concordCleared=True, s3House1Started=False, applied=10, s3Stage=10)
        ns["UpdateS3HouseSearchProgress"]()
        self.assertFalse(ns["completed"])
        self.assertEqual(stages, [])

    def test_the_first_talks_restart_also_needs_the_player(self):
        text = psc_mini.function_text(script(), "RestartOrFailCodsworthScene")[1]
        guard = text.index("!IsPlayerWithCodsworth(TalkLeaveRadius)")
        self.assertLess(guard, text.index("scn.Start()"))
        self.assertIn('"+player_away"', text)


class CameraGuardTests(unittest.TestCase):
    def guard(self, distance):
        cods = base.Ref(*base.SPOT)
        cods.GetAngleZ = lambda: 0.0
        player = base.Ref(base.SPOT[0], base.SPOT[1] - distance, base.SPOT[2])   # south of him: clear of the house wall
        events = []
        player.SetPosition = lambda x, y, z: events.append(("SetPosition", x, y, z))
        player.SetAngle = lambda x, y, z: events.append(("SetAngle", z))
        ns = {"MinTalkCameraDistance": 1.65, "SafeTalkCameraDistance": 1.85, "CameraGuardInside": 0.75,
              "Trace": lambda line: events.append(("log", str(line))),
              "Math": type("M", (), {"Sqrt": staticmethod(math.sqrt),
                                     "Sin": staticmethod(lambda d: math.sin(math.radians(d))),
                                     "Cos": staticmethod(lambda d: math.cos(math.radians(d))),
                                     "atan": staticmethod(lambda v: math.degrees(math.atan(v)))})}
        psc_mini.load(script(), ("EnsureSafeCodsworthCameraDistance",), ns)
        ns["EnsureSafeCodsworthCameraDistance"](player, cods)
        return events

    def test_a_45_cm_step_is_not_made(self):
        """13 Dec: the player stood 1.40 m from him and was set to 1.85 m: a loading screen at the first talk."""
        for distance in (1.40, 1.0, 0.76):
            events = self.guard(distance)
            self.assertEqual([e for e in events if e[0] != "log"], [], distance)
            lines = [e[1] for e in events if e[0] == "log"]
            self.assertEqual(len(lines), 1, distance)
            self.assertIn("camera_guard no_move reason=small_step", lines[0])

    def test_inside_the_chassis_the_move_is_made_with_a_line_before_it(self):
        events = self.guard(0.62)
        kinds = [e[0] for e in events]
        self.assertEqual(kinds.count("SetPosition"), 1)
        at = kinds.index("SetPosition")
        self.assertEqual(events[at - 1][0], "log")
        self.assertIn("player_move by=camera_guard kind=SetPosition", events[at - 1][1])

    def test_a_normal_walk_up_writes_nothing(self):
        self.assertEqual(self.guard(2.0), [])


class Clock:
    def __init__(self):
        self.now = 300.0

    def GetCurrentRealTime(self): return self.now


def tick_harness(start_distance):
    ns, cods, log, objectives = base.harness()
    clock = Clock()
    player = base.player_at(start_distance)
    reads, timers, guards = [], [], []
    plain_distance = player.GetDistance
    player.GetDistance = lambda other: (reads.append(1), plain_distance(other))[1]
    ns["Utility"] = clock
    ns["Game"] = type("G", (), {"GetPlayer": staticmethod(lambda: player),
                                "IsMovementControlsEnabled": staticmethod(lambda: True)})
    ns["StartTimer"] = lambda seconds, timer_id: timers.append((seconds, timer_id))
    real_guard = ns["GuardCodsworthGround"]
    ns["GuardCodsworthGround"] = lambda p: (guards.append(1), real_guard(p))[1]
    psc_mini.load(script(), ("WorldTick", "NearApproachTick", "UpdateNearTick"), ns)
    return ns, cods, player, log, reads, timers, guards, clock


class NearTickTests(unittest.TestCase):
    def test_far_from_him_the_tick_stays_at_one_second(self):
        ns, cods, player, log, reads, timers, guards, clock = tick_harness(60.0)
        ns["WorldTick"]()
        self.assertEqual(timers, [(1.0, 7)])
        self.assertFalse(ns["nearTickOn"])

    def test_inside_30_m_the_tick_is_a_quarter_second_and_three_of_four_passes_are_one_read(self):
        ns, cods, player, log, reads, timers, guards, clock = tick_harness(25.0)
        ns["WorldTick"]()                                      # a full pass turns near mode on
        self.assertEqual(timers, [(0.25, 7)])
        self.assertEqual(sum("near tick on=True" in line for line in log), 1)
        for _ in range(3):
            del reads[:], guards[:]
            ns["WorldTick"]()
            self.assertEqual((len(reads), guards), (1, []))    # lean: one distance read, no ground pass
            self.assertEqual(timers[-1], (0.25, 7))
        del guards[:]
        ns["WorldTick"]()                                      # every fourth pass is a full one
        self.assertEqual(guards, [1])
        self.assertEqual(sum("near tick on=" in line for line in log), 1)

    def test_a_sprinting_player_is_greeted_between_5_m_and_3_m(self):
        """13 Dec: 5.318 m at one tick, 1.4 m at the next. At 7 m/s a quarter-second look is 1.75 m of running."""
        for start in (12.0, 11.3, 10.6, 9.9):
            ns, cods, player, log, reads, timers, guards, clock = tick_harness(start)
            greeted_at = None
            for _ in range(40):
                ns["WorldTick"]()
                if cods.activated:
                    greeted_at = player.x - base.SPOT[0]
                    break
                player.x -= 7.0 * timers[-1][0]
                clock.now += timers[-1][0]
            self.assertIsNotNone(greeted_at, start)
            self.assertLessEqual(greeted_at, 5.0, start)
            self.assertGreaterEqual(greeted_at, 3.0, start)
            line = [text for text in log if "approach greet d=" in text][0]
            self.assertIn("near_tick=True", line)
            self.assertIn("near_ticks=", line)
            ns["WorldTick"]()
            self.assertEqual(len(cods.activated), 1, start)    # once
            self.assertEqual(timers[-1], (1.0, 7), start)      # and the quarter-second look ends with it

    def test_near_mode_ends_when_the_player_walks_away_or_a_talk_was_seen(self):
        ns, cods, player, log, reads, timers, guards, clock = tick_harness(25.0)
        ns["WorldTick"]()
        player.x = base.SPOT[0] + 45.0
        for _ in range(4):
            ns["WorldTick"]()
        self.assertFalse(ns["nearTickOn"])
        self.assertEqual(timers[-1], (1.0, 7))
        self.assertEqual(sum("near tick on=False" in line for line in log), 1)
        ns, cods, player, log, reads, timers, guards, clock = tick_harness(25.0)
        ns["dialogueSeen"] = True
        ns["WorldTick"]()
        self.assertEqual(timers, [(1.0, 7)])


class OneActivationAtATimeTests(unittest.TestCase):
    def harness(self):
        ns, cods, log, objectives = base.harness()
        clock = Clock()
        handled = []
        ns.update({"talkActivateBusyAt": 0.0, "TalkActivateBusyMax": 5.0, "Utility": clock})
        ns["HandleTalkActivate"] = lambda sender, who: handled.append((sender, who))
        psc_mini.load(script(), ("ObjectReference.OnActivate",), ns)
        return ns, cods, log, handled, clock

    def test_the_greeting_does_not_fire_into_the_players_own_e_press(self):
        """13 Dec: the player pressed E at 1.40 m; the greeting's request came 0.03 s later, while the first was still
        being handled, and the scene was asked for twice."""
        ns, cods, log, handled, clock = self.harness()
        player = base.player_at(1.4)
        seen = {}

        def while_handling(sender, who):
            handled.append((sender, who))
            seen["busy"] = ns["talkActivateBusy"]
            ns["CheckCodsworthApproach"](player)                # the tick lands inside 5 m now
            ns["OnActivate"](cods, player)                      # and any second request arrives now
        ns["HandleTalkActivate"] = while_handling
        ns["OnActivate"](cods, player)
        self.assertTrue(seen["busy"])
        self.assertEqual(len(handled), 1)                      # one talk request, not two
        self.assertEqual(cods.activated, [])                   # the greeting did not activate anything
        self.assertTrue(ns["approachGreetDone"])
        self.assertTrue(any("approach greet skipped reason=activation_in_flight" in line for line in log), log)
        self.assertTrue(any("activate ignored reason=activation_in_flight" in line for line in log), log)
        self.assertFalse(ns["talkActivateBusy"])               # released when the first is done

    def test_the_flag_has_a_safety_timer(self):
        ns, cods, log, handled, clock = self.harness()
        ns["talkActivateBusy"], ns["talkActivateBusyAt"] = True, clock.now - 5.5     # left set by a lost call
        ns["OnActivate"](cods, base.player_at(2.0))
        self.assertEqual(len(handled), 1)
        self.assertTrue(any("busy flag dropped by safety timer" in line for line in log), log)
        ns["talkActivateBusy"], ns["talkActivateBusyAt"] = True, clock.now + 50.0    # a clock from another launch
        ns["OnActivate"](cods, base.player_at(2.0))
        self.assertEqual(len(handled), 2)

    def test_a_load_clears_the_flag_and_the_near_tick(self):
        text = psc_mini.function_text(script(), "Actor.OnPlayerLoadGame")[1]
        for line in ("talkActivateBusy = False", "nearTickOn = False", "s3WaitLoggedHouse = 0"):
            self.assertIn(line, text)

    def test_the_player_talking_first_is_one_log_line(self):
        ns, cods, log, objectives = base.harness(dialogueSeen=True)
        ns["CheckCodsworthApproach"](base.player_at(3.0))
        ns["CheckCodsworthApproach"](base.player_at(3.0))
        self.assertEqual(sum("approach greet skipped reason=player_talked_first" in line for line in log), 1)


if __name__ == "__main__":
    unittest.main()
