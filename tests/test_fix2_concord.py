"""Fix batch "fix2" (14 Dec 2026), lane "concord": the street fight after the roof, in Fallout 4's order.

Pure stdlib, synthetic data only: every box, ball and spot below is made up for the test (the real ones are read
from the player's own Fallout 4 files when the plugin is built and are never written into this repository). The
Papyrus functions under test are the real ones, run through the same translator and fakes as
tests/test_fix1_pa_concord.py. Every class here fails on the script as it stood at 1e197d2b (fix1) and passes
after this batch:

  1. the street raiders are the plugin's own placed actors, not copies made by the script
  2. they are switched on by entering a box and attack when a box is left (not by "suit on" / "z under 93 m")
  3. the Deathclaw comes by the first of three causes and the step ends only after it
  4. the fight does not need the power armor
  5. no wait can stall the mission: a refused move, an enemy out of reach, a player indoors, no creature record
  6. a plugin without the new data, the switch off, and a save from fix1 keep the fix1 behaviour
"""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from tests import test_r11_cell_independent_quest as r11  # noqa: E402
from tests import test_trace_pa_concord as t  # noqa: E402

MIN00_PSC = REPO_ROOT / "scripts" / "mission" / "FO4SF_Min00Quest.psc"
PARITY_MD = REPO_ROOT / "docs" / "powerarmor" / "PARITY.md"

# Synthetic shapes in the merged frame (not Fallout 4's numbers).
ROOF_BOX = (-1996.0, -1722.0, 100.0, 12.0, 15.0, 6.0, 30.0)          # centre, half sizes, turn in degrees
GUN_BOX = (-1998.0, -1720.0, 101.0, 3.0, 2.0, 1.5, 30.0)             # small box on the roof (enter)
DOOR_BOX = (-2030.0, -1690.0, 90.0, 2.5, 1.5, 1.5, 0.0)              # front door (enter and leave)
PIT = (-2070.0, -1640.0, 88.0, 17.0)
CLAW_SPOT = (-2069.0, -1641.0, 88.3)
SPOTS = [(-2050.0 - 4.0 * i, -1660.0 + 3.0 * i, 88.0 + 0.1 * i) for i in range(5)]

ON_ROOF = (-1990.0, -1715.0, 97.5)            # inside ROOF_BOX, outside GUN_BOX
AT_GUN = (-1998.0, -1720.0, 100.2)            # inside both
STREET = (-2030.0, -1670.0, 88.5)             # outside every box and the ball
AT_DOOR = (-2030.0, -1690.0, 89.0)            # inside DOOR_BOX
AT_PIT = (-2062.0, -1640.0, 88.0)             # inside the ball


def _box(kind, shape):
    cx, cy, cz, hx, hy, hz, deg = shape
    rad = math.radians(deg)
    return [float(kind), 0.0, cx, cy, cz, hx, hy, hz, math.cos(rad), math.sin(rad)]


class _Placed(r11._FakeActor):
    """A placed, initially disabled actor waiting in the plugin's holding cell at its own numbers."""

    def __init__(self, name, spot):
        super().__init__(name, spot[0], spot[1], spot[2], interior=True)
        self.unmerged_world = True            # another cell: the player's distance to it is "float max"
        self.enabled = False
        self.refuse = False
        self.loaded = True

    def MoveTo(self, target, ox=0.0, oy=0.0, oz=0.0, *_args):
        if self.refuse:
            return
        super().MoveTo(target, ox, oy, oz)
        self.unmerged_world = False

    def EnableNoWait(self, _fade=False):
        self.enabled = True

    def DisableNoWait(self, _fade=False):
        self.enabled = False

    def GetWorldSpace(self):
        return None if self.unmerged_world else "Commonwealth"


def _has(mh, word):
    return [ln for ln in mh.logs if word.lower() in ln.lower()]


def _mission(suit=True, claw=False, data=True, switch=True):
    """Preston's talk is over (a core was held). With suit=True the core, the suit and the gun steps are done."""
    mh = t.MissionRoofSteps()._mission()
    ns = mh.ns
    dead = r11._FakeActor("street_raider_0", -2050.0, -1650.0, 88.0, dead=True)
    ns["Raiders"], ns["raiderCleared"] = [dead], [False]
    ns["AdvanceS6PrestonGroupTalk"]()
    assert ns["s6FullStage"] == 50
    mh.fight = [_Placed(f"fight_{i}", SPOTS[i]) for i in range(5)]
    mh.claw = _Placed("deathclaw", CLAW_SPOT) if claw else None
    mh.armed = []
    ns["ArmRaiderForCombat"] = lambda a, idx: mh.armed.append((a.name, idx))
    if data:
        ns["EnableS7StreetFight"] = switch
        ns["S7FightActors"] = list(mh.fight)
        ns["S7FightSpots"] = [v for s in SPOTS for v in s]
        ns["S7FightBoxes"] = _box(0, GUN_BOX) + _box(0, DOOR_BOX) + _box(1, ROOF_BOX) + _box(1, DOOR_BOX)
        ns["S7DeathclawPit"] = list(PIT)
        ns["S7DeathclawSpot"] = list(CLAW_SPOT)
        ns["S7Deathclaw"] = mh.claw
        ns["S7DeathclawKills"] = 8
        ns["S7DeathclawFailsafeSeconds"] = 300.0
    _at(mh, ON_ROOF)
    if suit:
        ns["OnPowerArmorCoreInserted"]("t")
        ns["OnPowerArmorEntered"]("t")
        ns["OnMinigunTaken"]("t")
    return mh


def _at(mh, pos, interior=False):
    mh.player.x, mh.player.y, mh.player.z = pos
    mh.player.interior = interior


def _tick(mh, n=1):
    for _ in range(n):
        mh.ns["UpdateS7RoofSteps"](mh.player)


def _fight_started(claw=False, suit=True):
    """Raiders on (box at the gun), then the roof left: the attack is ordered."""
    mh = _mission(suit=suit, claw=claw)
    _at(mh, AT_GUN)
    _tick(mh)
    _at(mh, STREET)
    _tick(mh)
    assert mh.ns["s7WaveAttack"]
    return mh


class BoxShapes(unittest.TestCase):
    """The turned box and the ball are tested by numbers; the body, not only the feet, counts."""

    def test_a_turned_box_is_not_its_unturned_box(self):
        mh = _mission()
        ns = mh.ns
        ns["S7FightBoxes"] = _box(1, (0.0, 0.0, 10.0, 10.0, 2.0, 3.0, 90.0))
        # turned a quarter: long side now along y
        self.assertTrue(ns["S7InFightBox"](0.0, 9.0, 9.0, 0))
        self.assertFalse(ns["S7InFightBox"](9.0, 0.0, 9.0, 0))
        ns["S7FightBoxes"] = _box(1, (0.0, 0.0, 10.0, 10.0, 2.0, 3.0, 0.0))
        self.assertFalse(ns["S7InFightBox"](0.0, 9.0, 9.0, 0))
        self.assertTrue(ns["S7InFightBox"](9.0, 0.0, 9.0, 0))

    def test_the_turn_follows_the_clockwise_heading_rule(self):
        mh = _mission()
        ns = mh.ns
        # 30 degrees clockwise seen from above: the box's long y side points to (sin 30, cos 30).
        ns["S7FightBoxes"] = _box(1, (0.0, 0.0, 0.0, 1.0, 10.0, 5.0, 30.0))
        self.assertTrue(ns["S7InFightBox"](9.0 * 0.5, 9.0 * math.cos(math.radians(30.0)), 0.0, 0))
        self.assertFalse(ns["S7InFightBox"](-9.0 * 0.5, 9.0 * math.cos(math.radians(30.0)), 0.0, 0))

    def test_feet_just_under_a_box_still_count_because_the_body_is_in_it(self):
        mh = _mission()
        ns = mh.ns
        ns["S7FightBoxes"] = _box(0, (0.0, 0.0, 10.0, 2.0, 2.0, 1.0, 0.0))      # from 9 to 11
        self.assertTrue(ns["S7InFightBox"](0.0, 0.0, 8.0, 0))                   # body 8.0 to 9.8
        self.assertFalse(ns["S7InFightBox"](0.0, 0.0, 7.0, 0))                  # body 7.0 to 8.8
        self.assertFalse(ns["S7InFightBox"](0.0, 0.0, 11.5, 0))                 # feet above it

    def test_the_ball_is_a_ball(self):
        mh = _mission()
        ns = mh.ns
        _at(mh, (PIT[0] + 16.0, PIT[1], PIT[2] - 0.9))
        self.assertTrue(ns["S7InDeathclawBall"](mh.player))
        _at(mh, (PIT[0] + 13.0, PIT[1] + 13.0, PIT[2] - 0.9))                    # inside the square, outside the ball
        self.assertFalse(ns["S7InDeathclawBall"](mh.player))


class RaidersComeByTheBox(unittest.TestCase):
    """Fallout 4: entering a small box switches the raiders on; the suit alone does nothing."""

    def test_suit_and_gun_alone_do_not_bring_them(self):
        mh = _mission()
        _tick(mh, 5)
        self.assertFalse(mh.ns["s7FightOn"])
        self.assertFalse(mh.ns["s7WaveSpawned"])
        self.assertFalse(any(a.enabled for a in mh.fight))
        self.assertEqual(getattr(mh.player, "placed", []), [])                  # and no copy was made (fix1 stand-in)

    def test_the_box_at_the_gun_switches_on_the_plugins_own_five(self):
        mh = _mission()
        _at(mh, AT_GUN)
        _tick(mh)
        ns = mh.ns
        self.assertTrue(ns["s7FightOn"])
        self.assertEqual(ns["s7Wave"], mh.fight)
        for a, spot in zip(mh.fight, SPOTS):
            self.assertTrue(a.enabled)
            self.assertFalse(a.interior)
            self.assertAlmostEqual(a.x, spot[0], places=3)
            self.assertAlmostEqual(a.y, spot[1], places=3)
            self.assertAlmostEqual(a.z, spot[2], places=3)
            self.assertEqual(a.combat_starts, 0)                                # no attack order before the roof is left
        self.assertEqual(getattr(mh.player, "placed", []), [])
        self.assertEqual(len(_has(mh, "s7 fight on why=entered_box actors=5")), 1)
        self.assertEqual(len(_has(mh, "s7 fight raider ")), 5)
        self.assertEqual(len(_has(mh, "s7 wave spawned=5 failed=false standin=false placed_actors=true of=5 tries=1")), 1)
        self.assertEqual(len(mh.armed), 5)
        _tick(mh, 3)
        self.assertEqual(len(_has(mh, "s7 fight on")), 1)                       # once
        self.assertEqual(len(_has(mh, "s7 wave spawned=")), 1)
        self.assertFalse(ns["s7LeftRoof"])                                      # still on the roof

    def test_leaving_the_roof_box_orders_the_attack(self):
        mh = _mission()
        _at(mh, AT_GUN)
        _tick(mh)
        _at(mh, STREET)
        _tick(mh)
        ns = mh.ns
        self.assertTrue(ns["s7LeftRoof"])
        self.assertTrue(all(a.combat_starts == 1 for a in mh.fight))
        self.assertEqual(len(_has(mh, "s7 roof_left")), 1)
        self.assertIn("left_box=true", _has(mh, "s7 roof_left")[0].lower())
        self.assertEqual(len(_has(mh, "s7 wave attack ordered=5 alive=5")), 1)
        self.assertEqual(ns["s6FullStage"], 65)

    def test_high_on_the_roof_is_not_leaving(self):
        # fix1 used "z under 93 m": the box is the test now. A step to the far end of the roof box stays "on the roof".
        mh = _mission()
        _at(mh, AT_GUN)
        _tick(mh)
        _at(mh, (ROOF_BOX[0] + 4.0, ROOF_BOX[1] - 9.0, 94.5))
        _tick(mh, 3)
        self.assertFalse(mh.ns["s7LeftRoof"])
        self.assertTrue(all(a.combat_starts == 0 for a in mh.fight))

    def test_leaving_the_roof_without_the_small_box_switches_on_and_attacks(self):
        # Fallout 4's attack stage switches the raiders on first if that was missed.
        mh = _mission()
        _tick(mh)                                                               # on the roof, never at the gun
        _at(mh, STREET)
        _tick(mh)
        ns = mh.ns
        self.assertTrue(ns["s7FightOn"] and ns["s7LeftRoof"])
        self.assertEqual(len(_has(mh, "s7 fight on why=left_box")), 1)
        _tick(mh)
        self.assertTrue(all(a.enabled and a.combat_starts >= 1 for a in mh.fight))

    def test_the_gun_is_looked_at_again_once_the_body_is_loaded(self):
        mh = _mission()
        for a in mh.fight:
            a.loaded = False
        _at(mh, AT_GUN)
        _tick(mh)
        self.assertEqual(len(mh.armed), 5)
        _at(mh, STREET)
        _tick(mh)
        self.assertEqual(len(mh.armed), 5)                                      # not loaded: nothing looked at, no order
        self.assertTrue(all(a.combat_starts == 0 for a in mh.fight))
        for a in mh.fight:
            a.loaded = True
        _tick(mh, 4)
        self.assertEqual(len(mh.armed), 10)                                     # once more each, now that it is loaded
        _tick(mh, 8)
        self.assertEqual(len(mh.armed), 10)


class ShotFromTheRoof(unittest.TestCase):
    """Fallout 4 ends the step on the kills alone: the roof need not be left."""

    def test_all_five_killed_from_the_roof_end_the_step_there(self):
        mh = _mission()
        _at(mh, AT_GUN)
        _tick(mh)
        ns = mh.ns
        for a in mh.fight[:4]:
            a.dead = True
        _tick(mh)
        self.assertEqual(ns["s6FullStage"], 65)
        mh.fight[4].dead = True
        _tick(mh)
        self.assertFalse(ns["s7LeftRoof"])
        self.assertEqual(len(_has(mh, "s7 deathclaw trigger why=raiders_dead")), 1)
        self.assertEqual(ns["s6FullStage"], 80)

    def test_with_a_deathclaw_it_still_has_to_die(self):
        mh = _mission(claw=True)
        _at(mh, AT_GUN)
        _tick(mh)
        for a in mh.fight:
            a.dead = True
        _tick(mh, 3)
        self.assertTrue(mh.ns["s7ClawPlaced"])
        self.assertEqual(mh.ns["s6FullStage"], 65)
        mh.claw.dead = True
        _tick(mh)
        self.assertEqual(mh.ns["s6FullStage"], 80)

    def test_nothing_ends_before_the_raiders_were_switched_on(self):
        mh = _mission()
        _tick(mh, 10)                                                           # on the roof, never at the gun
        self.assertEqual(mh.ns["s6FullStage"], 65)


class WalkingBackDownThroughTheMuseum(unittest.TestCase):
    """Going indoors from the roof counts as leaving (as a trigger's leave event does); the raiders wait for the
    player to come out. fix1 gave up after 30 s and ticked the step."""

    def test_the_fight_waits_for_the_player_and_is_not_given_up(self):
        mh = _mission()
        _tick(mh)
        _at(mh, (0.0, 0.0, 0.0), interior=True)                                 # roof door, back into the museum
        _tick(mh, 120)
        ns = mh.ns
        self.assertTrue(ns["s7FightOn"] and ns["s7LeftRoof"])
        self.assertFalse(ns["s7WaveSpawned"])
        self.assertEqual(ns["s6FullStage"], 65)                                 # "Clear Concord" still open
        self.assertFalse(any(a.enabled for a in mh.fight))
        self.assertEqual(len(_has(mh, "s7 fight place waits reason=player_not_outdoors")), 1)
        self.assertEqual(_has(mh, "not_outdoors_since_roof_left"), [])
        _at(mh, AT_DOOR)                                                        # out by the front door
        _tick(mh)
        self.assertTrue(ns["s7WaveSpawned"])
        self.assertTrue(all(a.enabled and not a.interior for a in mh.fight))
        _tick(mh)
        self.assertTrue(all(a.combat_starts >= 1 for a in mh.fight))


class WithoutThePowerArmor(unittest.TestCase):
    """Fallout 4's boxes ask only for the end of Preston's talk: the fight works without suit and gun."""

    def test_front_door_in_and_out_gives_the_same_fight_and_the_step_ends(self):
        mh = _mission(suit=False)
        ns = mh.ns
        self.assertEqual(ns["s6FullStage"], 50)
        _at(mh, (0.0, 0.0, 0.0), interior=True)
        _tick(mh, 3)
        self.assertFalse(ns["s7FightOn"])
        _at(mh, AT_DOOR)
        _tick(mh)
        self.assertTrue(ns["s7FightOn"])
        self.assertFalse(ns["s7LeftRoof"])
        self.assertIn("in_suit=false", _has(mh, "s7 fight on")[0].lower())
        _at(mh, STREET)
        _tick(mh)
        self.assertTrue(ns["s7LeftRoof"])
        self.assertTrue(all(a.combat_starts == 1 for a in mh.fight))
        for a in mh.fight:
            a.dead = True
        _tick(mh)
        self.assertEqual(ns["s6FullStage"], 80)
        self.assertIn(120, mh.obj_done)
        self.assertIn(140, mh.obj_disp)
        self.assertEqual(len(_has(mh, "s7 stage 80 without_minigun=true")), 1)

    def test_the_report_closes_the_lines_the_player_skipped(self):
        mh = _mission(suit=False)
        ns = mh.ns
        _at(mh, AT_DOOR)
        _tick(mh)
        _at(mh, STREET)
        _tick(mh)
        for a in mh.fight:
            a.dead = True
        _tick(mh)
        before = list(mh.obj_done)
        ns["ReportS7ToPreston"](mh.player)
        closed = mh.obj_done[len(before):]
        for line in (90, 95, 110, 115):
            self.assertIn(line, closed)


class TheDeathclaw(unittest.TestCase):
    """Three causes, the first wins; the step ends only after it came, and with a creature only after it died."""

    def test_nothing_before_the_raiders_are_on(self):
        mh = _mission(claw=True)
        _at(mh, AT_PIT)                       # cannot happen in play (the roof comes first); the rule is still tested
        mh.ns["UpdateS7Deathclaw"](mh.player)
        self.assertFalse(mh.ns["s7ClawTriggered"])

    def test_the_player_inside_the_ball_brings_it(self):
        mh = _fight_started(claw=True)
        ns = mh.ns
        _tick(mh, 3)
        self.assertFalse(ns["s7ClawTriggered"])
        _at(mh, AT_PIT)
        _tick(mh)
        self.assertTrue(ns["s7ClawTriggered"] and ns["s7ClawPlaced"])
        self.assertEqual(len(_has(mh, "s7 deathclaw trigger why=pit_ball")), 1)
        self.assertTrue(mh.claw.enabled)
        self.assertAlmostEqual(mh.claw.x, CLAW_SPOT[0], places=3)
        self.assertAlmostEqual(mh.claw.y, CLAW_SPOT[1], places=3)
        self.assertEqual(mh.claw.combat_starts, 1)

    def test_all_five_dead_bring_it_when_the_plugin_asks_for_more_than_there_are(self):
        mh = _fight_started(claw=True)
        ns = mh.ns
        for a in mh.fight[:4]:
            a.dead = True
        _tick(mh)
        self.assertFalse(ns["s7ClawTriggered"])
        mh.fight[4].dead = True
        _tick(mh)
        self.assertTrue(ns["s7ClawTriggered"])
        line = _has(mh, "s7 deathclaw trigger why=raiders_dead")
        self.assertEqual(len(line), 1)
        self.assertIn("kills=5 need=5 plugin_need=8", line[0])
        self.assertEqual(ns["s6FullStage"], 65)                                 # the Deathclaw is alive: not over

    def test_the_plugins_kill_number_is_used_when_it_can_be_reached(self):
        mh = _fight_started(claw=True)
        ns = mh.ns
        ns["S7DeathclawKills"] = 3
        for a in mh.fight[:3]:
            a.dead = True
        _tick(mh)
        self.assertIn("kills=3 need=3 plugin_need=3", _has(mh, "s7 deathclaw trigger why=raiders_dead")[0])

    def test_the_timer_from_the_attack_order_brings_it(self):
        mh = _fight_started(claw=True)
        ns = mh.ns
        for a in mh.fight:
            a.x, a.y = mh.player.x + 5.0, mh.player.y                           # near and loaded: nobody is removed
        _tick(mh, 298)
        self.assertFalse(ns["s7ClawTriggered"])
        _tick(mh)
        self.assertEqual(len(_has(mh, "s7 deathclaw trigger why=timer")), 1)

    def test_the_step_waits_for_the_deathclaw_and_says_which_half_is_over(self):
        mh = _fight_started(claw=True)
        ns = mh.ns
        for a in mh.fight:
            a.dead = True
        _tick(mh, 3)
        self.assertEqual(ns["s6FullStage"], 65)
        self.assertEqual(len(_has(mh, "s7 raiders_dead deathclaw_alive=true")), 1)
        self.assertEqual(mh.obj_disp.count(120), 1)                             # every line of this mission is shown once
        mh.claw.dead = True
        _tick(mh)
        self.assertEqual(ns["s6FullStage"], 80)
        self.assertEqual(len(_has(mh, "deathclaw_came=true deathclaw_present=true")), 1)

    def test_deathclaw_dead_first_then_the_raiders(self):
        mh = _fight_started(claw=True)
        ns = mh.ns
        _at(mh, AT_PIT)
        _tick(mh)
        mh.claw.dead = True
        _tick(mh, 2)
        self.assertEqual(ns["s6FullStage"], 65)
        self.assertEqual(len(_has(mh, "s7 deathclaw_dead raiders_alive=5")), 1)
        for a in mh.fight:
            a.dead = True
        _tick(mh)
        self.assertEqual(ns["s6FullStage"], 80)

    def test_no_creature_record_is_said_and_the_step_ends_on_the_raiders(self):
        mh = _fight_started(claw=False)
        ns = mh.ns
        _at(mh, AT_PIT)
        _tick(mh)
        self.assertTrue(ns["s7ClawTriggered"])
        self.assertFalse(ns["s7ClawPresent"])
        self.assertEqual(len(_has(mh, "s7 deathclaw present=false reason=no_creature_record_in_plugin")), 1)
        self.assertEqual(ns["s6FullStage"], 65)                                 # raiders still alive
        for a in mh.fight:
            a.dead = True
        _tick(mh)
        self.assertEqual(ns["s6FullStage"], 80)
        self.assertEqual(len(_has(mh, "deathclaw_came=true deathclaw_present=false")), 1)

    def test_the_raiders_alone_never_end_the_step_before_the_deathclaw_was_called(self):
        # the clear test and the Deathclaw's call are two steps of one check: dead raiders call it, then the end.
        mh = _fight_started(claw=False)
        ns = mh.ns
        for a in mh.fight:
            a.dead = True
        _tick(mh)
        self.assertEqual(ns["s6FullStage"], 80)
        order = [ln for ln in mh.logs if ln.startswith("s7 deathclaw trigger") or ln.startswith("s7 stage 80 all")]
        self.assertEqual([ln.split()[1] for ln in order], ["deathclaw", "stage"])


class NoWaitCanStall(unittest.TestCase):
    """Every wait of the fight ends: refused moves, enemies out of reach, a Deathclaw that cannot be put down."""

    def test_a_refused_actor_is_switched_off_and_left_out_after_five_tries(self):
        mh = _mission()
        mh.fight[1].refuse = True
        _at(mh, AT_GUN)
        _tick(mh)
        ns = mh.ns
        self.assertFalse(ns["s7WaveSpawned"])                                   # tried again at the next check
        self.assertFalse(mh.fight[1].enabled)
        tries = int(ns["S7FightPlaceTries"])
        _tick(mh, tries - 2)
        self.assertFalse(ns["s7WaveSpawned"])
        _tick(mh)
        self.assertTrue(ns["s7WaveSpawned"])
        self.assertFalse(ns["s7WaveFailed"])
        self.assertIsNone(ns["s7Wave"][1])
        self.assertEqual(len(_has(mh, f"s7 wave spawned=4 failed=false standin=false placed_actors=true of=5 tries={tries}")), 1)
        self.assertEqual(len(_has(mh, "s7 fight raider 1 placed=false put=move failed")), tries)
        self.assertEqual(len([a for a in mh.fight if a.enabled]), 4)
        _at(mh, STREET)
        _tick(mh)
        for a in mh.fight:
            if a is not mh.fight[1]:
                a.dead = True
        _tick(mh)
        self.assertEqual(ns["s6FullStage"], 80)                                 # the one left out is not waited for

    def test_all_moves_refused_does_not_stall_and_says_so(self):
        mh = _mission()
        for a in mh.fight:
            a.refuse = True
        _at(mh, AT_GUN)
        _tick(mh)
        _at(mh, STREET)
        _tick(mh, int(mh.ns["S7FightPlaceTries"]))
        ns = mh.ns
        self.assertTrue(ns["s7WaveSpawned"] and ns["s7WaveFailed"])
        self.assertEqual(ns["s6FullStage"], 80)
        self.assertEqual(len(_has(mh, "s7 wave spawned=0 failed=true standin=false")), 1)
        self.assertEqual(len(_has(mh, "s7 clear_check alive=0 wave_made=false")), 1)
        self.assertFalse(any(a.enabled for a in mh.fight))

    def test_a_raider_out_of_reach_is_removed_by_the_fix1_safety(self):
        mh = _fight_started(claw=False)
        ns = mh.ns
        for a in mh.fight[:4]:
            a.dead = True
        mh.fight[4].loaded = False
        _tick(mh, int(ns["S7WaveSafetySeconds"]))
        self.assertTrue(mh.fight[4].dead)
        self.assertEqual(ns["s6FullStage"], 80)

    def test_a_deathclaw_that_cannot_be_put_down_is_given_up(self):
        mh = _fight_started(claw=True)
        ns = mh.ns
        mh.claw.refuse = True
        for a in mh.fight:
            a.dead = True
        tries = int(ns["S7FightPlaceTries"])
        _tick(mh, tries - 1)
        self.assertEqual(ns["s6FullStage"], 65)
        self.assertEqual(_has(mh, "s7 deathclaw given_up=true"), [])
        _tick(mh)
        self.assertFalse(mh.claw.enabled)
        self.assertEqual(len(_has(mh, "s7 deathclaw placed=false put=move failed")), tries)
        self.assertEqual(len(_has(mh, "s7 deathclaw given_up=true reason=move_refused")), 1)
        self.assertEqual(ns["s6FullStage"], 80)

    def test_a_deathclaw_out_of_reach_is_removed_and_one_in_sight_at_the_hard_cap(self):
        mh = _fight_started(claw=True)
        ns = mh.ns
        for a in mh.fight:
            a.dead = True
        _tick(mh)
        self.assertTrue(ns["s7ClawPlaced"])
        mh.claw.loaded = False
        _tick(mh, int(ns["S7ClawSafetySeconds"]) - 1)
        self.assertFalse(mh.claw.dead)
        _tick(mh)
        self.assertTrue(mh.claw.dead)
        self.assertEqual(len(_has(mh, "s7 deathclaw safety_remove loaded=false")), 1)
        _tick(mh)
        self.assertEqual(ns["s6FullStage"], 80)

        mh = _fight_started(claw=True)
        ns = mh.ns
        for a in mh.fight:
            a.dead = True
        _tick(mh)
        mh.claw.x, mh.claw.y = mh.player.x + 5.0, mh.player.y                   # loaded and near, never killed
        _tick(mh, int(ns["S7ClawHardCapSeconds"]) - 1)
        self.assertFalse(mh.claw.dead)
        _tick(mh)
        self.assertTrue(mh.claw.dead)
        self.assertIn("hard_cap=true", _has(mh, "s7 deathclaw safety_remove")[0].lower())

    def test_the_deathclaw_waits_for_the_player_to_be_outdoors(self):
        mh = _fight_started(claw=True)
        ns = mh.ns
        for a in mh.fight:
            a.dead = True
        _at(mh, (0.0, 0.0, 0.0), interior=True)
        _tick(mh, 30)
        self.assertTrue(ns["s7ClawTriggered"])
        self.assertFalse(ns["s7ClawPlaced"])
        self.assertEqual(ns["s7ClawTries"], 0)                                  # a look from indoors is not a try
        self.assertEqual(ns["s6FullStage"], 65)
        _at(mh, STREET)
        _tick(mh)
        self.assertTrue(ns["s7ClawPlaced"])

    def test_state_is_plain_script_state_so_a_save_keeps_it(self):
        # No timer of its own and nothing held on the player: every wait is a count on the mission's 1 s check.
        text = MIN00_PSC.read_text(encoding="utf-8")
        for fn in ("UpdateS7FightTriggers", "PlaceS7FightActors", "UpdateS7Deathclaw"):
            body = text.split(f"Function {fn}(", 1)[1].split("EndFunction", 1)[0]
            for word in ("StartTimer", "Utility.Wait", "GetCurrentRealTime", "InputEnableLayer", "SetPlayerControls",
                         "SetRestrained(True", "DisablePlayerControls"):
                self.assertNotIn(word, body, f"{fn} uses {word}")
        for var in ("s7FightOn", "s7FightInLeaveBox", "s7FightTries", "s7ClawTriggered", "s7ClawPresent",
                    "s7ClawPlaced", "s7ClawTries", "s7ClawElapsed"):
            self.assertRegex(text, rf"(?m)^(?:bool|int|float) {var} = ")


class NoBoxCanStall(unittest.TestCase):
    """Second reader: the wait for a box has a safety too (boxes that miss our world; a fix1 save past the roof)."""

    def test_boxes_that_are_never_entered_do_not_hold_clear_concord_for_ever(self):
        mh = _mission()
        ns = mh.ns
        ns["S7FightBoxes"] = [v + (500.0 if i % 10 in (2, 3) else 0.0) for i, v in enumerate(ns["S7FightBoxes"])]
        need = int(ns["S7FightNoBoxChecks"])
        _at(mh, AT_GUN)
        _tick(mh, 5)
        _at(mh, (600.0, -400.0, 600.0), interior=True)
        _tick(mh, need * 2)                                                     # indoors does not count
        self.assertFalse(ns["s7FightOn"])
        _at(mh, STREET)
        _tick(mh, need - 6)
        self.assertFalse(ns["s7FightOn"])
        _tick(mh)
        self.assertTrue(ns["s7FightOn"] and ns["s7LeftRoof"] and ns["s7WaveSpawned"])
        self.assertEqual(len(_has(mh, "s7 fight safety reason=no_box_entered")), 1)
        self.assertEqual(len(_has(mh, "s7 fight on why=safety_no_box")), 1)
        for a in mh.fight:
            a.dead = True
        _tick(mh, 2)
        self.assertEqual(ns["s6FullStage"], 80)

    def test_the_safety_does_not_fire_before_the_gun_is_taken_or_when_a_box_fired(self):
        mh = _mission(suit=False)
        ns = mh.ns
        ns["S7FightBoxes"] = [v + (500.0 if i % 10 in (2, 3) else 0.0) for i, v in enumerate(ns["S7FightBoxes"])]
        _at(mh, STREET)
        _tick(mh, int(ns["S7FightNoBoxChecks"]) * 3)
        self.assertFalse(ns["s7FightOn"])                                       # no suit, no gun: no line is waiting
        mh = _mission()
        _at(mh, AT_GUN)
        _tick(mh, int(mh.ns["S7FightNoBoxChecks"]) * 2)
        self.assertEqual(len(_has(mh, "s7 fight on why=entered_box")), 1)
        self.assertEqual(_has(mh, "safety_no_box"), [])
        self.assertFalse(mh.ns["s7LeftRoof"])                                   # still on the roof: no attack order

    def test_a_fix1_save_past_the_roof_with_no_wave_yet_gets_the_fight(self):
        mh = _mission()
        ns = mh.ns
        ns["s7LeftRoof"] = True                                                 # fix1 recorded the roof as left
        _at(mh, (600.0, -400.0, 600.0), interior=True)
        _tick(mh, 3)
        self.assertTrue(ns["s7FightOn"])
        self.assertEqual(len(_has(mh, "s7 fight on why=roof_left_before")), 1)
        self.assertFalse(ns["s7WaveSpawned"])                                   # indoors: placed at the first check outdoors
        _at(mh, STREET)
        _tick(mh)
        self.assertTrue(ns["s7WaveSpawned"] and ns["s7WaveAttack"])
        self.assertEqual(len([a for a in mh.fight if a.enabled]), 5)


class OldPluginsAndOldSavesKeepFix1(unittest.TestCase):
    """The new script on a plugin built before the data, with the switch off, or on a save from fix1."""

    def _fix1_wave_when_the_suit_is_on(self, mh):
        _tick(mh)
        self.assertFalse(mh.ns["s7FightOn"])
        self.assertEqual(len(getattr(mh.player, "placed", [])), 3)              # the stand-in copies (S-51)
        self.assertEqual(len(_has(mh, "standin=true when=suit_on")), 1)
        self.assertFalse(any(a.enabled for a in mh.fight))

    def test_a_plugin_without_the_data(self):
        self._fix1_wave_when_the_suit_is_on(_mission(data=False))

    def test_the_switch_off(self):
        mh = _mission(switch=False)
        self.assertFalse(mh.ns["S7StreetFightReady"]())
        self._fix1_wave_when_the_suit_is_on(mh)

    def test_short_data_counts_as_no_data(self):
        mh = _mission()
        mh.ns["S7FightSpots"] = mh.ns["S7FightSpots"][:14]                      # one number short
        self.assertFalse(mh.ns["S7StreetFightReady"]())

    def test_a_save_in_which_the_stand_in_wave_was_made_keeps_it(self):
        mh = _mission(data=False)
        _tick(mh)                                                               # fix1 made its three copies
        ns = mh.ns
        ns["EnableS7StreetFight"] = True                                        # then the new plugin is installed
        ns["S7FightActors"] = list(mh.fight)
        ns["S7FightSpots"] = [v for s in SPOTS for v in s]
        ns["S7FightBoxes"] = _box(0, GUN_BOX) + _box(1, ROOF_BOX)
        self.assertFalse(ns["S7StreetFightReady"]())
        _at(mh, STREET)
        _tick(mh)
        self.assertTrue(all(w.combat_starts == 1 for w in ns["s7Wave"]))        # the copies attack
        self.assertFalse(any(a.enabled for a in mh.fight))                      # the placed actors stay off
        for w in ns["s7Wave"]:
            w.dead = True
        _tick(mh)
        self.assertEqual(ns["s6FullStage"], 80)

    def test_without_the_story_missions_nothing_runs(self):
        mh = _mission()
        mh.ns["EnableS6ToS9Full"] = False
        _at(mh, AT_GUN)
        _tick(mh, 3)
        self.assertFalse(mh.ns["s7FightOn"])
        self.assertFalse(any(a.enabled for a in mh.fight))


class NoFallout4NumbersInTheScript(unittest.TestCase):
    def test_the_new_properties_carry_no_defaults_from_the_game(self):
        text = MIN00_PSC.read_text(encoding="utf-8")
        for name in ("S7FightActors", "S7FightSpots", "S7FightBoxes", "S7DeathclawPit", "S7DeathclawSpot"):
            self.assertRegex(text, rf"(?m)^(?:Actor|float)\[\] Property {name} Auto Const$")
        self.assertRegex(text, r"(?m)^Actor Property S7Deathclaw Auto Const$")
        self.assertRegex(text, r"(?m)^int Property S7DeathclawKills = 0 Auto Const$")
        self.assertRegex(text, r"(?m)^float Property S7DeathclawFailsafeSeconds = 0\.0 Auto Const$")
        self.assertRegex(text, r"(?m)^bool Property EnableS7StreetFight = False Auto Const$")


class Fix2ParityLines(unittest.TestCase):
    def test_new_behaviours_have_parity_lines(self):
        text = PARITY_MD.read_text(encoding="utf-8")
        for row in ("MI-11", "MI-12", "MI-13", "MI-14", "MI-15", "MI-16", "MI-17"):
            self.assertRegex(text, rf"(?m)^\| {row} \|")


if __name__ == "__main__":
    unittest.main()
