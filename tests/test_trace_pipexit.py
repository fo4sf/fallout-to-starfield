"""Pip-Boy pickup, door console and lift arrival: the order of Fallout 4's own opening (pip-exit lane, 13 Dec 2026).

These tests run the production Papyrus bodies of scripts/newgame/FO4SF_NewGameQuest.psc through the
tests.test_exit_arrival translator with the game's calls replaced by recorders. They prove the ORDER the script asks
for (hold, weapon away, raise, wait, first open, release, autosave) and that every hold has a way out. They do not
prove what the game shows: that is a game row.
"""
import re
import unittest
from types import SimpleNamespace

from tests.test_exit_arrival import translated_functions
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
    def __init__(self, log):
        self.log, self.value = log, 0.0

    def SetValue(self, v):
        self.value = v
        self.log.append(("plugin_request", v))

    def GetValue(self):
        return self.value


class Player:
    def __init__(self, log):
        self.log = log

    def SheatheWeapon(self):
        self.log.append(("sheathe",))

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
        self.ns["ActivateGearDoorConsole"]()
        self.assertEqual(self.log[0], ("controls_off", CONSOLE_OFF))
        self.assertEqual(self.at("idle"), 0.0)
        self.assertEqual(self.at("anim", "Stage2"), 3.5)
        self.assertEqual(self.at("note", "VAULT DOOR REMOTE ACCESS"), 3.5)
        self.assertEqual(self.at("note", "READY"), 4.5)
        self.assertEqual(self.at("anim", "Stage3"), 8.8)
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


if __name__ == "__main__":
    unittest.main()
