"""Lane "pa-entry-time" (15 Dec 2026): how long the two presses on the power armor take, against Fallout 4.

The owner said after the Starfield run of 14 Dec 2026 that getting into the suit takes too long. Measured in that
run (scripts/powerarmor/measure_pa_entry.py on the run's own log and frames; the table is private):

  press 1 to free         4.27 s   Fallout 4 3.4 s   (our own calls before the 3.4 s timer was started: 0.74 s)
  press 2 to suit seen    10.1 to 11.0 s   Fallout 4 7.5 s   (our own suit-on work, 2.6 to 3.1 s, began only
                                                              AFTER the 7.1 s Fallout 4 spends on its climb-in)
  press 2 to free         7.3 s    Fallout 4 8.3 s   (inside Fallout 4's; left alone)

The model here is the script itself: FO4SF_PAPortQuest.psc run through the same translator and fakes as
tests/test_trace_pa_concord.py, with a clock that moves by what each of OUR calls cost in the 14 Dec run, and its
own timers fired in time order. The seconds Fallout 4 takes are the script's own constants (13 Dec run). Pure
stdlib, synthetic world; no private file is read.

Run against another build's script (the "before" evidence):  FO4SF_PA_PSC=<path to FO4SF_PAPortQuest.psc>
"""

from __future__ import annotations

import os
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))

from tests import test_r11_cell_independent_quest as r11  # noqa: E402
from tests import test_trace_pa_concord as t  # noqa: E402

PORT_PSC = Path(os.environ.get("FO4SF_PA_PSC") or (REPO_ROOT / "scripts" / "powerarmor" / "port" / "FO4SF_PAPortQuest.psc"))
MISSION_PSC = REPO_ROOT / "scripts" / "mission" / "FO4SF_Min00Quest.psc"
PARITY_MD = REPO_ROOT / "docs" / "powerarmor" / "PARITY.md"

# Fallout 4, 13 Dec run, card 01 (the same numbers the script carries as constants).
FO4_PRESS1_FREE_S = 3.4
FO4_PRESS2_SIT_S = 7.1
FO4_PRESS2_FREE_S = 8.3
SLACK_S = 0.1

# What OUR calls cost in the Starfield run of 14 Dec 2026 (seconds between the script's own log lines).
COST_14_DEC = {
    "press_core_calls": 0.37,      # press 1 only: core out of the pack, charge, frame's core line
    "press_layer": 0.37,           # the control lock, up to the timer start (0.74 s in all on press 1)
    "before_reading": 0.42,        # the diagnostic 'before' line of the entry step
    "pieces_and_race": 2.02,       # 2.37 s from the 'before' line to the fall perk line, less the 0.35 s wait
    "dials": 0.26,                 # fall perk line to hud_handoff
}
NO_COST = {k: 0.0 for k in COST_14_DEC}

# Card 01: press 1 holds everything but looking; press 2 holds moving, camera switch and menus only.
ARGS = ("movement", "fighting", "camswitch", "looking", "sneaking", "menu", "activate", "journal", "vats",
        "favorites", "running")
CARD_PRESS2_HELD = {"movement", "camswitch", "menu"}
CARD_PRESS2_MUST_BE_FREE = {"fighting", "activate", "looking"}


class _Timed(t._Port):
    """The port with a moving clock: our calls cost time, waits take their time, timers fire when due."""

    def __init__(self, cost):
        saved = t.PORT_PSC
        t.PORT_PSC = PORT_PSC
        try:
            super().__init__(functions=list(t._PORT_FUNCTIONS) + ["StartPress2Work"])
        finally:
            t.PORT_PSC = saved
        self.cost = cost
        self.due: dict[int, float] = {}
        self.waits: list[float] = []
        self.seen_at: list[float] = []         # when the screen is back after the entry's black
        self.black_at: list[float] = []
        self.freed_at: dict[int, float] = {}   # layer number -> clock when it was deleted
        ns = self.ns

        def start_timer(sec, tid):
            self.timers[int(tid)] = float(sec)
            self.due[int(tid)] = self.clock + float(sec)

        def cancel_timer(tid):
            self.timers.pop(int(tid), None)
            self.due.pop(int(tid), None)

        def wait(sec):
            self.waits.append(float(sec))
            self.clock += float(sec)

        def fade(out, _black, _delay, secs, *_rest):
            (self.black_at if out else self.seen_at).append(self.clock + float(secs))

        def costly(name, key, when=lambda *_a: True):
            inner = ns[name]

            def run(*a):
                if when(*a):
                    self.clock += self.cost[key]
                return inner(*a)
            ns[name] = run

        ns["StartTimer"], ns["CancelTimer"] = start_timer, cancel_timer
        ns["Utility"].Wait = wait
        ns["Game"].FadeOutGame = fade
        costly("HeldFusionCore", "press_core_calls")
        costly("Reading", "before_reading", lambda when, *_a: when == "before")
        costly("EquipAllPaPieces", "pieces_and_race", lambda _p, add_missing: bool(add_missing))
        make = ns["InputEnableLayer"].Create

        def make_layer():
            self.clock += self.cost["press_layer"]
            return make()
        ns["InputEnableLayer"].Create = make_layer
        hud = ns["HudHandOffEnter"]

        def hud_enter(*a):
            self.clock += self.cost["dials"]
            return hud(*a)
        ns["HudHandOffEnter"] = hud_enter

    def run_press_timers(self, skip=()):
        """Fire the press timers in time order. A timer fires at its own time even when a longer call of ours
        is still running (the game runs it in between), so the clock never moves back for the rest."""
        names = ("TIMER_PRESS1", "TIMER_PRESS1_SAFETY", "TIMER_PRESS2", "TIMER_PRESS2_WORK")
        ids = {self.ns[n] for n in names if n in self.ns and n not in skip}
        while True:
            ready = sorted((d, tid) for tid, d in self.due.items() if tid in ids)
            if not ready:
                return
            due, tid = ready[0]
            del self.due[tid]
            self.timers.pop(tid, None)
            held = self.clock
            self.clock = due
            live = [i for i, layer in enumerate(self.layers) if not layer.deleted]
            self.ns["OnTimer"](tid)
            for i in live:
                if self.layers[i].deleted:
                    self.freed_at[i] = due
            self.clock = max(held, self.clock)


def _two_presses(cost, skip=()):
    """(press 1 to free, press 2 to suit seen, press 2 to free, harness)."""
    h = _Timed(cost)
    h.player.items[h.core_core] = 1
    h.poll()
    t1 = h.clock
    h.press(h.frame)
    h.run_press_timers()
    free1 = h.freed_at[0] - t1
    h.clock = max(h.clock, h.freed_at[0]) + 1.7           # Fallout 4's free gap between the presses
    t2 = h.clock
    h.press(h.frame)
    h.run_press_timers(skip=skip)
    if not h.ns["InSuit"] or not h.seen_at:
        raise AssertionError("the two presses did not end in the suit")
    return free1, h.seen_at[-1] - t2, h.freed_at[1] - t2, h


def _fn(text, name):
    return r11._extract_fn(text, name)[1]


class EntryTakesFallout4sTime(unittest.TestCase):
    def test_press_1_frees_after_fallout_4s_3_4_s_with_our_own_calls_counted(self):
        free1, _seen, _free2, h = _two_presses(COST_14_DEC)
        over = free1 - FO4_PRESS1_FREE_S
        self.assertLessEqual(
            free1, FO4_PRESS1_FREE_S + SLACK_S,
            f"press 1 to free is {free1:.2f} s, Fallout 4's is {FO4_PRESS1_FREE_S} s: {over:.2f} s of our own calls "
            f"(core, charge, control lock: {COST_14_DEC['press_core_calls'] + COST_14_DEC['press_layer']:.2f} s in the "
            "14 Dec run) run BEFORE the lock timer is started and are added on top of it")
        self.assertGreaterEqual(free1, FO4_PRESS1_FREE_S - SLACK_S, "shorter than Fallout 4's own 3.4 s")
        self.assertAlmostEqual(h.ns["PRESS1_LOCK_S"], FO4_PRESS1_FREE_S)

    def test_press_2_has_the_suit_on_inside_fallout_4s_8_3_s(self):
        _free1, seen, free2, h = _two_presses(COST_14_DEC)
        work = sum(COST_14_DEC[k] for k in ("before_reading", "pieces_and_race", "dials")) + sum(h.waits)
        self.assertLessEqual(
            seen, FO4_PRESS2_FREE_S + SLACK_S,
            f"press 2 to suit seen is {seen:.2f} s, Fallout 4 is free again after {FO4_PRESS2_FREE_S} s: our own "
            f"suit-on work ({work:.2f} s: 'before' reading {COST_14_DEC['before_reading']}, waits {h.waits}, pieces "
            f"and race {COST_14_DEC['pieces_and_race']}, dials {COST_14_DEC['dials']}, fade back 0.35) starts only "
            f"after the {FO4_PRESS2_SIT_S} s lock instead of inside it")
        self.assertLessEqual(free2, FO4_PRESS2_FREE_S + SLACK_S)
        self.assertAlmostEqual(h.ns["PRESS2_LOCK_S"], FO4_PRESS2_SIT_S)
        self.assertEqual(h.enter_count, 1)
        self.assertEqual([c[0] for c in h.mission.calls].count("OnPowerArmorEntered"), 1)

    def test_nothing_is_shorter_than_fallout_4_on_a_machine_where_our_calls_cost_nothing(self):
        # No invented shorter number: with instant calls the screen still comes back no earlier than the 7.1 s
        # Fallout 4 spends climbing in, and the controls are not freed before them.
        free1, seen, free2, _h = _two_presses(NO_COST)
        self.assertGreaterEqual(free1, FO4_PRESS1_FREE_S - 0.001)
        self.assertGreaterEqual(seen, FO4_PRESS2_SIT_S - 0.001)
        self.assertLessEqual(seen, FO4_PRESS2_FREE_S + SLACK_S)
        self.assertGreaterEqual(free2, FO4_PRESS2_SIT_S - 0.001)
        self.assertLessEqual(free2, FO4_PRESS2_FREE_S + SLACK_S)

    def test_a_lost_early_timer_still_ends_in_the_suit_once(self):
        # The 7.1 s timer alone does the whole entry, as before this lane (late, but never stuck outside).
        _free1, _seen, free2, h = _two_presses(COST_14_DEC, skip=("TIMER_PRESS2_WORK",))
        self.assertTrue(h.ns["InSuit"])
        self.assertEqual(h.enter_count, 1)
        self.assertLessEqual(free2, FO4_PRESS2_FREE_S + SLACK_S)
        self.assertEqual(h.ns["PressPhase"], 0)

    def test_a_release_stops_the_early_timer(self):
        h = _Timed(NO_COST)
        if "TIMER_PRESS2_WORK" not in h.ns:
            self.fail("no early suit-on timer: the suit-on work can only start after the 7.1 s lock")
        h.player.items[h.core_core] = 1
        h.poll()
        h.press(h.frame)
        h.run_press_timers()
        h.press(h.frame)
        self.assertIn(h.ns["TIMER_PRESS2_WORK"], h.timers)
        h.ns["ReleasePress"]("test")
        self.assertNotIn(h.ns["TIMER_PRESS2_WORK"], h.timers)
        self.assertNotIn(h.ns["TIMER_PRESS2"], h.timers)
        self.assertFalse(h.ns["InSuit"])

    def test_no_wait_of_ours_is_left_on_the_path_but_the_black_screen_and_the_hold_to_7_1_s(self):
        text = PORT_PSC.read_text(encoding="utf-8")
        waits = []
        for name in ("HandleFramePress", "FinishPress2", "StartPress2Work", "Step40AddOnlyFallbackEnter",
                     "ReleasePress", "NoteEntered", "StartEntryHints"):
            if re.search(rf"^Function {name}\(", text, re.M):
                waits += [(name, w) for w in re.findall(r"Utility\.Wait\(([^)]*)\)", _fn(text, name))]
        self.assertEqual(waits, [("Step40AddOnlyFallbackEnter", "0.35"), ("Step40AddOnlyFallbackEnter", "holdLeft")])
        # The settle timer and the once-a-second check hold nothing up: neither frees a press nor ends the entry.
        timer = _fn(text, "OnTimer")
        settle = timer[timer.index("aiTimerID >= TIMER_SETTLE"):]
        self.assertNotIn("ReleasePress", settle)
        self.assertNotIn("FinishPress2", settle)
        self.assertNotRegex(_fn(text, "HandleFramePress"), r"POLL_S|SETTLE_S")


class Press2IsFallout4sPress(unittest.TestCase):
    def test_the_objective_is_ticked_at_press_2_not_at_the_end(self):
        _f, _s, _f2, h = _two_presses(COST_14_DEC)
        calls = [c[0] for c in h.mission.calls]
        self.assertEqual(calls[:2], ["OnPowerArmorCoreInserted", "OnPowerArmorEntering"])
        text = PORT_PSC.read_text(encoding="utf-8")
        press = _fn(text, "HandleFramePress")
        press2 = press[press.index("PressPhase = 2"):]
        self.assertIn('NotifyMission("OnPowerArmorEntering")', press2)
        # The mission's side of that call sets the stage and ticks "Enter the Power Armor" (objective 110).
        mission = MISSION_PSC.read_text(encoding="utf-8")
        self.assertIn("OnPowerArmorEntered(who)", _fn(mission, "OnPowerArmorEntering"))
        entered = _fn(mission, "OnPowerArmorEntered")
        self.assertIn("SetStage(60)", entered)
        self.assertIn("SetObjectiveCompleted(110)", entered)

    def test_press_2_holds_what_card_01_says_and_nothing_else(self):
        _f, _s, _f2, h = _two_presses(COST_14_DEC)
        layer = h.layers[1]
        held = {name for name, off in zip(ARGS, layer.disabled) if off}
        self.assertEqual(held, CARD_PRESS2_HELD)
        self.assertFalse(held & CARD_PRESS2_MUST_BE_FREE)
        self.assertTrue(layer.jumping)
        self.assertTrue(layer.deleted)


class ParityLines(unittest.TestCase):
    def test_parity_has_a_line_per_behaviour_touched(self):
        text = PARITY_MD.read_text(encoding="utf-8")
        for pid in ("PA-13", "PA-14"):
            row = next((ln for ln in text.splitlines() if ln.startswith(f"| {pid} |")), None)
            self.assertIsNotNone(row, f"no {pid} line in PARITY.md")
            self.assertIn("14 Dec", row)
            self.assertIn("13 Dec", row)
            self.assertEqual(row.count("|"), 6, f"{pid}: five cells")


if __name__ == "__main__":
    unittest.main()
