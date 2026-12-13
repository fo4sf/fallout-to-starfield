"""Candidate 2i, the Vault 111 exit build (D-PROC-43, 29 Nov 2026): one test class per fix.

Synthetic execution of the production Papyrus bodies with the translator of tests/test_exit_arrival.py (native calls
substituted). These are offline checks only: what the engine does with a save, a load or a move is a game-run question.

Fix 1 (D-LIFT-18 measured): every move to the surface goes through FO4TerrainCore.esm 0x0A773F, a marker no quest holds;
0x0A775B stays the Vault 111 map marker. (Fallout 4 has no such move: its Vault 111 exit is a lift into the exterior,
MQ102; the exit target is ours, so the measurement, not a Fallout 4 reading, decides it.)

Fix 2 (D-LIFT-17, D-LIFT-06): the cog rise never drops the player: it carries the rider (who only goes up) or is skipped
with the rider put on the pad, and the arrival is declared on the pad. Fallout 4 never moves its rider by script and keeps
a collision platform under the rider until its exterior elevator ride is over (vaultExitCommonWealthSCRIPT.psc:12,
56, 66-80). The cog's world is read from the exit target, not from the quest-held map marker.

Fix 3 (D-V111-13): the vault save relock goes. Fallout 4 unlocks saving once when Vault 111 starts
(QF_MQ101_0001ED86.psc Fragment_Stage_1000_Item_00, `Game.SetInCharGen(False, False, False)`) and never locks it again in
the vault; our pod autosave already unlocks it, and nothing may lock it again afterwards.

Fix 4 (D-V111-11): the in-place pod reset goes. A death in Vault 111 is left to the engine's death reload, as in Fallout 4
(no player OnDying/OnDeath in MQ101/MQ102; QF_MQ101_0001ED86.psc:1779 kills the player and the engine reloads).

Fix 5 (D-LIFT-16): the stage-20 autosave is not requested while the map setup runs. Fallout 4 requests its Vault 111
pod autosave only after the pod animation's end event and menu mode have cleared (MQ03QuestScript.psc:126-168).
"""
import re
from types import SimpleNamespace
import unittest

from tests.test_exit_arrival import translated_functions
import tests.test_exit_arrival as exit_arrival          # the module, so its test classes are not collected here again
from tests.test_newgame import PSC, read


def _psc_with_events():
    psc = read(PSC)
    ev_timer = re.search(r"Event OnTimer\((.*?)\)\n(.*?)EndEvent", psc, re.S)
    ev_stage = re.search(r"Event OnStageSet\((.*?)\)\n(.*?)EndEvent", psc, re.S)
    assert ev_timer is not None and ev_stage is not None
    return (
        psc
        + f"\nFunction TimerEvent({ev_timer[1]})\n{ev_timer[2]}EndFunction\n"
        + f"\nFunction StageSetEvent({ev_stage[1]})\n{ev_stage[2]}EndFunction\n"
    )


class VaultSaveRelockRemovedTests(unittest.TestCase):
    """Fix 3: after the pod autosave (or the Pip-Boy pickup autosave) and after a load in the vault, saving stays allowed."""

    FUNCS = (
        "TriggerVaultPodRecoveryAutosave", "TriggerVaultPickupAutosave", "EnsureLoadHookRegistered",
        "ClearVaultSaveLock", "SetDeathReloadPlainBlackCover", "ApplyStage", "Actor.OnPlayerLoadGame",
        "TimerEvent", "StageSetEvent",
    )
    VARS = (
        "applied, pendingStage, pendingStageBy, looksSetStage20, exitUsedFallback, "
        "vaultPodAutosaved, vaultSavingRelocked, vaultRecoveryTriggered, vaultPodAutosaveSkips, pipboyPickupAutosaved, "
        "deathReloadPlainBlackActive, loadHookRegistered, dyingHookRegistered, h00SuspectsRead, "
        "returnSurfacePending, returnVaultAsked, returnSurfaceWaitTicks, returnSurfaceTries"
    )

    @classmethod
    def setUpClass(cls):
        wrapped = _psc_with_events()
        funcs = cls.FUNCS
        if "Function RelockVaultSaving(" in wrapped:     # the old build: still run it, so the checks below can fail
            funcs = funcs + ("RelockVaultSaving",)
        cls.compiled = compile(translated_functions(wrapped, funcs, cls.VARS), PSC, "exec")

    def setUp(self):
        self.logs, self.chargens, self.autosaves, self.timers, self.cancels = [], [], [], [], []
        self.stage = [10]
        player = SimpleNamespace(interior=True, loaded=True, dead=False)
        player.Is3DLoaded = lambda: player.loaded
        player.IsDead = lambda: player.dead
        player.IsInInterior = lambda: player.interior
        self.player = player
        ns = dict(
            GameModeGlobal=SimpleNamespace(GetValue=lambda: 1.0, SetValue=lambda *_: None),
            applied=0, pendingStage=-1, pendingStageBy="other", looksSetStage20=False, exitUsedFallback=False,
            vaultPodAutosaved=False, vaultSavingRelocked=False, vaultRecoveryTriggered=False, vaultPodAutosaveSkips=0,
            pipboyPickupAutosaved=False, deathReloadPlainBlackActive=False, loadHookRegistered=False,
            dyingHookRegistered=False, h00SuspectsRead=False, returnSurfacePending=False, returnVaultAsked=False,
            returnSurfaceWaitTicks=0, returnSurfaceTries=0, warfareFadeTicks=0, storyFadeTicks=0,
            modeBoxWaiting=False, modeBoxWaitSeconds=0, ticks=0, LogName="fo4sf_newgame",
            Debug=SimpleNamespace(OpenUserLog=lambda *_: None),
            Game=SimpleNamespace(
                GetPlayer=lambda: player,
                GetFormFromFile=lambda *_: None,
                SetInChargen=lambda a, b, c: self.chargens.append((bool(a), bool(b), bool(c))),
                RequestAutoSave=lambda: self.autosaves.append(self.stage[0]),
                ShowFirstPersonGeometry=lambda *_: None,
                FadeOutGame=lambda *_: None,
                SetCharGenHUDMode=lambda *_: None,
            ),
            RegisterForRemoteEvent=lambda *_: None,
            StandsInVault=lambda p: p.interior,
            StartTimer=lambda s, tid: self.timers.append((s, tid)),
            CancelTimer=lambda tid: self.cancels.append(tid),
            GetStage=lambda: self.stage[0],
            SetStage=lambda st: self.stage.__setitem__(0, st),
            SetObjectiveDisplayed=lambda *_: None,
            SetObjectiveCompleted=lambda *_: None,
            SetActive=lambda *_: None,
            CompleteQuest=lambda: None,
            StartLandingQuests=lambda: None,
            ReleaseStoryLandingFade=lambda: None,
            SyncPipboyOwnedWornState=lambda *_: False,
            Trace=lambda m: self.logs.append(str(m)),
        )
        exec(self.compiled, ns)
        self.ns = ns

    def locks(self):
        return [c for c in self.chargens if c[0]]

    def assert_saving_allowed(self):
        self.assertEqual(self.locks(), [], self.chargens)
        self.assertFalse(self.ns["vaultSavingRelocked"])
        self.assertFalse(any("save_locked" in m for m in self.logs), self.logs)

    def fire_started_timers(self):
        """Fire every timer the code asked for except the stage tick (1), plus id 6 as an older save's pending timer."""
        for tid in sorted({tid for _s, tid in self.timers if tid != 1} | {6}):
            self.ns["TimerEvent"](tid)

    def test_the_pod_autosave_does_not_relock_saving(self):
        self.stage[0] = 20
        self.ns["ApplyStage"](20, "Trigger")
        self.assertEqual(self.autosaves, [20])
        self.assertEqual(self.chargens, [(False, False, False)])
        self.assertNotIn(6, [tid for _s, tid in self.timers])
        self.fire_started_timers()
        self.assert_saving_allowed()

    def test_the_pipboy_pickup_autosave_does_not_relock_saving(self):
        self.stage[0] = 30
        self.ns["TriggerVaultPickupAutosave"](30)
        self.assertEqual(self.autosaves, [30])
        self.assertIn("vault_death_recovery=autosave stage=30 after=pipboy_pickup", self.logs)
        self.assertNotIn(6, [tid for _s, tid in self.timers])
        self.fire_started_timers()
        self.assert_saving_allowed()

    def test_a_load_in_the_vault_after_the_pod_autosave_leaves_saving_allowed_and_stage_40_still_clears(self):
        for st in (10, 20, 30):
            self.setUp()
            self.stage[0] = st
            self.ns["applied"] = st
            self.ns["vaultPodAutosaved"] = True
            self.ns["OnPlayerLoadGame"](self.player)
            self.assert_saving_allowed()
        # a save written by an older build while its relock was on: the exit still clears it (ClearVaultSaveLock kept)
        self.ns["vaultSavingRelocked"] = True
        self.stage[0] = 40
        self.ns["ApplyStage"](40, "Trigger")
        self.assertFalse(self.ns["vaultSavingRelocked"])
        self.assertEqual(self.chargens[-1], (False, False, False))

    def test_the_source_holds_no_relock(self):
        psc = read(PSC)
        self.assertFalse("RelockVaultSaving(" in psc, "RelockVaultSaving is still in the script")
        self.assertFalse("save_locked" in psc, "the save_locked log line is still in the script")
        self.assertIsNone(re.search(r"StartTimer\([^,()]*,\s*6\s*\)", psc))
        # the saving lock that went: SetInChargen(true, false, false); the pod's own lock before stage 20 stays
        self.assertEqual(re.findall(r"SetInChargen\(true, false, false\)", psc), [])


class PodResetRemovedTests(unittest.TestCase):
    """Fix 4 (D-V111-11): a death in Vault 111 is never reset in place; it is left to the engine's death reload.

    Fallout 4 read first: MQ101 and MQ102 (Base.zip, every MQ10* script) hold no OnDying/OnDeath handler for the player,
    and QF_MQ101_0001ED86.psc:1779 (Fragment_Stage_5000_Item_00) simply kills the player: the engine's own death and
    reload handle it. Our old handler restored health, moved the player back to the pod and re-armed the pod autosave.
    """

    VARS = (
        "vaultRecoveryTriggered, vaultPodAutosaved, vaultPodAutosaveSkips, deathReloadPlainBlackActive, "
        "podHoldLayer, podFellBack, podExitDone"
    )

    @classmethod
    def setUpClass(cls):
        cls.compiled = compile(
            translated_functions(read(PSC), ("Actor.OnDying", "SetDeathReloadPlainBlackCover"), cls.VARS), PSC, "exec"
        )

    def make(self, *, stage, autosaved, interior=True):
        rec = SimpleNamespace(logs=[], restores=[], sets=[], moves=[], angles=[], timers=[], autosaves=[], released=[],
                              covers=[])
        player = SimpleNamespace(interior=interior)
        player.IsInInterior = lambda: player.interior
        player.RestoreValue = lambda av, v: rec.restores.append((av, v))
        player.SetPosition = lambda x, y, z: rec.sets.append((x, y, z))
        player.MoveTo = lambda *a: rec.moves.append(a)
        player.SetAngle = lambda *a: rec.angles.append(a)
        health_av, pod_anchor = object(), object()

        def get_form(fid, plugin):
            if (fid, plugin) == (0x0002D4, "Starfield.esm"):
                return health_av
            if (fid, plugin) == (0x805, "FO4Port.esm"):
                return pod_anchor
            return None

        ns = dict(
            vaultRecoveryTriggered=False, vaultPodAutosaved=autosaved, vaultPodAutosaveSkips=0,
            deathReloadPlainBlackActive=False, podHoldLayer=object(), podFellBack=False, podExitDone=True,
            GameModeGlobal=SimpleNamespace(GetValue=lambda: 1.0),
            Game=SimpleNamespace(GetPlayer=lambda: player, GetFormFromFile=get_form,
                                 RequestAutoSave=lambda: rec.autosaves.append(stage)),
            GetStage=lambda: stage,
            StandsInVault=lambda p: p.interior,
            ReleasePodHold=lambda: rec.released.append(True),
            SetLoadingBlackCover=lambda on, why: rec.covers.append((bool(on), why)),
            StartTimer=lambda s, tid: rec.timers.append((s, tid)),
            Trace=lambda m: rec.logs.append(str(m)),
            # the old handler's pod geometry (only read by the in-place reset)
            PodEntryX=lambda: -62.5, PodEntryY=lambda: 0.8, PodSafeX=lambda: -62.5, PodSafeY=lambda: 0.8,
            PodSeatPosX=lambda: -62.5, PodSeatPosY=lambda: 1.5, PodAnimReady=lambda: True,
            PodHeading=90.0, PodSeatHeadingDeg=90.0, PodSafeHeading=270.0, PodExitMode="safe_spawn",
            PodZ=-1.0, PodLift=0.3, AnchorX=-60.0, AnchorY=0.0, AnchorZ=-1.0, VaultAnchorId=0x805,
            VaultPlugin="FO4Port.esm",
        )
        exec(self.compiled, ns)
        return ns, player, rec

    def assert_left_to_the_engine(self, ns, rec, stage):
        self.assertEqual(rec.restores, [], "health was restored in place")
        self.assertEqual(rec.sets, [], "the player was set back to the pod")
        self.assertEqual(rec.moves, [], "the player was moved back to the pod")
        self.assertEqual(rec.angles, [])
        self.assertNotIn(7, [tid for _s, tid in rec.timers], "the pod autosave retry was re-armed by the death")
        self.assertEqual(rec.autosaves, [])
        self.assertFalse(any("pod_reset" in m for m in rec.logs), rec.logs)
        self.assertTrue(ns["deathReloadPlainBlackActive"], "the death reload must get the plain-black cover")
        self.assertIn("death_reload plain_black_cover=True", rec.logs)
        self.assertEqual(rec.released, [True], "the pod input hold is still released on a death")

    def test_a_death_in_the_vault_before_the_pod_autosave_is_not_reset_in_place(self):
        for stage in (10, 20, 30):
            ns, player, rec = self.make(stage=stage, autosaved=False)
            ns["OnDying"](player, None)
            self.assert_left_to_the_engine(ns, rec, stage)
            self.assertIn(f"vault_death_recovery=engine_reload stage={stage} autosaved=false", rec.logs)
        # after the pod autosave the handler is as before: cover + the autosave line
        ns, player, rec = self.make(stage=20, autosaved=True)
        ns["OnDying"](player, None)
        self.assert_left_to_the_engine(ns, rec, 20)
        self.assertIn("vault_death_recovery=autosave stage=20", rec.logs)

    def test_a_death_outside_the_vault_cell_before_the_autosave_is_not_moved_to_the_pod(self):
        ns, player, rec = self.make(stage=30, autosaved=False, interior=False)
        ns["OnDying"](player, None)
        self.assert_left_to_the_engine(ns, rec, 30)
        # a second OnDying for the same death does nothing more
        ns["OnDying"](player, None)
        self.assertEqual(rec.restores, [])
        self.assertEqual(rec.logs.count("vault_death_recovery=engine_reload stage=30 autosaved=false"), 1)

    def test_the_source_holds_no_pod_reset(self):
        psc = read(PSC)
        body = re.search(r"Event Actor\.OnDying\((.*?)\)\n(.*?)EndEvent", psc, re.S)
        self.assertIsNotNone(body)
        self.assertFalse("pod_reset" in psc, "the pod_reset log line is still in the script")
        for call in ("RestoreValue(", "SetPosition(", "MoveTo(", "SetAngle(", "StartTimer("):
            self.assertNotIn(call, body[2], call + " is still in Actor.OnDying")


class Stage20AutosaveTests(unittest.TestCase):
    """Fix 5 (D-LIFT-16): the stage-20 autosave is never requested while the map setup runs (or before it has run).

    Fallout 4 read first: MQ03QuestScript.psc:126-168 requests the Vault 111 pod autosave (line 168) only from the
    pod animation's end event (`CameraOverrideStop`, line 128) and after menu mode has cleared (lines 147-149): the save
    follows the work it depends on, by event and state. Our old ApplyStage(20) queued the map setup with
    CallFunctionNoWait and requested the autosave one line later (s4-run26: queued rt=101.25, autosave rt=101.43,
    prepare_all done rt=112.05). The engine model here: the setup counts as running from the moment it is queued (any
    NoWait thread that carries it) until PrepareKnownUndiscoveredAll has returned.
    """

    VARS = (
        "applied, pendingStage, pendingStageBy, looksSetStage20, exitUsedFallback, "
        "vaultPodAutosaved, vaultSavingRelocked, vaultRecoveryTriggered, vaultPodAutosaveSkips, pipboyPickupAutosaved, "
        "loadHookRegistered, dyingHookRegistered, mapSetupQueued, mapSetupDone, h00SkipMap, "
        "mapSetupRunning, vaultAutosaveAfterMapSetup, pickupAutosaveAfterMapSetup"
    )

    @classmethod
    def setUpClass(cls):
        wrapped = _psc_with_events()
        funcs = (
            "ApplyStage", "StageSetEvent", "NoteLooksStage20", "QueueSharedMapSetup", "TriggerVaultPodRecoveryAutosave",
            "TriggerVaultPickupAutosave", "EnsureLoadHookRegistered", "ClearVaultSaveLock",
        )
        if "Function RunQueuedMapSetup(" in wrapped:      # absent on ff5c7b8b; the checks below still run (and fail) there
            funcs = funcs + ("RunQueuedMapSetup",)
        cls.compiled = compile(translated_functions(wrapped, funcs, cls.VARS), PSC, "exec")

    def make(self, *, map_quest=True, h00_skip=False):
        rec = SimpleNamespace(logs=[], saves=[], threads=[], setup=dict(running=False, done=False, starts=0))
        self.stage = [10]
        player = SimpleNamespace(interior=True, loaded=True, dead=False)
        player.Is3DLoaded = lambda: player.loaded
        player.IsDead = lambda: player.dead

        def start_setup(*_a):
            rec.setup["running"] = True
            rec.setup["starts"] += 1

        def prepare_returns(fn, _a=()):
            if fn == "PrepareKnownUndiscoveredAll":
                rec.setup["running"] = False
                rec.setup["done"] = True
            return 0

        def mm_no_wait(fn, _a=()):              # the old build: the setup runs on, its end is not seen by our quest
            if fn == "PrepareKnownUndiscoveredAll":
                start_setup()
                rec.threads.append(("mm", None))

        def self_no_wait(fn, args=()):
            start_setup()
            rec.threads.append((fn, list(args)))

        mm_quest = SimpleNamespace(CallFunction=prepare_returns, CallFunctionNoWait=mm_no_wait)
        mm_form = SimpleNamespace(CastAs=lambda name: mm_quest if name == "FO4SF_MapMarkers" else None)
        ns = dict(
            GameModeGlobal=SimpleNamespace(GetValue=lambda: 1.0),
            applied=0, pendingStage=-1, pendingStageBy="other", looksSetStage20=False, exitUsedFallback=False,
            vaultPodAutosaved=False, vaultSavingRelocked=False, vaultRecoveryTriggered=False, vaultPodAutosaveSkips=0,
            pipboyPickupAutosaved=False, loadHookRegistered=False, dyingHookRegistered=False,
            mapSetupQueued=False, mapSetupDone=False, h00SkipMap=h00_skip, mapSetupRunning=False,
            vaultAutosaveAfterMapSetup=False, pickupAutosaveAfterMapSetup=False,
            MapMarkerQuestIds=[0x000800] if map_quest else [], CoreMarkerIds=[], CorePlugin="FO4TerrainCore.esm",
            Self=SimpleNamespace(CallFunctionNoWait=self_no_wait),
            Game=SimpleNamespace(
                GetPlayer=lambda: player,
                GetFormFromFile=lambda fid, plg: mm_form if (fid, plg) == (0x000800, "FO4SFMapMarkers.esm") else None,
                SetInChargen=lambda *_: None,
                RequestAutoSave=lambda: rec.saves.append(
                    (self.stage[0], rec.setup["running"], rec.setup["done"], rec.setup["starts"])),
            ),
            RegisterForRemoteEvent=lambda *_: None,
            StandsInVault=lambda p: p.interior,
            StartTimer=lambda *_: None,
            CancelTimer=lambda *_: None,
            GetStage=lambda: self.stage[0],
            SetStage=lambda st: self.stage.__setitem__(0, st),
            SetObjectiveDisplayed=lambda *_: None,
            SetActive=lambda *_: None,
            Trace=lambda m: rec.logs.append(str(m)),
        )
        exec(self.compiled, ns)
        return ns, player, rec

    def finish_setup(self, ns, rec):
        """The setup's thread runs to its end (new build: RunQueuedMapSetup; old build: the mm NoWait call returns)."""
        threads, rec.threads = rec.threads, []
        for fn, args in threads:
            if fn == "RunQueuedMapSetup":
                ns["RunQueuedMapSetup"](*args)
            else:
                rec.setup["running"] = False
                rec.setup["done"] = True

    def assert_saves_after_the_setup(self, rec):
        for stage, running, done, _starts in rec.saves:
            self.assertFalse(running, f"autosave requested while the map setup ran (stage {stage}): {rec.saves}")
            self.assertTrue(done, f"autosave requested before the map setup had run (stage {stage}): {rec.saves}")

    def test_the_stage_20_autosave_waits_for_the_map_setup_and_its_flag_stays_honest(self):
        ns, _player, rec = self.make()
        self.stage[0] = 20
        ns["ApplyStage"](20, "Trigger")
        self.assertIn("map setup queued by=stage_20", rec.logs)
        self.assertEqual(rec.setup["starts"], 1)
        self.assert_saves_after_the_setup(rec)
        self.assertEqual(rec.saves, [], "no autosave may be requested while the setup runs")
        self.assertFalse(ns["vaultPodAutosaved"], "vaultPodAutosaved claims a save that was not requested")
        self.assertIn("vault_death_recovery=autosave_wait map_setup=running stage=20", rec.logs)
        self.stage[0] = 30                       # the player walks on while the setup runs
        self.finish_setup(ns, rec)
        self.assertEqual(len(rec.saves), 1, rec.saves)
        self.assert_saves_after_the_setup(rec)
        self.assertTrue(ns["vaultPodAutosaved"])
        self.assertIn("map setup finished by=stage_20", rec.logs)
        self.assertIn("vault_death_recovery=autosave stage=30 skips=0", rec.logs)
        # with no map-marker quest or with the H00 skip the setup does not run in the background: the save is not held
        for kw in (dict(map_quest=False), dict(h00_skip=True)):
            ns, _player, rec = self.make(**kw)
            self.stage[0] = 20
            ns["ApplyStage"](20, "Trigger")
            self.assertEqual(len(rec.saves), 1, (kw, rec.saves))
            self.assertFalse(any("autosave_wait" in m for m in rec.logs), (kw, rec.logs))

    def test_stage_set_event_before_apply_stage_does_not_save_ahead_of_the_setup(self):
        ns, _player, rec = self.make()
        self.stage[0] = 20
        ns["StageSetEvent"](20, 0)               # OnStageSet asks for the autosave before ApplyStage queues the setup
        self.assert_saves_after_the_setup(rec)
        self.finish_setup(ns, rec)
        self.assertEqual(len(rec.saves), 1, rec.saves)
        self.assert_saves_after_the_setup(rec)
        self.assertEqual(rec.setup["starts"], 1, "the setup was queued twice")

    def test_the_looks_path_queues_the_setup_and_saves_after_it(self):
        ns, _player, rec = self.make()
        ns["applied"] = 15
        ns["NoteLooksStage20"]()                 # stage 20 set by the looks menu: ApplyStage(20) does not run
        self.assert_saves_after_the_setup(rec)
        self.assertIn("map setup queued by=stage_20", rec.logs)
        self.finish_setup(ns, rec)
        self.assertEqual(len(rec.saves), 1, rec.saves)
        self.assert_saves_after_the_setup(rec)

    def test_the_pipboy_pickup_autosave_also_waits_for_a_running_setup(self):
        ns, _player, rec = self.make()
        self.stage[0] = 20
        ns["ApplyStage"](20, "Trigger")
        self.stage[0] = 30
        ns["QueueSharedMapSetup"]("pickup")      # as PipboyPickedUp: a no-op, the stage-20 setup is still running
        ns["TriggerVaultPickupAutosave"](30)
        self.assert_saves_after_the_setup(rec)
        self.assertFalse(ns["pipboyPickupAutosaved"])
        self.finish_setup(ns, rec)
        self.assert_saves_after_the_setup(rec)
        self.assertEqual(len(rec.saves), 2, rec.saves)
        self.assertTrue(ns["pipboyPickupAutosaved"])
        self.assertIn("vault_death_recovery=autosave stage=30 after=pipboy_pickup", rec.logs)

    def test_the_source_queues_the_setup_in_a_thread_whose_end_is_seen(self):
        psc = read(PSC)
        body = re.search(r"Function QueueSharedMapSetup\((.*?)\)\n(.*?)EndFunction", psc, re.S)
        self.assertIsNotNone(body)
        self.assertNotIn('mm.CallFunctionNoWait("PrepareKnownUndiscoveredAll"', body[2])
        self.assertIn('Self.CallFunctionNoWait("RunQueuedMapSetup"', body[2])


EXIT_TARGET_LINE = "surface exit_target rule=D-LIFT-18 target=FO4TerrainCore.esm:0A773F ref="


class ExitTargetEveryPathTests(unittest.TestCase):
    """Fix 1: every move of the player to the surface goes to FO4TerrainCore.esm 0x0A773F, a marker no quest holds.

    Measured (FL-01): after a first load in a new-game session a MoveTo onto 0x0A775B (the Vault 111 map marker, held by
    the map-marker quests) does nothing (world=None, exit retry n=1); the D-LIFT-18 build moved the paired ride to
    0x0A773F and landed 3 of 3 (rows X1-X3). Its other paths (the refused lift's fallback_move, the offered exit fallback
    by=move, the return lift, the descent failure, the last fallback leg, the Warfare fallback) still used 0x0A775B.
    0x0A775B stays the map marker only; ResolveHostWorld moved over in fix 2 (CogRiseTests).
    """

    EXIT_FUNCTIONS = exit_arrival.ExitRetryAndFallbackExecutionTests.EXIT_FUNCTIONS + ("CheckReturnLift",)
    EXIT_VARS = (exit_arrival.ExitRetryAndFallbackExecutionTests.EXIT_VARS
                 + ", returnSurfacePending, returnSurfaceWaitTicks, returnSurfaceTries")

    def setUp(self):
        exit_arrival.ExitRetryAndFallbackExecutionTests.setUp(self)
        # the installed record: XMarker, persistent, FO4Core_Commonwealth's persistent cell, raw (267.923, 888.810, 16.431)
        self.target = exit_arrival.Reference(self.surface_world, (267.923, 888.810286, 16.43064), form_id=0x030A773F)
        self.target.interior = False
        self.target.cell = self.exit_anchor.cell
        self.target_resolves = True
        base_get_form = self.ns["Game"].GetFormFromFile

        def get_form(fid, plg):
            if plg == "FO4TerrainCore.esm" and fid == 0x0A773F:
                return self.target if self.target_resolves else None
            return base_get_form(fid, plg)

        self.ns["Game"].GetFormFromFile = get_form
        self.ns.update(returnSurfacePending=False, returnSurfaceWaitTicks=0, returnSurfaceTries=0)
        self.ns.setdefault("ResolveHostWorld", lambda: None)

    def moved_to(self):
        return [c[0] for c in self.player.moveto_calls]

    def assert_map_marker_untouched(self):
        self.assertNotIn(self.exit_anchor, self.moved_to())
        self.assertNotIn(self.exit_anchor, self.fast_travels)
        self.assertEqual(self.exit_anchor.enables, [])
        self.assertEqual(self.exit_anchor.enable_fast_travel_calls, [])

    def ride_to_the_transfer(self):
        self.ns["InVault"](self.player, 30)
        self.assertTrue(self.ns["liftPairActive"])
        self.now += 10.0
        self.player.pos = (-77.742, -3.958, 19.88)
        self.ns["OnAnimationEvent"](self.lift, "Done")
        self.ns["CheckPairedLiftRide"](self.player)
        self.assertTrue(any(t.startswith("lift_pair transfer dir=up ") for t in self.traces), self.traces)

    def test_the_ride_its_retry_and_the_last_fallback_leg_go_to_the_exit_target(self):
        self.player.take_move = False                      # a locked load: no MoveTo leaves the vault
        self.ride_to_the_transfer()
        self.now += 11.0
        self.ns["CheckPairedLiftRide"](self.player)        # "moving again"
        self.now += 11.0
        self.ns["CheckPairedLiftRide"](self.player)        # two misses: the fallback legs
        self.assertEqual(self.moved_to(),
                         [self.target, self.target, self.core_anchor, self.land_marker, self.target])
        self.assertEqual(self.fast_travels, [self.land_marker, self.target])
        self.assert_map_marker_untouched()
        self.assertEqual([t.startswith(EXIT_TARGET_LINE) for t in self.traces if t.startswith("surface exit_target ")],
                         [True, True])

    def test_a_ride_through_the_exit_target_lands_and_reaches_stage_40(self):
        self.ride_to_the_transfer()
        self.assertEqual(self.moved_to(), [self.target])
        self.now += 1.0
        self.ns["CheckPairedLiftRide"](self.player)
        self.assertEqual(self.player.moves[-1], (-1200.0, -2700.0, 100.0))
        self.assertEqual(self.stages, [40])
        self.assert_map_marker_untouched()

    def test_the_refused_lift_and_the_offered_fallback_go_to_the_exit_target(self):
        self.lift.accepted = False
        self.ns["InVault"](self.player, 30)
        self.assertIn("lift_pair fallback_move dir=up reason=play_refused", self.traces)
        self.assertEqual(self.moved_to(), [self.target])
        self.assert_map_marker_untouched()
        self.setUp()
        self.ns["exitFailures"] = 3
        self.fallback_button = 0
        self.ns["InVault"](self.player, 30)
        self.assertIn("exit fallback by=move", self.traces)
        self.assertEqual(self.moved_to(), [self.target])
        self.assert_map_marker_untouched()

    def test_the_return_lift_and_a_failed_descent_put_the_player_on_the_surface_through_the_exit_target(self):
        # a failed ride down (surface -> vault): the player is put back on the surface
        self.ns["liftPairDescending"] = True
        self.ns["FailPairedLift"]("lift_timeout")
        self.assertEqual(self.moved_to(), [self.target])
        self.assertFalse(self.player.interior)
        self.assertEqual(self.player.moves[-1], (-1200.0, -2700.0, 100.0))
        self.assert_map_marker_untouched()
        # the return lift without an animated lift (LiftId 0): the vault platform's prompt moves the player up
        self.setUp()
        self.ns["LiftId"] = 0
        self.player.take_move = False
        self.ns["CheckReturnLift"](self.player)
        self.assertIn("return lift surface moveto requested", self.traces)
        self.assertEqual(self.moved_to(), [self.target])
        for _ in range(5):                                  # its retry, five ticks later
            self.ns["CheckReturnLift"](self.player)
        self.assertIn("return lift surface retry n=1", self.traces)
        self.assertEqual(self.moved_to(), [self.target, self.target])
        self.assert_map_marker_untouched()
        # the return lift with a lift that refuses Play01: lift_pair fallback_move through Surface
        self.setUp()
        self.lift.accepted = False
        self.ns["CheckReturnLift"](self.player)
        self.assertIn("lift_pair fallback_move dir=up reason=play_refused", self.traces)
        self.assertEqual(self.moved_to(), [self.target])
        self.assert_map_marker_untouched()

    def test_an_exit_target_that_does_not_resolve_never_falls_back_to_the_map_marker(self):
        self.target_resolves = False
        self.ns["Surface"](self.player)
        self.assertEqual(self.moved_to(), [])
        self.assertIn("exit anchor FO4TerrainCore.esm:0A773F does not resolve", self.traces)
        self.assert_map_marker_untouched()

    def test_the_source_uses_the_map_marker_for_nothing_but_the_map(self):
        psc = read(PSC)
        code = re.sub(r"\{[^}]*\}", "", psc)
        code = "\n".join(line.split(";")[0] for line in code.splitlines())
        users = set()
        for m in re.finditer(r"(?ms)^(?:[\w\[\]]+[ \t]+)?(?:Function|Event)[ \t]+([\w.]+)\(.*?^End(?:Function|Event)\b", code):
            if "ExitAnchorId" in m.group(0):
                users.add(m.group(1))
        # Begin: the init log line; ResolveArrivalDiscoveryMarker: the guard that keeps discovery off it
        # (fix 2: ResolveHostWorld now reads the exit target first)
        # CoreVault111Marker (12 Dec, Fix B): the one place that resolves the map marker for the discovery code.
        # ApplyArrivalDiscoveryFix sets the marker's own flags (shown, travel, discovered) and never moves it or the
        # player to it. BeginArrivalDiscoveryHop puts the marker itself at its spot in the arrival world (the move
        # FO4SF_MapMarkers makes later anyway) and never moves the player to it: still "the map only".
        self.assertLessEqual(users, {"Begin", "ResolveArrivalDiscoveryMarker", "CoreVault111Marker"}, users)
        fix = code[code.index("Function ApplyArrivalDiscoveryFix("):]
        fix = fix[:fix.index("EndFunction")]
        self.assertNotIn("MoveTo", fix)
        self.assertNotIn("SetPosition", fix)
        for fn in ("BeginArrivalDiscoveryHop", "ContinueArrivalDiscoveryHop", "FinishArrivalDiscoveryByGame"):
            body = code[code.index("Function " + fn + "("):]
            body = body[:body.index("EndFunction")]
            self.assertNotIn("MoveTo(core", body)                # the player never goes to the map marker
            self.assertNotIn("MoveTo(CoreVault111Marker", body)
            self.assertNotIn("SetMarkerDiscovered", body)        # mode 3: no script discovery
            self.assertNotIn("AddToMap", body)
        warfare = psc[psc.index("Function RunWarfareBranch("):]
        warfare = warfare[:warfare.index("EndFunction")]
        self.assertIn("ObjectReference eFallback = ExitTargetRef()", warfare)
        self.assertNotIn("probe_target", psc)


PAD = (-2475.5824, -1403.9297, 33.253544)          # the harness's arrival pad: Arrival + merge offset, ArrivalZ
CARRY_Z = 33.253544 - 25.9932 + 0.3                # where the rise places the rider: ArrivalZ - rise + 0.3


class CogRiseTests(unittest.TestCase):
    """Fix 2 (D-LIFT-17, D-LIFT-06): the cog rise never drops the player; its world comes from no quest-held marker.

    Measured (FL-01, s4-run26/27): the rise placed the rider at ArrivalZ - rise + 0.3 (z 102.4), the rider was at z 97.6 /
    91.9 two seconds later and at z 71.2 when the rise ended; the arrival was declared there (`ride arrived dir=up
    z=71.20`) and the landing check's fall fallback moved the player (`fell z=71.20: fallback pos=...`). In s4-run28 the
    rise was skipped (not loaded) with the player on the pad and the landing held (`landed z=128.04 fallback=false`).
    Fallout 4 never moves its rider by script and keeps a collision platform under the rider until the ride is over
    (vaultExitCommonWealthSCRIPT.psc:12, 56, 66-80). Whether Starfield's moving cog carries the rider is a game-run
    question; offline, the rise either carries (the rider only goes up) or is skipped with the rider put on the pad.
    """

    # the harness of the existing rise tests (test_exit_arrival.G7AndG12eLiftOrderAndFadeTests), borrowed as is
    _compile_harness = exit_arrival.G7AndG12eLiftOrderAndFadeTests._compile_harness
    _build_env = exit_arrival.G7AndG12eLiftOrderAndFadeTests._build_env

    def ride_up(self, env):
        ns, player = env.ns, env.player
        self.assertTrue(ns["StartPairedLiftRide"](player, False))
        env.now[0] += 9.8
        player.pos = (-77.742, -3.958, -1.751 + 21.6)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)
        env.now[0] += 0.3
        ns["FinishSurface"](player)
        self.assertTrue(ns["surfaceCogRising"])
        # FL-03 / D-LIFT-20: removed shaft-drop CARRY_Z placement; player stands on hilltop floor box at PAD[2].
        self.assertAlmostEqual(player.pos[2], PAD[2], places=3)

    def assert_on_pad_and_landed(self, env, poll):
        ns, player = env.ns, env.player
        self.assertFalse(ns["surfaceCogRising"])
        for got, want in zip(player.pos, PAD):
            self.assertAlmostEqual(got, want, places=3, msg=player.pos)
        arrived = [t for t in env.traces if t.startswith("lift_pair ride arrived dir=up z=")]
        self.assertEqual(len(arrived), 1, env.traces)
        self.assertTrue(arrived[0].startswith("lift_pair ride arrived dir=up z=33.25"), arrived)
        self.assertEqual(env.custom_events[-1][0], "LiftPairArrived")
        self.assertAlmostEqual(env.custom_events[-1][1][2], PAD[2], places=3)
        env.now[0] += 0.3
        ns[poll](player)
        self.assertFalse(any(t.startswith("fell z=") for t in env.traces), env.traces)
        self.assertFalse(ns["fallbackPending"])

    def test_a_rise_that_stops_carrying_the_player_is_skipped_with_the_player_on_the_pad(self):
        env = self._build_env()
        ns, player = env.ns, env.player
        self.ride_up(env)
        env.now[0] += 2.0
        player.pos = (PAD[0], PAD[1], PAD[2])               # held on the hilltop floor box at PAD[2]
        ns["CheckLanding"](player)
        self.assertTrue(ns["surfaceCogRising"])
        self.assertFalse(any("not_carried" in t for t in env.traces), env.traces)
        env.now[0] += 0.15
        player.pos = (PAD[0], PAD[1], PAD[2] - 3.5)         # 3.5 m below PAD[2]: dropped off the pad
        ns["CheckLanding"](player)
        self.assertTrue(any(t.startswith("surface_cog rise skipped reason=not_carried z=") for t in env.traces),
                        env.traces)
        self.assertTrue(any(t.startswith("surface_cog pad placed why=not_carried ") for t in env.traces), env.traces)
        self.assertGreaterEqual(env.surface_cog.resets, 1)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "A")
        self.assert_on_pad_and_landed(env, "CheckLanding")
        self.assertEqual(env.cur_stage[0], 200)

    def test_a_rise_that_ends_with_the_player_down_the_shaft_declares_the_arrival_on_the_pad(self):
        env = self._build_env()
        ns, player = env.ns, env.player
        self.ride_up(env)
        env.now[0] += 11.7
        player.pos = (PAD[0], PAD[1], PAD[2] - 56.91)       # s4-run26: z 71.20 against a pad at z 128.11
        ns["AnimEvent"](env.surface_cog, "Done")
        ns["CheckLanding"](player)
        self.assertTrue(any(t.startswith("surface_cog pad placed why=rise_end ") for t in env.traces), env.traces)
        self.assert_on_pad_and_landed(env, "CheckLanding")
        self.assertEqual(env.cur_stage[0], 200)

    def test_a_repeat_ride_up_after_stage_200_is_watched_the_same_way(self):
        # FL-03 / D-LIFT-19: removed repeat-ascent visible rise (StateB_Play / Play02); later ascents after stage 200
        # send StateA_Idle behind black (0.5 s hold), skip the rise with reason=later_ascent, and land on the pad.
        env = self._build_env()
        ns, player = env.ns, env.player
        self.ride_up(env)
        env.now[0] += 11.7
        player.pos = PAD
        ns["AnimEvent"](env.surface_cog, "Done")
        ns["CheckLanding"](player)
        env.now[0] += 0.3
        ns["CheckLanding"](player)
        self.assertEqual(env.cur_stage[0], 200)
        # down to the vault (as test_exit_arrival's first/repeat ride test), then up again
        self.assertTrue(ns["StartPairedLiftRide"](player, True))
        env.now[0] += 18.6
        player.pos = (PAD[0], PAD[1], 25.0)
        ns["AnimEvent"](env.surface_cog, "Done")
        ns["CheckPairedLiftRide"](player)
        ns["CheckPairedLiftRide"](player)
        env.now[0] += 23.8
        player.pos = (-77.742, -3.958, -1.751 + 0.2)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)
        env.traces.clear()
        self.assertTrue(ns["StartPairedLiftRide"](player, False))
        env.now[0] += 9.8
        player.pos = (-77.742, -3.958, -1.751 + 21.6)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)
        env.now[0] += 0.2
        ns["FinishSurface"](player)
        self.assertFalse(ns["surfaceCogRising"])
        self.assertIn("lift_pair surface_cog top try=1 by=arrival state=B event=StateA_Idle ok=True", env.traces)
        env.now[0] += 0.55
        ns["CheckPairedLiftRide"](player)
        self.assertIn("surface_cog rise skipped reason=later_ascent", env.traces)
        self.assert_on_pad_and_landed(env, "CheckPairedLiftRide")

    def test_the_cog_world_comes_from_the_exit_target_not_the_map_marker(self):
        env = self._build_env()
        ns = env.ns
        other_world = object()
        map_marker = exit_arrival.Reference(other_world, (-1275.31, 1305.28, 127.21), form_id=0x030A775B)
        target = exit_arrival.Reference(env.surface_world, (267.923, 888.810286, 16.43064), form_id=0x030A773F)
        asked = []
        base_get_form = ns["Game"].GetFormFromFile

        def get_form(fid, plg):
            asked.append((fid, plg))
            if plg == "FO4TerrainCore.esm" and fid == 0x0A775B:
                return map_marker
            if plg == "FO4TerrainCore.esm" and fid == 0x0A773F:
                return target
            return base_get_form(fid, plg)

        ns["Game"].GetFormFromFile = get_form
        self.assertIs(ns["ResolveHostWorld"](), env.surface_world)
        self.assertNotIn((0x0A775B, "FO4TerrainCore.esm"), asked)
        # outside on the pad in the surface world, the cog is found (the map marker would have said another world)
        player = env.player
        player.interior = False
        player.world = env.surface_world
        player.pos = PAD
        self.assertIs(ns["EnsureSurfaceLiftCog"](player), env.surface_cog)
        self.assertNotIn((0x0A775B, "FO4TerrainCore.esm"), asked)

    def test_cog_is_found_when_exit_target_reports_static_authored_world_instead_of_live_planet(self):
        # FL-13 regression for candidate 2i Repair 1 (s4-run30..33 vs s4-run26..28):
        # 0x0A773F is an unmoved persistent ref (cell 04001805) held by no quest, so in game it reports the static
        # authored worldspace while the player and loaded non-persistent Sanctuary workbench 0x005C50 live in the
        # active MarsPlanetWorld instance. 0x0A775B must still never be read.
        env = self._build_env()
        ns, player = env.ns, env.player
        live_world = env.surface_world
        authored_world = object()
        other_planet = object()

        exit_target = exit_arrival.Reference(authored_world, (267.923, 888.8103, 16.4306), form_id=0x030A773F)
        exit_target.cell = SimpleNamespace(GetFormID=lambda: 0x03001805)
        map_marker = exit_arrival.Reference(None, (-1275.31, 1305.28, 127.21), form_id=0x030A775B)
        bench_world = [live_world]
        bench_ref = SimpleNamespace(GetWorldSpace=lambda: bench_world[0])
        bench_loaded = [True]
        asked = []
        base_get_form = ns["Game"].GetFormFromFile

        def get_form(fid, plg):
            asked.append((fid, plg))
            if plg == "FO4TerrainCore.esm" and fid == 0x0A775B:
                return map_marker
            if plg == "FO4TerrainCore.esm" and fid == 0x0A773F:
                return exit_target
            if plg == "FO4TerrainCore.esm" and fid == 0x005C50:
                return bench_ref if bench_loaded[0] else None
            return base_get_form(fid, plg)

        ns["Game"].GetFormFromFile = get_form

        # 1. Locked session / post-arrival where arrivalWorld is None and 0x005C50 is loaded in live_world,
        #    while 0x0A773F reports authored_world (s4-run26/27 tick 1): ResolveHostWorld returns live_world.
        ns["arrivalWorld"] = None
        player.interior = False
        player.world = live_world
        player.pos = PAD
        self.assertIs(ns["ResolveHostWorld"](), live_world)
        self.assertIs(ns["EnsureSurfaceLiftCog"](player), env.surface_cog)
        self.assertNotIn((0x0A775B, "FO4TerrainCore.esm"), asked)

        # 2. Fresh arrival right after FinishSurface where 0x005C50 is unloaded (None), arrivalWorld is live_world,
        #    and 0x0A773F still reports authored_world: EnsureSurfaceLiftCog still finds the cog.
        bench_loaded[0] = False
        ns["arrivalWorld"] = live_world
        ns["SetPairSurfaceCog"]("fo4.vault111_exit", None)
        ns["SetPairCogLogged"]("fo4.vault111_exit", False)
        self.assertIs(ns["ResolveHostWorld"](), live_world)
        self.assertIs(ns["EnsureSurfaceLiftCog"](player), env.surface_cog)
        self.assertNotIn((0x0A775B, "FO4TerrainCore.esm"), asked)

        # 3. Negative guard: player in another worldspace must not resolve the cog even when arrivalWorld == live_world.
        player.world = other_planet
        self.assertIsNone(ns["EnsureSurfaceLiftCog"](player))

        # 4. Full ride_up flow: MoveTo(0x0A773F) lands player in live_world while 0x0A773F.GetWorldSpace() stays
        #    authored_world and 0x005C50 is unloaded; wait_3d finds the cog on tick 1 and starts the rise.
        env = self._build_env()
        ns, player = env.ns, env.player
        live_world = env.surface_world
        bench_loaded[0] = False
        base_get_form2 = ns["Game"].GetFormFromFile

        def get_form2(fid, plg):
            if plg == "FO4TerrainCore.esm" and fid == 0x0A775B:
                return map_marker
            if plg == "FO4TerrainCore.esm" and fid == 0x0A773F:
                return exit_target
            if plg == "FO4TerrainCore.esm" and fid == 0x005C50:
                return None
            return base_get_form2(fid, plg)

        ns["Game"].GetFormFromFile = get_form2
        orig_move_to = player.MoveTo

        def move_to_live(target, dx=0.0, dy=0.0, dz=0.0, match_rot=False, match_dead=False):
            orig_move_to(target, dx, dy, dz, match_rot, match_dead)
            if target is exit_target:
                player.world = live_world

        player.MoveTo = move_to_live
        self.assertTrue(ns["StartPairedLiftRide"](player, False))
        env.now[0] += 9.8
        player.pos = (-77.742, -3.958, -1.751 + 21.6)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)
        env.now[0] += 0.3
        ns["FinishSurface"](player)
        if ns["surfaceCogWaiting3D"]:
            env.now[0] += 3.1
            ns["CheckLanding"](player)
        self.assertTrue(any(t.startswith("lift_pair surface_cog ready ") for t in env.traces), env.traces)
        self.assertTrue(any(t.lower() == "lift_pair surface_cog wait_3d n=1 loaded=true" for t in env.traces), env.traces)
        self.assertFalse(any("reason=not_loaded" in t for t in env.traces), env.traces)
        self.assertTrue(ns["surfaceCogRising"])


class RiseSwitchedOffTests(unittest.TestCase):
    """Candidate 2i Repair 2 (owner decision, 1 Dec 2026): the visible cog rise is switched off, a declared stand-in.

    Measured (FL-01): on da8ac118 the rise carried the rider in 2 of 4 rides; `s4-run41` died in the shaft
    (`rise carry t=2.0 z=80.915001`, `rise skipped reason=not_carried z=75.569901`, `death_reload` 0.14 s later) and the
    put-back, the arrival line and the fall fallback still ran for the dead player. Rides without a rise (`s4-run30`:
    `rise skipped reason=not_loaded`, `landed z=128.036240 confirmed=True fallback=false`, `stage 200`) kept the player on
    the pad. Fallout 4 keeps its rider on solid collision and moves the rider by no script
    (vaultExitCommonWealthSCRIPT.psc:12, 56, 78-80). Offline only: whether the player stands on the pad in game is a
    game-run question.
    """

    _compile_harness = exit_arrival.G7AndG12eLiftOrderAndFadeTests._compile_harness
    _build_env = exit_arrival.G7AndG12eLiftOrderAndFadeTests._build_env

    def ride_to_the_surface(self, env, settle=0.3):
        ns, player = env.ns, env.player
        self.assertTrue(ns["StartPairedLiftRide"](player, False))
        env.now[0] += 9.8
        player.pos = (-77.742, -3.958, -1.751 + 21.6)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)
        env.now[0] += settle
        ns["FinishSurface"](player)

    def assert_stood_on_the_pad_without_a_rise(self, env, cog_plays_before=0, expected_plays=(), expected_state="A"):
        ns, player = env.ns, env.player
        self.assertEqual(env.surface_cog.plays[cog_plays_before:], list(expected_plays),
                         "the cog must play only the expected events on arrival")
        self.assertFalse(ns["surfaceCogRising"])
        self.assertFalse(ns["surfaceCogRisePending"])
        self.assertFalse(ns["surfaceCogWaiting3D"])
        self.assertIn("surface_cog rise skipped reason=stand_in_off", env.traces)
        for got, want in zip(player.pos, PAD):
            self.assertAlmostEqual(got, want, places=3, msg=player.pos)
        arrived = [t for t in env.traces if t.startswith("lift_pair ride arrived dir=up z=")]
        self.assertEqual(len(arrived), 1, env.traces)
        self.assertTrue(arrived[0].startswith("lift_pair ride arrived dir=up z=33.25"), arrived)
        self.assertEqual(env.custom_events[-1][0], "LiftPairArrived")
        self.assertEqual(env.custom_events[-1][1][1], "up")
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), expected_state)

    def test_rise_off_by_default_the_player_stays_on_the_pad_and_lands(self):
        # FL-03 / D-LIFT-20: S-35 stand-in (SurfaceCogRiseShown() == False) is now retired in favour of Fallout 4's
        # hilltop floor box + first-exit rise (SurfaceCogRiseShown() == True by default); passing rise_shown=False
        # still exercises the stand_in_off kill-switch cleanly.
        env_default = self._build_env(rise_shown=None)
        self.assertIs(env_default.ns["SurfaceCogRiseShown"](), True)
        env = self._build_env(rise_shown=False)
        ns, player = env.ns, env.player
        self.ride_to_the_surface(env)
        self.assertEqual(env.cur_stage[0], 40)
        self.assertIn("lift_pair surface_cog wait_3d n=1 loaded=True", env.traces)
        self.assert_stood_on_the_pad_without_a_rise(env)
        env.now[0] += 0.3
        ns["CheckLanding"](player)
        landed = [t for t in env.traces if t.startswith("landed z=")]
        self.assertEqual(len(landed), 1, env.traces)
        self.assertIn("confirmed=True fallback=False", landed[0])
        self.assertFalse(any(t.startswith("fell z=") for t in env.traces), env.traces)
        self.assertEqual(env.cur_stage[0], 200)
        self.assertIs(ns["SurfaceCogRiseShown"](), False)

    def test_rise_off_the_ride_down_is_accepted_and_the_next_ride_up_ends_on_the_pad(self):
        env = self._build_env(rise_shown=False)
        ns, player = env.ns, env.player
        self.ride_to_the_surface(env)
        env.now[0] += 0.3
        ns["CheckLanding"](player)
        self.assertEqual(env.cur_stage[0], 200)
        # the ride down (s4-run41 FO4SF_NewGame.0.log:118-121: state=A, Play01 ok=true, ride start dir=Down accepted=true)
        self.assertTrue(ns["StartPairedLiftRide"](player, True))
        self.assertEqual(env.surface_cog.plays, ["Play01"])
        self.assertIn("lift_pair surface_cog state=A player_z=33.253544", env.traces)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "B")
        env.now[0] += 18.6
        player.pos = (PAD[0], PAD[1], 25.0)
        ns["AnimEvent"](env.surface_cog, "Done")
        ns["CheckPairedLiftRide"](player)
        ns["CheckPairedLiftRide"](player)
        env.now[0] += 23.8
        player.pos = (-77.742, -3.958, -1.751 + 0.2)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)
        self.assertTrue(any(t.startswith("lift_pair ride arrived dir=down z=") for t in env.traces), env.traces)
        # the next ride up (state B): sends StateA_Idle behind black (no Reset(), no Play02, no extra SetPosition),
        # holds 0.5 s before fading in, then ends on the pad without breaking the next ride down
        env.traces.clear()
        env.custom_events.clear()
        resets_before = env.surface_cog.resets
        self.ride_to_the_surface(env, settle=0.2)
        moves_after_event = len(player.moves)
        self.assertEqual(env.surface_cog.resets, resets_before)
        self.assertEqual(env.surface_cog.plays, ["Play01", "StateA_Idle"])
        self.assertIn("lift_pair surface_cog top try=1 by=arrival state=B event=StateA_Idle ok=True", env.traces)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "A")
        self.assertTrue(ns["surfaceCogWaiting3D"])
        self.assertFalse(ns["surfaceFadeInDone"])
        env.now[0] += 0.3
        ns["CheckPairedLiftRide"](player)
        self.assertTrue(ns["surfaceCogWaiting3D"])
        self.assertFalse(ns["surfaceFadeInDone"])
        env.now[0] += 0.25
        ns["CheckPairedLiftRide"](player)
        self.assertEqual(len(player.moves), moves_after_event)
        self.assertFalse(any("surface_cog play " in t or "pad placed" in t for t in env.traces), env.traces)
        hold_idx = next(i for i, t in enumerate(env.traces) if t.startswith("lift_pair surface_cog top hold "))
        fade_idx = next(i for i, t in enumerate(env.traces) if t.startswith("fade in by=story_landing"))
        self.assertLess(hold_idx, fade_idx)
        self.assert_stood_on_the_pad_without_a_rise(env, cog_plays_before=1, expected_plays=("StateA_Idle",), expected_state="A")
        env.now[0] += 0.3
        ns["CheckPairedLiftRide"](player)
        self.assertFalse(any(t.startswith("fell z=") for t in env.traces), env.traces)
        # and the ride down after it is accepted again from state A
        self.assertTrue(ns["StartPairedLiftRide"](player, True))
        self.assertEqual(env.surface_cog.plays, ["Play01", "StateA_Idle", "Play01"])

    def test_a_dead_player_is_never_moved_and_never_lands(self):
        # s4-run41: "Cannot move the player because they are dead" after the put-back and the fall fallback, then
        # `ride arrived` and `fell z=`. Fails on da8ac118 (the rise's put-back moves the dead player).
        env = self._build_env(rise_shown=False)
        ns, player = env.ns, env.player
        self.ride_to_the_surface(env)
        player.dead = True
        player.pos = (PAD[0], PAD[1], PAD[2] - 40.0)        # died down the shaft
        moves = len(player.moves)
        env.traces.clear()
        env.now[0] += 0.3
        ns["CheckLanding"](player)
        env.now[0] += 0.3
        ns["CheckLanding"](player)
        ns["PutPlayerOnArrivalPad"](player, "test")
        self.assertEqual(len(player.moves), moves, player.moves)
        self.assertFalse(any(t.startswith(("fell z=", "landed z=", "lift_pair ride arrived", "surface_cog pad placed"))
                             for t in env.traces), env.traces)
        self.assertEqual(env.cur_stage[0], 40)

    def test_a_player_dead_when_the_skip_runs_gets_no_move_and_no_arrival(self):
        env = self._build_env(rise_shown=False)
        ns, player = env.ns, env.player
        self.assertTrue(ns["StartPairedLiftRide"](player, False))
        env.now[0] += 9.8
        player.pos = (-77.742, -3.958, -1.751 + 21.6)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)
        env.surface_cog.loaded = False                      # wait_3d keeps waiting: the skip runs on a later tick
        env.now[0] += 0.3
        ns["FinishSurface"](player)
        self.assertTrue(ns["surfaceCogWaiting3D"])
        env.surface_cog.loaded = True
        player.dead = True
        player.pos = (PAD[0], PAD[1], PAD[2] - 40.0)
        moves = len(player.moves)
        env.now[0] += 0.15
        ns["CheckLanding"](player)
        self.assertIn("surface_cog rise skipped reason=stand_in_off", env.traces)
        self.assertEqual(len(player.moves), moves, player.moves)
        self.assertFalse(any(t.startswith("lift_pair ride arrived") for t in env.traces), env.traces)
        self.assertEqual(env.surface_cog.plays, [])

    def test_switch_on_keeps_the_rise_as_at_da8ac118(self):
        # FL-03 / D-LIFT-20: default source switch is True; plays StateB_Play on first exit while keeping the player
        # standing on the hilltop floor box at PAD[2] (never dropped to CARRY_Z).
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        self.ride_to_the_surface(env)
        self.assertEqual(env.surface_cog.plays, ["StateB_Play"])
        self.assertTrue(ns["surfaceCogRising"])
        self.assertAlmostEqual(player.pos[2], PAD[2], places=3)
        self.assertTrue(ns["surfaceCogCarryArmed"])
        self.assertFalse(any("stand_in_off" in t for t in env.traces), env.traces)
        self.assertFalse(any(t.startswith("lift_pair ride arrived dir=up") for t in env.traces), env.traces)
        env.now[0] += 11.7
        player.pos = PAD                                    # carried to the top
        ns["AnimEvent"](env.surface_cog, "Done")
        ns["CheckLanding"](player)
        self.assertTrue(any(t.startswith("lift_pair surface_cog done elapsed=") for t in env.traces), env.traces)
        arrived = [t for t in env.traces if t.startswith("lift_pair ride arrived dir=up z=")]
        self.assertEqual(len(arrived), 1, env.traces)
        env.now[0] += 0.3
        ns["CheckLanding"](player)
        self.assertTrue(any(t.startswith("landed z=33.253544 confirmed=True fallback=False") for t in env.traces),
                        env.traces)
        self.assertEqual(env.cur_stage[0], 200)


class Repair3CogTopEventTests(unittest.TestCase):
    """Candidate 2i Repair 3 (2 Dec 2026): put a lowered surface cog back at its top with StateA_Idle.

    Measured (FL-01, probes 1-2): Reset() does not raise a lowered cog (6 of 6); PlayAnimation("StateA_Idle") puts it
    back at its top in under 1 s (6 of 6), leaving a player on the hatch on the cog's rim (~2.4 m from pad centre,
    fact 5); a set-position in the same batch does not hold (0 of 2, fact 6); Play01 is taken afterwards (fact 7).
    Offline only: what PlayAnimation returns for StateA_Idle is assumed True on a lowered cog and False at top.
    """

    _compile_harness = exit_arrival.G7AndG12eLiftOrderAndFadeTests._compile_harness
    _build_env = exit_arrival.G7AndG12eLiftOrderAndFadeTests._build_env

    def _prepare_surface_arrival(self, env, state="B", lowered=True):
        ns, player = env.ns, env.player
        env.cur_stage[0] = 200
        ns["applied"] = 200
        ns["SetPairCogState"]("fo4.vault111_exit", state)
        env.surface_cog.lowered = lowered
        player.interior = False
        player.world = env.surface_world
        player.cell = env.core_cell
        player.pos = PAD
        ns["surfaceMovedAt"] = env.now[0]
        ns["liftPairTransferred"] = True
        ns["liftPairTransferPending"] = True
        ns["SetLoadingBlackCover"](True, "surface")
        ns["RegisterStartLoadingHook"](True)

    def test_state_b_arrival_sends_statea_idle_holds_0_5s_no_reset_no_play02_no_extra_setpos_and_rim_stays_unmoved(self):
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        self._prepare_surface_arrival(env, state="B", lowered=True)
        ns["FinishSurface"](player)
        self.assertEqual([t for t in env.traces if t.startswith("lift_pair surface_cog wait_3d ")],
                         ["lift_pair surface_cog wait_3d n=1 loaded=True"])
        self.assertEqual(env.surface_cog.plays, ["StateA_Idle"])
        self.assertEqual(env.surface_cog.resets, 0)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "A")
        self.assertTrue(ns["surfaceCogWaiting3D"])
        self.assertFalse(ns["surfaceFadeInDone"])
        # Simulate player pushed onto the cog rim (~2.42 m from pad centre, fact 5): within 3.2 m radius, not re-centred
        player.pos = (PAD[0] - 1.42, PAD[1] - 1.96, PAD[2] + 0.64)
        moves_before_hold = len(player.moves)
        env.now[0] += 0.3
        ns["CheckPairedLiftRide"](player)
        self.assertTrue(ns["surfaceCogWaiting3D"])
        self.assertFalse(ns["surfaceFadeInDone"])
        env.now[0] += 0.25
        ns["CheckPairedLiftRide"](player)
        self.assertFalse(ns["surfaceCogWaiting3D"])
        self.assertTrue(ns["surfaceFadeInDone"])
        self.assertEqual(len(player.moves), moves_before_hold)
        self.assertNotIn("Play02", env.surface_cog.plays)
        self.assertEqual([t for t in env.traces if t.startswith("lift_pair surface_cog wait_3d ")],
                         ["lift_pair surface_cog wait_3d n=1 loaded=True"])
        hold_idx = next(i for i, t in enumerate(env.traces) if t.startswith("lift_pair surface_cog top hold "))
        fade_idx = next(i for i, t in enumerate(env.traces) if t.startswith("fade in by=story_landing"))
        self.assertLess(hold_idx, fade_idx)
        self.assertIn("pad_dist=", env.traces[hold_idx])
        self.assertFalse(any("surface_cog play " in t or "pad placed" in t for t in env.traces), env.traces)

    def test_state_b_arrival_false_false_true_turns_state_a_on_third_call_and_still_holds(self):
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        env.surface_cog.reject_clips.add("StateA_Idle")
        self._prepare_surface_arrival(env, state="B", lowered=True)
        ns["FinishSurface"](player)
        self.assertEqual(env.surface_cog.plays, ["StateA_Idle"])
        self.assertIn("lift_pair surface_cog top try=1 by=arrival state=B event=StateA_Idle ok=False", env.traces)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "B")
        # Poll under 0.5 s does not send try 2 yet
        env.now[0] += 0.3
        ns["PollSurfaceCogWait3D"](player)
        self.assertEqual(env.surface_cog.plays, ["StateA_Idle"])
        # At >= 0.5 s try 2 runs and fails -> still B
        env.now[0] += 0.25
        ns["PollSurfaceCogWait3D"](player)
        self.assertEqual(env.surface_cog.plays, ["StateA_Idle", "StateA_Idle"])
        self.assertIn("lift_pair surface_cog top try=2 by=arrival state=B event=StateA_Idle ok=False", env.traces)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "B")
        # Try 3 succeeds -> state becomes A, fade-in still holds >= 0.5 s
        env.surface_cog.reject_clips.discard("StateA_Idle")
        env.now[0] += 0.5
        ns["PollSurfaceCogWait3D"](player)
        self.assertEqual(env.surface_cog.plays, ["StateA_Idle", "StateA_Idle", "StateA_Idle"])
        self.assertIn("lift_pair surface_cog top try=3 by=arrival state=B event=StateA_Idle ok=True", env.traces)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "A")
        self.assertTrue(ns["surfaceCogWaiting3D"])
        self.assertFalse(ns["surfaceFadeInDone"])
        env.now[0] += 0.3
        ns["PollSurfaceCogWait3D"](player)
        self.assertFalse(ns["surfaceFadeInDone"])
        env.now[0] += 0.25
        ns["PollSurfaceCogWait3D"](player)
        self.assertTrue(ns["surfaceFadeInDone"])
        self.assertTrue(any(t.startswith("lift_pair surface_cog top hold ") for t in env.traces), env.traces)

    def test_state_b_arrival_three_falses_logs_timeout_keeps_state_b_and_finishes_on_same_poll(self):
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        env.surface_cog.reject_clips.add("StateA_Idle")
        self._prepare_surface_arrival(env, state="B", lowered=True)
        ns["FinishSurface"](player)
        env.now[0] += 0.55
        ns["PollSurfaceCogWait3D"](player)
        self.assertFalse(ns["surfaceFadeInDone"])
        env.now[0] += 0.55
        ns["PollSurfaceCogWait3D"](player)
        self.assertEqual(env.surface_cog.plays, ["StateA_Idle", "StateA_Idle", "StateA_Idle"])
        self.assertTrue(any(t.startswith("lift_pair surface_cog top timeout tries=3 waited=") and t.endswith(" state=B")
                            for t in env.traces), env.traces)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "B")
        self.assertFalse(ns["surfaceCogWaiting3D"])
        self.assertTrue(ns["surfaceFadeInDone"])
        self.assertIn("surface_cog rise skipped reason=later_ascent", env.traces)

    def test_state_b_arrival_dead_player_before_try1_and_during_hold_stops_without_extra_event(self):
        # (a) Dead right after wait_3d (before try 1)
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        env.cur_stage[0] = 40
        ns["applied"] = 40
        ns["SetPairCogState"]("fo4.vault111_exit", "B")
        env.surface_cog.lowered = True
        player.interior = False
        player.world = env.surface_world
        player.cell = env.core_cell
        player.pos = PAD
        player.dead = True
        ns["arrivalWorld"] = env.surface_world
        ns["arrivedAt"] = env.now[0]
        ns["BeginSurfaceCogWait3D"](player, "loading_close")
        self.assertEqual(env.surface_cog.plays, [])
        self.assertIn("lift_pair surface_cog top not_sent by=arrival state=B reason=dead", env.traces)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "B")
        self.assertFalse(ns["surfaceCogWaiting3D"])
        self.assertTrue(ns["surfaceFadeInDone"])
        self.assertFalse(any(t.startswith("lift_pair ride arrived") for t in env.traces), env.traces)

        # (b) Dead during 0.5 s hold after try 1 succeeded
        env2 = self._build_env(rise_shown=None)
        ns2, p2 = env2.ns, env2.player
        env2.cur_stage[0] = 40
        ns2["applied"] = 40
        ns2["SetPairCogState"]("fo4.vault111_exit", "B")
        env2.surface_cog.lowered = True
        p2.interior = False
        p2.world = env2.surface_world
        p2.cell = env2.core_cell
        p2.pos = PAD
        ns2["arrivalWorld"] = env2.surface_world
        ns2["arrivedAt"] = env2.now[0]
        ns2["BeginSurfaceCogWait3D"](p2, "loading_close")
        self.assertEqual(env2.surface_cog.plays, ["StateA_Idle"])
        self.assertTrue(ns2["surfaceCogWaiting3D"])
        p2.dead = True
        env2.now[0] += 0.6
        ns2["PollSurfaceCogWait3D"](p2)
        self.assertIn("lift_pair surface_cog top not_sent by=arrival state=A reason=dead", env2.traces)
        self.assertEqual(ns2["GetPairCogState"]("fo4.vault111_exit"), "A")
        self.assertFalse(any(t.startswith("lift_pair surface_cog top hold ") for t in env2.traces), env2.traces)
        self.assertFalse(ns2["surfaceCogWaiting3D"])
        self.assertTrue(ns2["surfaceFadeInDone"])
        self.assertFalse(any(t.startswith("lift_pair ride arrived") for t in env2.traces), env2.traces)

    def test_state_b_not_loaded_and_exit_fallback_write_not_sent_while_state_a_writes_nothing_new(self):
        # State B + not_loaded
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        env.surface_cog.loaded = False
        self._prepare_surface_arrival(env, state="B", lowered=True)
        ns["FinishSurface"](player)
        env.now[0] += 3.1
        ns["PollSurfaceCogWait3D"](player)
        self.assertEqual(env.surface_cog.plays, [])
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "B")
        self.assertIn("lift_pair surface_cog top not_sent by=arrival state=B reason=not_loaded", env.traces)

        # State B + exit_fallback
        env2 = self._build_env(rise_shown=None)
        ns2, p2 = env2.ns, env2.player
        ns2["exitUsedFallback"] = True
        self._prepare_surface_arrival(env2, state="B", lowered=True)
        ns2["FinishSurface"](p2)
        self.assertEqual(env2.surface_cog.plays, [])
        self.assertEqual(ns2["GetPairCogState"]("fo4.vault111_exit"), "B")
        self.assertIn("lift_pair surface_cog top not_sent by=arrival state=B reason=exit_fallback", env2.traces)

        # State A writes nothing new for either
        for fallback in (False, True):
            env3 = self._build_env(rise_shown=None)
            ns3, p3 = env3.ns, env3.player
            ns3["exitUsedFallback"] = fallback
            env3.surface_cog.loaded = False
            self._prepare_surface_arrival(env3, state="A", lowered=False)
            ns3["FinishSurface"](p3)
            if not fallback:
                env3.now[0] += 3.1
                ns3["PollSurfaceCogWait3D"](p3)
            self.assertFalse(any("surface_cog top" in t for t in env3.traces), env3.traces)

    def test_poll_busy_guard_keeps_wait_3d_and_helper_call_single(self):
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        self._prepare_surface_arrival(env, state="B", lowered=True)
        ns["surfaceCogWaiting3D"] = True
        ns["surfaceCogPollBusy"] = True
        ns["PollSurfaceCogWait3D"](player)
        self.assertEqual(env.surface_cog.plays, [])
        self.assertEqual(ns["surfaceCogWaitTicks"], 0)
        self.assertFalse(any("wait_3d" in t for t in env.traces), env.traces)

    def test_state_b_arrival_driven_only_through_timer_handler_from_setpos_to_fade_in(self):
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        ns["EnsureLoadHookRegistered"] = lambda *_: None
        ns["CheckReturnLift"] = lambda *_: None
        self._prepare_surface_arrival(env, state="B", lowered=True)
        # Advance through FinishSurface -> BeginSurfaceCogWait3D -> StateA_Idle -> top hold -> CompleteLandingFadeIn
        # calling ONLY TimerEvent(1)
        for _ in range(10):
            ns["TimerEvent"](1)
            if ns["surfaceFadeInDone"]:
                break
            env.now[0] += 0.2
        self.assertTrue(ns["surfaceFadeInDone"], env.traces)
        self.assertFalse(ns["surfaceCogWaiting3D"])
        self.assertEqual(env.surface_cog.plays, ["StateA_Idle"])
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "A")
        self.assertTrue(any(t.startswith("lift_pair surface_cog top hold ") for t in env.traces), env.traces)
        self.assertIn("surface_cog rise skipped reason=later_ascent", env.traces)

    def test_settle_lines_fire_once_each_at_5_15_30s_from_timer1_and_stop_after_load(self):
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        ns["EnsureLoadHookRegistered"] = lambda *_: None
        ns["CheckReturnLift"] = lambda *_: None
        self._prepare_surface_arrival(env, state="B", lowered=True)
        ns["FinishSurface"](player)
        env.now[0] += 0.6
        ns["TimerEvent"](1)
        self.assertTrue(ns["surfaceFadeInDone"])
        arrived_at = ns["arrivedAt"]
        env.traces.clear()

        env.now[0] = arrived_at + 4.9
        ns["TimerEvent"](1)
        self.assertEqual([t for t in env.traces if t.startswith("lift_pair surface_cog settle ")], [])

        env.now[0] = arrived_at + 5.1
        ns["TimerEvent"](1)
        ns["TimerEvent"](1)
        settle = [t for t in env.traces if t.startswith("lift_pair surface_cog settle ")]
        self.assertEqual(len(settle), 1, settle)
        self.assertIn("pad_dist=", settle[0])
        self.assertIn("state=A", settle[0])

        # Stage-200 settle still logs even when another ride sub-branch is active
        ns["liftPairActive"] = True
        env.now[0] = arrived_at + 15.2
        ns["TimerEvent"](1)
        ns["liftPairActive"] = False
        settle = [t for t in env.traces if t.startswith("lift_pair surface_cog settle ")]
        self.assertEqual(len(settle), 2, settle)

        env.now[0] = arrived_at + 30.3
        ns["TimerEvent"](1)
        ns["TimerEvent"](1)
        settle = [t for t in env.traces if t.startswith("lift_pair surface_cog settle ")]
        self.assertEqual(len(settle), 3, settle)

        # RecoverPairedLiftOnLoad ends the settle log across loads
        ns["FinishSurface"](player)
        env.now[0] += 0.6
        ns["TimerEvent"](1)
        env.traces.clear()
        ns["RecoverPairedLiftOnLoad"](player)
        env.now[0] += 35.0
        ns["TimerEvent"](1)
        self.assertEqual([t for t in env.traces if t.startswith("lift_pair surface_cog settle ")], [])

    def test_refused_ride_down_sends_statea_idle_waits_1s_prints_real_state_and_gap_and_second_refusal_keeps_state_b(self):
        # 1) Lowered cog with script believing A -> Play01 refused -> StateA_Idle -> Wait(1.0) -> Play01 accepted
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        env.cur_stage[0] = 200
        player.interior = False
        player.world = env.surface_world
        player.cell = env.core_cell
        player.pos = PAD
        env.surface_cog.lowered = True
        ns["SetPairCogState"]("fo4.vault111_exit", "A")
        waits = []
        ns["Utility"] = SimpleNamespace(
            GetCurrentRealTime=lambda: env.now[0],
            Wait=lambda dt: (waits.append(dt), env.now.__setitem__(0, env.now[0] + dt)),
        )
        self.assertTrue(ns["StartPairedLiftRide"](player, True))
        self.assertEqual(env.surface_cog.resets, 0)
        self.assertEqual(env.surface_cog.plays, ["Play01", "StateA_Idle", "Play01"])
        self.assertIn(1.0, waits)
        self.assertIn("lift_pair surface_cog top try=1 by=ride_refused state=B event=StateA_Idle ok=True", env.traces)
        self.assertIn("lift_pair surface_cog play state=A event=Play01 ok=True gap=1.0", env.traces)
        self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "B")

        # 2) Second Play01 also refused -> sets state B before FailPairedLift -> ResetSurfaceLiftCog keeps state B
        env2 = self._build_env(rise_shown=None)
        ns2, p2 = env2.ns, env2.player
        env2.cur_stage[0] = 200
        p2.interior = False
        p2.world = env2.surface_world
        p2.cell = env2.core_cell
        p2.pos = PAD
        env2.surface_cog.lowered = True
        env2.surface_cog.reject_clips.add("Play01")
        ns2["SetPairCogState"]("fo4.vault111_exit", "A")
        self.assertFalse(ns2["StartPairedLiftRide"](p2, True))
        self.assertEqual(env2.surface_cog.resets, 0)
        self.assertIn("lift_pair surface_cog play state=A event=Play01 ok=False gap=1.0", env2.traces)
        self.assertIn("lift_pair surface_cog top not_sent by=failure state=B reason=failure_path", env2.traces)
        self.assertEqual(ns2["GetPairCogState"]("fo4.vault111_exit"), "B")

        # 3) StateA_Idle refused on retry -> second play prints real state=B (not literal A) and leaves B
        env3 = self._build_env(rise_shown=None)
        ns3, p3 = env3.ns, env3.player
        env3.cur_stage[0] = 200
        p3.interior = False
        p3.world = env3.surface_world
        p3.cell = env3.core_cell
        p3.pos = PAD
        env3.surface_cog.lowered = True
        env3.surface_cog.reject_clips.add("StateA_Idle")
        env3.surface_cog.reject_clips.add("Play01")
        ns3["SetPairCogState"]("fo4.vault111_exit", "A")
        self.assertFalse(ns3["StartPairedLiftRide"](p3, True))
        self.assertIn("lift_pair surface_cog play state=B event=Play01 ok=False gap=1.0", env3.traces)
        self.assertEqual(ns3["GetPairCogState"]("fo4.vault111_exit"), "B")

        # 4) Refused ride UP still waits 0.25 s, not 1.0 s
        env4 = self._build_env(rise_shown=None)
        ns4, p4 = env4.ns, env4.player
        env4.interior_lift.accept_clips = False
        waits_up = []
        ns4["Utility"] = SimpleNamespace(
            GetCurrentRealTime=lambda: env4.now[0],
            Wait=lambda dt: (waits_up.append(dt), env4.now.__setitem__(0, env4.now[0] + dt)),
        )
        self.assertFalse(ns4["StartPairedLiftRide"](p4, False))
        self.assertIn(0.25, waits_up)
        self.assertNotIn(1.0, waits_up)

    def test_reset_surface_lift_cog_sends_nothing_on_either_switch_setting(self):
        for rise_shown in (None, True):
            env = self._build_env(rise_shown=rise_shown)
            ns = env.ns
            ns["SetPairSurfaceCog"]("fo4.vault111_exit", env.surface_cog)
            ns["SetPairCogState"]("fo4.vault111_exit", "B")
            ns["ResetSurfaceLiftCog"]()
            self.assertEqual(env.surface_cog.plays, [])
            self.assertEqual(env.surface_cog.resets, 0)
            self.assertEqual(ns["GetPairCogState"]("fo4.vault111_exit"), "B")
            self.assertIn("lift_pair surface_cog top not_sent by=failure state=B reason=failure_path", env.traces)

            env.traces.clear()
            ns["SetPairCogState"]("fo4.vault111_exit", "A")
            ns["ResetSurfaceLiftCog"](False)
            self.assertEqual(env.surface_cog.plays, [])
            self.assertEqual(env.surface_cog.resets, 0)
            self.assertEqual(env.traces, [])

    def test_state_a_arrival_unchanged_and_writes_no_top_lines(self):
        env = self._build_env(rise_shown=None)
        ns, player = env.ns, env.player
        self._prepare_surface_arrival(env, state="A", lowered=False)
        ns["FinishSurface"](player)
        self.assertFalse(ns["surfaceCogWaiting3D"])
        self.assertTrue(ns["surfaceFadeInDone"])
        self.assertEqual(env.surface_cog.plays, [])
        self.assertFalse(any("surface_cog top" in t for t in env.traces), env.traces)
        self.assertFalse(any("surface_cog play " in t or "pad placed" in t for t in env.traces), env.traces)


if __name__ == "__main__":
    unittest.main()
