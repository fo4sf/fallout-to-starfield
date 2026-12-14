"""Loading menus at the lift exit and at exterior doors (fix2, loads lane, 14 Dec 2026).

What the owner's run of 13 Dec 2026 showed, as synthetic cases (no log text, no private data):
  1. the lift exit made six calls on the player (three MoveTo, one SetPosition, two SetAngle) and the log had six
     "loading menu opened" lines; Fallout 4 has one loading menu inside one black;
  2. every exterior door exit made three calls on the player and showed three loading menus; Fallout 4 one;
  3. an exit's fade in was asked whatever the LoadingMenu did, and a failed exit or a load in mid exit left the black up.

The production Papyrus runs here: FO4SF_PlacementLive and FO4SF_LoadDoorQuest through tests/psc_mini.py, and
FO4SF_NewGameQuest's exit on the harness of tests/test_v111_discovery_fixb.py (the hidden trip, D-WORLD-22).

What these tests cannot prove: that the game shows one loading menu per call on the player (the reading of that run),
that a heading survives a move in the game, and that a MoveTo with an offset lands inside the merged footprint in one
loading menu. The stand-in world models the reading of that run's log for the one-move cases: a core reference reads
raw-frame numbers and stands at those numbers plus the merge offset once it is in the player's world. Those are game
rows. The one-move switches are off by default for that reason.

Set FO4SF_FIX2_SRC to a checkout of the build before (its scripts folder) to see the checks fail on the old text.
"""
import math
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import psc_mini  # noqa: E402
import test_fix1_world_doors as fix1_doors  # noqa: E402

from tests import test_v111_discovery_fixb as fixb  # noqa: E402

OLD_SRC = os.environ.get("FO4SF_FIX2_SRC")
if OLD_SRC:
    os.environ["FO4SF_TRACE_WORLD_SRC"] = OLD_SRC              # psc_mini.read_script reads the old text too

MERGE = (-1200.0, -2700.0)
ROOF_OUT = fix1_doors.ROOF_OUT
ROOF_IN = fix1_doors.ROOF_IN
LIVE_NAMES = ("HeadingOff", "LogLive", "IsAtSpot", "TurnIfNeeded", "SetPlayerMergedPositionKeepHeading",
              "MovePlayerToExteriorAnchorKeepHeading", "MovePlayerToMergedSpot")


def inside_footprint(x, y):
    return (-4400.0 <= x <= 2000.0) and (-5900.0 <= y <= 500.0)


def has_live_script():
    return os.path.exists(os.path.join(psc_mini.source_root(), "scripts", "newgame", "FO4SF_PlacementLive.psc"))


def load_live(placement, log):
    """The production FO4SF_PlacementLive as an object; placement is the test's FO4SF_Placement, log takes its lines."""
    ns = {"FO4SF_Placement": placement,
          "Debug": SimpleNamespace(OpenUserLog=lambda name: None, TraceUser=lambda name, msg: log(str(msg)))}
    psc_mini.load(psc_mini.read_script("newgame", "FO4SF_PlacementLive.psc"), LIVE_NAMES, ns)
    return SimpleNamespace(**{name: ns[name] for name in LIVE_NAMES})


class Fades:
    """FO4SF_Placement's fade calls, counted, with the real footprint rule."""

    def __init__(self, log):
        self.log, self.begun, self.held, self.ended = log, 0, 0, []

    def ToMergedX(self, x, off=MERGE[0]): return x + off
    def ToMergedY(self, y, off=MERGE[1]): return y + off
    def IsInsideMergedFootprint(self, x, y): return inside_footprint(x, y)
    def IsCoreCellMatch(self, cell, anchor): return True
    def BeginHeldTransferFade(self): self.begun += 1
    def HoldPlainBlackFrame(self): self.held += 1
    def EndHeldTransferFade(self, seconds=0.5): self.ended.append(seconds)

    def MovePlayerToExteriorAnchor(self, player, anchor, what, log_name="x", hold=True):
        ax, ay = anchor.GetPositionX(), anchor.GetPositionY()
        self.log("place move=" + what + " frame=raw")
        if inside_footprint(ax, ay):
            self.log("place refused reason=inside_merged_footprint move=" + what)
            return False
        if hold:
            self.BeginHeldTransferFade()
        player.MoveTo(anchor, 0.0, 0.0, 0.0, True, False)
        return True


# ---------------------------------------------------------------------------------------------------------------------
# FO4SF_PlacementLive
# ---------------------------------------------------------------------------------------------------------------------

class Body:
    def __init__(self, pos=(0.0, 0.0, 0.0), heading=0.0, world="runtime world"):
        self.pos, self.heading, self.world, self.calls = pos, heading, world, []

    def GetPositionX(self): return self.pos[0]
    def GetPositionY(self): return self.pos[1]
    def GetPositionZ(self): return self.pos[2]
    def GetAngleZ(self): return self.heading
    def GetParentCell(self): return None
    def GetWorldSpace(self): return self.world
    def Enable(self, fade=False): self.calls.append(("Enable",))
    def SetPosition(self, x, y, z): self.calls.append(("SetPosition", x, y, z)); self.pos = (x, y, z)
    def SetAngle(self, x, y, z): self.calls.append(("SetAngle", z)); self.heading = z
    def MoveTo(self, target, dx=0.0, dy=0.0, dz=0.0, match=True, rot=False):
        self.calls.append(("MoveTo", target, dx, dy, dz, match))


@unittest.skipUnless(has_live_script(), "the build before fix2 has no FO4SF_PlacementLive: nothing to run")
class PlacementLiveTests(unittest.TestCase):
    def setUp(self):
        self.lines = []
        self.fades = Fades(self.lines.append)
        self.live = load_live(self.fades, self.lines.append)

    def test_one_move_is_the_anchor_plus_the_offset_to_the_spot(self):
        """13 Dec: the Vault 111 marker read its raw numbers and stood 14.4 m from the pad: raw plus the merge offset."""
        anchor, player = Body((-1275.31, 1305.28, 129.71)), Body()
        self.assertTrue(self.live.MovePlayerToMergedSpot(player, anchor, ROOF_OUT[0], ROOF_OUT[1], ROOF_OUT[2], "roof", "log"))
        moves = [c for c in player.calls if c[0] == "MoveTo"]
        self.assertEqual(len(moves), 1)
        _, target, dx, dy, dz, match = moves[0]
        self.assertIs(target, anchor)
        self.assertAlmostEqual(dx, ROOF_OUT[0] - (-1275.31 + MERGE[0]), places=3)      # 484.73
        self.assertAlmostEqual(dy, ROOF_OUT[1] - (1305.28 + MERGE[1]), places=3)       # -329.47
        self.assertAlmostEqual(dz, ROOF_OUT[2] - 129.71, places=3)
        self.assertTrue(match)
        self.assertEqual(self.fades.begun, 1)                    # the black first, then the move (Fallout 4's order)
        self.assertEqual(len([l for l in self.lines if l.startswith("place one_move=roof ")]), 1)
        self.assertEqual(player.calls.index(moves[0]), 0)        # nothing else is done to the player

    def test_the_footprint_guard_of_the_frozen_helper_is_kept(self):
        """2h-4: a MoveTo onto a marker authored at merged numbers hung the game. An anchor that reads inside the
        footprint is refused, as FO4SF_Placement refuses it; so is a spot that is not inside it."""
        player = Body()
        merged_anchor = Body((-2475.31, -1394.72, 127.21))
        self.assertFalse(self.live.MovePlayerToMergedSpot(player, merged_anchor, ROOF_OUT[0], ROOF_OUT[1], ROOF_OUT[2], "roof", "log"))
        self.assertFalse(self.live.MovePlayerToExteriorAnchorKeepHeading(player, merged_anchor, "back", "log", True))
        raw_anchor = Body((-1275.31, 1305.28, 129.71))
        self.assertFalse(self.live.MovePlayerToMergedSpot(player, raw_anchor, 5000.0, 900.0, 10.0, "off_map", "log"))
        self.assertEqual(player.calls, [])
        self.assertEqual(self.fades.begun, 0)                    # a refused move asks for no black
        refused = [l for l in self.lines if l.startswith("place refused reason=")]
        self.assertEqual(len(refused), 3)
        self.assertIn("reason=spot_outside_merged_footprint", refused[2])
        self.assertFalse(self.live.MovePlayerToMergedSpot(None, raw_anchor, 0.0, 0.0, 0.0, "none", "log"))

    def test_the_turn_is_made_only_when_the_heading_is_off(self):
        player = Body(heading=209.2)
        self.assertFalse(self.live.TurnIfNeeded(player, 210.0, 2.0, "pad", "log"))
        self.assertEqual(player.calls, [])
        self.assertTrue(self.live.TurnIfNeeded(player, 30.0, 2.0, "pad", "log"))
        self.assertEqual(player.calls, [("SetAngle", 30.0)])
        self.assertAlmostEqual(self.live.HeadingOff(359.5, 0.0), 0.5)
        self.assertAlmostEqual(self.live.HeadingOff(181.0, -179.0), 0.0)
        self.assertAlmostEqual(self.live.HeadingOff(10.0, 350.0), 20.0)
        turns = [l for l in self.lines if l.startswith("place turn=pad ")]
        self.assertEqual(len(turns), 2)                          # one line per decision, turned or not
        self.assertIn("set_angle=False", turns[0])
        self.assertIn("set_angle=True", turns[1])

    def test_a_position_set_keeps_the_heading_the_player_has(self):
        player = Body(heading=210.0)
        turned = self.live.SetPlayerMergedPositionKeepHeading(player, 0.0, 0.0, 100.0, 210.0, MERGE[0], MERGE[1], 2.0, "top", "log")
        self.assertFalse(turned)
        self.assertEqual(player.calls, [("SetPosition", -1200.0, -2700.0, 100.0)])
        player = Body(heading=90.0)
        self.assertTrue(self.live.SetPlayerMergedPositionKeepHeading(player, 0.0, 0.0, 100.0, 210.0, MERGE[0], MERGE[1], 2.0, "top", "log"))
        self.assertEqual([c[0] for c in player.calls], ["SetPosition", "SetAngle"])

    def test_the_way_back_can_keep_the_players_own_heading(self):
        anchor, player = Body((267.92, 888.81, 16.43)), Body(heading=210.0)
        self.assertTrue(self.live.MovePlayerToExteriorAnchorKeepHeading(player, anchor, "back", "log", False))
        self.assertEqual([c for c in player.calls if c[0] == "MoveTo"], [("MoveTo", anchor, 0.0, 0.0, 0.0, False)])
        self.assertEqual(self.fades.begun, 0)

    def test_at_spot(self):
        player = Body((-1990.4, -1724.0, 97.4))
        self.assertTrue(self.live.IsAtSpot(player, ROOF_OUT[0], ROOF_OUT[1], ROOF_OUT[2], 0.25, 6.0))
        self.assertFalse(self.live.IsAtSpot(player, ROOF_OUT[0] + 3.0, ROOF_OUT[1], ROOF_OUT[2], 0.25, 6.0))
        self.assertFalse(self.live.IsAtSpot(player, ROOF_OUT[0], ROOF_OUT[1], ROOF_OUT[2] + 7.0, 0.25, 6.0))
        self.assertFalse(self.live.IsAtSpot(None, 0.0, 0.0, 0.0, 25.0, 6.0))


# ---------------------------------------------------------------------------------------------------------------------
# FO4SF_LoadDoorQuest
# ---------------------------------------------------------------------------------------------------------------------

class LivePlayer(fix1_doors.Player):
    """The fix1 stand-in player with the offset honoured. An anchor in the player's world (anchor.live) stands at its
    raw numbers plus the merge offset; one that is not lands the player at its raw numbers (13 Dec, exit target)."""

    def MoveTo(self, anchor, dx=0.0, dy=0.0, dz=0.0, match=True, rot=False):
        self.events.append(("move", "MoveTo"))
        if getattr(self, "stuck", False):
            return                                            # the move did nothing
        base = anchor.pos
        if getattr(anchor, "live", False) and not anchor.interior:
            base = (anchor.pos[0] + MERGE[0], anchor.pos[1] + MERGE[1], anchor.pos[2])
        self.pos = (base[0] + dx, base[1] + dy, base[2] + dz)
        self.interior, self.cell = anchor.interior, anchor.cell
        if match:
            self.heading = anchor.heading


class Door(fix1_doors.Door):
    def ResetOnReload(self): self.done.append(("reload", ""))


class DoorHarness(fix1_doors.Harness):
    def __init__(self, direction="out", one_move=True, anchor_live=True, **kwargs):
        fix1_doors.Harness.__init__(self, direction, **kwargs)
        self.player.__class__ = LivePlayer
        self.door = Door()
        self.anchor.live = anchor_live
        self.anchor.GetWorldSpace = lambda: None if self.anchor.interior else "runtime world"
        self.fades = Fades(self.log)
        self.ns["FO4SF_Placement"] = self.fades
        if has_live_script():
            self.ns["FO4SF_PlacementLive"] = load_live(self.fades, self.log)
        self.ns["OneMove"] = one_move
        self.ns["RegisterLoadGameEvent"] = lambda: None
        if "Function ResetAfterReload(" in fix1_doors.script():
            psc_mini.load(fix1_doors.script(), ["ResetAfterReload"], self.ns)

    def tick(self, seconds=0.3):
        self.clock[0] += seconds
        self.ns["OnTimer"](1)

    def menu(self, opening):
        self.ns["OnMenuOpenCloseEvent"]("LoadingMenu", opening)


class OneMoveDoorTests(unittest.TestCase):
    def test_the_roof_door_goes_straight_to_the_roof_spot(self):
        """Fallout 4: one fade, one load, straight to the roof. Ours, 13 Dec: three loading menus per exit."""
        h = DoorHarness("out")
        self.assertEqual(h.run(), ["MoveTo"])
        for have, want in zip(h.player.pos, ROOF_OUT):
            self.assertAlmostEqual(have, want, places=3)
        self.assertEqual(h.door.done, [(True, "")])
        self.assertEqual((h.fades.begun, h.fades.ended), (1, [0.35]))
        self.assertEqual(len(h.lines("shift tag=s5_roof_out dir=out skipped=true reason=one_move_landed")), 1)
        self.assertIn("player_moves=1 loading_menus=0 one_move=True", h.lines("FO4SF_LOADDOOR loads tag=s5_roof_out")[0])

    def test_a_one_move_that_lands_elsewhere_is_put_right_by_the_set_position(self):
        """The anchor is not in the player's world (a fresh process): the player lands at its raw numbers plus the offset."""
        h = DoorHarness("out", anchor_live=False)
        self.assertEqual(h.run(), ["MoveTo", "SetPosition"])
        self.assertEqual(h.player.pos, ROOF_OUT)
        self.assertEqual(len(h.lines("FO4SF_LOADDOOR one_move missed tag=s5_roof_out")), 1)
        self.assertIn("player_moves=2", h.lines("FO4SF_LOADDOOR loads tag=")[0])
        self.assertIn("one_move=False", h.lines("FO4SF_LOADDOOR loads tag=")[0])
        self.assertEqual(h.door.done, [(True, "")])

    def test_a_one_move_with_the_wrong_heading_turns_and_does_not_set_the_position(self):
        h = DoorHarness("out", anchor_heading=90.0, want_heading=0.0)
        self.assertEqual(h.run(), ["MoveTo", "SetAngle"])
        self.assertEqual(h.player.heading, 0.0)

    def test_one_move_is_off_until_the_probe_passes(self):
        """Owner rule: a build that rests on a guess about the engine gets a probe first. The default is the two-step way."""
        text = fix1_doors.script()
        self.assertIn("bool Property OneMove = false Auto Const", text)
        # Const: read from the script, never from a save (a save from before fix2 cannot bring a 0 s safety in)
        self.assertIn("float Property FadeInLoadingWait = 6.0 Auto Const", text)
        self.assertIn("float Property FadeInClosedSettle = 0.3 Auto Const", text)
        self.assertIn("float Property OneMoveTolerance = 0.5 Auto Const", text)
        h = DoorHarness("out", one_move=False)
        self.assertEqual(h.run(), ["MoveTo", "SetPosition"])
        self.assertEqual(h.lines("place one_move="), [])
        self.assertIn("one_move=False", h.lines("player_move by=loaddoor kind=MoveTo")[0])
        self.assertIn("player_moves=2", h.lines("FO4SF_LOADDOOR loads tag=")[0])

    def test_an_entry_with_its_own_spot_is_one_move_too(self):
        h = DoorHarness("in", dest=ROOF_IN)
        self.assertEqual(h.run(), ["MoveTo"])
        for have, want in zip(h.player.pos, ROOF_IN):
            self.assertAlmostEqual(have, want, places=3)
        self.assertEqual((h.fades.begun, h.fades.ended), (0, []))    # an entry asks for no black of its own

    def test_a_retry_is_always_the_two_step_way(self):
        h = DoorHarness("out")
        h.player.stuck = True                                  # the one move did nothing: still in the museum
        h.begin()
        h.tick(1.6)                                            # past OutRetryAfterSeconds
        h.player.stuck = False
        h.tick(1.6)                                            # the retry's move (two-step) is asked
        for _ in range(4):
            if h.ns["inFlight"]:
                h.tick()
        self.assertEqual(h.door.done, [(True, "")])
        self.assertEqual(h.moves()[-1], "SetPosition")
        self.assertEqual(h.player.pos, ROOF_OUT)
        self.assertEqual(len(h.lines("place one_move=")), 1)   # asked once, never again on the retries


class DoorFadeTests(unittest.TestCase):
    def confirmed(self, h):
        return len(h.lines("FO4SF_LOADDOOR confirmed tag="))

    def to_the_confirm(self, h):
        h.begin()
        h.menu(True)                                           # the move's loading menu
        h.tick()                                               # arrived: the second step (or the landing kept)
        return h

    def test_no_fade_in_while_a_loading_menu_is_open(self):
        """Fallout 4: the picture comes back after the load (roof door: 1.8 s after the arrival), never under it."""
        h = self.to_the_confirm(DoorHarness("out", one_move=False))
        h.tick(0.4)                                            # the settle is over; the loading menu is still up
        self.assertEqual((h.fades.ended, self.confirmed(h)), ([], 0))
        self.assertTrue(h.ns["busy"])
        self.assertEqual(len(h.lines("FO4SF_LOADDOOR fade held tag=s5_roof_out why=loading_menu_open")), 1)
        h.tick(0.1)
        h.tick(0.1)
        self.assertEqual(len(h.lines("FO4SF_LOADDOOR fade held")), 1)       # one line, not one per pass
        h.menu(False)
        h.tick(0.1)                                            # closed 0.1 s ago: not settled yet
        self.assertEqual(h.fades.ended, [])
        h.tick(0.25)
        self.assertEqual((h.fades.ended, self.confirmed(h)), ([0.35], 1))
        self.assertFalse(h.ns["busy"])
        self.assertIn("loading_menus=1", h.lines("FO4SF_LOADDOOR loads tag=")[0])
        self.assertIn("fade_waited=True", h.lines("FO4SF_LOADDOOR loads tag=")[0])

    def test_the_black_is_asked_again_between_two_loading_menus(self):
        h = self.to_the_confirm(DoorHarness("out", one_move=False))
        held = h.fades.held
        h.menu(False)
        self.assertEqual(h.fades.held, held + 1)
        h.menu(True)                                           # the second step's loading menu
        h.menu(False)
        self.assertEqual(h.fades.held, held + 2)
        h.tick(0.4)
        self.assertEqual(self.confirmed(h), 1)
        self.assertIn("loading_menus=2", h.lines("FO4SF_LOADDOOR loads tag=")[0])

    def test_a_close_that_is_never_reported_costs_six_seconds_not_the_game(self):
        h = self.to_the_confirm(DoorHarness("out", one_move=False))
        h.tick(0.4)
        for _ in range(58):
            h.tick(0.1)
        self.assertEqual(h.fades.ended, [])                    # 5.8 s held
        for _ in range(4):
            h.tick(0.1)
        self.assertEqual((h.fades.ended, self.confirmed(h)), ([0.35], 1))
        self.assertEqual(len(h.lines("FO4SF_LOADDOOR fade release tag=s5_roof_out why=safety_timer")), 1)
        self.assertFalse(h.ns["loadingMenuOpen"])              # not believed any more: the next door does not wait

    def test_a_close_that_comes_in_while_the_fade_in_is_asked_does_not_ask_the_black_back(self):
        """Second reader, fix2: a script is open to its events while it calls another script. After the 6 s safety the
        real close can come in during the fade in's own call; with the flag still set it asked the black back, for good."""
        h = self.to_the_confirm(DoorHarness("out", one_move=False))
        seen = []

        def end(seconds=0.5):
            h.fades.ended.append(seconds)
            seen.append(h.fades.held)
            h.menu(False)                                      # the late close, inside the call
            seen.append(h.fades.held)

        h.fades.EndHeldTransferFade = end
        h.tick(0.4)
        for _ in range(62):
            h.tick(0.1)
        self.assertEqual(h.fades.ended, [0.35])
        self.assertEqual(seen[0], seen[1])                     # no black asked after the fade in
        self.assertFalse(h.ns["fadeHeld"] or h.ns["busy"])

    def test_an_entry_never_waits_for_the_fade(self):
        h = DoorHarness("in", one_move=False, use_dest=False)
        h.begin()
        h.menu(True)
        h.tick()
        self.assertEqual(h.door.done, [(True, "")])
        self.assertEqual((h.fades.begun, h.fades.ended), (0, []))

    def test_a_failed_exit_lifts_the_black(self):
        """Before fix2 a failed exit ended with the black still asked and nothing left to lift it."""
        h = DoorHarness("out", one_move=False)
        h.player.stuck = True
        h.begin()
        for _ in range(200):
            if not h.ns["inFlight"]:
                break
            h.tick(0.26)
        self.assertEqual(h.door.done[-1][0], False)
        self.assertEqual(h.fades.ended, [0.35])
        self.assertEqual(len(h.lines("FO4SF_LOADDOOR fade release tag=s5_roof_out why=transition_ended ok=False")), 1)
        self.assertFalse(h.ns["fadeHeld"])

    def test_an_anchor_inside_the_footprint_fails_and_lifts_the_black(self):
        h = DoorHarness("out")
        h.anchor.pos = (-2475.31, -1394.72, 127.21)            # reads merged numbers: refused both ways
        self.assertFalse(h.begin())
        self.assertEqual(h.moves(), [])
        self.assertEqual(h.door.done, [(False, "anchor_inside_footprint")])
        self.assertEqual(h.fades.ended, [0.35])
        self.assertEqual(len(h.lines("FO4SF_LOADDOOR one_move refused tag=s5_roof_out")), 1)

    def test_a_load_in_mid_exit_lifts_the_black(self):
        h = DoorHarness("out", one_move=False)
        h.begin()
        h.menu(True)
        self.assertTrue(h.ns["fadeHeld"])
        h.ns["ResetAfterReload"](h.player)
        self.assertEqual(h.fades.ended, [0.35])
        self.assertEqual(len(h.lines("FO4SF_LOADDOOR fade release tag=s5_roof_out why=load")), 1)
        self.assertFalse(h.ns["busy"] or h.ns["fadeHeld"] or h.ns["loadingMenuOpen"])
        h.ns["ResetAfterReload"](h.player)                     # a second load: nothing asked twice
        self.assertEqual(h.fades.ended, [0.35])

    def test_a_save_from_before_fix2_brings_the_new_variables_in_unset(self):
        h = DoorHarness("out", one_move=False)
        for name in ("loadingMenuOpen", "fadeHeld", "activeOneMove", "fadeHoldLogged"):
            self.assertIs(h.ns[name], False)
        for name in ("loadingMenuClosedAt", "fadeHoldAt"):
            self.assertEqual(h.ns[name], 0.0)
        self.assertEqual(h.run(), ["MoveTo", "SetPosition"])


# ---------------------------------------------------------------------------------------------------------------------
# FO4SF_NewGameQuest: the lift exit with the hidden trip
# ---------------------------------------------------------------------------------------------------------------------

def old_newgame_text():
    with open(os.path.join(OLD_SRC, "scripts", "newgame", "FO4SF_NewGameQuest.psc"), encoding="utf-8") as fh:
        return fh.read()


class LiftCase(fixb.FixBRideTests):
    """The first exit in mode 3 on the Fix B harness, with a heading the pad wants (210) that no anchor has."""

    SOURCE = old_newgame_text() if OLD_SRC else None
    WANT = 210.0
    DIRECT = False

    def setUp(self):
        fixb.FixBRideTests.setUp(self)
        self.ns["ArrivalHeading"] = self.WANT
        self.ns["ArrivalDirectBack"] = self.DIRECT
        self.target.heading = 75.0                             # the exit target's own rotation
        self.player.heading = 135.0
        if has_live_script():
            self.ns["FO4SF_PlacementLive"] = load_live(self.ns["FO4SF_Placement"], self.traces.append)

    def calls_on_the_player(self):
        p = self.player
        return len(p.moveto_calls), len(p.moves), len(getattr(p, "set_angle_calls", []))

    PAD = (-1200.0, -2700.0)                                   # the harness's ArrivalX/Y plus the merge offset

    def at_the_pad(self):
        return math.dist(self.player.pos[:2], self.PAD) < 0.01


# the inherited Fix B tests are run by their own module, not again here
for _name in [n for n in dir(fixb.FixBRideTests) if n.startswith("test_")]:
    setattr(LiftCase, _name, None)


class LiftHeadingTests(LiftCase):
    def test_the_first_exit_makes_four_calls_on_the_player_not_six(self):
        """13 Dec: MoveTo, MoveTo, SetAngle, MoveTo, SetPosition, SetAngle = six loading menus in about 15 s."""
        self.ride_out()
        self.assertEqual(self.calls_on_the_player(), (3, 1, 0))
        self.assertEqual(self.moved_to(), [self.target, self.room_marker, self.target])
        self.assertTrue(self.at_the_pad())
        self.assertEqual(self.player.heading, self.WANT)       # and still the pad's heading
        self.assertEqual(self.room_marker.heading, self.WANT)  # the marker was turned, not the player
        self.assertEqual(len(self.lines("arrival discovery hop heading carried ")), 1)
        decision = self.lines("surface place decision ")
        self.assertIn("set_position=True set_angle=False kept_heading=True", decision[-1])
        self.assertEqual(self.engine.banners, [("Vault 111 (core)", "landing")])     # D-WORLD-22: the trip is whole
        self.assertEqual(self.ns["arrivalHopPhase"], 3)
        self.assertEqual(self.ns["surfaceMoves"], 1)

    def test_a_heading_the_move_in_did_not_carry_is_set_once_in_the_start_room(self):
        move_to = self.player.MoveTo

        def no_rotation(target, dx=0.0, dy=0.0, dz=0.0, match=False, dead=False):
            move_to(target, dx, dy, dz, False, dead)           # the game ignores the rotation

        self.player.MoveTo = no_rotation
        where = []
        set_angle = self.player.SetAngle
        self.player.SetAngle = lambda *a: (where.append(self.player.interior), set_angle(*a))
        self.ride_out()
        self.assertEqual(self.calls_on_the_player(), (3, 1, 1))
        self.assertEqual(where, [True])                        # in the room, under the black, not at the top
        self.assertEqual(self.player.heading, self.WANT)
        self.assertEqual(len(self.lines("arrival discovery hop heading not_carried ")), 1)
        self.assertEqual(self.engine.banners, [("Vault 111 (core)", "landing")])

    def test_a_heading_lost_on_the_way_back_is_set_at_the_top_as_before(self):
        move_to = self.player.MoveTo

        def back_takes_the_anchors_rotation(target, dx=0.0, dy=0.0, dz=0.0, match=False, dead=False):
            move_to(target, dx, dy, dz, match or target is self.target, dead)

        self.player.MoveTo = back_takes_the_anchors_rotation
        self.ride_out()
        self.assertEqual(self.calls_on_the_player(), (3, 1, 1))
        self.assertEqual(self.player.heading, self.WANT)
        self.assertIn("set_position=True set_angle=True", self.lines("surface place decision ")[-1])

    def test_the_trip_waits_for_the_start_rooms_loading_menu(self):
        self.ride_to_the_transfer()
        self.tick(1.0)                                         # out to the start room
        self.assertEqual(self.ns["arrivalHopPhase"], 1)
        self.ns["landingLoadingMode"], self.ns["loadingMenuOpen"] = True, True
        for _ in range(10):
            self.tick()
        self.assertEqual(self.ns["arrivalHopPhase"], 1)        # 1.5 s: still waiting, no move under the loading menu
        self.assertEqual(len(self.lines("arrival discovery hop waits why=loading_menu_open")), 1)
        self.ns["loadingMenuOpen"] = False
        self.tick()
        self.assertEqual(self.ns["arrivalHopPhase"], 2)
        self.setUp()
        self.ride_to_the_transfer()
        self.tick(1.0)
        self.ns["landingLoadingMode"], self.ns["loadingMenuOpen"] = True, True
        self.tick(6.1)                                         # a close never reported: ArrivalHopWait ends the wait
        self.assertEqual(self.ns["arrivalHopPhase"], 2)

    def test_the_switch_off_is_the_build_before(self):
        self.ns["ArrivalHopCarriesHeading"] = False
        self.ride_out()
        self.assertEqual(self.calls_on_the_player(), (3, 1, 2))
        self.assertEqual(self.player.heading, self.WANT)


class LiveCore(fixb.Marker):
    """The core Vault 111 marker as the 13 Dec log reads it: once in the arrival world it stands at its merged spot
    (pos) and reads its raw numbers (pos minus the merge offset). pos is what the stand-in game and GetDistance use."""

    def GetPositionX(self): return self.pos[0] - (MERGE[0] if self.world is self.live_world else 0.0)
    def GetPositionY(self): return self.pos[1] - (MERGE[1] if self.world is self.live_world else 0.0)


class LiftDirectBackTests(LiftCase):
    DIRECT = True
    PAD = (-1267.78 + MERGE[0], 1293.08 + MERGE[1])            # rounded world numbers: the pad, 14.4 m from the marker

    def setUp(self):
        LiftCase.setUp(self)
        # a marker whose raw numbers read outside the footprint box, as the real one does (the harness's own record
        # spot, -10 -20, reads inside it and would be refused by the guard)
        self.ns.update(FallbackX=-1275.31, FallbackY=1305.28, FallbackZ=127.21,
                       ArrivalX=-1267.78, ArrivalY=1293.08, ArrivalZ=128.11)

        def core_cell_at_this_pad(pos):                        # the harness knows only its own pad
            if not self.player.interior and math.dist(pos[:2], self.PAD) < 1.0:
                self.player.cell = self.core_cell

        self.player.on_set_position = core_cell_at_this_pad
        self.core.__class__ = LiveCore
        self.core.live_world = self.surface_world
        self.core_takes_the_player = True
        self.landing_error = (0.0, 0.0)
        inner = self.player.MoveTo                              # the Fix B wrapper: move, then the stand-in game

        def move_to(target, dx=0.0, dy=0.0, dz=0.0, match=False, dead=False):
            if target is not self.core:
                return inner(target, dx, dy, dz, match, dead)
            if not self.core_takes_the_player:
                self.player.moveto_calls.append((target, dx, dy, dz))
                return None
            # the player lands at the marker's own spot plus the offset: undo the raw read the plain stand-in adds;
            # that spot is in the merged footprint, so the cell is a core cell (the stand-in marker has the cell of
            # the place it was moved from)
            inner(target, dx + MERGE[0] + self.landing_error[0], dy + MERGE[1] + self.landing_error[1], dz, match, dead)
            self.player.cell = self.core_cell
            return None

        self.player.MoveTo = move_to

    def test_the_way_back_is_one_move_to_the_pad(self):
        self.ride_out()
        self.assertEqual(self.calls_on_the_player(), (3, 0, 0))
        self.assertEqual(self.moved_to(), [self.target, self.room_marker, self.core])
        self.assertTrue(self.at_the_pad(), self.player.pos)
        self.assertEqual(self.player.heading, self.WANT)
        self.assertEqual(len(self.lines("surface direct back landed on_pad=True")), 1)
        self.assertIn("direct=True set_position=False set_angle=False", self.lines("surface place decision ")[-1])
        self.assertEqual(self.engine.banners, [("Vault 111 (core)", "landing")])     # the trip still lists the marker
        self.assertEqual(self.ns["arrivalHopPhase"], 3)
        self.assertEqual(self.ns["surfaceMoves"], 1)
        self.assertEqual(self.failures_logged(), [])

    def test_a_direct_move_that_does_nothing_goes_the_old_way_after_two_seconds(self):
        self.core_takes_the_player = False
        self.ride_out()
        self.assertEqual(self.moved_to(), [self.target, self.room_marker, self.core, self.target])
        self.assertEqual(self.calls_on_the_player(), (4, 1, 0))
        self.assertTrue(self.at_the_pad())
        self.assertEqual(self.player.heading, self.WANT)
        missed = self.lines("surface direct back missed: still inside after ")
        self.assertEqual(len(missed), 1)
        waited = float(missed[0].split("after ")[1].split(" s")[0])
        self.assertTrue(2.0 < waited < 2.4, waited)            # ArrivalDirectWait, then the next pass
        self.assertTrue(self.ns["surfaceDirectMissed"])
        self.assertEqual(self.ns["surfaceMoves"], 1)           # the old way after a miss spent no retry
        self.assertEqual(self.engine.banners, [("Vault 111 (core)", "landing")])
        self.assertEqual(self.failures_logged(), [])

    def test_a_direct_landing_off_the_pad_is_put_right(self):
        """The platform rises under the player's feet: 3 m off is not a landing (2 Dec: 2.4 m off was a flaw)."""
        self.landing_error = (3.0, 0.0)
        self.ride_out()
        self.assertEqual(self.calls_on_the_player(), (3, 1, 0))
        self.assertTrue(self.at_the_pad())
        self.assertEqual(len(self.lines("surface direct back landed on_pad=False")), 1)
        self.assertIn("direct=True set_position=True", self.lines("surface place decision ")[-1])

    def test_a_marker_that_is_not_in_the_arrival_world_is_never_the_target(self):
        self.ride_to_the_transfer()
        self.tick(1.0)                                         # out to the start room
        self.core.world = object()                             # taken away by something else meanwhile
        n = 0
        while self.stage < 40 and n < 60:
            self.tick()
            n += 1
        self.assertEqual(self.stage, 40)
        self.assertEqual(self.moved_to(), [self.target, self.room_marker, self.target])
        self.assertEqual(len(self.lines("surface direct back refused reason=core_marker_not_in_arrival_world")), 1)

    def test_a_failed_exit_and_a_load_drop_a_pending_direct_move(self):
        self.ns["surfaceDirectAt"], self.ns["surfaceDirectMissed"] = 123.0, True
        self.ns["ResetArrivalDiscoveryHop"]("load_recover")
        self.assertEqual((self.ns["surfaceDirectAt"], self.ns["surfaceDirectMissed"]), (0.0, False))


class LiftDefaultsTests(unittest.TestCase):
    @unittest.skipIf(OLD_SRC, "the build before has none of these switches")
    def test_what_is_on_and_what_waits_for_its_probe(self):
        text = psc_mini.read_script("newgame", "FO4SF_NewGameQuest.psc")
        self.assertIn("bool Property ArrivalHopCarriesHeading = true Auto Const", text)
        self.assertIn("bool Property ArrivalDirectBack = false Auto Const", text)    # probe first (owner rule)
        hop = psc_mini.function_text(text, "BeginArrivalDiscoveryHop")[1]
        self.assertIn("EnterStartRoom(player)", hop)                                  # D-WORLD-22: the trip is not removed
        surface = psc_mini.function_text(text, "Surface")[1]
        self.assertLess(surface.index("if arrivalHopPhase == 2"), surface.index("SurfaceDirectBack(player)"))
        direct = psc_mini.function_text(text, "SurfaceDirectBack")[1]
        self.assertIn("CoreVault111Marker()", direct)
        self.assertNotIn("SetPosition", direct)


if __name__ == "__main__":
    unittest.main()
