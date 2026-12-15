"""Pip-Boy pickup, door console and lift arrival: the order of Fallout 4's own opening (pip-exit lane, 13 Dec 2026).

These tests run the production Papyrus bodies of scripts/newgame/FO4SF_NewGameQuest.psc through the
tests.test_exit_arrival translator with the game's calls replaced by recorders. They prove the ORDER the script asks
for (hold, weapon away, raise, wait, first open, release, autosave) and that every hold has a way out. They do not
prove what the game shows: that is a game row.
"""
import re
import unittest
from types import SimpleNamespace

from tests.test_exit_arrival import Reference, translated_functions
from tests.test_newgame import PSC, read

HOLD_FUNCS = ("BeginSceneHold", "ApplySceneHoldControls", "EndSceneHold", "SceneHoldSafetyRelease", "RecoverSceneHoldOnLoad")
PICKUP_FUNCS = ("HandlePipboyPickup", "RequestPipboyPlugin", "HandlePipboyMenuEvent", "HandlePipboyOpenTimer", "FinishPipboyPickup")
HOLD_VARS = (
    "sceneHoldLayer, sceneHoldWhy, sceneHoldStartedAt, pipboyFirstOpenPending, pipboyFirstOpenSeen, pipboyMenuOpenNow, "
    "pipboyPickedUp, pipboyGranted"
)
# move, fight, camera switch, look, sneak, menu, activate, journal, VATS, favourites, run
PICKUP_OFF = (True, False, True, False, False, True, False, False, False, False, False)


def body_of(text, name):
    """The source text of one function or event, header to its End line."""
    m = re.search(r"(?m)^(?:[\w\[\]]+ +)?(Function|Event) " + re.escape(name) + r"\(", text)
    if not m:
        raise AssertionError("no such function or event in the script: " + name)
    end = text.index("\nEnd" + m.group(1), m.start())
    return text[m.start():end]


class Layer:
    def __init__(self, log):
        self.log = log

    def DisablePlayerControls(self, *flags):
        self.log.append(("controls_off", tuple(bool(f) for f in flags)))

    def EnablePlayerControls(self, *flags):
        self.log.append(("controls_on",))

    def Delete(self):
        self.log.append(("layer_deleted",))


class Glob:
    """The request global. takes=True is a plugin that polls it: the first read after a request finds it back at 0
    (fix1: that zero is the plugin's answer). takes=False is a record no installed plugin polls."""

    def __init__(self, log, takes=True):
        self.log, self.value, self.takes, self.on_take = log, 0.0, takes, None

    def SetValue(self, v):
        self.value = v
        self.log.append(("plugin_request", v) if v >= 0.5 else ("plugin_request_taken_back",))

    def GetValue(self):
        if self.takes and self.value >= 0.5:
            self.value = 0.0
            if self.on_take is not None:
                self.on_take()
        return self.value


class Player:
    def __init__(self, log):
        self.log, self.weapon_drawn = log, True

    def SheatheWeapon(self):
        self.weapon_drawn = False
        self.log.append(("sheathe",))

    def IsWeaponDrawn(self):
        return self.weapon_drawn

    def PlayIdle(self, idle):
        self.log.append(("idle", idle))
        return True


class Harness(unittest.TestCase):
    FUNCS = HOLD_FUNCS + PICKUP_FUNCS
    VARS = HOLD_VARS

    def setUp(self):
        self.log, self.traces = [], []
        self.now = 100.0
        self.glob = None                                      # the plugin's request global; None = no such record
        log = self.log
        self.player = Player(log)

        def wait(seconds):
            log.append(("wait", round(seconds, 3)))
            self.now += seconds

        def get_form(form_id, plugin):
            if plugin == "Starfield.esm":
                return "examine_idle"
            if plugin == "FO4SFCoreValues.esm":
                return self.glob
            return None

        self.ns = dict(
            Trace=self.traces.append,
            InputEnableLayer=SimpleNamespace(Create=lambda: Layer(log)),
            Utility=SimpleNamespace(Wait=wait, GetCurrentRealTime=lambda: self.now),
            Game=SimpleNamespace(GetFormFromFile=get_form, ForceFirstPerson=lambda: log.append(("first_person",)),
                                 GetPlayer=lambda: self.player),
            StartTimer=lambda s, i: log.append(("timer_start", i, round(s, 3))),
            CancelTimer=lambda i: log.append(("timer_cancel", i)),
            RegisterForMenuOpenCloseEvent=lambda n: log.append(("menu_watch", n)),
            UnregisterForMenuOpenCloseEvent=lambda n: log.append(("menu_unwatch", n)),
            UnregisterForRemoteEvent=lambda *a: None,
            EnsurePipboyWristEquipped=lambda p, why: log.append(("equip", why)) or True,
            QueueSharedMapSetup=lambda why: log.append(("map_setup", why)),
            TriggerVaultPickupAutosave=lambda stage: log.append(("autosave", stage)),
            GetStage=lambda: 20,
            PipboyCorpseRef=None, PortPipboyStaticId=0, VaultPlugin="FO4Port.esm",
            PipboyPickupHold=2.0, PipboyFirstOpenWait=6.0, PipboyCloseSettle=1.0, PipboyPickupSafety=150.0,
            PipboyMenuName="FO4SF_PipboyMenu", PipboyOpenRequestId=0, PipboyOpenRequestPlugin="FO4SFCoreValues.esm",
            sceneHoldLayer=None, sceneHoldWhy="", sceneHoldStartedAt=0.0,
            pipboyFirstOpenPending=False, pipboyFirstOpenSeen=False, pipboyMenuOpenNow=False,
            pipboyPickedUp=False, pipboyGranted=False,
        )
        self.extend_namespace()
        exec(compile(translated_functions(read(PSC), names=self.FUNCS, variables=self.VARS), PSC, "exec"), self.ns)

    def extend_namespace(self):
        pass

    def kinds(self):
        return [e[0] for e in self.log]

    def assert_order(self, *kinds):
        """Each named step is in the log, in this order."""
        at = -1
        for k in kinds:
            found = next((i for i, e in enumerate(self.log) if i > at and e[0] == k), None)
            self.assertIsNotNone(found, "%s missing after step %d in %s" % (k, at, self.log))
            at = found

    def held(self):
        return self.ns["sceneHoldLayer"] is not None


class Step1PipboyPickupOrderTests(Harness):
    """DIFFERENCES 1.1: hold from the press, weapon away, raise, wait, first open, release at the first close, autosave."""

    def test_no_plugin_route_holds_two_seconds_then_releases_then_autosaves(self):
        self.ns["HandlePipboyPickup"](self.player)
        self.assertEqual(self.log[0], ("controls_off", PICKUP_OFF), "the hold is the first thing the pickup does")
        self.assert_order("controls_off", "equip", "first_person", "sheathe", "idle", "wait", "controls_on",
                          "layer_deleted", "autosave")
        self.assertIn(("wait", 2.0), self.log)
        self.assertIn(("timer_start", 11, 150.0), self.log)
        self.assertNotIn("plugin_request", self.kinds())
        self.assertFalse(self.held())
        self.assertTrue(any("reason=no_plugin_route hook=PipboyOpenRequestId" in t for t in self.traces), self.traces)
        self.assertTrue(any("pipboy pickup finished why=no_plugin_route" in t for t in self.traces), self.traces)
        self.assertEqual(self.kinds().count("autosave"), 1)

    def test_with_a_plugin_route_the_hold_lasts_until_the_first_close_and_the_autosave_follows_it(self):
        self.glob = Glob(self.log)
        self.ns["PipboyOpenRequestId"] = 0x900
        self.ns["HandlePipboyPickup"](self.player)
        self.assert_order("controls_off", "sheathe", "idle", "wait", "plugin_request")
        self.assertIn(("plugin_request", 2.0), self.log)      # 2 = open on STAT with the boot film
        self.assertIn(("timer_start", 12, 6.0), self.log)
        self.assertTrue(self.held())
        self.assertNotIn("autosave", self.kinds())
        self.ns["HandlePipboyMenuEvent"](True)                # the boot film opens
        self.ns["HandlePipboyMenuEvent"](False)               # ... closes ...
        self.assertIn(("timer_start", 12, 1.0), self.log)
        self.ns["HandlePipboyMenuEvent"](True)                # ... and the page opens at once
        self.ns["HandlePipboyOpenTimer"]()                    # a late timer must not end the pickup while it is open
        self.assertTrue(self.held(), "the boot film's close and reopen is not the first close")
        self.assertNotIn("autosave", self.kinds())
        self.ns["HandlePipboyMenuEvent"](False)               # the player closes it
        self.assertTrue(self.held(), "the close has to last PipboyCloseSettle first")
        self.ns["HandlePipboyOpenTimer"]()
        self.assertFalse(self.held())
        self.assert_order("plugin_request", "controls_on", "layer_deleted", "autosave")
        self.assertTrue(any("pipboy pickup finished why=first_close" in t for t in self.traces), self.traces)
        self.assertEqual(self.kinds().count("autosave"), 1)

    def test_an_open_that_never_comes_releases_after_the_wait(self):
        self.glob = Glob(self.log)
        self.ns["PipboyOpenRequestId"] = 0x900
        self.ns["HandlePipboyPickup"](self.player)
        self.assertTrue(self.held())
        self.ns["HandlePipboyOpenTimer"]()
        self.assertFalse(self.held())
        self.assert_order("controls_on", "autosave")
        self.assertTrue(any("why=open_not_seen" in t for t in self.traces), self.traces)

    def test_the_safety_timer_always_releases(self):
        self.glob = Glob(self.log)
        self.ns["PipboyOpenRequestId"] = 0x900
        self.ns["HandlePipboyPickup"](self.player)
        self.ns["SceneHoldSafetyRelease"]()
        self.assertFalse(self.held())
        self.assert_order("controls_on", "layer_deleted", "autosave")
        self.ns["SceneHoldSafetyRelease"]()                   # a second firing is harmless
        self.assertEqual(self.kinds().count("autosave"), 1)

    def test_the_safety_timer_with_the_pipboy_open_drops_the_hold_and_keeps_the_autosave_for_the_close(self):
        self.glob = Glob(self.log)
        self.ns["PipboyOpenRequestId"] = 0x900
        self.ns["HandlePipboyPickup"](self.player)
        self.ns["HandlePipboyMenuEvent"](True)
        self.ns["SceneHoldSafetyRelease"]()
        self.assertFalse(self.held())
        self.assertNotIn("autosave", self.kinds())
        self.ns["HandlePipboyMenuEvent"](False)
        self.ns["HandlePipboyOpenTimer"]()
        self.assertEqual(self.kinds().count("autosave"), 1)

    def test_a_load_never_keeps_the_hold(self):
        self.glob = Glob(self.log)
        self.ns["PipboyOpenRequestId"] = 0x900
        self.ns["HandlePipboyPickup"](self.player)
        self.ns["RecoverSceneHoldOnLoad"]()
        self.assertFalse(self.held())
        self.assertFalse(self.ns["pipboyFirstOpenPending"])

    def test_one_hold_at_a_time_and_a_second_pickup_does_nothing(self):
        self.assertTrue(self.ns["BeginSceneHold"]("a", 1, 10.0))
        self.assertFalse(self.ns["BeginSceneHold"]("b", 1, 10.0))
        self.assertEqual(self.ns["sceneHoldWhy"], "a")
        self.assertTrue(self.ns["EndSceneHold"]("test"))
        self.assertFalse(self.ns["EndSceneHold"]("test"))
        self.ns["HandlePipboyPickup"](self.player)
        n = len(self.log)
        self.ns["HandlePipboyPickup"](self.player)
        self.assertEqual(len(self.log), n)

    def test_events_reach_the_handlers_and_no_hold_reads_a_mission_stage(self):
        psc = read(PSC)
        timer = body_of(psc, "OnTimer")
        self.assertRegex(timer, r"aiTimerID == 11\s+SceneHoldSafetyRelease\(\)")
        self.assertRegex(timer, r"aiTimerID == 12\s+HandlePipboyOpenTimer\(\)")
        self.assertRegex(body_of(psc, "OnMenuOpenCloseEvent"), r"asMenuName == PipboyMenuName\s+HandlePipboyMenuEvent\(abOpening\)")
        self.assertIn("RecoverSceneHoldOnLoad()", body_of(psc, "Actor.OnPlayerLoadGame"))
        for name in HOLD_FUNCS + ("HandlePipboyPickup", "HandlePipboyMenuEvent", "HandlePipboyOpenTimer"):
            text = re.sub(r"\{.*?\}", "", body_of(psc, name), flags=re.S)
            for word in ("GetStage", "IsRunning", "GetStageDone", "IsObjective"):
                self.assertNotIn(word, text, "%s must work with no story mission (D-WORLD-21)" % name)
        self.assertNotIn("TriggerVaultPickupAutosave", body_of(psc, "HandlePipboyPickup"),
                         "the autosave belongs to the end of the pickup, not its start")


CONSOLE_OFF = (True, False, True, False, False, True, False, False, True, False, False)


class Door:
    def __init__(self, log, opens=True):
        self.log, self.opens, self.state = log, opens, 3

    def BlockActivation(self, *a):
        self.log.append(("door_block",) + tuple(bool(x) for x in a))

    def GetOpenState(self):
        return self.state

    def SetOpen(self, want):
        self.log.append(("door_open",))
        if self.opens:
            self.state = 2


class Console:
    def __init__(self, log):
        self.log = log

    def PlayAnimation(self, name):
        self.log.append(("anim", name))
        return True


class Step2DoorConsoleTests(Harness):
    """DIFFERENCES 1.2: held about 11 s, arm up, the two screen lines about 5 s, then the console animation and the door."""
    FUNCS = Harness.FUNCS + ("ActivateGearDoorConsole", "ShowConsoleRemoteAccess", "EndConsoleHold")
    VARS = Harness.VARS + ", consoleOpening"

    def extend_namespace(self):
        self.door, self.console = Door(self.log), Console(self.log)
        self.stage, self.advanced = 20, []
        self.acquired = 1.0
        inner = self.ns["Game"].GetFormFromFile

        def get_form(form_id, plugin):
            if plugin == "FO4Port.esm":
                return {0x111: self.console, 0x222: self.door}.get(form_id)
            return inner(form_id, plugin)

        self.ns["Game"].GetFormFromFile = get_form
        self.ns.update(
            GetStage=lambda: self.stage, AdvanceTo=lambda n, by="Trigger": self.advanced.append((n, by)),
            PipboyAcquiredGlobal=SimpleNamespace(GetValue=lambda: self.acquired), TestModeGlobal=None,
            NoPipboyMsg=SimpleNamespace(Show=lambda: self.log.append(("no_pipboy_msg",))),
            IsFix1OnlyPortTest=lambda: False, consoleOpening=False, consoleWatchedRef=None,
            ConsoleRefId=0x111, CogDoorId=0x222,
            Debug=SimpleNamespace(Notification=lambda text: self.log.append(("note", str(text), round(self.now - 100.0, 3)))),
            ConsoleArmLead=3.5, ConsoleReadyDelay=1.0, ConsoleScreenSeconds=4.7, ConsoleButtonDelay=0.6,
            ConsoleDoorDelay=0.8, ConsoleDoorCheckWait=1.6, ConsoleHoldSafety=25.0,
            ConsoleScreenLine1="VAULT DOOR REMOTE ACCESS", ConsoleScreenLine2="READY",
        )

    def at(self, kind, *rest):
        """Seconds after the press at which a logged step happened (waits are the only thing that moves the clock)."""
        t = 0.0
        for e in self.log:
            if e[0] == kind and e[1:1 + len(rest)] == rest:
                return round(t, 3)
            if e[0] == "wait":
                t += e[1]
        raise AssertionError("%s %s not in %s" % (kind, rest, self.log))

    def test_the_sequence_follows_fallout_4s_times_and_gives_control_back_at_eleven_seconds(self):
        self.ns["ConsoleAnimGraph"] = True                     # a console that has its animation graph (fix1 switch)
        self.ns["ActivateGearDoorConsole"]()
        self.assertEqual(self.log[0], ("controls_off", CONSOLE_OFF))
        self.assertEqual(self.at("idle"), 0.0)
        self.assertEqual(self.at("anim", "Play01"), 3.5)
        self.assertEqual(self.at("note", "VAULT DOOR REMOTE ACCESS"), 3.5)
        self.assertEqual(self.at("note", "READY"), 4.5)
        self.assertEqual(self.at("anim", "StateC_Play"), 8.8)
        self.assertEqual(self.at("door_open"), 9.6)
        self.assertEqual(self.at("controls_on"), 11.2)
        self.assertFalse(self.held())
        self.assertEqual(self.advanced, [(30, "vault_console")])
        self.assertLess(self.kinds().index("controls_on"), len(self.log))
        self.assertFalse(self.ns["consoleOpening"])
        self.assertTrue(any("console screen shown on_glass=False stand_in=True" in t for t in self.traces), self.traces)
        self.assertGreater(25.0, 11.2)
        self.assertIn(("timer_start", 11, 25.0), self.log)

    def test_a_press_after_the_door_has_started_plays_no_second_scene(self):
        self.ns["ActivateGearDoorConsole"]()
        self.stage = 30
        self.log.clear()
        self.ns["ActivateGearDoorConsole"]()
        self.assertNotIn("controls_off", self.kinds())
        self.assertNotIn("note", self.kinds())
        self.assertFalse(self.held())

    def test_the_door_never_waits_on_an_animation_event(self):
        text = re.sub(r"\{.*?\}", "", body_of(read(PSC), "ActivateGearDoorConsole"), flags=re.S)
        self.assertNotIn("RegisterForAnimationEvent", text)   # OPEN-02: timed waits only
        self.assertIn("cogDoor.SetOpen(True)", text)
        self.console.PlayAnimation = lambda name: False       # a console that refuses every animation
        self.ns["ConsoleAnimGraph"] = True
        self.ns["ActivateGearDoorConsole"]()
        self.assertIn("door_open", self.kinds())
        self.assertFalse(self.held())

    def test_a_door_that_does_not_open_still_gives_control_back(self):
        self.door.opens = False
        self.ns["ActivateGearDoorConsole"]()
        self.assertFalse(self.held())
        self.assertEqual(self.advanced, [])
        self.assertFalse(self.ns["consoleOpening"])
        self.assertTrue(any("console sequence end why=door_failed" in t for t in self.traces), self.traces)

    def test_no_pipboy_and_a_running_hold_are_refused_without_a_hold_of_their_own(self):
        self.acquired = 0.0
        self.ns["ActivateGearDoorConsole"]()
        self.assertEqual(self.kinds(), ["no_pipboy_msg"])
        self.acquired = 1.0
        self.assertTrue(self.ns["BeginSceneHold"]("pipboy_pickup", 1, 10.0))
        n = len(self.log)
        self.ns["ActivateGearDoorConsole"]()
        self.assertEqual(len(self.log), n)
        self.assertEqual(self.ns["sceneHoldWhy"], "pipboy_pickup")
        self.assertTrue(any("console refused: scene hold why=pipboy_pickup" in t for t in self.traces), self.traces)

    def test_with_a_plugin_route_the_lines_go_to_the_glass_and_no_stand_in_message_is_shown(self):
        self.glob = Glob(self.log)
        self.ns["PipboyOpenRequestId"] = 0x900
        self.ns["ActivateGearDoorConsole"]()
        self.assertIn(("plugin_request", 3.0), self.log)
        self.assertNotIn("note", self.kinds())
        self.assertEqual(self.at("controls_on"), 11.2)

    def test_the_safety_timer_and_a_missing_input_layer_both_leave_the_player_free_and_the_door_open(self):
        self.assertTrue(self.ns["BeginSceneHold"]("door_console", 2, 25.0))
        self.ns["SceneHoldSafetyRelease"]()
        self.assertFalse(self.held())
        self.log.clear()
        self.ns["InputEnableLayer"].Create = lambda: None
        self.ns["ActivateGearDoorConsole"]()
        self.assertNotIn("controls_off", self.kinds())
        self.assertIn("door_open", self.kinds())
        self.assertEqual(self.advanced, [(30, "vault_console")])
        for name in ("ShowConsoleRemoteAccess", "EndConsoleHold"):
            self.assertNotIn("GetStage", body_of(read(PSC), name))


LIFT_OFF = (True, True, True, False, False, True, True, False, True, True, False)
ALL_OFF = (True, True, True, True, True, True, True, False, True, True, True)
ARRIVAL_FUNCS = (
    "PrepareForLiftPlatform", "BeginLiftHold", "BeginArrivalBeat", "ArrivalBeatHolding", "FinishArrivalBeat",
    "ShowArrivalRadioLines", "ResetArrivalBeat", "ReleaseLiftHoldAfterLaterRide", "CheckLanding", "CompleteLandingFadeIn", "AdvanceTo", "ApplyStage",
)


class LandPlayer(Reference):
    def __init__(self, world, pos, log):
        Reference.__init__(self, world, pos)
        self.log, self.weapon_drawn = log, True

    def SheatheWeapon(self):
        self.weapon_drawn = False
        self.log.append(("sheathe",))


class Step3LiftHoldAndArrivalBeatTests(Harness):
    """DIFFERENCES 2.2 and 2.5: held from the ride's start; after the black a locked first-person beat; the objective
    update, the radio lines and the controls at its END, in that order; Fix B's discovery release keeps its place."""
    FUNCS = HOLD_FUNCS + ARRIVAL_FUNCS
    VARS = Harness.VARS + (", arrivalBeatStartedAt, arrivalFirstExit, arrivalObjectivePending, arrivalRadioShown, applied, "
                           "pendingStage, pendingStageBy, arrivedAt, landingChecks, fallbackPending, discoveryAttachPending")
    RISE_SECONDS = 3.0

    def extend_namespace(self):
        log = self.log
        self.world = object()
        self.player = LandPlayer(self.world, (-1200.0, -2700.0, 100.0), log)
        self.stage = 30

        def play_rise(player):
            log.append(("rise_start",))
            self.ns["surfaceCogRising"] = True
            self.ns["surfaceCogRiseStartedAt"] = self.now

        def finish_rise(player):
            log.append(("rise_end",))
            self.ns["surfaceCogRising"] = False
            self.ns["firstExitSurfaceRiseDone"] = True
            self.ns["arrivedAt"] = self.now

        def request_discovery(player):
            log.append(("discovery_release",))               # Fix B: the game's location discovery comes back on here
            return True

        self.ns.update(
            Debug=SimpleNamespace(Notification=lambda text: log.append(("note", str(text)))),
            GetStage=lambda: self.stage, SetStage=lambda n: setattr(self, "stage", n),
            SetObjectiveCompleted=lambda n: log.append(("objective_done", n)),
            SetObjectiveDisplayed=lambda *a: None, SetActive=lambda *a: None, CompleteQuest=lambda: None,
            StartLandingQuests=lambda: log.append(("landing_quests",)), ClearVaultSaveLock=lambda: None,
            ReleaseStoryLandingFade=lambda: None, RunPodExitHook=lambda *a: None, FailExit=lambda why: log.append(("fail_exit", why)),
            PlaySurfaceCogRise=play_rise, FinishSurfaceCogRise=finish_rise, PollSurfaceCogWait3D=lambda p: None,
            SurfaceCogRiseDroppedPlayer=lambda p, t: False, PairSurfaceAscendSeconds=lambda pair: self.RISE_SECONDS,
            EnsurePipboyWristEquipped=lambda p, why: True, ForceFadeIn=lambda why: log.append(("fade_in",)),
            RequestArrivalDiscovery=request_discovery,
            arrivalWorld=self.world, ArrivalZ=100.0, FallDrop=3.0, FallbackX=0.0, FallbackY=0.0, FallbackZ=95.0,
            MergeOffsetX=0.0, MergeOffsetY=0.0, ActiveLiftPairId="fo4.vault111_exit", LandingHandoff="single_quest",
            SinglePassLandingFade=True, landingAwaitingFadeIn=True, surfaceFadeInDone=False, surfaceCogRisePending=True,
            surfaceCogRising=False, surfaceCogWaiting3D=False, surfaceCogDone=False, surfaceCogCarryLogged=True,
            firstExitSurfaceRiseDone=False, laterSurfaceAscent=False, exitUsedFallback=False,
            applied=30, pendingStage=0, pendingStageBy="", arrivedAt=0.0, landingChecks=0, fallbackPending=False,
            discoveryAttachPending=False, podExitDone=True, podFellBack=False, podExitStarted=True,
            PodAnimReady=lambda: False, loadingMenuOpen=False, loadingBlackCoverEnabled=False, ascentGapStartedAt=0.0,
            arrivalBeatStartedAt=0.0, arrivalFirstExit=False, arrivalObjectivePending=False, arrivalRadioShown=False,
            LiftHoldSafety=120.0, ArrivalBeatSeconds=8.9, ArrivalBeatSafety=30.0, ArrivalBeatLockLook=True,
            ArrivalRadioLine1="Diamond City Radio signal found.", ArrivalRadioLine2="Classical Radio signal found.",
        )

    def arrive(self):
        """The ride has started, the player is at the top under the black, stage 40 is set, then the black lifts."""
        self.ns["BeginLiftHold"](self.player)
        self.ns["AdvanceTo"](40)
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        self.fade_at = self.now

    def land(self, limit=400):
        """Timer 1 runs CheckLanding every 0.15 s until stage 200. Returns the seconds from the black lifting."""
        n = 0
        while self.stage < 200 and n < limit:
            self.now += 0.15
            self.ns["CheckLanding"](self.player)
            n += 1
        self.assertEqual(self.stage, 200, self.traces[-8:])
        return round(self.now - self.fade_at, 2)

    def test_stepping_on_the_platform_puts_the_weapon_away_in_first_person_and_the_ride_holds_the_player(self):
        self.ns["PrepareForLiftPlatform"](self.player)
        self.assertEqual(self.kinds(), ["first_person", "sheathe", "timer_start"])   # fix1: timer 15 = the read-back
        self.log.clear()
        self.ns["BeginLiftHold"](self.player)
        self.assertEqual(self.log[0], ("controls_off", LIFT_OFF))
        self.assertIn(("timer_start", 11, 120.0), self.log)
        self.assertEqual(self.ns["sceneHoldWhy"], "lift_ride")
        psc = read(PSC)
        prompt = body_of(psc, "PromptVaultExitLift")
        self.assertLess(prompt.index("PrepareForLiftPlatform(player)"), prompt.index("ShowPausedExitLiftMenu("))
        ride = body_of(psc, "StartPairedLiftRide")
        self.assertRegex(ride, r"if !descending\s+BeginLiftHold\(player\)")
        self.assertLess(ride.index("FailPairedLift(\"play_refused\")"), ride.index("BeginLiftHold(player)"),
                        "the hold starts only once the ride was accepted")

    def test_first_exit_the_objective_the_radio_lines_and_the_controls_come_at_the_end_of_the_beat_in_that_order(self):
        self.arrive()
        self.assertTrue(self.held())
        self.assertNotIn("objective_done", self.kinds())      # stage 40 no longer ticks "Exit Vault 111" under the black
        self.assert_order("controls_off", "fade_in")
        self.assertIn(("controls_off", ALL_OFF), self.log)    # the beat also locks looking, as Fallout 4's clip does
        self.assertIn(("timer_start", 11, 38.9), self.log)
        took = self.land()
        self.assertGreaterEqual(took, 8.9)
        self.assertLess(took, 8.9 + 0.5)
        self.assert_order("rise_start", "fade_in", "rise_end", "discovery_release", "objective_done", "landing_quests",
                          "note", "note", "controls_on", "layer_deleted")
        self.assertEqual([e[1] for e in self.log if e[0] == "note"],
                         ["Diamond City Radio signal found.", "Classical Radio signal found."])
        self.assertFalse(self.held())
        self.assertEqual(self.kinds().count("discovery_release"), 1)
        self.assertEqual(self.kinds().count("objective_done"), 1)

    def test_fix_b_order_is_kept_the_discovery_release_still_follows_the_fade_in_and_the_rise_and_precedes_stage_200(self):
        self.arrive()
        self.now += 4.0                                       # the 3 s rise is over, the beat is not
        self.ns["CheckLanding"](self.player)
        self.ns["CheckLanding"](self.player)
        self.assertIn("rise_end", self.kinds())
        self.assertNotIn("discovery_release", self.kinds(), "nothing is discovered before the beat ends")
        self.assertEqual(self.stage, 40)
        self.land()
        self.assert_order("fade_in", "rise_end", "discovery_release", "landing_quests")
        check = body_of(read(PSC), "CheckLanding")
        self.assertLess(check.index("FinishSurfaceCogRise(player)"), check.index("if ArrivalBeatHolding()"))
        self.assertLess(check.index("if ArrivalBeatHolding()"), check.index("RequestArrivalDiscovery(player)"))
        self.assertLess(check.index("RequestArrivalDiscovery(player)"), check.index("AdvanceTo(200)"))
        self.assertLess(check.index("AdvanceTo(200)"), check.index("FinishArrivalBeat()"))

    def test_with_the_fix1_switch_off_a_rise_longer_than_the_beat_keeps_the_hold_until_the_rise_is_over(self):
        """The build before fix1 (owner run 13 Dec: 15.7 s locked). Kept behind ArrivalLandDuringRise = False."""
        self.RISE_SECONDS = 11.6667
        self.ns["ArrivalLandDuringRise"] = False
        self.arrive()
        took = self.land()
        self.assertGreaterEqual(took, 11.6667)
        self.assert_order("rise_end", "discovery_release", "controls_on")

    def test_a_later_ride_up_has_no_beat_and_no_radio_lines_and_still_frees_the_player_at_the_landing(self):
        self.ns["firstExitSurfaceRiseDone"] = True
        self.ns["surfaceCogRisePending"] = False
        self.ns["applied"], self.stage = 40, 40
        self.ns["BeginLiftHold"](self.player)
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        self.fade_at = self.now
        self.assertFalse(self.ns["ArrivalBeatHolding"]())
        took = self.land()
        self.assertLess(took, 1.0)
        self.assertNotIn("note", self.kinds())
        self.assertFalse(self.held())

    def test_a_later_ride_up_at_stage_200_is_freed_by_timer_1_because_check_landing_never_runs_there(self):
        """Second reader, 13 Dec 2026: a real later ride lands with our stage at 200. Timer 1 runs CheckLanding only at
        stage 40, so the ride's hold stood until timer 11 (120 s). Timer 1 now frees it once no ride state is left."""
        psc = read(PSC)
        timer = body_of(psc, "OnTimer")
        at_200 = timer[timer.index("elseif stage == 200"):]
        self.assertNotIn("CheckLanding(", at_200.split("if GetStage() < 200")[0], "the premise: no CheckLanding at 200")
        self.assertLess(at_200.index("CheckReturnLift(player)"), at_200.index("ReleaseLiftHoldAfterLaterRide()"))
        self.assertLess(at_200.index("ReleaseLiftHoldAfterLaterRide()"), at_200.index("if GetStage() < 200"))
        ride_flags = dict(liftPairActive=False, liftPairTransferPending=False, surfaceMovedAt=0.0,
                          landingAwaitingFadeIn=False, surfaceCogWaiting3D=False, surfaceCogRising=False,
                          interiorLiftDescending=False)
        self.ns.update(ride_flags, firstExitSurfaceRiseDone=True, surfaceCogRisePending=False, applied=200)
        self.stage = 200
        release = self.ns["ReleaseLiftHoldAfterLaterRide"]
        release()                                             # no hold: nothing happens
        self.assertEqual(self.log, [])
        for flag, busy in (("liftPairActive", True), ("liftPairTransferPending", True), ("surfaceMovedAt", 5.0),
                           ("landingAwaitingFadeIn", True), ("surfaceCogWaiting3D", True), ("surfaceCogRising", True),
                           ("interiorLiftDescending", True)):
            self.ns.update(ride_flags)
            self.ns[flag] = busy
            if not self.held():
                self.ns["BeginLiftHold"](self.player)
            release()
            self.assertTrue(self.held(), "the ride is still running: " + flag)
        self.ns.update(ride_flags)
        self.ns["surfaceFadeInDone"] = False
        self.ns["CompleteLandingFadeIn"](self.player, "loading_close")
        self.assertFalse(self.ns["ArrivalBeatHolding"](), "a later ride has no beat")
        self.assertTrue(self.held(), "the black lifting alone does not free the player")
        release()
        self.assertFalse(self.held())
        self.assertNotIn("note", self.kinds())                # no radio lines on a later ride
        self.assertEqual(self.stage, 200)
        self.ns["sceneHoldLayer"], self.ns["sceneHoldWhy"] = Layer(self.log), "door_console"
        release()
        self.assertTrue(self.held(), "another scene's hold is not this function's to end")
        text = re.sub(r"\{.*?\}", "", body_of(psc, "ReleaseLiftHoldAfterLaterRide"), flags=re.S)
        for word in ("GetStage", "IsRunning", "GetStageDone"):
            self.assertNotIn(word, text)

    def test_the_beat_clock(self):
        self.ns["arrivalBeatStartedAt"] = self.now
        self.now += 8.8
        self.assertTrue(self.ns["ArrivalBeatHolding"]())
        self.now += 0.2
        self.assertFalse(self.ns["ArrivalBeatHolding"]())
        self.now -= 500.0                                     # a new session: the clock starts again
        self.assertFalse(self.ns["ArrivalBeatHolding"]())
        self.ns["arrivalBeatStartedAt"] = 0.0
        self.assertFalse(self.ns["ArrivalBeatHolding"]())

    def test_a_failed_exit_a_load_and_the_safety_timer_each_free_the_player(self):
        psc = read(PSC)
        self.assertIn('ResetArrivalBeat("fail_exit")', body_of(psc, "FailExit"))
        self.assertIn('ResetArrivalBeat("fail_paired")', body_of(psc, "FailPairedLift"))
        for way in ("fail", "load", "safety"):
            self.arrive()
            self.assertTrue(self.held(), way)
            if way == "fail":
                self.ns["ResetArrivalBeat"]("fail_exit")
            elif way == "load":
                self.ns["RecoverSceneHoldOnLoad"]()
            else:
                self.ns["SceneHoldSafetyRelease"]()
            self.assertFalse(self.held(), way)
            if way != "safety":
                self.assertFalse(self.ns["ArrivalBeatHolding"](), way)
            self.ns.update(surfaceFadeInDone=False, landingAwaitingFadeIn=True, applied=30, arrivalBeatStartedAt=0.0)
            self.stage = 30

    def test_with_the_beat_switched_off_stage_40_ticks_the_objective_as_before(self):
        self.ns["ArrivalBeatSeconds"] = 0.0
        self.ns["AdvanceTo"](40)
        self.assertIn(("objective_done", 10), self.log)
        for name in ("BeginLiftHold", "BeginArrivalBeat", "ArrivalBeatHolding", "FinishArrivalBeat", "ResetArrivalBeat",
                     "ShowArrivalRadioLines", "PrepareForLiftPlatform"):
            text = re.sub(r"\{.*?\}", "", body_of(read(PSC), name), flags=re.S)
            for word in ("GetStage", "IsRunning", "GetStageDone"):
                self.assertNotIn(word, text, "%s must work with no story mission (D-WORLD-21)" % name)


class Step4RepoIniTests(unittest.TestCase):
    """DIFFERENCES 1.4: the repo's Pip-Boy ini keeps "no Pip-Boy before the pickup", as the installed game has it."""

    def test_the_repo_ini_requires_the_pickup(self):
        import os

        from tests.test_newgame import ROOT
        ini = read(os.path.join(ROOT, "sfse", "FO4SFPipboyMenu", "FO4SFPipboyMenu.ini"))
        values = re.findall(r"(?m)^RequirePickup=(\S+)\s*$", ini)
        self.assertEqual(values, ["1"], "one RequirePickup line, and it says 1")


if __name__ == "__main__":
    unittest.main()
