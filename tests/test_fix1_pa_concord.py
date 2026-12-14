"""Fix batch "fix1" (14 Dec 2026), lane "pa-concord": the faults of the owner's Starfield run of 13 Dec 2026.

Pure stdlib, synthetic data only. The Papyrus functions under test are the real ones, run through the same
translator and fakes as tests/test_trace_pa_concord.py. Every class here fails on the scripts as they stood at
commit 9c803134 (the build the owner played) and passes after this batch:

  1. no way out of the suit, and the suit forced back on after a load
  3. the group's move to the museum front ran in the middle of the load door and its log line was a fixed word;
     the Sanctuary failsafe did not say why it fired and moved a group in sight
  4. "Clear Concord of Hostiles" ticked over an empty street
  5. calls by name with short argument lists
  6. museum raiders armed before their bodies were loaded
  7. a menu name Starfield does not have
  8. the combat key script looked into a plugin that is not installed
"""

from __future__ import annotations

import math
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from tests import test_r11_cell_independent_quest as r11  # noqa: E402
from tests import test_trace_pa_concord as t  # noqa: E402

PORT_PSC = REPO_ROOT / "scripts" / "powerarmor" / "port" / "FO4SF_PAPortQuest.psc"
MIN00_PSC = REPO_ROOT / "scripts" / "mission" / "FO4SF_Min00Quest.psc"
SANCTUARY_PSC = REPO_ROOT / "scripts" / "mission" / "FO4SF_Sanctuary01Quest.psc"
COMBAT_INPUT_PSC = REPO_ROOT / "scripts" / "combat" / "FO4SF_CombatInput.psc"
BLOCKING_MENUS_H = REPO_ROOT / "sfse" / "common" / "blocking_menus.h"
PARITY_MD = REPO_ROOT / "docs" / "powerarmor" / "PARITY.md"


def _in_suit() -> t._Port:
    """On the roof, both presses done: in the suit through the entry normal play uses."""
    h = t._roof_ready()
    h.press(h.frame)
    h.fire("TIMER_PRESS1")
    h.press(h.frame)
    h.fire("TIMER_PRESS2")
    assert h.ns["InSuit"] and h.ns["FallbackMode"]
    h.player.equipped.append(h.frame_item)
    h.fire("TIMER_STOP_RECORD")                                   # the 1.5 s "what was I wearing" window is over
    return h


def _lines(h, word):
    return [ln for ln in h.logs if ln.startswith(word)]


def _fn_body(text: str, name: str) -> str:
    """A function's body, also for one declared Global (the shared extractor wants ")" at the end of the line)."""
    m = re.search(rf"(?ms)^(?:[\w\[\]]+\s+)?Function\s+{re.escape(name)}\s*\([^)]*\)[^\n]*\n(.*?)^EndFunction\b", text)
    if not m:
        raise AssertionError(f"function {name} not found")
    return re.sub(r"\{.*?\}", "", m.group(1), flags=re.S)


class SuitExitWays(unittest.TestCase):
    """Fault 1: three ways out, all through the one guarded exit; one line per decision."""

    def test_the_global_function_reads_nothing_and_hands_over(self):
        text = PORT_PSC.read_text(encoding="utf-8")
        body = _fn_body(text, "RequestExitGlobal")
        self.assertRegex(text, r"(?m)^Function RequestExitGlobal\(\) Global$")
        self.assertIn('Game.GetFormFromFile(0x000803, "FO4SFPowerArmorPort.esm") as FO4SF_PAPortQuest', body)
        self.assertIn('q.RequestExit("held_use_key")', body)
        self.assertIn("reason=quest_not_found", body)            # a missing quest is said, not swallowed

    def test_a_request_in_the_suit_leaves_it_with_a_line_for_each_step(self):
        h = _in_suit()
        self.assertIn(h.ns["TIMER_EXIT_WATCH"], h.timers)        # the watch started with the entry
        self.assertTrue(h.ns["RequestExit"]("held_use_key"))
        self.assertFalse(h.ns["InSuit"])
        self.assertTrue(h.ns["LeftSuitByChoice"])
        self.assertEqual(len(_lines(h, "exit_request how=held_use_key accepted=true")), 1)
        self.assertEqual(len(_lines(h, "exit_complete reason=request_held_use_key")), 1)
        self.assertEqual(len(_lines(h, "frame_left ")), 1)
        self.assertNotIn(h.ns["TIMER_EXIT_WATCH"], h.timers)

    def test_a_request_out_of_the_suit_is_refused_with_a_line(self):
        h = t._roof_ready()
        self.assertFalse(h.ns["RequestExit"]("held_use_key"))
        self.assertEqual(len(_lines(h, "exit_request how=held_use_key accepted=false reason=not_in_suit")), 1)

    def test_a_request_during_an_entry_is_kept_and_run_when_free(self):
        for wake in ("timer", "poll"):
            h = _in_suit()
            h.ns["TransitionBusy"] = True
            self.assertFalse(h.ns["RequestExit"]("held_use_key"))
            self.assertTrue(h.ns["InSuit"])
            self.assertTrue(h.ns["ExitRequested"])
            self.assertEqual(len(_lines(h, "exit_request waiting")), 1)
            h.ns["TransitionBusy"] = False
            h.clock += 0.3
            if wake == "timer":
                h.fire("TIMER_EXIT_REQ")
            else:
                h.timers.pop(h.ns["TIMER_EXIT_REQ"])              # its own timer lost: the 1 s check runs it
                h.poll()
            self.assertFalse(h.ns["InSuit"], wake)
            self.assertFalse(h.ns["ExitRequested"])

    def test_an_old_request_is_dropped_never_run_late(self):
        h = _in_suit()
        h.ns["TransitionBusy"] = True
        h.ns["RequestExit"]("held_use_key")
        h.clock += float(t._state_value(h.text, "EXIT_REQ_TTL_S")) + 0.5
        h.ns["TransitionBusy"] = False
        h.poll()
        self.assertTrue(h.ns["InSuit"])
        self.assertEqual(len(_lines(h, "exit_request dropped how=held_use_key")), 1)
        h.poll(3)
        self.assertTrue(h.ns["InSuit"])

    def test_the_ttl_is_longer_than_a_poll_and_shorter_than_a_press(self):
        ttl = float(t._state_value(PORT_PSC.read_text(encoding="utf-8"), "EXIT_REQ_TTL_S"))
        text = PORT_PSC.read_text(encoding="utf-8")
        self.assertGreater(ttl, float(t._state_value(text, "POLL_S")))
        self.assertLess(ttl, float(t._state_value(text, "PRESS2_LOCK_S")))

    def test_the_global_number_is_a_request_and_is_put_back(self):
        h = _in_suit()
        h.exit_glob.SetValue(1.0)                                 # what the entry writes: no request
        h.fire("TIMER_EXIT_WATCH")
        self.assertTrue(h.ns["InSuit"])
        self.assertIn(h.ns["TIMER_EXIT_WATCH"], h.timers)        # it keeps looking
        h.exit_glob.SetValue(float(t._state_value(h.text, "EXIT_REQUEST_GLOB")))
        h.fire("TIMER_EXIT_WATCH")
        self.assertFalse(h.ns["InSuit"])
        self.assertLess(h.exit_glob.GetValue(), 2.0)
        self.assertEqual(len(_lines(h, "exit_request how=held_use_key_global accepted=true")), 1)

    def test_the_1_s_check_reads_the_global_when_the_watch_timer_is_lost(self):
        h = _in_suit()
        h.timers.pop(h.ns["TIMER_EXIT_WATCH"])
        h.exit_glob.SetValue(2.0)
        h.poll()
        self.assertFalse(h.ns["InSuit"])

    def test_out_of_the_suit_the_global_is_not_read(self):
        h = t._roof_ready()
        h.exit_glob.SetValue(2.0)
        h.poll(2)
        self.assertEqual(_lines(h, "exit_request"), [])
        self.assertEqual(h.exit_glob.GetValue(), 2.0)

    def test_taking_the_frame_item_off_leaves_the_suit_without_any_plugin(self):
        h = _in_suit()
        grace = float(t._state_value(h.text, "ITEM_EXIT_GRACE_S"))
        h.player.equipped.remove(h.frame_item)
        h.clock += grace - 1.0
        h.ns["Actor_OnItemUnequipped"](h.player, h.frame_item, None)
        self.assertTrue(h.ns["InSuit"])                           # the game's own off-and-on right after an entry
        self.assertEqual(len(_lines(h, "frame_item_off ignored reason=grace")), 1)
        h.clock += 1.5
        h.ns["Actor_OnItemUnequipped"](h.player, h.frame_item, None)
        self.assertFalse(h.ns["InSuit"])
        self.assertEqual(len(_lines(h, "exit_request how=frame_item_unequipped accepted=true")), 1)

    def test_only_the_frame_item_and_only_when_it_is_really_off(self):
        h = _in_suit()
        h.clock += 30.0
        h.ns["Actor_OnItemUnequipped"](h.player, t._Form("FO4SF_PAT45LeftArm"), None)   # a piece is not the suit
        self.assertTrue(h.ns["InSuit"])
        h.ns["Actor_OnItemUnequipped"](h.player, h.frame_item, None)                    # event, but still worn
        self.assertTrue(h.ns["InSuit"])
        self.assertEqual(len(_lines(h, "frame_item_off ignored reason=still_equipped")), 1)

    def test_a_lost_frame_is_made_again_a_step_away(self):
        h = _in_suit()
        h.ns["ActiveFrameRef"] = None
        h.ns["RoofFrameRef"] = None
        h.player.x, h.player.y, h.player.heading = -2050.0, -1650.0, 90.0
        self.assertTrue(h.ns["RequestExit"]("test"))
        f = h.ns["ActiveFrameRef"]
        self.assertIsNotNone(f)
        self.assertIs(h.ns["RoofFrameRef"], f)                    # it takes presses like the first one
        self.assertFalse(f.disabled)
        self.assertAlmostEqual(math.hypot(f.x - h.player.x, f.y - h.player.y),
                               float(t._state_value(h.text, "EXIT_FRAME_AHEAD")), places=3)
        self.assertIn("src=placed_new", _lines(h, "frame_left ")[0])
        h.clock += float(t._state_value(h.text, "REENTRY_HOLD_S")) + 0.1
        h.press(f)
        self.assertEqual(h.ns["PressPhase"], 2)

    def test_re_entry_hold_is_the_asked_number_and_the_frame_is_left_at_least_a_metre_off(self):
        # fix2 replaced the 1.2 m "behind" of fix1 by Fallout 4's own distance, in front (tests/test_fix2_pa.py).
        text = PORT_PSC.read_text(encoding="utf-8")
        self.assertGreaterEqual(float(t._state_value(text, "EXIT_FRAME_AHEAD")), 1.0)
        self.assertEqual(float(t._state_value(text, "REENTRY_HOLD_S")), 2.0)


class SuitAfterALoad(unittest.TestCase):
    """Fault 1, second half: a load never puts the suit back on a player who had left it."""

    def _load(self, h):
        h.ns["Actor_OnPlayerLoadGame"](h.player)

    def test_left_by_choice_and_the_body_still_in_the_armor_race_finishes_the_exit(self):
        h = _in_suit()
        h.ns["RequestExit"]("held_use_key")
        h.player.race = h.pa_race                                 # the save caught the body before the race change
        before = h.removed_pieces
        self._load(h)
        self.assertFalse(h.ns["InSuit"])
        self.assertEqual(h.player.race, "human")
        self.assertEqual(h.removed_pieces, before + 1)
        self.assertEqual(len(_lines(h, "reload_decision inpa_saved=false race_is_pa=false left_by_choice=true why=left_by_choice_exit_finished")), 1)
        self.assertEqual(len(_lines(h, "reload_exit_finished")), 1)

    def test_saved_in_the_suit_stays_in_and_can_leave(self):
        h = _in_suit()
        h.timers.clear()
        self._load(h)
        self.assertTrue(h.ns["InSuit"])
        self.assertIn("why=script_says_in", _lines(h, "reload_decision")[0])
        self.assertIn(h.ns["TIMER_EXIT_WATCH"], h.timers)        # the 13 Dec saves: in the suit, now with a way out
        h.clock += 10.0
        self.assertTrue(h.ns["RequestExit"]("held_use_key"))

    def test_a_save_from_before_this_state_is_taken_by_the_body(self):
        h = t._roof_ready()
        h.player.race = h.pa_race
        self._load(h)
        self.assertTrue(h.ns["InSuit"])
        self.assertIn("why=race_only_no_exit_seen", _lines(h, "reload_decision")[0])

    def test_out_of_the_suit_stays_out(self):
        h = _in_suit()
        h.ns["RequestExit"]("held_use_key")
        h.player.race = "human"
        self._load(h)
        self.assertFalse(h.ns["InSuit"])
        self.assertIn("why=script_says_out", _lines(h, "reload_decision")[0])

    def test_a_request_kept_before_the_load_does_not_run_after_it(self):
        h = _in_suit()
        h.ns["TransitionBusy"] = True
        h.ns["RequestExit"]("held_use_key")
        self._load(h)
        h.poll(2)
        self.assertTrue(h.ns["InSuit"])


class SuitLogHonesty(unittest.TestCase):
    """Faults 2 and the HUD line: what the log says is what the script knows."""

    def test_the_hud_line_no_longer_says_suppressed(self):
        text = PORT_PSC.read_text(encoding="utf-8")
        self.assertNotIn("sf_hud_suppressed=true", text)
        self.assertIn("sf_hud_suppress_requested=true sf_hud_reader=none", text)

    def test_one_weapon_line_at_the_entry_the_minigun_and_each_weapon_put_in_the_hands(self):
        h = _in_suit()
        self.assertEqual(len(_lines(h, "weapon_state when=entered")), 1)
        h.press(h.minigun_prop)
        self.assertEqual(len(_lines(h, "weapon_state when=minigun_taken")), 1)
        h.player.weapon = t._Form("FO4_LaserMusket")
        h.ns["Actor_OnItemEquipped"](h.player, h.player.weapon, None)
        line = _lines(h, "weapon_state when=weapon_equipped")
        self.assertEqual(len(line), 1)
        self.assertIn("weapon=FO4_LaserMusket", line[0])


def _mission(**kw):
    mh = r11._build_min00_harness(enable_s4=True, enable_s6_s9=True, **kw)
    return mh


def _has(mh, start):
    return [ln for ln in mh.logs if ln.startswith(start)]


class GroupLeavesAfterTheDoor(unittest.TestCase):
    """Fault 3: the exit move waits for the door, tells the truth, and never writes outdoor numbers indoors."""

    def _after_reward(self):
        mh = _mission()
        self.assertTrue(mh.ns["CompleteS9LobbyTalkAndReward"](mh.player))
        mh.preston.SetPosition(11.0, -5.9, 9.1)                   # in his room in the museum
        mh.preston.interior = True
        return mh

    def test_nothing_moves_indoors_or_in_the_middle_of_the_door(self):
        mh = self._after_reward()
        mh.player.interior = True
        mh.ns["TryS9MuseumExit"](mh.player)
        self.assertFalse(mh.ns["s9PatrolStarted"])
        # the door's first move: outdoors, at the raw-frame spot, far from the museum
        mh.player.interior = False
        mh.player.SetPosition(-1275.3, 1305.3, 129.7)
        mh.ns["TryS9MuseumExit"](mh.player)
        self.assertFalse(mh.ns["s9PatrolStarted"])
        self.assertEqual(mh.preston.moveto_calls, [])
        # the door's second move: the street. One check there is not "settled" yet.
        mh.player.SetPosition(-2012.5, -1697.9, 88.2)
        mh.ns["TryS9MuseumExit"](mh.player)
        self.assertFalse(mh.ns["s9PatrolStarted"])
        self.assertEqual(len(_has(mh, "min01 museum_exit waiting reason=door_not_settled")), 1)
        mh.ns["TryS9MuseumExit"](mh.player)
        self.assertTrue(mh.ns["s9PatrolStarted"])
        self.assertFalse(mh.preston.interior)
        self.assertAlmostEqual(mh.preston.x, -2010.57, places=2)
        self.assertIn("min01 museum_exit moveto_front=true", mh.logs)
        self.assertEqual(len(_has(mh, "min01 museum_exit result moved=3/3 tries=1")), 1)

    def test_a_jump_between_two_checks_starts_the_count_again(self):
        mh = self._after_reward()
        mh.player.SetPosition(-2100.0, -1600.0, 88.0)
        mh.ns["TryS9MuseumExit"](mh.player)
        mh.player.SetPosition(-2012.5, -1697.9, 88.2)             # 130 m in one second: the door, not legs
        mh.ns["TryS9MuseumExit"](mh.player)
        self.assertFalse(mh.ns["s9PatrolStarted"])
        mh.ns["TryS9MuseumExit"](mh.player)
        self.assertTrue(mh.ns["s9PatrolStarted"])

    def test_an_actor_that_stays_inside_is_reported_and_keeps_its_own_position(self):
        mh = self._after_reward()
        mh.preston.MoveTo = lambda *_a: None                      # the placement does not take
        for n in range(1, 5):
            self.assertFalse(mh.ns["BeginS9MuseumExitAndPatrol"](mh.player))
            self.assertFalse(mh.ns["s9PatrolStarted"])
            self.assertEqual(len(_has(mh, f"min01 museum_exit moveto_front=false moved=2/3 try={n} of=5 retry=true")), 1)
        self.assertNotIn("min01 museum_exit moveto_front=true", mh.logs)
        # 13 Dec: the plain SetPosition put the exit spot's numbers on Preston while he was in the museum cell.
        self.assertEqual((mh.preston.x, mh.preston.y, mh.preston.z), (11.0, -5.9, 9.1))
        self.assertTrue(any("spot_move Preston by=s9_exit" in ln and "actor_outdoors=false" in ln and "ok=false" in ln
                            for ln in mh.logs))
        # fifth try: the walk starts anyway (the Sanctuary failsafe brings him), and the line says so
        self.assertTrue(mh.ns["BeginS9MuseumExitAndPatrol"](mh.player))
        self.assertTrue(mh.ns["s9PatrolStarted"])
        self.assertEqual(len(_has(mh, "min01 museum_exit moveto_front=false moved=2/3 try=5 of=5 retry=false gave_up=true")), 1)

    def test_safety_timer_starts_the_walk_when_the_player_left_far_from_the_museum(self):
        mh = self._after_reward()
        mh.player.SetPosition(-2356.0, -1470.0, 109.0)            # outdoors, 400 m away: never "settled" there
        limit = int(mh.ns["S9ExitWaitSafetySeconds"])
        for _ in range(limit - 1):
            mh.ns["TryS9MuseumExit"](mh.player)
        self.assertFalse(mh.ns["s9PatrolStarted"])
        mh.ns["TryS9MuseumExit"](mh.player)
        self.assertTrue(any(ln.startswith("min01 museum_exit go settled=false waited_s=") for ln in mh.logs))

    def test_the_balcony_snap_still_works_for_an_actor_outdoors(self):
        mh = _mission()
        mh.preston.SetPosition(-2010.51, -1697.71, 96.0)          # outdoors, 2.5 m under the balcony spot
        ok = mh.ns["MoveActorToExteriorSpot"](mh.preston, "Preston", None, -2010.51, -1697.71, 98.51, mh.player, "s4_balcony", "on the museum balcony")
        self.assertTrue(ok)
        self.assertAlmostEqual(mh.preston.z, 98.51, places=2)
        self.assertEqual(_has(mh, "spot_move"), [])               # the once-a-second balcony keeper stays quiet


class SanctuaryFailsafeSaysWhy(unittest.TestCase):
    """Fault 3, second half: the failsafe keeps its timer, names its reason, and moves nobody in sight."""

    def _walking(self):
        mh = _mission()
        self.assertTrue(mh.ns["CompleteS9LobbyTalkAndReward"](mh.player))
        self.assertTrue(mh.ns["BeginS9MuseumExitAndPatrol"](mh.player))
        return mh

    def test_player_ahead_and_group_in_sight_is_held_with_one_line(self):
        mh = self._walking()
        mh.player.SetPosition(-2350.0, -1465.0, 109.0)
        mh.preston.SetPosition(-2180.0, -1570.0, 103.0)           # on the road, loaded, 200 m out
        for _ in range(5):
            self.assertFalse(mh.ns["CheckS9SanctuaryArrival"](mh.player, 1.0))
        self.assertEqual(len(_has(mh, "min01 failsafe held reason=group_in_sight")), 1)
        self.assertEqual(_has(mh, "min01 failsafe fired"), [])
        self.assertAlmostEqual(mh.preston.x, -2180.0)

    def test_player_ahead_and_group_out_of_sight_is_brought_along(self):
        mh = self._walking()
        mh.player.SetPosition(-2350.0, -1465.0, 109.0)
        mh.preston.loaded = False
        self.assertTrue(mh.ns["CheckS9SanctuaryArrival"](mh.player, 71.0))
        fired = _has(mh, "min01 failsafe fired reason=player_in_sanctuary_group_out_of_sight")
        self.assertEqual(len(fired), 1)
        for word in ("elapsed_s=71", "timer_s=180", "preston_loaded=false", "player_in_sanctuary=true", "preston_dist_m="):
            self.assertIn(word, fired[0])
        self.assertEqual(len(_has(mh, "min01 failsafe result moved=3/3")), 1)

    def test_the_timer_always_fires_and_says_timer(self):
        mh = self._walking()
        mh.preston.SetPosition(-2180.0, -1570.0, 103.0)
        self.assertFalse(mh.ns["CheckS9SanctuaryArrival"](mh.player, 179.0))
        self.assertTrue(mh.ns["CheckS9SanctuaryArrival"](mh.player, 1.0))
        self.assertEqual(len(_has(mh, "min01 failsafe fired reason=timer_ran_out")), 1)


class ClearConcordNeedsSomethingToClear(unittest.TestCase):
    """Fault 4: the last roof step cannot tick over an empty street."""

    ROOF = (-1996.0, -1722.0, 97.5)
    STREET = (-2030.0, -1690.0, 88.5)

    def _suit_on_the_roof(self, minigun=True):
        mh = t.MissionRoofSteps()._mission()
        ns = mh.ns
        dead = r11._FakeActor("street_raider_0", -2050.0, -1650.0, 88.0, dead=True)
        dead.base = "FO4SF_Min00_RaiderBase"
        ns["Raiders"], ns["raiderCleared"] = [dead], [False]
        ns["AdvanceS6PrestonGroupTalk"]()
        mh.player.x, mh.player.y, mh.player.z = self.ROOF
        ns["OnPowerArmorCoreInserted"]("t")
        ns["OnPowerArmorEntered"]("t")
        if minigun:
            ns["OnMinigunTaken"]("t")
        ns["UpdateS7RoofSteps"](mh.player)
        return mh

    def test_three_raiders_are_made_when_the_suit_is_on_and_wait(self):
        mh = self._suit_on_the_roof()
        wave = mh.ns["s7Wave"]
        self.assertEqual(len([w for w in wave if w is not None]), 3)
        self.assertTrue(all(w.base == "FO4SF_Min00_RaiderBase" for w in wave))
        for i, w in enumerate(wave):
            self.assertAlmostEqual(w.x, mh.ns["S7WaveX"] + 3.0 * i, places=2)   # on the road, apart from each other
            self.assertEqual(w.combat_starts, 0)                                # not ordered before the roof is left
        self.assertEqual(len(_has(mh, "s7 wave spawned=3 failed=false")), 1)
        mh.ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(len(mh.player.placed), 3)                # made once

    def test_leaving_the_roof_orders_the_attack_and_the_step_waits_for_the_kills(self):
        mh = self._suit_on_the_roof()
        ns = mh.ns
        mh.player.x, mh.player.y, mh.player.z = self.STREET
        ns["UpdateS7RoofSteps"](mh.player)
        # 13 Dec: stage 80 came 1 s after "roof_left", every counted hostile already dead.
        self.assertEqual(ns["s6FullStage"], 65)
        self.assertTrue(all(w.combat_starts == 1 for w in ns["s7Wave"]))
        self.assertEqual(len(_has(mh, "s7 wave attack ordered=3 alive=3 when=roof_left")), 1)
        for w in ns["s7Wave"][:2]:
            w.dead = True
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 65)
        ns["s7Wave"][2].dead = True
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 80)
        self.assertEqual(len(_has(mh, "s7 clear_check alive=0 wave_made=true wave_attack=true")), 1)

    def test_a_wave_that_cannot_be_made_does_not_stall_the_mission_and_says_so(self):
        mh = t.MissionRoofSteps()._mission()
        ns = mh.ns
        dead = r11._FakeActor("street_raider_0", dead=True)
        ns["Raiders"], ns["raiderCleared"] = [dead], [False]
        mh.player.placeatme_fails = True
        ns["AdvanceS6PrestonGroupTalk"]()
        mh.player.x, mh.player.y, mh.player.z = self.ROOF
        ns["OnPowerArmorCoreInserted"]("t")
        ns["OnPowerArmorEntered"]("t")
        ns["UpdateS7RoofSteps"](mh.player)
        mh.player.x, mh.player.y, mh.player.z = self.STREET
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 80)
        self.assertEqual(len(_has(mh, "s7 wave spawned=0 failed=true")), 1)
        self.assertEqual(len(_has(mh, "s7 clear_check alive=0 wave_made=false")), 1)

    def test_safety_after_300_s_removes_only_a_raider_out_of_sight_or_reach(self):
        mh = self._suit_on_the_roof()
        ns = mh.ns
        mh.player.x, mh.player.y, mh.player.z = self.STREET
        wave = ns["s7Wave"]
        wave[0].loaded = False                                    # ran off, body gone
        wave[1].x = mh.player.x + 500.0                           # loaded but far beyond reach
        limit = int(ns["S7WaveSafetySeconds"])
        self.assertEqual(limit, 300)                              # Fallout 4's own timer length for this fight
        for _ in range(limit - 1):
            ns["UpdateS7RoofSteps"](mh.player)
        self.assertFalse(any(w.dead for w in wave))
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertTrue(wave[0].dead and wave[1].dead)
        self.assertFalse(wave[2].dead)                            # the one in sight is the player's to kill
        self.assertEqual(ns["s6FullStage"], 65)
        self.assertEqual(len(_has(mh, "s7 wave safety_remove raider=")), 2)
        wave[2].dead = True
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 80)


class ClearConcordWaitsAlwaysEnd(unittest.TestCase):
    """Second reader: the two waits the wave adds to the last roof step each end by a timer of their own."""

    def test_a_wave_raider_in_sight_but_never_killed_is_removed_at_the_hard_cap(self):
        mh = ClearConcordNeedsSomethingToClear()._suit_on_the_roof()
        ns = mh.ns
        mh.player.x, mh.player.y, mh.player.z = ClearConcordNeedsSomethingToClear.STREET
        wave = ns["s7Wave"]
        cap = int(ns["S7WaveHardCapSeconds"])
        self.assertGreater(cap, int(ns["S7WaveSafetySeconds"]))
        for _ in range(cap - 1):
            ns["UpdateS7RoofSteps"](mh.player)
        self.assertFalse(any(w.dead for w in wave))               # loaded and near: the 300 s rule leaves them
        self.assertEqual(ns["s6FullStage"], 65)
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertTrue(all(w.dead for w in wave))
        capped = [ln for ln in _has(mh, "s7 wave safety_remove raider=") if "hard_cap=true" in ln.lower()]
        self.assertEqual(len(capped), 3)
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 80)

    def test_a_wave_that_was_never_tried_ends_by_its_own_timer(self):
        mh = t.MissionRoofSteps()._mission()
        ns = mh.ns
        dead = r11._FakeActor("street_raider_0", dead=True)
        ns["Raiders"], ns["raiderCleared"] = [dead], [False]
        ns["AdvanceS6PrestonGroupTalk"]()
        ns["OnPowerArmorCoreInserted"]("t")
        ns["OnPowerArmorEntered"]("t")
        ns["s7OnRoof"] = True
        mh.player.x, mh.player.y, mh.player.z = 0.0, 0.0, 0.0     # back inside by the roof door, never outdoors
        mh.player.interior = True
        limit = int(ns["S7WaveTrySafetySeconds"])
        for _ in range(limit - 1):
            ns["UpdateS7RoofSteps"](mh.player)
        self.assertLess(ns["s6FullStage"], 80)
        self.assertEqual(_has(mh, "s7 wave spawned="), [])
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 80)
        self.assertEqual(len(_has(mh, "s7 wave spawned=0 failed=true reason=not_outdoors_since_roof_left")), 1)
        self.assertEqual(len(_has(mh, "s7 clear_check alive=0 wave_made=false")), 1)


class MuseumRaiderAlreadyFighting(unittest.TestCase):
    """Second reader: the forced walk is not laid over a raider who already fights the player."""

    def test_no_forced_walk_for_a_raider_fighting_the_player(self):
        mh, raiders = MuseumRaiders()._museum()
        raiders[0].IsInCombat = lambda: True
        raiders[0].GetCombatTarget = lambda: mh.player
        mh.ns["UpdateS5MuseumEncounter"](mh.player)
        self.assertEqual(raiders[0].async_calls, [])
        self.assertEqual(sorted(fn for fn, _ in raiders[1].async_calls), ["PathToReference", "StartCombat"])


class MuseumRaiders(unittest.TestCase):
    """Faults 5 and 6: calls by name carry every argument; a gun is looked at again once the body is loaded."""

    def _museum(self, n=3):
        cell = SimpleNamespace(name="FO4Port_ConcordMuseum01")
        anchor = r11._FakeMarker("FO4Port_MuseumAnchorRef", 8.228572, 0.000002, -0.914286)
        raiders = [r11._FakeActor(f"MR_{i}") for i in range(n)]
        mh = _mission(museum_anchor=anchor, museum_cell=cell, museum_raiders=raiders)
        mh.player.interior = True
        mh.player.GetParentCell = lambda: cell
        self.unarmed = SimpleNamespace(name="UnarmedHuman")
        for r in raiders:
            r.weapon = self.unarmed
        mh.arm_calls = []

        def arm(r, idx):
            mh.arm_calls.append(idx)
            if getattr(r, "equip_takes", True):
                r.weapon = mh.ns["RaiderWeapon"]

        mh.ns["ArmRaiderForCombat"] = arm
        return mh, raiders

    def test_startcombat_gets_2_and_pathtoreference_5_arguments(self):
        mh, raiders = self._museum()
        mh.ns["UpdateS5MuseumEncounter"](mh.player)
        for r in raiders:
            calls = dict((fn, args) for fn, args in r.async_calls)
            self.assertEqual(len(calls["StartCombat"]), 2)        # Actor.StartCombat(akTarget, abPreferredTarget)
            self.assertIs(calls["StartCombat"][0], mh.player)
            self.assertEqual(len(calls["PathToReference"]), 5)    # (aTarget, speed, rotation speed, radius, hard radius)
            self.assertIs(calls["PathToReference"][0], mh.player)
            self.assertEqual(calls["PathToReference"][3:], [-1.0, False])   # the function's own defaults

    def test_no_short_argument_list_is_left_in_the_script(self):
        text = MIN00_PSC.read_text(encoding="utf-8")
        for m in re.finditer(r'CallFunctionNoWait\("(\w+)",\s*(\w+)\)', text):
            fn, arr = m.groups()
            size = int(re.search(rf"var\[\]\s+{arr}\s*=\s*new var\[(\d+)\]", text).group(1))
            self.assertEqual(size, {"StartCombat": 2, "PathToReference": 5}[fn], fn)

    def test_an_unarmed_loaded_raider_is_armed_again_and_the_look_is_logged(self):
        mh, raiders = self._museum()
        armed_at_init = None
        mh.ns["UpdateS5MuseumEncounter"](mh.player)               # first check: places, arms, then looks
        armed_at_init = len(mh.arm_calls)
        self.assertTrue(all(r.weapon is mh.ns["RaiderWeapon"] for r in raiders))
        self.assertEqual(len(_has(mh, "s5 museum_raider ")), 3)
        self.assertTrue(all("ok=true" in ln for ln in _has(mh, "s5 museum_raider ")))
        mh.ns["UpdateS5MuseumEncounter"](mh.player)
        self.assertEqual(len(mh.arm_calls), armed_at_init)        # a gun in the hands is not armed again

    def test_a_body_that_is_not_loaded_is_not_looked_at_yet(self):
        mh, raiders = self._museum()
        raiders[0].loaded = False
        mh.ns["s5MuseumInitialized"] = True
        mh.ns["UpdateS5MuseumEncounter"](mh.player)
        self.assertIs(raiders[0].weapon, self.unarmed)
        self.assertEqual(_has(mh, "s5 museum_raider 0 "), [])
        raiders[0].loaded = True
        mh.ns["UpdateS5MuseumEncounter"](mh.player)
        self.assertIs(raiders[0].weapon, mh.ns["RaiderWeapon"])
        self.assertIn("was=", _has(mh, "s5 museum_raider 0 rearm try=1 of=5")[0])

    def test_five_tries_then_it_stops_and_says_so(self):
        mh, raiders = self._museum(n=1)
        raiders[0].equip_takes = False
        mh.ns["s5MuseumInitialized"] = True
        for _ in range(9):
            mh.ns["UpdateS5MuseumEncounter"](mh.player)
        self.assertEqual(len(mh.arm_calls), 5)
        self.assertEqual(len(_has(mh, "s5 museum_raider 0 rearm try=")), 5)
        self.assertIn("gave_up=true", _has(mh, "s5 museum_raider 0 rearm try=5")[0])


class NamesStarfieldHas(unittest.TestCase):
    """Faults 7 and 8."""

    def test_the_terminal_menu_is_registered_by_starfields_name(self):
        text = SANCTUARY_PSC.read_text(encoding="utf-8")
        names = re.findall(r'RegisterForMenuOpenCloseEvent\("(\w+)"\)', r11._extract_fn(text, "RegisterMenuGuards")[1])
        self.assertNotIn("TerminalMenu", names)
        self.assertIn("GenesisTerminalMenu", names)
        self.assertIn('"GenesisTerminalMenu"', BLOCKING_MENUS_H.read_text(encoding="utf-8"))   # the plugin's own list
        self.assertEqual(len(names), 15)                          # none lost

    def test_the_combat_keys_do_not_look_into_a_plugin_that_is_not_installed(self):
        text = COMBAT_INPUT_PSC.read_text(encoding="utf-8")
        find = _fn_body(text, "FindQuest")
        self.assertLess(find.index('Game.IsPluginInstalled("FO4SFCombat.esm")'), find.index("Game.GetFormFromFile("))
        self.assertIn("reason=combat_plugin_not_installed", find)
        for fn, key in (("OnVatsKey", "vats"), ("OnAmmoKey", "ammo")):
            body = _fn_body(text, fn)
            self.assertIn(f'FindQuest("{key}")', body)
            self.assertNotIn("GetFormFromFile", body)
        self.assertRegex(text, r"(?m)^Function OnVatsKey\(\) global$")        # still what the DLL calls: no arguments
        self.assertRegex(text, r"(?m)^Function OnAmmoKey\(\) global$")


class Fix1ParityLines(unittest.TestCase):
    def test_new_behaviours_have_parity_lines(self):
        text = PARITY_MD.read_text(encoding="utf-8")
        ids = re.findall(r"(?m)^\|\s*((?:PA|MI)-\d\d)\s*\|", text)
        for want in ("PA-07", "MI-07", "MI-08", "MI-09", "MI-10"):
            self.assertIn(want, ids)
        self.assertNotRegex(text, r"0x[0-9A-Fa-f]{7,}")


if __name__ == "__main__":
    unittest.main()
