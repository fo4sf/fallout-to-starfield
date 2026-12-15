"""fix1 (14 Dec 2026): the new-game script after the owner's Starfield run of 13 Dec.

Five faults, one test class each. Every test here FAILS on the script of commit 7c10d0fc (the build that ran) and
passes on the fix. As in tests/test_trace_pipexit.py the production Papyrus bodies run through the
tests.test_exit_arrival translator with the game's calls replaced by recorders; all data is synthetic. These tests prove
what the script ASKS for and in which order. They do not prove what the game shows: those are game rows.

1. Arrival lock: the landing comes at the end of the 8.9 s beat, not at the end of the platform rise.
2. The fade in at the top is never asked while a LoadingMenu is open.
3. The door console's two clips are not asked for while the console has no animation graph.
4. The Pip-Boy plugin route: bound by a property, answered by the plugin, with a fall-back when it is not.
5. Log lines say what was read, not what was typed.
"""
import re
import unittest

from tests.test_exit_arrival import Reference
from tests.test_newgame import PSC, read
from tests import test_trace_pipexit as tp                   # as a module: its test classes must not be collected here
from tests.test_trace_pipexit import ARRIVAL_FUNCS, HOLD_FUNCS, Glob, Harness, body_of


class ArrivalHarness(Harness):
    """The lift arrival harness of tests/test_trace_pipexit.py (Step3) without its test methods."""
    FUNCS = HOLD_FUNCS + ARRIVAL_FUNCS + ("OnMenuOpenCloseEvent",)
    VARS = tp.Step3LiftHoldAndArrivalBeatTests.VARS
    RISE_SECONDS = 11.6667                                    # our platform clip, as installed

    def extend_namespace(self):
        tp.Step3LiftHoldAndArrivalBeatTests.extend_namespace(self)
        log = self.log
        self.ns["Game"].FadeOutGame = lambda *a: log.append(("black_hold",) if a[0] else ("fade_call",))
        self.ns.update(landingLoadingMode=True, loadingHookRegistered=True, surfaceCogCarryArmed=True,
                       surfaceMovedAt=0.0, surfaceSets=1, landingAwaitingFadeIn=False)

    arrive = tp.Step3LiftHoldAndArrivalBeatTests.arrive
    land = tp.Step3LiftHoldAndArrivalBeatTests.land

    def menu(self, opening):
        self.ns["OnMenuOpenCloseEvent"]("LoadingMenu", opening)


class Fault1ArrivalLockTests(ArrivalHarness):
    """Owner run 13 Dec: locked 15.7 s at the top (Fallout 4: 8.9 s to the end of its clip). The landing waited for
    our 11.7 s platform rise, and the pass that ended the rise returned instead of landing."""

    def test_the_lock_is_the_beat_even_when_the_platform_rise_is_longer(self):
        self.arrive()
        took = self.land()
        self.assertGreaterEqual(took, 8.9)
        self.assertLessEqual(took, 9.05, "8.9 s and at most one 0.15 s pass, not the 11.7 s rise")
        self.assertNotIn("rise_end", self.kinds(), "the rise is still running when the controls come back")
        self.assert_order("rise_start", "fade_in", "discovery_release", "objective_done", "landing_quests", "note", "note",
                          "controls_on", "layer_deleted")
        self.assertFalse(self.held())
        self.assertTrue(self.ns["landedDuringRise"])
        self.assertFalse(self.ns["surfaceCogCarryArmed"], "a player who walks off is not a dropped rider")
        self.assertTrue(any(t.startswith("landing decision beat_over=True rise=running rise_left_s=") for t in self.traces),
                        self.traces)

    def test_the_beat_has_its_own_timer_and_it_lands_without_waiting_for_a_timer_1_pass(self):
        self.arrive()
        self.assertIn(("timer_start", 13, 8.92), self.log)
        self.now += 8.93
        self.ns["HandleArrivalBeatTimer"]()
        self.assertEqual(self.stage, 200)
        self.assertFalse(self.held())
        self.assertIn(("timer_cancel", 13), self.log)
        self.assertTrue(any(t.startswith("arrival beat timer fired beat_s=") for t in self.traces), self.traces)
        timer = body_of(read(PSC), "OnTimer")
        self.assertRegex(timer, r"aiTimerID == 13\s+HandleArrivalBeatTimer\(\)")
        self.assertRegex(timer, r"elseif stage == 40\s+GuardedCheckLanding\(player\)")

    def test_a_beat_timer_that_fires_early_or_with_no_beat_lands_nothing(self):
        self.ns["HandleArrivalBeatTimer"]()                   # no beat at all
        self.assertEqual(self.stage, 30)
        self.arrive()
        self.now += 4.0
        self.ns["HandleArrivalBeatTimer"]()
        self.assertEqual(self.stage, 40)
        self.assertTrue(self.held())

    def test_the_pass_that_ends_a_short_rise_goes_on_to_the_landing(self):
        """7c10d0fc: that pass returned, and the 0.25 s settle after it cost a second pass (0.5 to 1.15 s each)."""
        self.RISE_SECONDS = 3.0
        self.arrive()
        self.now += 9.0                                       # no pass at all until the beat is over
        self.ns["CheckLanding"](self.player)
        self.assertEqual(self.stage, 200, "one pass: rise ended, landed")
        self.assert_order("rise_end", "discovery_release", "controls_on")
        self.assertFalse(self.ns["landedDuringRise"])

    def test_two_landing_checks_never_run_at_once_and_a_stale_flag_is_not_believed(self):
        self.arrive()
        self.now += 9.0
        self.ns["checkLandingBusy"], self.ns["checkLandingBusyAt"] = True, self.now
        self.ns["GuardedCheckLanding"](self.player)
        self.assertEqual(self.stage, 40, "another pass is inside the check")
        self.now += 5.1
        self.ns["GuardedCheckLanding"](self.player)
        self.assertEqual(self.stage, 200, "a flag older than 5 s cannot lock the landing out")
        self.assertFalse(self.ns["checkLandingBusy"])
        self.assertEqual(self.kinds().count("discovery_release"), 1)

    def test_without_a_beat_the_landing_still_waits_for_the_rise(self):
        self.ns["ArrivalBeatSeconds"] = 0.0
        self.arrive()
        took = self.land()
        self.assertGreaterEqual(took, 11.6667)
        self.assert_order("rise_end", "discovery_release")
        self.assertFalse(self.held())


class Fault1RiseEndAfterLandingTests(Harness):
    """The rise that ends after the landing must not put a free player back on the pad."""
    FUNCS = HOLD_FUNCS + ("FinishSurfaceCogRise",)
    VARS = Harness.VARS + ", arrivedAt"

    def extend_namespace(self):
        self.world = object()
        self.player = Reference(self.world, (-1150.0, -2700.0, 98.0))     # 50 m from the pad: he walked off
        self.box = []
        self.ns.update(
            ArrivalX=0.0, ArrivalY=0.0, ArrivalZ=100.0, ArrivalHeading=120.0, MergeOffsetX=-1200.0, MergeOffsetY=-2700.0,
            DisableHilltopFloorBox=self.box.append, UnregisterForAnimationEvent=lambda *a: None, arrivedAt=0.0,
        )

    def test_a_player_who_already_landed_is_not_moved_and_the_floor_box_still_goes(self):
        self.ns["landedDuringRise"] = True
        self.ns["surfaceCogRising"] = True
        self.ns["FinishSurfaceCogRise"](self.player)
        self.assertEqual(self.player.moves, [], "he has the controls: no move back to the pad")
        self.assertEqual(self.box, ["first_rise_end"])
        self.assertFalse(self.ns["surfaceCogRising"])
        self.assertFalse(self.ns["landedDuringRise"])
        self.assertIn("surface_cog rise end after_landing=true player=not_moved", self.traces)

    def test_a_rise_that_ends_before_the_landing_still_puts_an_off_pad_player_on_the_pad(self):
        self.ns["surfaceCogRising"] = True
        self.ns["FinishSurfaceCogRise"](self.player)
        self.assertEqual(self.player.moves, [(-1200.0, -2700.0, 100.0)])

    def test_a_load_after_such_a_landing_does_not_put_the_player_back_either(self):
        load = body_of(read(PSC), "RecoverPairedLiftOnLoad")
        self.assertIn("bool riseAfterLanding = surfaceCogRising && landedDuringRise", load)
        self.assertIn("(surfaceCogRising && !riseAfterLanding)", load)
        self.assertLess(load.index("bool riseAfterLanding"), load.index('ResetLandingFadeHold("load")'))
        self.assertIn('SendSurfaceCogToTop(lateCog, 1, "load_rise_after_landing")', load)


class Fault2FadeInAndLoadingMenuTests(ArrivalHarness):
    """Owner run 13 Dec: the fade in was asked with a LoadingMenu up (it closed about 0.5 s later). One loading menu
    closed and the next opened in the same instant, and the arrival read "closed" in between."""

    def at_the_top(self):
        self.ns["BeginLiftHold"](self.player)
        self.ns["AdvanceTo"](40)

    def test_the_fade_in_waits_for_the_loading_menu_and_for_its_close_to_settle(self):
        self.at_the_top()
        self.menu(False)                                      # the fifth loading menu closes ...
        self.menu(True)                                       # ... and the sixth opens in the same instant
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        self.assertNotIn("fade_in", self.kinds(), "never a fade in under an open LoadingMenu")
        self.assertIn("rise_start", self.kinds(), "the work that belongs under the black is done meanwhile")
        self.assertIn("black_hold", self.kinds())
        self.assertFalse(self.ns["surfaceFadeInDone"])
        self.assertEqual(self.ns["arrivalBeatStartedAt"], 0.0, "the beat is counted from the black lifting")
        self.assertTrue(any(t.startswith("story_fade held why=loading_menu_open path=loading_close") for t in self.traces),
                        self.traces)
        self.assertTrue(any(e[:2] == ("timer_start", 14) for e in self.log), self.log)
        self.now += 1.05
        self.ns["HandleLandingFadeTimer"]()                   # still open: still black
        self.assertNotIn("fade_in", self.kinds())
        self.menu(False)                                      # the last loading menu closes
        self.assertNotIn("fade_in", self.kinds(), "a close has to settle: the next menu may open at once")
        self.assertIn(("timer_start", 14, 0.32), self.log)
        self.now += 0.33
        self.ns["HandleLandingFadeTimer"]()
        self.assertIn("fade_in", self.kinds())
        self.assertTrue(self.ns["surfaceFadeInDone"])
        self.assertEqual(self.ns["arrivalBeatStartedAt"], self.now)
        self.assertEqual(self.kinds().count("rise_start"), 1)
        self.assert_order("rise_start", "black_hold", "controls_off", "fade_in")
        self.assertTrue(any("story_fade single_pass=true path=loading_close loading_menu_open=False" in t for t in self.traces))
        self.assertTrue(any(t.startswith("story_fade release why=after_loading_menu_open held_s=") for t in self.traces),
                        self.traces)
        self.assertEqual([t for t in self.traces if "loading_menu_open=True" in t and "story_fade single_pass" in t], [])
        self.fade_at = self.now
        self.assertLessEqual(self.land(), 9.05)               # and the arrival goes on as in fault 1

    def test_a_loading_menu_that_never_reports_its_close_cannot_keep_the_black(self):
        self.at_the_top()
        self.menu(True)
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        self.now += 5.9
        self.ns["HandleLandingFadeTimer"]()
        self.assertNotIn("fade_in", self.kinds())
        self.now += 0.2                                       # LandingFadeLoadingWait = 6 s
        self.ns["HandleLandingFadeTimer"]()
        self.assertIn("fade_in", self.kinds())
        self.assertTrue(any(t.startswith("story_fade release why=safety_timer") for t in self.traces), self.traces)

    def test_nothing_lands_and_no_hold_is_released_while_the_fade_in_is_held(self):
        self.at_the_top()
        self.menu(True)
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        for _ in range(5):
            self.now += 0.15
            self.ns["CheckLanding"](self.player)
        self.assertEqual(self.stage, 40)
        self.assertNotIn("discovery_release", self.kinds())
        self.assertNotIn("fade_in", self.kinds(), "timer 1's passes do not lift the black under the loading menu either")
        self.assertEqual(self.ns["arrivalBeatStartedAt"], 0.0)
        self.ns.update(liftPairActive=False, liftPairTransferPending=False, surfaceMovedAt=0.0, surfaceCogRising=False,
                       interiorLiftDescending=False)
        self.ns["ReleaseLiftHoldAfterLaterRide"]()
        self.assertTrue(self.held(), "the black has not lifted yet")
        self.menu(False)
        self.now += 0.35
        self.ns["CheckLanding"](self.player)                  # timer 1's pass asks for the held fade in too
        self.assertIn("fade_in", self.kinds())

    def test_no_loading_menu_no_wait_and_the_two_second_guard_keeps_its_way_through(self):
        self.at_the_top()
        self.ns["CompleteLandingFadeIn"](self.player, "immediate")
        self.assertIn("fade_in", self.kinds())
        self.assertTrue(any(t.startswith("story_fade release why=no_loading_menu held_s=0") for t in self.traces), self.traces)
        self.log.clear()
        self.ns.update(surfaceFadeInDone=False, loadingMenuOpen=True)
        self.ns["CompleteLandingFadeIn"](self.player, "guard")   # timer 5: the close was never reported for 2 s
        self.assertIn("fade_in", self.kinds())

    def test_a_second_call_that_fades_in_during_the_rise_start_is_not_followed_by_a_second_fade_in(self):
        """Second reader: the rise start makes game calls; timer 1's landing check can come in at each of them, find
        the fade in due and ask for it. The first call must then stop: one fade in, one beat start, one gap line."""
        self.at_the_top()
        self.ns["surfaceCogRisePending"] = True
        play_rise = self.ns["PlaySurfaceCogRise"]
        inner = []

        def slow_rise(player):
            play_rise(player)
            self.now += 0.4                                   # the rise start took long (busy script engine) ...
            self.ns["CheckLanding"](player)                   # ... and timer 1's pass came in meanwhile
            inner.append(self.kinds().count("fade_in"))
            self.now += 0.05

        self.ns["PlaySurfaceCogRise"] = slow_rise
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        self.assertEqual(inner, [1], "the pass that came in asked for the fade in (nothing held it)")
        self.assertEqual(self.kinds().count("fade_in"), 1, "and the first call did not ask again")
        self.assertEqual(len([t for t in self.traces if t.startswith("arrival beat begin")]), 1, self.traces)
        self.assertEqual(len([t for t in self.traces if t.startswith("ascent gap_ms=")]), 1, self.traces)
        self.assertEqual(self.ns["arrivalBeatStartedAt"], self.now - 0.05, "the beat keeps its first start")
        self.assertTrue(any(t.startswith("story_fade first call ends: answered meanwhile") for t in self.traces))

    def test_on_a_later_ride_timer_1_also_carries_the_held_fade_in_and_its_safety(self):
        """Second reader: at stage 200 CheckLanding never runs. Without timer 14 (lost, late) the black of a later
        ride up must still lift: timer 1's release check asks for the held fade in as well."""
        self.at_the_top()
        self.ns.update(firstExitSurfaceRiseDone=True, laterSurfaceAscent=True, surfaceCogRisePending=False)
        self.ns["AdvanceTo"](200)
        self.menu(True)
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        self.ns.update(liftPairActive=False, liftPairTransferPending=False, surfaceMovedAt=0.0, surfaceCogRising=False,
                       interiorLiftDescending=False)
        self.now += 3.0
        self.ns["ReleaseLiftHoldAfterLaterRide"]()            # no timer 14 fires in this test
        self.assertNotIn("fade_in", self.kinds())
        self.assertTrue(self.held())
        self.now += 3.1                                       # past LandingFadeLoadingWait
        self.ns["ReleaseLiftHoldAfterLaterRide"]()
        self.assertIn("fade_in", self.kinds())
        self.assertTrue(any(t.startswith("story_fade release why=safety_timer") for t in self.traces), self.traces)
        self.now += 1.0
        self.ns["ReleaseLiftHoldAfterLaterRide"]()
        self.assertFalse(self.held(), "and the next pass frees the player")

    def test_a_pass_that_decided_to_hold_asks_for_no_black_after_another_pass_has_faded_in(self):
        """Second reader: a pass decides "hold" just before the close has settled and writes its log line; the
        settle timer's pass comes in during that call and fades in. A black frame asked after that would stay."""
        self.at_the_top()
        self.menu(False)
        self.now += 0.29
        plain = self.ns["Trace"]

        def trace(msg):
            plain(msg)
            if str(msg).startswith("story_fade held why=loading_menu_just_closed"):
                self.now += 0.05
                self.ns["HandleLandingFadeTimer"]()           # timer 14: the close has settled now
        self.ns["Trace"] = trace
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        kinds = self.kinds()
        self.assertEqual(kinds.count("fade_in"), 1)
        self.assertNotIn("black_hold", kinds[kinds.index("fade_in"):], "no black is asked after the fade in")
        self.assertNotIn(("timer_start", 14, 0.1), self.log[[e[0] for e in self.log].index("fade_in"):])

    def test_a_failed_ride_a_new_move_and_a_load_drop_a_held_fade_in(self):
        psc = read(PSC)
        self.assertIn("ResetLandingFadeHold(why)", body_of(psc, "ResetArrivalBeat"))
        self.assertIn('ResetLandingFadeHold("surface_move")', body_of(psc, "Surface"))
        self.assertIn('ResetLandingFadeHold("load")', body_of(psc, "RecoverPairedLiftOnLoad"))
        self.assertRegex(body_of(psc, "OnTimer"), r"aiTimerID == 14\s+HandleLandingFadeTimer\(\)")
        self.at_the_top()
        self.menu(True)
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        self.ns["ResetArrivalBeat"]("fail_exit")
        self.assertFalse(self.ns["landingFadePrepared"])
        self.assertIn(("timer_cancel", 14), self.log)
        self.assertFalse(self.held())
        self.log.clear()
        self.ns["HandleLandingFadeTimer"]()                   # a late timer 14 does nothing
        self.assertEqual(self.log, [])


class Fault3ConsoleClipTests(Harness):
    """Owner run 13 Dec: two Papyrus errors, PlayAnimation("Stage2") and ("Stage3") on a console with no animation graph."""
    FUNCS = tp.Step2DoorConsoleTests.FUNCS
    VARS = tp.Step2DoorConsoleTests.VARS
    extend_namespace = tp.Step2DoorConsoleTests.extend_namespace
    at = tp.Step2DoorConsoleTests.at

    def test_no_clip_is_asked_of_a_console_without_a_graph_and_the_timing_is_kept(self):
        self.ns["ConsoleAnimGraph"] = False                    # the safety toggle: the console plugin is not installed
        self.ns["ActivateGearDoorConsole"]()
        self.assertNotIn("anim", self.kinds(), "PlayAnimation on an object with no graph is a Papyrus error")
        skipped = [t for t in self.traces if t.startswith("console clip skipped")]
        self.assertEqual(len(skipped), 1, "logged once, not once per clip")
        self.assertIn("clip=Play01 reason=no_anim_graph", skipped[0])
        self.assertIn("switch=ConsoleAnimGraph", skipped[0])
        self.assertEqual(self.at("note", "VAULT DOOR REMOTE ACCESS"), 3.5)
        self.assertEqual(self.at("door_open"), 9.6)
        self.assertEqual(self.at("controls_on"), 11.2)
        self.assertEqual(self.advanced, [(30, "vault_console")])

    def test_the_script_default_is_on_and_both_calls_go_through_the_switch(self):
        """fix3b: FO4SFDoorConsole.esm gives the console its graph, so the switch is on and the events are the
        generic state graph's (Play01 = Fallout 4's Stage2 cover, StateC_Play = Stage3 button)."""
        psc = read(PSC)
        self.assertRegex(psc, r"(?m)^bool Property ConsoleAnimGraph = true Auto Const")
        text = re.sub(r"\{.*?\}", "", body_of(psc, "ActivateGearDoorConsole"), flags=re.S)
        self.assertNotIn(".PlayAnimation(", text)
        self.assertEqual(re.findall(r'PlayConsoleClip\(portCon, "(\w+)"\)', text), ["Play01", "StateC_Play"])
        self.assertNotIn('"Play02"', text)                     # Play02 snaps the cover shut
        self.assertEqual(psc.count('.PlayAnimation("Stage'), 0)

    def test_with_the_switch_on_both_clips_are_asked_and_each_is_logged(self):
        self.ns["ConsoleAnimGraph"] = True
        self.ns["ActivateGearDoorConsole"]()
        self.assertEqual([e[1] for e in self.log if e[0] == "anim"], ["Play01", "StateC_Play"])
        self.assertEqual(len([t for t in self.traces if t.startswith("console clip asked clip=")]), 2)


class Fault4PluginRouteTests(Harness):
    """The plugin route: value 2 at the pickup, value 3 at the console; bound by a property; answered by the plugin."""
    FUNCS = tp.Step2DoorConsoleTests.FUNCS
    VARS = tp.Step2DoorConsoleTests.VARS
    extend_namespace = tp.Step2DoorConsoleTests.extend_namespace
    at = tp.Step2DoorConsoleTests.at

    def test_the_property_binds_the_route_without_any_form_id(self):
        self.ns["PipboyRequestGlobal"] = Glob(self.log)
        self.ns["HandlePipboyPickup"](self.player)
        self.assertIn(("plugin_request", 2.0), self.log)
        self.assertTrue(self.held(), "held until the first close")
        self.assertIn(("timer_start", 12, 6.0), self.log)
        self.assertNotIn("autosave", self.kinds())
        self.assertTrue(any("request=first_open_boot sent=True code=2.0 taken=True" in t and "bound_by=property" in t
                            for t in self.traces), self.traces)
        self.ns["HandlePipboyMenuEvent"](True)
        self.ns["HandlePipboyMenuEvent"](False)
        self.ns["HandlePipboyOpenTimer"]()
        self.assertFalse(self.held())
        self.assert_order("plugin_request", "controls_on", "layer_deleted", "autosave")
        self.assertRegex(read(PSC), r"(?m)^GlobalVariable Property PipboyRequestGlobal Auto Const")

    def test_a_record_no_plugin_polls_is_taken_back_and_the_pickup_goes_on_as_without_a_route(self):
        glob = self.ns["PipboyRequestGlobal"] = Glob(self.log, takes=False)
        self.ns["HandlePipboyPickup"](self.player)
        self.assertEqual(self.log.count(("wait", 0.1)), 6, "PipboyRequestAckWait = 0.6 s")
        self.assertEqual(glob.value, 0.0, "the request does not stay standing for a later moment")
        self.assertIn(("plugin_request_taken_back",), self.log)
        self.assertFalse(self.held())
        self.assert_order("plugin_request", "plugin_request_taken_back", "controls_on", "autosave")
        self.assertTrue(any("sent=True taken=False reason=plugin_did_not_take" in t for t in self.traces), self.traces)
        self.assertTrue(any("pipboy pickup finished why=no_plugin_route" in t for t in self.traces), self.traces)

    def test_the_form_id_binding_still_works_and_says_so(self):
        self.glob = Glob(self.log)
        self.ns["PipboyOpenRequestId"] = 0x900
        self.ns["HandlePipboyPickup"](self.player)
        self.assertTrue(any("taken=True" in t and "bound_by=form_id" in t for t in self.traces), self.traces)

    def test_an_open_that_came_while_the_request_waited_is_not_waited_for_again(self):
        glob = self.ns["PipboyRequestGlobal"] = Glob(self.log)
        glob.on_take = lambda: self.ns["HandlePipboyMenuEvent"](True)
        self.ns["HandlePipboyPickup"](self.player)
        self.assertTrue(self.ns["pipboyFirstOpenSeen"])
        self.assertNotIn(("timer_start", 12, 6.0), self.log, "an open-wait timer would end the pickup with the menu open")
        self.assertTrue(self.held())
        self.ns["HandlePipboyMenuEvent"](False)
        self.ns["HandlePipboyOpenTimer"]()
        self.assertTrue(any("pipboy pickup finished why=first_close" in t for t in self.traces), self.traces)

    def test_console_value_three_on_the_glass_and_the_stand_in_when_the_plugin_does_not_take_it(self):
        self.ns["PipboyRequestGlobal"] = Glob(self.log)
        self.ns["ActivateGearDoorConsole"]()
        self.assertIn(("plugin_request", 3.0), self.log)
        self.assertNotIn("note", self.kinds())
        self.assertEqual(self.at("controls_on"), 11.2)
        self.assertTrue(any("console screen shown on_glass=True stand_in=False" in t for t in self.traces), self.traces)
        self.setUp()                                          # a second console press in a fresh game
        self.ns["PipboyRequestGlobal"] = Glob(self.log, takes=False)
        self.ns["ActivateGearDoorConsole"]()
        self.assertEqual([e[1] for e in self.log if e[0] == "note"], ["VAULT DOOR REMOTE ACCESS", "READY"])
        self.assertEqual(self.at("note", "VAULT DOOR REMOTE ACCESS"), 4.1, "3.5 s and the 0.6 s wait for an answer")
        self.assertEqual(self.at("note", "READY"), 4.5, "the second line keeps its time")
        self.assertEqual(self.at("door_open"), 9.6)
        self.assertEqual(self.at("controls_on"), 11.2, "the wait for an answer does not lengthen the hold")
        self.assertTrue(any("console screen shown on_glass=False stand_in=True" in t for t in self.traces), self.traces)

    def test_the_key_hold_global_is_on_for_every_hold_and_off_at_every_end(self):
        """The plugin's second global: while it is 0.5 or more the Pip-Boy keys open nothing (Tab during a hold)."""
        hold = self.ns["PipboyKeyHoldGlobal"] = Glob(self.log, takes=False)
        self.ns["PipboyRequestGlobal"] = Glob(self.log)
        self.ns["HandlePipboyPickup"](self.player)
        self.assertEqual(hold.value, 1.0, "on from the press, through the scripted open, until the first close")
        self.ns["HandlePipboyMenuEvent"](True)
        self.ns["HandlePipboyMenuEvent"](False)
        self.ns["HandlePipboyOpenTimer"]()
        self.assertEqual(hold.value, 0.0)
        self.assertTrue(any(t.startswith("pipboy key hold on=true why=pipboy_pickup") for t in self.traces), self.traces)
        self.assertTrue(any(t.startswith("pipboy key hold on=false why=pipboy_first_close") for t in self.traces), self.traces)
        self.ns["ActivateGearDoorConsole"]()
        self.assertEqual(hold.value, 0.0, "off again when the console gives the controls back")
        self.assertTrue(any(t.startswith("pipboy key hold on=true why=door_console") for t in self.traces), self.traces)
        self.assertTrue(self.ns["BeginSceneHold"]("lift_ride", 3, 120.0))
        self.assertEqual(hold.value, 1.0)
        self.ns["SceneHoldSafetyRelease"]()                   # the safety timer clears it too
        self.assertEqual(hold.value, 0.0)
        hold.value = 1.0                                      # a save made in a hold, loaded: the layer is gone
        self.ns["sceneHoldLayer"] = None
        self.ns["RecoverSceneHoldOnLoad"]()
        self.assertEqual(hold.value, 0.0, "a load never leaves the Pip-Boy keys dead")

    def test_a_long_hold_re_arms_the_plugins_thirty_seconds_and_no_refresh_outlives_the_hold(self):
        """fix1 integration: the plugin gives its keys back 30 s after it first read the hold and counts again only
        after it has read 0. The lift hold runs about 36 s: at 24 s the global drops to 0 for 0.4 s and comes back."""
        hold = self.ns["PipboyKeyHoldGlobal"] = Glob(self.log, takes=False)
        self.assertTrue(self.ns["BeginSceneHold"]("lift_ride", 3, 120.0))
        self.assertEqual(hold.value, 1.0)
        self.assertIn(("timer_start", 16, 24.0), self.log)
        self.ns["RefreshPipboyKeyHold"](1)                    # timer 16
        self.assertEqual(hold.value, 0.0, "the plugin must read 0 once to start its 30 s again")
        self.assertIn(("timer_start", 17, 0.4), self.log)
        self.ns["RefreshPipboyKeyHold"](2)                    # timer 17
        self.assertEqual(hold.value, 1.0)
        self.assertEqual(self.log.count(("timer_start", 16, 24.0)), 2, "and the next refresh is set")
        self.assertTrue(self.held(), "the refresh never touches the hold itself")
        # the hold ends inside the gap: the global stays 0 and timer 17 must not set it again
        self.ns["RefreshPipboyKeyHold"](1)
        self.ns["EndSceneHold"]("Landed")
        self.assertIn(("timer_cancel", 16), self.log)
        self.assertIn(("timer_cancel", 17), self.log)
        self.ns["RefreshPipboyKeyHold"](2)                    # a timer that fires anyway
        self.assertEqual(hold.value, 0.0, "no hold runs: the Pip-Boy keys stay free")
        self.ns["RefreshPipboyKeyHold"](1)
        self.assertEqual(hold.value, 0.0)
        # a save made in a hold, loaded: the layer is gone, a refresh timer from the save writes nothing
        self.assertTrue(self.ns["BeginSceneHold"]("pipboy_pickup", 1, 150.0))
        self.ns["sceneHoldLayer"] = None
        self.ns["RecoverSceneHoldOnLoad"]()
        self.ns["RefreshPipboyKeyHold"](2)
        self.assertEqual(hold.value, 0.0, "a load never leaves the Pip-Boy keys dead")
        psc = read(PSC)
        self.assertRegex(psc, r"(?m)^int Property PipboyOpenRequestId = 0x000869 Auto Const")
        self.assertRegex(psc, r"(?m)^int Property PipboyKeyHoldId = 0x00086A Auto Const")
        self.assertRegex(psc, r"(?m)^string Property PipboyOpenRequestPlugin = \"FO4SFCoreValues.esm\" Auto Const")
        timer = body_of(psc, "OnTimer")
        self.assertIn("if aiTimerID == 16\n        RefreshPipboyKeyHold(1)", timer)
        self.assertIn("if aiTimerID == 17\n        RefreshPipboyKeyHold(2)", timer)

    def test_the_bound_ids_are_the_core_values_records(self):
        """fix1 integration: the two script defaults name records that core_values.json really holds."""
        import json
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "src", "fo4sf", "core", "core_values.json"), encoding="utf-8") as f:
            recs = {r["edid"]: r for r in json.load(f)["records"]}
        for edid, fid in (("FO4SF_PipboyOpenRequest", 0x869), ("FO4SF_PipboyKeyHold", 0x86A)):
            self.assertEqual(int(recs[edid]["id"], 16), fid)
            self.assertEqual(recs[edid]["type"], "GLOB")
            self.assertEqual(recs[edid]["default"], 0.0)
            self.assertFalse(recs[edid]["constant"])

    def test_without_the_key_hold_binding_nothing_is_written_and_one_line_says_so(self):
        self.assertTrue(self.ns["BeginSceneHold"]("a", 1, 10.0))
        self.ns["EndSceneHold"]("test")
        self.assertTrue(self.ns["BeginSceneHold"]("b", 1, 10.0))
        lines = [t for t in self.traces if t.startswith("pipboy key hold")]
        self.assertEqual(len(lines), 1, lines)
        self.assertIn("sent=False reason=no_plugin_route hook=PipboyKeyHoldGlobal", lines[0])
        self.assertRegex(read(PSC), r"(?m)^GlobalVariable Property PipboyKeyHoldGlobal Auto Const")

    def test_with_no_binding_the_old_log_line_and_the_old_behaviour(self):
        self.ns["HandlePipboyPickup"](self.player)
        self.assertNotIn("plugin_request", self.kinds())
        self.assertTrue(any("sent=False reason=no_plugin_route hook=PipboyOpenRequestId" in t for t in self.traces))
        self.assertNotIn(("wait", 0.1), self.log, "no route, no waiting for an answer")
        self.assertIn(("wait", 2.0), self.log)


class NodePlayer:
    def __init__(self, nodes):
        self.nodes = nodes

    def HasNode(self, name):
        return name in self.nodes


class Fault5HonestLogLineTests(ArrivalHarness):
    """Second read, 13 Dec: "first_person=True" was typed into the log text; "housing=false" with the Pip-Boy on screen."""
    FUNCS = ArrivalHarness.FUNCS + ("LogPipboyWrist3DNodes",)

    def test_the_lift_platform_line_says_what_was_asked_and_the_read_back_is_a_real_read(self):
        psc = read(PSC)
        self.assertNotIn("first_person=True", psc)
        self.assertNotIn('"lift platform first_person="', psc)
        self.ns["PrepareForLiftPlatform"](self.player)
        self.assertIn("lift platform first_person_asked=true first_person_read=not_readable_in_papyrus "
                      "weapon_was_drawn=True sheathe_asked=True", self.traces)
        self.assertIn(("timer_start", 15, 1.5), self.log)
        self.assertRegex(body_of(psc, "OnTimer"), r"aiTimerID == 15\s+LogLiftPlatformReadback\(\)")
        self.now += 1.5
        self.ns["LogLiftPlatformReadback"]()
        self.assertTrue(any(t.startswith("lift platform readback after_s=1.5 weapon_drawn=False ") for t in self.traces),
                        self.traces)

    def test_a_sheathe_the_game_did_not_take_shows_in_the_read_back(self):
        self.player.SheatheWeapon = lambda: None              # asked, not done
        self.ns["PrepareForLiftPlatform"](self.player)
        self.now += 1.5
        self.ns["LogLiftPlatformReadback"]()
        self.assertTrue(any("readback after_s=1.5 weapon_drawn=True" in t for t in self.traces), self.traces)

    def test_the_wrist_line_no_longer_gives_a_housing_verdict_from_stale_names(self):
        self.ns["LogPipboyWrist3DNodes"](NodePlayer({"PipboyScreen", "FO4WristHousing1st_37"}))   # this build's number
        self.assertEqual(self.traces, ["pipboy wrist 3d screen=True housing_node=name_not_matched_proves_nothing names_checked=8"])
        self.assertFalse(any("housing=False" in t or "housing=false" in t for t in self.traces))
        self.traces.clear()
        self.ns["LogPipboyWrist3DNodes"](NodePlayer({"PipboyScreen", "FO4WristHousing1st_21"}))
        self.assertEqual(self.traces, ["pipboy wrist 3d screen=True housing_node=name_matched names_checked=8"])

    def test_the_pickup_reads_the_weapon_back_too(self):
        pickup = body_of(read(PSC), "HandlePipboyPickup")
        self.assertIn('"pipboy pickup readback weapon_drawn=" + player.IsWeaponDrawn()', pickup)
        self.assertLess(pickup.index("Utility.Wait(PipboyPickupHold)"), pickup.index("pipboy pickup readback"))


class Fix1SafetyTests(unittest.TestCase):
    """Every hold keeps a safety timer; no new path reads a mission stage (D-WORLD-21)."""

    def test_new_paths_read_no_mission_stage_and_the_holds_keep_their_timers(self):
        psc = read(PSC)
        for name in ("PlayConsoleClip", "LogLiftPlatformReadback", "NoteArrivalFirstExit", "ArrivalBeatOver",
                     "HandleLandingFadeTimer", "ResetLandingFadeHold", "GuardedCheckLanding", "CompleteLandingFadeIn",
                     "RequestPipboyPlugin"):
            text = re.sub(r"\{.*?\}", "", body_of(psc, name), flags=re.S)
            for word in ("IsRunning", "GetStageDone", "IsObjective", "GetStage"):
                self.assertNotIn(word, text, "%s must work with no story mission (D-WORLD-21)" % name)
        fade = body_of(psc, "CompleteLandingFadeIn")
        self.assertIn("fadeHeldFor >= LandingFadeLoadingWait", fade)
        self.assertIn("StartTimer(fadeAgainIn, 14)", fade)
        self.assertRegex(psc, r"(?m)^float Property LandingFadeLoadingWait = 6\.0 Auto Const")
        self.assertRegex(psc, r"(?m)^float Property ArrivalBeatSeconds = 8\.9 Auto Const")
        self.assertRegex(psc, r"(?m)^float Property PipboyPickupSafety = 150\.0 Auto Const")
        self.assertIn("StartTimer(safety, 11)", body_of(psc, "BeginArrivalBeat"))


if __name__ == "__main__":
    unittest.main()
