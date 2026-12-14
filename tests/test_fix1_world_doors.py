"""Load doors after the owner's run of 13 Dec 2026, 18:03 (fix1, world lane).

What that run showed, as synthetic cases:
  1. every exit through a load door showed three loading-menu cycles, every entry one;
  2. the player was once put inside the museum with one loading screen and no door line in any log.

FO4SF_LoadDoorQuest's production Papyrus runs through tests/psc_mini.py. The stand-in player counts every MoveTo,
SetPosition and SetAngle made on it: in the run each exit made three such calls and showed three loading-menu cycles,
each entry one and one. That the game shows one cycle per call is the reading of that run, not something this test
can prove; the test proves the number of calls and that each has its own log line first.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import psc_mini  # noqa: E402

ROOF_OUT = (-1990.58, -1724.19, 97.56)
ROOF_IN = (-21.9, 8.68, 9.15)


def script():
    return psc_mini.read_script("doors", "FO4SF_LoadDoorQuest.psc")


class Anchor:
    def __init__(self, pos, heading=0.0, interior=False, cell="anchor cell"):
        self.pos, self.heading, self.interior, self.cell = pos, heading, interior, cell

    def GetPositionX(self): return self.pos[0]
    def GetPositionY(self): return self.pos[1]
    def GetPositionZ(self): return self.pos[2]
    def GetAngleZ(self): return self.heading
    def GetParentCell(self): return self.cell
    def GetFormID(self): return 0x040A775B
    def Enable(self, fade=False): pass
    def __str__(self): return "[anchor]"


class Player:
    def __init__(self, events, pos, heading, interior, cell):
        self.events, self.pos, self.heading, self.interior, self.cell = events, pos, heading, interior, cell

    def GetPositionX(self): return self.pos[0]
    def GetPositionY(self): return self.pos[1]
    def GetPositionZ(self): return self.pos[2]
    def GetAngleZ(self): return self.heading
    def IsInInterior(self): return self.interior
    def Is3DLoaded(self): return True
    def IsInScene(self): return False
    def GetParentCell(self): return self.cell
    def GetWorldSpace(self): return None if self.interior else "runtime world"

    def MoveTo(self, anchor, dx=0.0, dy=0.0, dz=0.0, match=True, rot=False):
        self.events.append(("move", "MoveTo"))
        self.pos, self.interior, self.cell = anchor.pos, anchor.interior, anchor.cell
        if match:
            self.heading = anchor.heading

    def SetPosition(self, x, y, z):
        self.events.append(("move", "SetPosition"))
        self.pos = (x, y, z)

    def SetAngle(self, x, y, z):
        self.events.append(("move", "SetAngle"))
        self.heading = z


class Door:
    def __init__(self): self.done = []
    def NotifyControllerComplete(self, ok, reason): self.done.append((ok, str(reason)))


class Harness:
    def __init__(self, direction="out", anchor_heading=0.0, want_heading=0.0, dest=ROOF_OUT, use_dest=True):
        self.events, self.timers, self.clock = [], [], [500.0]
        self.direction, self.want_heading, self.dest, self.use_dest = direction, want_heading, dest, use_dest
        is_out = direction == "out"
        self.anchor = Anchor((-1275.31, 1305.28, 127.21) if is_out else (8.23, 0.0, -0.92), anchor_heading,
                             interior=not is_out)
        self.player = Player(self.events, (-20.5, 8.5, 9.19) if is_out else (-1990.6, -1724.2, 97.4), 135.0,
                             interior=is_out, cell="museum" if is_out else "surface")
        self.door = Door()
        h = self

        class Placement:
            @staticmethod
            def MovePlayerToExteriorAnchor(player, anchor, what, log_name, hold):
                h.log("place move=" + what + " frame=raw")
                player.MoveTo(anchor, 0.0, 0.0, 0.0, True, False)
                return True

            @staticmethod
            def SetPlayerMergedPosition(player, x, y, z, heading, off_x, off_y, what, log_name):
                player.SetPosition(x + off_x, y + off_y, z)    # the code before fix1 went through here
                player.SetAngle(0.0, 0.0, heading)
                h.log("place move=" + what + " frame=merged")
                return True

            HoldPlainBlackFrame = staticmethod(lambda: None)
            EndHeldTransferFade = staticmethod(lambda seconds=0.5: None)
            IsInsideMergedFootprint = staticmethod(lambda x, y: True)
            IsCoreCellMatch = staticmethod(lambda cell, anchor: True)

        self.ns = ns = {
            "TIMER_ARRIVAL": 1, "OutRetryAfterSeconds": 1.5, "LogName": "fo4sf_loaddoor", "EnableLog": True,
            "HeadingTolerance": 2.0, "DoorExplainsSeconds": 10.0, "BusyMaxSeconds": 20.0,
            "busy": False, "inFlight": False, "settlePending": False, "activeIsOut": False, "activeUseDestPos": False,
            "activeRequireCoreCell": True, "activeAttempt": 0, "activeMaxTries": 3, "activeWaitStep": 0,
            "activeMaxWaitSteps": 40, "activeTx": 0.0, "activeTy": 0.0, "activeTz": 0.0, "activeHeading": 0.0,
            "activePosTolSq": 25.0, "activeFallDrop": 6.0, "activeWaitStepSec": 0.25, "activeSettleSec": 0.35,
            "attemptStartedAt": 0.0, "activeDoor": None, "activeAnchor": None, "activeBeforeCell": None,
            "activeAnchorCell": None, "activeTargetPlugin": "", "activeTargetFormId": 0, "activeFallbackPlugin": "",
            "activeFallbackFormId": 0, "activeDirection": "in", "activeDoorTag": "museum_door", "lastReason": "",
            "activeStep": "", "lastDoorEndAt": 0.0, "lastDoorTag": "", "stepOneLogged": False,
            # fix2 (loads lane): the script's new variables and switches at their defaults (one move off), so these
            # tests keep describing the two-step way; tests/test_fix2_loads.py has the rest.
            "OneMove": False, "OneMoveTolerance": 0.5, "FadeInClosedSettle": 0.3, "FadeInLoadingWait": 6.0,
            "loadingMenuOpen": False, "loadingMenuClosedAt": 0.0, "activeLoadingCycles": 0, "activeMoves": 0,
            "activeOneMove": False, "fadeHeld": False, "fadeHoldAt": 0.0, "fadeHoldLogged": False, "fadeBeganAt": 0.0,
            "EnsureInitialized": lambda: None, "ResolvePrimaryAnchor": lambda *a: self.anchor,
            "ResolveRetryAnchor": lambda *a: self.anchor, "Log": self.log,
            "StartTimer": lambda seconds, timer_id: self.timers.append((seconds, timer_id)),
            "CancelTimer": lambda timer_id: None,
            "Utility": type("U", (), {"GetCurrentRealTime": staticmethod(lambda: self.clock[0])}),
            "Game": type("G", (), {"GetPlayer": staticmethod(lambda: self.player)}),
            "FO4SF_Placement": Placement,
        }
        text = script()
        names = ["BeginDoorTransition", "OnTimer", "ClearState", "FinishFailed", "IsTransitionReady", "ConfirmLanding",
                 "IsCoreCellMatch", "NeedsMoveTo", "AdvanceAttemptAndRetryMove", "FormatPos"]
        names += [n for n in ("ShiftToDestination", "HeadingOff", "IsBusy", "LogPlayerState", "OnMenuOpenCloseEvent",
                              "FadeMustWait", "AtDestination", "KeepOneMoveLanding")       # the last three: fix2
                  if ("Function " + n + "(" in text or "Event " + n + "(" in text)]
        if "Event Actor.OnLocationChange(" in text:
            names.append("Actor.OnLocationChange")
        psc_mini.load(text, names, ns)

    def log(self, line):
        self.events.append(("log", str(line)))

    def lines(self, part):
        return [e[1] for e in self.events if e[0] == "log" and part in e[1]]

    def moves(self):
        return [e[1] for e in self.events if e[0] == "move"]

    def begin(self):
        tag = "s5_roof_out" if self.direction == "out" else "s5_roof_in"
        return self.ns["BeginDoorTransition"](self.door, self.player, None, "FO4TerrainCore.esm", 0x0A775B, "", 0,
                                              self.direction, tag, self.use_dest, self.dest[0], self.dest[1],
                                              self.dest[2], self.want_heading, True, 25.0, 6.0, 3, 0.25, 40, 0.35)

    def run(self):
        self.begin()
        for _ in range(6):
            if not self.ns["inFlight"]:
                break
            self.clock[0] += 0.3
            self.ns["OnTimer"](1)
        return self.moves()


class LoadsPerDoorTests(unittest.TestCase):
    def test_an_exit_makes_two_moves_of_the_player_not_three(self):
        """13 Dec: three loading-menu cycles at 18:13:20, :23.0, :24.0 for one roof exit (and for the two others)."""
        h = Harness("out", anchor_heading=0.0, want_heading=0.0)
        self.assertEqual(h.run(), ["MoveTo", "SetPosition"])
        self.assertEqual(h.door.done, [(True, "")])
        self.assertEqual(h.player.pos, ROOF_OUT)
        self.assertEqual(h.player.heading, 0.0)                # the heading came with the first move
        self.assertEqual(len(h.lines("confirmed tag=s5_roof_out")), 1)
        shift = h.lines("FO4SF_LOADDOOR shift tag=s5_roof_out")
        self.assertEqual(len(shift), 1)
        self.assertIn("set_angle=False", shift[0])

    def test_an_entry_with_its_own_spot_makes_two(self):
        h = Harness("in", dest=ROOF_IN)
        self.assertEqual(h.run(), ["MoveTo", "SetPosition"])
        self.assertEqual(h.player.pos, ROOF_IN)

    def test_an_entry_without_its_own_spot_makes_one(self):
        h = Harness("in", use_dest=False)
        self.assertEqual(h.run(), ["MoveTo"])
        self.assertEqual(h.door.done, [(True, "")])

    def test_the_turn_is_still_made_when_the_anchor_faces_another_way(self):
        h = Harness("out", anchor_heading=90.0, want_heading=0.0)
        self.assertEqual(h.run(), ["MoveTo", "SetPosition", "SetAngle"])
        self.assertEqual(h.player.heading, 0.0)
        self.assertIn("set_angle=True", h.lines("FO4SF_LOADDOOR shift tag=")[0])

    def test_headings_compare_across_the_360_wrap(self):
        h = Harness()
        off = h.ns["HeadingOff"]
        self.assertAlmostEqual(off(359.5, 0.0), 0.5)
        self.assertAlmostEqual(off(181.0, -179.0), 0.0)
        self.assertAlmostEqual(off(10.0, 350.0), 20.0)
        h = Harness("out", anchor_heading=359.2, want_heading=0.0)
        self.assertEqual(h.run(), ["MoveTo", "SetPosition"])

    def test_every_move_of_the_player_has_its_own_line_before_it(self):
        for h in (Harness("out"), Harness("out", anchor_heading=90.0), Harness("in", dest=ROOF_IN)):
            h.run()
            named = 0
            for kind, text in h.events:
                if kind == "log" and ("player_move by=loaddoor kind=" in text):
                    named += 1
                elif kind == "move":
                    self.assertEqual(named, 1, (text, h.events))
                    named = 0
        h = Harness("out")
        h.run()
        self.assertEqual(len(h.lines("step1_arrived tag=s5_roof_out")), 1)
        self.assertIn("heading=0.0", h.lines("step1_arrived")[0])


class UnnamedMoveTests(unittest.TestCase):
    def test_a_loading_menu_with_no_door_in_flight_is_named_as_not_ours(self):
        """13 Dec 18:13:53: one loading screen, the player inside the museum, no door line anywhere."""
        h = Harness("out")
        h.ns["OnMenuOpenCloseEvent"]("LoadingMenu", True)
        h.ns["OnMenuOpenCloseEvent"]("LoadingMenu", False)
        h.ns["OnMenuOpenCloseEvent"]("DialogueMenu", True)     # not this script's business
        opened, closed = h.lines("loading_menu opened"), h.lines("loading_menu closed")
        self.assertEqual((len(opened), len(closed), len(h.events)), (1, 1, 2))
        for part in ("by_door=False", "busy=False", "interior=True", "cell=museum", "pos=-20.5", "rt=500.0"):
            self.assertIn(part, opened[0])

    def test_a_location_change_is_logged_the_same_way(self):
        h = Harness("out")
        h.ns["OnLocationChange"](h.player, "ConcordLocation", "MuseumLocation")
        line = h.lines("player_location_change")[0]
        self.assertIn("old=ConcordLocation new=MuseumLocation", line)
        self.assertIn("by_door=False", line)

    def test_during_a_transition_and_ten_seconds_after_it_the_door_is_named(self):
        h = Harness("out")
        h.begin()
        h.ns["OnMenuOpenCloseEvent"]("LoadingMenu", True)
        first = h.lines("loading_menu opened")[-1]
        self.assertIn("by_door=True", first)
        self.assertIn("tag=s5_roof_out step=moveto_anchor", first)
        h.clock[0] += 0.3
        h.ns["OnTimer"](1)                                     # the second step is made
        h.ns["OnMenuOpenCloseEvent"]("LoadingMenu", True)
        self.assertIn("step=settle", h.lines("loading_menu opened")[-1])
        # fix2 (loads lane): the loading menu closes, as a real one does. Before fix2 this test left it open and the
        # door confirmed anyway; an exit's fade in now waits for the close (tests/test_fix2_loads.py).
        h.ns["OnMenuOpenCloseEvent"]("LoadingMenu", False)
        h.clock[0] += 0.4
        h.ns["OnTimer"](1)                                     # confirmed
        self.assertFalse(h.ns["busy"])
        h.clock[0] += 9.0
        h.ns["OnMenuOpenCloseEvent"]("LoadingMenu", False)
        self.assertIn("by_door=True", h.lines("loading_menu closed")[-1])
        self.assertIn("last_tag=s5_roof_out", h.lines("loading_menu closed")[-1])
        h.clock[0] += 2.0
        h.ns["OnMenuOpenCloseEvent"]("LoadingMenu", True)
        self.assertIn("by_door=False", h.lines("loading_menu opened")[-1])

    def test_the_events_are_registered_with_the_load_event(self):
        body = psc_mini.function_text(script(), "RegisterLoadGameEvent")[1]
        self.assertIn('RegisterForRemoteEvent(player, "OnLocationChange")', body)
        self.assertIn('RegisterForMenuOpenCloseEvent("LoadingMenu")', body)


class BusyTests(unittest.TestCase):
    def test_busy_only_while_a_door_moves_the_player_and_never_past_the_safety_time(self):
        h = Harness("out")
        self.assertFalse(h.ns["IsBusy"]())
        h.begin()
        self.assertTrue(h.ns["IsBusy"]())
        h.clock[0] += 20.5                                     # a transition that never ended
        self.assertFalse(h.ns["IsBusy"]())
        h = Harness("out")
        h.run()
        self.assertFalse(h.ns["IsBusy"]())


if __name__ == "__main__":
    unittest.main()
