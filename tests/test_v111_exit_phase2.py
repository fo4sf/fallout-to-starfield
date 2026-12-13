"""Unit tests for Vault 111 Exit Phase 2 (Fixes 1-5, FL-02 reload guards, FL-05 state waits, S-36 & T1 invariants)."""
from __future__ import annotations

import hashlib
import re
import unittest
from pathlib import Path
from types import SimpleNamespace

from tests import test_exit_arrival as exit_arrival

ROOT = Path(__file__).resolve().parents[1]
PSC = ROOT / "scripts" / "newgame" / "FO4SF_NewGameQuest.psc"
PLACEMENT_PSC = ROOT / "scripts" / "newgame" / "FO4SF_Placement.psc"
EXIT_FLOOR_CS = ROOT / "dotnet" / "NewGame" / "ExitFloorBuilder.cs"
PROGRAM_CS = ROOT / "dotnet" / "NewGame" / "Program.cs"
MAKE_EXIT_FLOOR_PY = ROOT / "scripts" / "newgame" / "make_exit_floor.py"

PLACEMENT_FROZEN_SHA256 = "92fb1e992bc34027e90fb2cd3e425aad16925c8f7cdf96c225d1ad0bb74fdf42"
PAD = (-2475.5824, -1403.9297, 33.253544)
BOX_DX = -0.957345
BOX_DY = 0.585530
BOX_DZ = -0.188700


class SafetyInvariantsTests(unittest.TestCase):
    def test_s36_fo4sf_placement_psc_is_byte_frozen(self) -> None:
        raw = PLACEMENT_PSC.read_bytes()
        got = hashlib.sha256(raw).hexdigest().lower()
        self.assertEqual(got, PLACEMENT_FROZEN_SHA256, "S-36 invariant violated: FO4SF_Placement.psc changed!")
        # FL-13 broken-copy check: a single-byte mutation of FO4SF_Placement.psc fails the SHA-256 check
        broken_got = hashlib.sha256(raw + b" ").hexdigest().lower()
        self.assertNotEqual(broken_got, PLACEMENT_FROZEN_SHA256)

    def test_t1_zero_wrld_and_zero_exterior_cell_overrides_in_builders(self) -> None:
        ef_cs = EXIT_FLOOR_CS.read_text(encoding="utf-8")
        prog_cs = PROGRAM_CS.read_text(encoding="utf-8")
        self.assertIn("Cell.Flag.IsInteriorCell", ef_cs)
        self.assertIn("plug.Worldspaces.Count == 0", ef_cs)
        self.assertIn('labelSig == "WRLD"', ef_cs)
        self.assertIn("overrides.Count == 0", ef_cs)
        self.assertIn("plug.Worldspaces.Count == 0", prog_cs)
        self.assertTrue(MAKE_EXIT_FLOOR_PY.is_file())

    def test_fl05_no_blind_sleep_regressions_and_state_driven_waits(self) -> None:
        psc = PSC.read_text(encoding="utf-8")
        for fn_name in (
            "EnsureHilltopFloorBoxAtPad",
            "DisableHilltopFloorBox",
            "PlaySurfaceCogRise",
            "FinishSurfaceCogRise",
            "SkipSurfaceCogRiseLaterAscent",
            "HandleMQ102BatonTake",
            "DrawEquippedBatonAfterPickup",
            "RequestPreDefrostInPodAutosave",
            "RecoverInPodDefrostOnLoad",
            "RecoverVaultInteractivesOnLoad",
        ):
            m = re.search(rf"(?m)^(?:[\w\[\]]+[ \t]+)?Function[ \t]+{fn_name}\b.*?\n(.*?)^EndFunction\b", psc, re.S)
            self.assertIsNotNone(m, f"missing {fn_name}")
            self.assertNotIn("Utility.Wait(", m.group(1), f"FL-05 blind sleep inside {fn_name}")


class Fix1HilltopFloorAndFirstExitRiseTests(unittest.TestCase):
    def _compile_fix1_harness(self):
        psc = PSC.read_text(encoding="utf-8")
        ev_timer = re.search(r"Event OnTimer\((.*?)\)\n(.*?)EndEvent", psc, re.S)
        ev_menu = re.search(r"Event OnMenuOpenCloseEvent\((.*?)\)\n(.*?)EndEvent", psc, re.S)
        ev_anim = re.search(r"Event OnAnimationEvent\((.*?)\)\n(.*?)EndEvent", psc, re.S)
        wrapped = (
            psc
            + f"\nFunction TimerEvent({ev_timer[1]})\n{ev_timer[2]}EndFunction\n"
            + f"\nFunction MenuEvent({ev_menu[1]})\n{ev_menu[2]}EndFunction\n"
            + f"\nFunction AnimEvent({ev_anim[1]})\n{ev_anim[2]}EndFunction\n"
        )
        funcs = (
            "IsFix1OnlyPortTest", "ShouldPlayFirstExitSurfaceRise", "SkipSurfaceCogRiseLaterAscent",
            "ResolveHilltopFloorBox", "EnsureHilltopFloorBoxAtPad", "EnableHilltopFloorBoxIfPlaced", "DisableHilltopFloorBox",
            "Surface", "FinishSurface", "CheckLanding", "FailExit", "ReturnPlayerToVaultPlatform",
            "ArriveOnInteriorLift", "SetInteriorLiftState", "ResetVaultExitLift",
            "ForceFadeIn", "CompleteLandingFadeIn", "BeginSurfaceCogWait3D", "PollSurfaceCogWait3D",
            "ReleaseStoryLandingFade", "RegisterStartLoadingHook", "UnregisterStartLoadingHook",
            "SetLoadingBlackCover", "IsLoadingBlackCoverEnabled",
            "SuppressMapMarkersDarkHold", "EnsurePipboyWristEquipped", "SyncPipboyOwnedWornState",
            "PairIndex", "EnsurePairCogStorage", "GetPairCogState", "SetPairCogState",
            "GetPairSurfaceCog", "SetPairSurfaceCog", "GetPairCogActivationReg", "SetPairCogActivationReg",
            "GetPairCogLogged", "SetPairCogLogged",
            "PairSurfaceCogLocalX", "PairSurfaceCogLocalY", "PairSurfaceCogLocalZ", "PairSurfaceCogPadRadius",
            "PairSurfaceLiftSeconds", "PairSurfaceLiftFadeAt", "PairSurfaceLiftDoneMargin",
            "PairSurfacePlayEvent", "PairSurfaceResetEvent", "PairSurfaceAscendClip",
            "PairSurfaceAscendSeconds", "PairSurfaceAscendRise", "PairCoreStaticCogBaseId",
            "EmitLiftPairArrived", "ResetSurfaceLiftCog", "EnsureSurfaceLiftCog",
            "PlaySurfaceCogRise", "FinishSurfaceCogRise",
            "HexFormId", "HexDigit", "SqrtF",
            "FailPairedLift", "StartPairedLiftRide", "CheckPairedLiftRide", "RecoverPairedLiftOnLoad",
            "Near", "StandsInVault", "ApplyStage", "AdvanceTo", "ClearVaultSaveLock",
            "RequestArrivalDiscovery", "ResolveArrivalDiscoveryMarker", "PreAttachArrivalMarker",
            "DiscoverMarkerViaMapMarkers", "TrySurfaceExteriorFallbacks", "ResolveHostWorld",
            "RunSharedMapSetup", "QueueSharedMapSetup", "RunQueuedMapSetup", "PrepareArrivalMarkerDuringRide",
            "TimerEvent", "MenuEvent", "AnimEvent",
        )
        vars_csv = (
            "faded, loadingHookRegistered, loadingMenuOpen, loadingMenuClosedSeen, "
            "landingLoadingMode, landingAwaitingFadeIn, landingFadeGuardRan, ascentGapStartedAt, "
            "surfaceFadeInDone, surfaceMovedAt, surfaceMoves, surfaceSets, arrivedAt, arrivalWorld, "
            "fallbackPending, discoveryMarkerMoved, discoveryAttachPending, landingChecks, asked, "
            "exitFailures, exitUsedFallback, applied, pendingStage, pendingStageBy, looksSetStage20, "
            "vaultSavingRelocked, modeChoiceRan, startUiReady, h00SuspectsRead, h00SkipLoading, "
            "h00ClearChargen, h00SkipDiscovery, h00SkipMap, h00SkipLoot, h00SkipActors, h00SkipQuests, "
            "h00SkipSetPos, mapSetupDone, rideMarkerPrepared, pipboyPickedUp, ticks"
        )
        return compile(exit_arrival.translated_functions(wrapped, funcs, vars_csv), str(PSC), "exec")

    def _build_env(self, fix1_only: float = 0.0):
        env = exit_arrival.G7AndG12eLiftOrderAndFadeTests()._build_env(rise_shown=None)
        code = self._compile_fix1_harness()
        exec(code, env.ns)
        holding_cell = SimpleNamespace(GetFormID=lambda: 0x0E000800)
        floor_box = exit_arrival.Reference(None, (0.0, 0.0, 0.0), form_id=0x0E000801)
        floor_box.interior = True
        floor_box.cell = holding_cell
        floor_box.disabled = True
        angles = []
        floor_box.SetAngle = lambda ax, ay, az: angles.append((ax, ay, az))
        floor_box.angles = angles
        fix1_glob = SimpleNamespace(v=fix1_only, GetValue=lambda: fix1_glob.v, SetValue=lambda val: setattr(fix1_glob, "v", val))
        base_get_form = env.ns["Game"].GetFormFromFile

        def get_form(fid, plg):
            if (fid, plg) == (0x000801, "FO4SFExitFloor.esm"):
                return floor_box
            if (fid, plg) == (0x000802, "FO4SFExitFloor.esm"):
                return fix1_glob
            return base_get_form(fid, plg)

        env.ns["Game"].GetFormFromFile = get_form
        env.floor_box = floor_box
        env.fix1_glob = fix1_glob
        return env

    def test_first_exit_enables_hilltop_floor_plays_rise_without_shaft_drop_then_disables_and_later_ascent_stays_behind_black(self):
        env = self._build_env(fix1_only=0.0)
        ns, player, box = env.ns, env.player, env.floor_box
        self.assertFalse(ns["IsFix1OnlyPortTest"]())

        # 1) First exit ride up: floor box enabled & positioned under standing player, StateB_Play runs at PAD[2], then box disables on Done!
        self.assertTrue(ns["StartPairedLiftRide"](player, False))
        self.assertFalse(ns["laterSurfaceAscent"])
        env.now[0] += 9.8
        player.pos = (-77.742, -3.958, -1.751 + 21.6)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)
        env.now[0] += 0.3
        ns["FinishSurface"](player)

        self.assertFalse(box.IsDisabled())
        self.assertIs(box.GetWorldSpace(), env.surface_world)
        self.assertAlmostEqual(box.pos[0], PAD[0] + BOX_DX, places=3)
        self.assertAlmostEqual(box.pos[1], PAD[1] + BOX_DY, places=3)
        self.assertAlmostEqual(box.pos[2], PAD[2] + BOX_DZ, places=3)
        self.assertAlmostEqual(box.angles[-1][2], 31.2493, places=3)
        self.assertAlmostEqual(player.pos[2], PAD[2], places=4)
        self.assertTrue(ns["surfaceCogRising"])
        self.assertEqual(env.surface_cog.plays, ["StateB_Play"])

        # Complete first-exit rise -> marks firstExitSurfaceRiseDone and disables floor box so shaft opens for descent!
        env.now[0] += 12.0
        ns["AnimEvent"](env.surface_cog, "Done")
        ns["CheckLanding"](player)
        self.assertTrue(ns["firstExitSurfaceRiseDone"])
        self.assertTrue(box.IsDisabled())
        self.assertTrue(any("surface_cog floor_box disabled why=" in t for t in env.traces), env.traces)
        env.now[0] += 0.3
        ns["CheckLanding"](player)
        self.assertEqual(env.cur_stage[0], 200)

        # 2) Ride down: DisableHilltopFloorBox("before_ride_down") keeps box disabled, Play01 lowers cog to state B
        box.Enable(False)  # Deliberately re-enable to prove StartPairedLiftRide(down) disables it before Play01!
        self.assertFalse(box.IsDisabled())
        self.assertTrue(ns["StartPairedLiftRide"](player, True))
        self.assertTrue(box.IsDisabled())
        self.assertTrue(any("surface_cog floor_box disabled why=before_ride_down" in t for t in env.traces), env.traces)
        env.now[0] += 18.6
        player.pos = (PAD[0], PAD[1], 25.0)
        ns["AnimEvent"](env.surface_cog, "Done")
        ns["CheckPairedLiftRide"](player)
        ns["CheckPairedLiftRide"](player)
        env.now[0] += 23.8
        player.pos = (-77.742, -3.958, -1.751 + 0.2)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)

        # 3) Later ascent (D-LIFT-19): box placed on arrival, StateA_Idle behind held black (0.5 s + HoldPlainBlackFrame),
        # box disabled at top hold, NO StateB_Play or Play02 re-played!
        env.traces.clear()
        self.assertFalse(ns["ShouldPlayFirstExitSurfaceRise"]())
        self.assertTrue(ns["StartPairedLiftRide"](player, False))
        env.now[0] += 9.8
        player.pos = (-77.742, -3.958, -1.751 + 21.6)
        ns["AnimEvent"](env.interior_lift, "Done")
        ns["CheckPairedLiftRide"](player)
        env.now[0] += 0.2
        ns["FinishSurface"](player)
        self.assertFalse(box.IsDisabled())
        self.assertEqual(env.surface_cog.plays, ["StateB_Play", "Play01", "StateA_Idle"])
        self.assertFalse(ns["surfaceFadeInDone"])
        env.now[0] += 0.55
        ns["CheckPairedLiftRide"](player)
        self.assertTrue(box.IsDisabled())
        self.assertTrue(ns["surfaceFadeInDone"])
        self.assertIn("surface_cog rise skipped reason=later_ascent", env.traces)
        self.assertTrue(any("surface_cog floor_box disabled why=later_ascent" in t for t in env.traces), env.traces)

    def test_fix1_only_port_test_mode_switch_reads_glob_0x802(self):
        env = self._build_env(fix1_only=1.0)
        self.assertTrue(env.ns["IsFix1OnlyPortTest"]())
        env.fix1_glob.SetValue(0.0)
        self.assertFalse(env.ns["IsFix1OnlyPortTest"]())


class Fixes2To5AndReloadHardeningTests(unittest.TestCase):
    def _compile_vault_and_call_button_harness(self):
        psc = PSC.read_text(encoding="utf-8")
        psc = re.sub(
            r"Event ObjectReference\.OnActivate\((.*?)\)\n(.*?)EndEvent",
            r"Function OnActivate(\1)\n\2EndFunction",
            psc,
            flags=re.S,
        )
        psc = re.sub(
            r"Event ObjectReference\.OnItemAdded\((.*?)\)\n(.*?)EndEvent",
            r"Function OnItemAdded(\1)\n\2EndFunction",
            psc,
            flags=re.S,
        )
        funcs = (
            "IsFix1OnlyPortTest",
            "EnsureVaultInteractivesRegistered",
            "RecoverVaultInteractivesOnLoad",
            "ActivateGearDoorConsole",
            "RegisterVaultBatonFilter",
            "ResolveVaultBatonBase",
            "HandleMQ102BatonTake",
            "DrawEquippedBatonAfterPickup",
            "RequestPreDefrostInPodAutosave",
            "RecoverInPodDefrostOnLoad",
            "EnsureSurfaceCallButton",
            "HandleSurfaceCallButtonActivate",
            "OnActivate",
            "OnItemAdded",
        )
        vars_csv = (
            "consoleRegistered, consoleWatchedRef, portConsoleRegistered, portConsoleWatchedRef, consoleOpening, "
            "cogDoorRegistered, cogDoorWatchedRef, pipboyRegistered, pipboyEquipWatchRegistered, pipboyPickedUp, itemWatchRegistered, "
            "pistolPickedLogged, ammoPickedLogged, podPreDefrostAutosaved, podExitStarted, podExitDone, podFellBack, "
            "podExitPhase, podOpenStartedAt, podStepOutStartedAt, podAnimOpened, podDoorDone, podAnimRef, "
            "mapSetupRunning, batonFilterRegistered, playerHasEquippedBaton, vatsUnlockedByBaton, "
            "surfaceCallButtonRef, surfaceCallButtonReg, leftArrivalPad, returnLiftArmed, returnAsked, "
            "liftPairActive, liftPairTransferPending, surfaceCogWaiting3D, surfaceCogRising, landingAwaitingFadeIn, "
            "lastLiftRefusalReason"
        )
        return compile(exit_arrival.translated_functions(psc, funcs, vars_csv), str(PSC), "exec")

    def _base_state_defaults(self):
        return dict(
            consoleRegistered=False,
            consoleWatchedRef=None,
            portConsoleRegistered=False,
            portConsoleWatchedRef=None,
            consoleOpening=False,
            cogDoorRegistered=False,
            cogDoorWatchedRef=None,
            pipboyRegistered=False,
            pipboyEquipWatchRegistered=False,
            pipboyPickedUp=False,
            PipboyCorpseRef=None,
            PipboyWristArmor=None,
            cogDoorWatchedRef_init=None,
            itemWatchRegistered=False,
            pistolPickedLogged=False,
            ammoPickedLogged=False,
            podPreDefrostAutosaved=False,
            podExitStarted=False,
            podExitDone=False,
            podFellBack=False,
            podExitPhase=0,
            podOpenStartedAt=0.0,
            podStepOutStartedAt=0.0,
            podAnimOpened=False,
            podDoorDone=False,
            podAnimRef=None,
            podHoldLayer=object(),
            mapSetupRunning=False,
            batonFilterRegistered=False,
            playerHasEquippedBaton=False,
            vatsUnlockedByBaton=False,
            surfaceCallButtonRef=None,
            surfaceCallButtonReg=False,
            leftArrivalPad=False,
            returnLiftArmed=False,
            returnAsked=False,
            liftPairActive=False,
            liftPairTransferPending=False,
            surfaceCogWaiting3D=False,
            surfaceCogRising=False,
            landingAwaitingFadeIn=False,
            lastLiftRefusalReason="",
            GameModeGlobal=None,
        )

    def test_fix2_gear_door_blocks_open_prompt_reapplies_on_reload_and_emits_zero_v4_toast(self):
        code = self._compile_vault_and_call_button_harness()
        logs, notifs, block_calls, regs = [], [], [], []
        cur_stage = [20]
        fix1_glob = SimpleNamespace(GetValue=lambda: 0.0)
        cog_door = SimpleNamespace(
            open_state=3,
            GetFormID=lambda: 0x0200126D,
            GetPositionX=lambda: -51.1, GetPositionY=lambda: 0.0, GetPositionZ=lambda: 0.0,
            GetOpenState=lambda: cog_door.open_state,
            SetOpen=lambda flag: setattr(cog_door, "open_state", 1 if flag else 3),
            BlockActivation=lambda b, hide=False: block_calls.append((b, hide)),
        )
        console_ref = SimpleNamespace(GetFormID=lambda: 0x0A000819, GetPositionX=lambda: -54.36, GetPositionY=lambda: -1.81, GetPositionZ=lambda: 1.75)
        pip_ref = SimpleNamespace(GetFormID=lambda: 0x0A00080F, GetPositionX=lambda: -55.05, GetPositionY=lambda: -0.92, GetPositionZ=lambda: 0.78)
        player = SimpleNamespace(IsDead=lambda: False, IsInInterior=lambda: True)

        def get_form(fid, plg):
            if (fid, plg) == (0x000802, "FO4SFExitFloor.esm"):
                return fix1_glob
            if (fid, plg) == (0x126D, "FO4Port.esm"):
                return cog_door
            return None

        ns = self._base_state_defaults()
        ns.update(
            _PStr=exit_arrival._PStr,
            Trace=lambda m: logs.append(str(m)),
            Debug=SimpleNamespace(Notification=lambda m: notifs.append(str(m))),
            Game=SimpleNamespace(GetPlayer=lambda: player, GetFormFromFile=get_form),
            Utility=SimpleNamespace(Wait=lambda *_: None, GetCurrentRealTime=lambda: 0.0),
            RegisterForRemoteEvent=lambda ref, ev: regs.append((ref, ev)),
            UnregisterForRemoteEvent=lambda *_: None,
            AddInventoryEventFilter=lambda *_: None,
            GetStage=lambda: cur_stage[0],
            AdvanceTo=lambda st, _by="": cur_stage.__setitem__(0, st),
            SyncPipboyOwnedWornState=lambda *_: True,
            HandlePipboyPickup=lambda *_: None,
            PipboyCorpseRef=pip_ref,
            GearDoorConsoleRef=console_ref,
            ConsoleRefId=0,
            CogDoorId=0x126D,
            VaultPlugin="FO4Port.esm",
            VaultPistolBase=object(),
            VaultPistolId=0x822,
            PipboyAcquiredGlobal=SimpleNamespace(GetValue=lambda: 1.0),
            TestModeGlobal=None,
            NoPipboyMsg=SimpleNamespace(Show=lambda: 0),
            ReturnMessage=None,
            ActiveLiftPairId="fo4.vault111_exit",
        )
        exec(code, ns)

        # Fresh registration blocks activation with abHideActivationText=True
        ns["EnsureVaultInteractivesRegistered"]()
        self.assertIn((True, True), block_calls)

        # FL-02 reload before stage 30 re-applies BlockActivation(True, True)
        block_calls.clear()
        ns["RecoverVaultInteractivesOnLoad"](player, 20)
        self.assertIn((True, True), block_calls)

        # Fix-1-only port-test mode keeps legacy BlockActivation(True, False) so Fix 2 is isolated
        fix1_only_blocks = []
        cog_door.BlockActivation = lambda b, hide=False: fix1_only_blocks.append((b, hide))
        fix1_glob.GetValue = lambda: 1.0
        ns["RecoverVaultInteractivesOnLoad"](player, 20)
        self.assertEqual(fix1_only_blocks, [(True, False)])
        fix1_glob.GetValue = lambda: 0.0
        cog_door.BlockActivation = lambda b, hide=False: block_calls.append((b, hide))

        # Console open -> stage 30 -> unblocks door activation and shows ZERO V4 toast notifications
        block_calls.clear()
        ns["OnActivate"](console_ref, player)
        self.assertEqual(cur_stage[0], 30)
        self.assertIn((False, False), block_calls)
        # pip-exit lane, 13 Dec 2026: the console's two screen lines are shown as marked stand-in messages (STAND-INS
        # S-46) until the Pip-Boy plugin can show them on the glass; the retired V4 toast stays gone.
        self.assertEqual(notifs, ["VAULT DOOR REMOTE ACCESS", "READY"])
        self.assertEqual(logs.count("catwalk hint shown"), 1)

    def test_fix3_baton_pickup_auto_equips_favorites_slot2_draws_once_when_unarmed_and_preserves_armed_weapon(self):
        code = self._compile_vault_and_call_button_harness()
        logs, filters, timers, favs, draws, equips = [], [], [], [], [], []
        baton_base = object()
        pistol_base = object()
        fix1_glob = SimpleNamespace(GetValue=lambda: 0.0)
        equipped_weapon = [None]

        player = SimpleNamespace(
            IsDead=lambda: False,
            Is3DLoaded=lambda: True,
            GetEquippedWeapon=lambda idx=0: equipped_weapon[0],
            IsEquipped=lambda item: equipped_weapon[0] is item,
            EquipItem=lambda item, prev=False, sil=False: (equips.append((item, prev, sil)), equipped_weapon.__setitem__(0, item)),
            MarkItemAsFavorite=lambda item, slot=-1: favs.append((item, slot)),
            DrawWeapon=lambda: draws.append("draw"),
        )

        def get_form(fid, plg):
            if (fid, plg) == (0x000802, "FO4SFExitFloor.esm"):
                return fix1_glob
            if (fid, plg) == (0x00089A, "FO4SFCoreValues.esm"):
                return baton_base
            return None

        ns = self._base_state_defaults()
        ns.update(
            _PStr=exit_arrival._PStr,
            Trace=lambda m: logs.append(str(m)),
            Game=SimpleNamespace(GetPlayer=lambda: player, GetFormFromFile=get_form),
            RegisterForRemoteEvent=lambda *_: None,
            AddInventoryEventFilter=lambda f: filters.append(f),
            StartTimer=lambda s, tid: timers.append((s, tid)),
            GetStage=lambda: 20,
            VaultPistolBase=pistol_base,
            VaultAmmoBase=None,
        )
        exec(code, ns)

        ns["RegisterVaultBatonFilter"](player)
        self.assertEqual(filters, [baton_base])

        # 1) First baton pickup while unarmed -> EquipItem + MarkItemAsFavorite(..., 2) + Timer 10 -> DrawWeapon()
        ns["OnItemAdded"](player, baton_base, 1, None, None, 0)
        self.assertEqual(equips, [(baton_base, False, False)])
        self.assertEqual(favs, [(baton_base, 2)])
        self.assertEqual(timers, [(0.5, 10)])
        self.assertTrue(ns["playerHasEquippedBaton"])
        self.assertTrue(ns["vatsUnlockedByBaton"])
        ns["DrawEquippedBatonAfterPickup"](player)
        self.assertEqual(draws, ["draw"])

        # 2) Second baton pickup -> does not re-equip or re-timer
        ns["OnItemAdded"](player, baton_base, 1, None, None, 0)
        self.assertEqual(len(equips), 1)
        self.assertEqual(len(timers), 1)

        # 3) Fresh player already holding 10mm pistol -> baton marks favorite slot 2 + unlocks VATS without overwriting weapon
        ns["playerHasEquippedBaton"] = False
        ns["vatsUnlockedByBaton"] = False
        equipped_weapon[0] = pistol_base
        equips.clear()
        favs.clear()
        timers.clear()
        ns["OnItemAdded"](player, baton_base, 1, None, None, 0)
        self.assertEqual(equips, [])
        self.assertEqual(favs, [(baton_base, 2)])
        self.assertEqual(timers, [])
        self.assertTrue(ns["playerHasEquippedBaton"])
        self.assertTrue(ns["vatsUnlockedByBaton"])

    def test_fix4_pre_defrost_autosave_respects_map_setup_and_recovers_defrost_after_reload_and_relaunch(self):
        code = self._compile_vault_and_call_button_harness()
        logs, chargen_calls, autosaves, holds, timers, cancels, anim_regs, pod_plays = [], [], [], [], [], [], [], []
        now = [250.0]
        fix1_glob = SimpleNamespace(GetValue=lambda: 0.0)
        pod_ref = SimpleNamespace(
            Is3DLoaded=lambda: True,
            PlayAnimation=lambda ev: (pod_plays.append(ev), True)[1],
        )
        static_pod = SimpleNamespace(disabled=False, IsDisabled=lambda: static_pod.disabled, DisableNoWait=lambda: setattr(static_pod, "disabled", True))
        player = SimpleNamespace(IsDead=lambda: False, Is3DLoaded=lambda: True)

        def get_form(fid, plg):
            if (fid, plg) == (0x000802, "FO4SFExitFloor.esm"):
                return fix1_glob
            if (fid, plg) == (0x000801, "FO4SFVaultPod.esm"):
                return pod_ref
            if (fid, plg) == (0x001617, "FO4Port.esm"):
                return static_pod
            return None

        ns = self._base_state_defaults()
        ns.update(
            _PStr=exit_arrival._PStr,
            Trace=lambda m: logs.append(str(m)),
            Game=SimpleNamespace(
                GetPlayer=lambda: player,
                GetFormFromFile=get_form,
                SetInChargen=lambda a, b, c: chargen_calls.append((a, b, c)),
                RequestAutoSave=lambda: autosaves.append(tuple(chargen_calls[-1]) if chargen_calls else None),
            ),
            Utility=SimpleNamespace(GetCurrentRealTime=lambda: now[0]),
            EnsureLoadHookRegistered=lambda *_: None,
            HoldInPod=lambda p: holds.append(p),
            ReleasePodHold=lambda: None,
            PodFallback=lambda *_: None,
            PodAnimReady=lambda: True,
            StandsInVault=lambda _p: True,
            CancelTimer=lambda tid: cancels.append(tid),
            StartTimer=lambda s, tid: timers.append((s, tid)),
            RegisterForAnimationEvent=lambda r, ev: anim_regs.append((r, ev)),
            UnregisterForAnimationEvent=lambda *_: None,
            GetStage=lambda: 10,
            PodAnimPlugin="FO4SFVaultPod.esm",
            PodAnimRefId=0x000801,
            PodStaticRefPlugin="FO4Port.esm",
            PodStaticRefId=0x001617,
            PodOpenEvent="Play01",
        )
        exec(code, ns)

        # FL-05: while mapSetupRunning is True, RequestPreDefrostInPodAutosave returns without calling RequestAutoSave
        ns["mapSetupRunning"] = True
        ns["RequestPreDefrostInPodAutosave"](player)
        self.assertEqual(autosaves, [])
        self.assertFalse(ns["podPreDefrostAutosaved"])

        # Once mapSetupRunning is False, lifts SetInChargen(False, False, False), saves, and restores SetInChargen(True, True, False)!
        ns["mapSetupRunning"] = False
        ns["RequestPreDefrostInPodAutosave"](player)
        self.assertEqual(autosaves, [(False, False, False)])
        self.assertEqual(chargen_calls[-1], (True, True, False))
        self.assertTrue(ns["podPreDefrostAutosaved"])
        self.assertIn("pod_start_save_written=true stage=10 mapSetupRunning=False", logs)

        # FL-02 quit -> relaunch -> load mid-defrost: GetCurrentRealTime() drops from 250.0 to 12.0!
        # RecoverInPodDefrostOnLoad resets podOpenStartedAt to 12.0, replays Play01, re-registers Done, and starts Timer 8 (0.1 s).
        ns["podExitStarted"] = True
        ns["podExitDone"] = False
        ns["podDoorDone"] = False
        ns["podExitPhase"] = 1
        ns["podOpenStartedAt"] = 250.0
        ns["podHoldLayer"] = None
        now[0] = 12.0
        ns["RecoverInPodDefrostOnLoad"](player)
        self.assertEqual(ns["podOpenStartedAt"], 12.0)
        self.assertEqual(ns["podStepOutStartedAt"], 12.0)
        self.assertTrue(static_pod.disabled)
        self.assertEqual(holds, [player])
        self.assertEqual(pod_plays, ["Play01"])
        self.assertIn((0.1, 8), timers)
        self.assertIn((pod_ref, "Done"), anim_regs)
        self.assertIn("pod_open reload_replay=Play01 ok=True", logs)

    def test_fix5_surface_call_button_resolves_checks_world_and_distance_raises_lowered_cog_and_starts_descent(self):
        code = self._compile_vault_and_call_button_harness()
        logs, regs, sent_top, disabled_box, rides, pad_puts = [], [], [], [], [], []
        fix1_glob = SimpleNamespace(GetValue=lambda: 0.0)
        host_world = object()
        other_world = object()
        btn_base = object()
        btn_ref = exit_arrival.Reference(host_world, (-2459.9692, -1396.0358, 128.6167), form_id=0x0401247C)
        cog_plays = []
        cog_ref = exit_arrival.Reference(host_world, PAD, form_id=0x0401247A)
        cog_ref.PlayAnimation = lambda clip: (cog_plays.append(clip), True)[1]
        player = exit_arrival.Reference(host_world, (-2460.5, -1396.5, 128.11), form_id=0x14)
        cog_state = ["B"]
        prompt_choice = [0]

        def get_form(fid, plg):
            if (fid, plg) == (0x000802, "FO4SFExitFloor.esm"):
                return fix1_glob
            if (fid, plg) == (0x01247C, "FO4TerrainCore.esm"):
                return btn_ref
            if (fid, plg) == (0x0A2D6C, "FO4TerrainCore.esm"):
                return btn_base
            return None

        ns = self._base_state_defaults()
        ns.update(
            _PStr=exit_arrival._PStr,
            Trace=lambda m: logs.append(str(m)),
            Game=SimpleNamespace(
                GetPlayer=lambda: player,
                GetFormFromFile=get_form,
                FindClosestReferenceOfType=lambda *_: btn_ref,
            ),
            Utility=SimpleNamespace(Wait=lambda *_: None),
            RegisterForRemoteEvent=lambda r, ev: regs.append((r, ev)),
            UnregisterForRemoteEvent=lambda *_: None,
            ResolveHostWorld=lambda: host_world,
            EnsureSurfaceLiftCog=lambda _p: cog_ref,
            GetPairCogState=lambda _id: cog_state[0],
            SendSurfaceCogToTop=lambda c, t, by: (sent_top.append((c, t, by)), cog_state.__setitem__(0, "A")),
            DisableHilltopFloorBox=lambda why: disabled_box.append(why),
            ShowPausedExitLiftMenu=lambda *_: prompt_choice[0],
            PutPlayerOnArrivalPad=lambda p, why: (pad_puts.append(why), setattr(p, "pos", PAD)),
            StartPairedLiftRide=lambda p, desc: (rides.append(desc), True)[1],
            ArrivalX=-1267.781,
            ArrivalY=1293.075,
            ArrivalZ=128.11,
            ArrivalHeading=180.0,
            CorePlugin="FO4TerrainCore.esm",
            MergeOffsetX=-1200.0,
            MergeOffsetY=-2700.0,
            ActiveLiftPairId="fo4.vault111_exit",
            ReturnMessage=None,
        )
        exec(code, ns)

        self.assertIs(ns["EnsureSurfaceCallButton"](player), btn_ref)
        self.assertEqual(regs, [(btn_ref, "OnActivate")])

        # B3 guard 1: wrong worldspace ignored
        player.world = other_world
        ns["OnActivate"](btn_ref, player)
        self.assertEqual(rides, [])

        # B3 guard 2: > 8.0 m away ignored
        player.world = host_world
        player.pos = (-2495.0, -1396.5, 128.11)
        ns["OnActivate"](btn_ref, player)
        self.assertEqual(rides, [])
        self.assertIn("lift_pair call_button ignored reason=too_far", logs)

        # Valid press beside control pod with lowered cog ("B"): raises cog via StateA_Idle, disables floor box,
        # moves player onto pad, and starts descent!
        ns["surfaceCogStates"] = ["B"]
        player.pos = (-2460.5, -1396.5, 128.11)
        ns["OnActivate"](btn_ref, player)
        self.assertEqual(cog_plays, ["StateA_Idle"])
        self.assertEqual(ns["surfaceCogStates"], ["A"])
        self.assertEqual(disabled_box, ["call_button"])
        self.assertAlmostEqual(player.pos[0], -1267.781 - 1200.0, places=3)
        self.assertAlmostEqual(player.pos[2], 128.11, places=3)
        self.assertEqual(rides, [True])


if __name__ == "__main__":
    unittest.main()
