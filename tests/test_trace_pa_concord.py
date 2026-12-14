"""13 Dec trace build, lane "pa-concord": the museum-roof power armor, leaving the suit, the roof steps of the
Concord mission, the roof minigun and the way up when no story mission runs.

Pure stdlib. The Papyrus functions under test are the real ones: they are translated to Python by the mission tests'
own translator (tests/test_r11_cell_independent_quest.py) and run against small fakes. Every class here fails on the
scripts as they stood before this build (commit 87bf95be plus the power armor port as installed) and passes after.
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

PORT_PSC = REPO_ROOT / "scripts" / "powerarmor" / "port" / "FO4SF_PAPortQuest.psc"
MIN00_PSC = REPO_ROOT / "scripts" / "mission" / "FO4SF_Min00Quest.psc"
PROGRAM_CS = REPO_ROOT / "dotnet" / "Mission" / "Program.cs"
PLACES_MD = REPO_ROOT / "docs" / "quests" / "first-missions-places.md"
PARITY_MD = REPO_ROOT / "docs" / "powerarmor" / "PARITY.md"

ROOF = (-1995.73, -1723.10, 97.54)
PORT = "FO4SFPowerArmorPort.esm"
CORE = "FO4SFPowerArmor.esm"
TERRAIN = "FO4TerrainCore.esm"

# Local types the shared translator does not know: declare them as plain variables for the test run.
_EXTRA_TYPES = r"WorldSpace|ScriptObject|ActorValue|Race|InputEnableLayer|Keyword|Perk"


def _port_source() -> str:
    text = PORT_PSC.read_text(encoding="utf-8")
    text = re.sub(rf"^(\s*)(?:{_EXTRA_TYPES})\s+(\w+)\s*=", r"\1var \2 =", text, flags=re.M)
    return text.replace("Var[] ", "var[] ").replace("new Var[", "new var[")


def _state_value(text: str, name: str) -> str:
    m = re.search(rf"^(?:int|float|bool|string)\s+{re.escape(name)}\s*=\s*(.+?)\s*$", text, re.M)
    if not m:
        raise AssertionError(f"script value {name} not found")
    return m.group(1)


class _Form:
    """A base form (an item, a furniture, a static): only its identity and a name matter here."""

    def __init__(self, name):
        self.name = name


class _Ref:
    """A placed thing or the player: position, heading, world, switched on or off, pack, lock, numbers."""

    def __init__(self, name, x=0.0, y=0.0, z=0.0, world="Commonwealth", interior=False, cell="Exterior", base=None):
        self.name, self.x, self.y, self.z = name, float(x), float(y), float(z)
        self.world, self.interior, self.cell, self.base = world, interior, cell, base
        self.heading = 0.0
        self.disabled = False
        self.blocked = None
        self.items: dict = {}
        self.equipped: list = []
        self.values: dict = {}
        self.locked = False
        self.lock_level = 0
        self.weapon_drawn = False
        self.sheathed = 0
        self.race = "human"
        self.placed: list[_Ref] = []
        self.switch_calls: list = []
        self.dead = False

    def IsDead(self):
        return self.dead

    def GetPositionX(self):
        return self.x

    def GetPositionY(self):
        return self.y

    def GetPositionZ(self):
        return self.z

    def GetAngleZ(self):
        return self.heading

    def SetAngle(self, x, _y, z):
        self.pitch = float(x)
        self.heading = float(z)

    def MoveTo(self, target, ox=0.0, oy=0.0, oz=0.0, match_rotation=True, _rotate_offset=False):
        self.x, self.y, self.z = target.x + float(ox), target.y + float(oy), target.z + float(oz)
        self.world, self.interior, self.cell = target.world, target.interior, target.cell
        if match_rotation:
            self.heading = target.heading
            self.pitch = getattr(target, "pitch", 0.0)             # the look up or down comes along too

    def PlaceAtMe(self, base, _count=1, _persist=False, disabled=False, *_rest):
        r = _Ref(f"placed_{getattr(base, 'name', base)}", self.x, self.y, self.z, self.world, self.interior, self.cell, base)
        r.disabled = bool(disabled)
        self.placed.append(r)
        return r

    def IsDisabled(self):
        return self.disabled

    def DisableNoWait(self, _fade=False):
        self.disabled = True

    def EnableNoWait(self, _fade=False):
        self.disabled = False

    def BlockActivation(self, blocked=True, hide=False):
        self.blocked = (bool(blocked), bool(hide))

    def IsInInterior(self):
        return self.interior

    def GetWorldSpace(self):
        return self.world

    def GetParentCell(self):
        return self.cell

    def GetItemCount(self, form):
        return self.items.get(form, 0)

    def AddItem(self, form, count=1, _silent=False):
        self.items[form] = self.items.get(form, 0) + int(count)

    def RemoveItem(self, form, count=1, _silent=False, _other=None):
        self.items[form] = self.items.get(form, 0) - int(count)

    def EquipItem(self, form, *_a):
        self.equipped.append(form)

    def UnequipItem(self, form, *_a):
        if form in self.equipped:
            self.equipped.remove(form)

    def GetEquippedWeapon(self, _index=0):
        return getattr(self, "weapon", None)

    def IsEquipped(self, form):
        return form in self.equipped

    def IsWeaponDrawn(self):
        return self.weapon_drawn

    def SheatheWeapon(self):
        self.weapon_drawn = False
        self.sheathed += 1

    def GetValue(self, av):
        return self.values.get(av, 0.0)

    def SetValue(self, av, val):
        self.values[av] = float(val)

    def GetRace(self):
        return self.race

    def SetRace(self, race):
        self.race = race

    def SwitchToPowerArmor(self, suit):
        self.switch_calls.append(suit)

    def GetSitState(self):
        return 0

    def IsSprinting(self):
        return False

    def GetDistance(self, other):
        return math.dist((self.x, self.y, self.z), (other.x, other.y, other.z))

    def IsLocked(self):
        return self.locked

    def Lock(self, lock=True, *_a):
        self.locked = bool(lock)

    def SetLockLevel(self, level):
        self.lock_level = int(level)


class _Layer:
    def __init__(self, log):
        self.log = log
        self.disabled = None
        self.jumping = True
        self.deleted = False

    def DisablePlayerControls(self, *args):
        self.disabled = tuple(bool(a) for a in args)
        self.log.append(("disable", self.disabled))

    def EnableJumping(self, enable=True):
        self.jumping = bool(enable)

    def Reset(self):
        self.log.append(("reset",))

    def Delete(self):
        self.deleted = True
        self.log.append(("delete",))


class _MissionQuest:
    """Stands for FO4SFMission.esm 0x800 with FO4SF_Min00Quest attached; records the calls made by name."""

    def __init__(self, running=True, script="FO4SF_Min00Quest"):
        self.running, self.script = running, script
        self.calls: list[tuple[str, list]] = []

    def IsRunning(self):
        return self.running

    def CastAs(self, name):
        return self if name == self.script else None

    def CallFunctionNoWait(self, fn, args):
        self.calls.append((fn, list(args)))


_PORT_FUNCTIONS = [
    "FindRoofStatic", "InCommonwealthWorld", "AdoptWorldFrame", "EnsureWorldFrames", "IsWorldFrame",
    "HeldFusionCore", "NotifyMission", "ReleasePress", "CheckPressBackstop", "OnQuestShutdown",
    "HandleFramePress", "FinishPress2",
    "ObjectReference.OnActivate", "EnsureRoofMinigun", "InAnySuit", "HandleMinigunPress",
    "KeepRoofRouteOpenWithoutStory", "UnlockPlaceDoor",
    "ExitSuit", "LeaveFrameBehind", "RequestExit",
    # fix2 (14 Dec): where the frame is left, the frame's own core, the two entry hints
    "StandFrameAtExit", "FrameSlot", "FrameChargeOf", "SetFrameCharge", "UseFrame", "StartEntryHints",
    "TickEntryHints",
    # fix1 (14 Dec): the ways out of the suit, the load decision, the weapon line
    "ServiceExitRequest", "WatchExitGlobal", "HandleFrameItemOff", "LogWeaponState", "NoteEntered",
    "FinishExitAfterLoad", "Actor.OnItemUnequipped", "Actor.OnItemEquipped", "Actor.OnPlayerLoadGame",
    "Step10NativeEnter", "Step30NativeExit", "Step40AddOnlyFallbackEnter", "OnTimer", "Poll",
]
# Enough of the script as it stood before this build to show the enter/exit loop on it.
_OLD_FUNCTIONS = ["Step10NativeEnter", "Step30NativeExit", "Step40AddOnlyFallbackEnter", "OnTimer", "Poll"]

_PORT_STATE = {
    "InSuit", "HudActive", "FallbackMode", "TransitionBusy", "RecordingWorn", "DepletedPenaltyApplied",
    "Done10", "Done20", "Done30", "Done40", "Done50", "OrigRace", "ActiveFrameRef", "SavedWornCount", "LastSit",
    "LastCell", "LastX", "LastY", "LastZ", "LastOxygen", "LastChargeBucket",
    "RoofFrameRef", "RoofFramePlaced", "RoofStaticMisses", "RoofStaticLogged", "PressFrameRef", "PendingEnterFrame",
    "PressPhase", "PressLayer", "PressStartedAt", "ReentryHoldUntil", "MinigunTaken", "MinigunPropRef",
    "ExitRequested", "ExitRequestedAt", "ExitRequestHow", "ExitWaitLogged", "EnteredAt", "LeftSuitByChoice",
    "FrameRefs", "FrameCharges", "LastFrameRef", "HintFallShown", "HintExitShown", "HintExitDue", "HintExitWaited",
}


class _Global:
    """A GlobalVariable record: one number."""

    def __init__(self, value=0.0):
        self.value = float(value)

    def GetValue(self):
        return self.value

    def SetValue(self, v):
        self.value = float(v)


class _Port:
    """FO4SF_PAPortQuest run in Python against a small fake world."""

    def __init__(self, psc_text: str | None = None, functions=None):
        text = psc_text if psc_text is not None else _port_source()
        self.text = text
        self.logs: list[str] = []
        self.notes: list[str] = []
        self.layer_log: list = []
        self.layers: list[_Layer] = []
        self.timers: dict[int, float] = {}
        self.registered: list[tuple] = []
        self.clock = 1000.0
        self.done_stages: set[int] = set()
        self.enter_count = 0
        self.exit_count = 0
        self.mission = _MissionQuest()

        self.player = _Ref("player", ROOF[0] - 4.0, ROOF[1] + 1.0, ROOF[2])
        self.static = _Ref("roof_static", *ROOF)
        self.static.heading = 351.07
        self.static_base = _Form(name="FO4Core_powerarmorfurniture")
        self.world_marker = _Ref("v111_marker", -2400.0, -1300.0, 100.0)
        self.frame_base = _Form(name="FO4SF_PAFrameFurnitureNoCore")
        self.test_frame = _Ref("test_cell_frame", 1.5, -1.5, 0.0, world=None, interior=True, cell="PortCell")
        self.port_core = _Form(name="port_core")
        self.core_core = _Form(name="core_core")
        self.charge_av, self.inpa_av, self.core_inpa_av = "charge_av", "inpa_av", "core_inpa_av"
        self.minigun_prop = _Ref("vertibird_minigun", -2004.72, -1715.40, 102.68)
        self.minigun = _Form(name="FO4_Minigun")
        self.ammo5mm = _Form(name="FO4_Ammo5mm")
        self.museum = "MuseumCell"
        self.room_door = _Ref("preston_door", cell=self.museum, interior=True)
        self.exit_door = _Ref("preston_exit_door", cell=self.museum, interior=True)
        for d in (self.room_door, self.exit_door):
            d.locked, d.lock_level = True, 255
        self.pa_race = "pa_race"
        self.static_ref_resolves = True
        self.closest_finds = True

        def get_form(fid, plugin):
            table = {
                (0x008913, TERRAIN): self.static if self.static_ref_resolves else None,
                (0x00221D, TERRAIN): self.static_base,
                (0x0A775B, TERRAIN): self.world_marker,
                (0x005119, TERRAIN): self.minigun_prop,
                (0x000809, CORE): self.core_core,
                (0x00080A, CORE): self.core_inpa_av,
                (0x000800, "FO4SFMission.esm"): self.mission,
                (0x0008A0, "FO4SFCoreValues.esm"): self.minigun,
                (0x00089F, "FO4SFCoreValues.esm"): self.ammo5mm,
                (0x00E2F4, "FO4Port.esm"): self.museum,
                (0x00EFA9, "FO4Port.esm"): self.room_door,
                (0x00EFAA, "FO4Port.esm"): self.exit_door,
            }
            return table.get((int(fid), plugin))

        self.frame_item = _Form(name="FO4SF_PAFrameArmor")
        self.exit_glob = _Global(0.0)
        self.removed_pieces = 0
        self.debug_traces: list[str] = []

        def own(local_id):
            return {0x801: self.frame_base, 0x80E: self.port_core, 0x802: self.pa_race,
                    0x808: self.frame_item, 0x815: self.exit_glob}.get(int(local_id))

        def remove_pieces(_p):
            self.removed_pieces += 1

        def find_closest(base, x, y, z, radius):
            if not self.closest_finds or base is not self.static_base:
                return None
            if math.dist((x, y, z), (self.static.x, self.static.y, self.static.z)) <= radius:
                return self.static
            return None

        def make_layer():
            layer = _Layer(self.layer_log)
            self.layers.append(layer)
            return layer

        ns = {
            "Game": SimpleNamespace(
                GetPlayer=lambda: self.player, GetFormFromFile=get_form, FindClosestReferenceOfType=find_closest,
                FadeOutGame=lambda *_a: None,
            ),
            "Utility": SimpleNamespace(GetCurrentRealTime=lambda: self.clock, Wait=lambda _s: None),
            "Debug": SimpleNamespace(Notification=lambda m: self.notes.append(str(m)),
                                     Trace=lambda m: self.debug_traces.append(str(m)),
                                     OpenUserLog=lambda _n: True),
            "RegisterPlayerEvents": lambda _p: None,
            "LogName": "FO4SFPAPort",
            "InputEnableLayer": SimpleNamespace(Create=make_layer),
            "Trace": lambda m: self.logs.append(str(m)),
            "Id": lambda f: "none" if f is None else getattr(f, "name", str(f)),
            "Own": own,
            "Ref": lambda local_id: {0x821: self.test_frame}.get(int(local_id)),
            "SfAv": lambda _id: None,
            "GetOwnAv": lambda p, local_id: p.GetValue({0x812: self.charge_av, 0x80F: self.inpa_av}.get(int(local_id), local_id)),
            "SetOwnAv": lambda p, local_id, v: p.SetValue({0x812: self.charge_av, 0x80F: self.inpa_av}.get(int(local_id), local_id), v),
            "ClearDepletedPenalty": lambda _p: None,
            "ApplyNoFallPerk": lambda *_a: None,
            "RemoveAllPaPieces": remove_pieces,
            "RestorePriorOutfit": lambda _p: None,
            "EquipAllPaPieces": lambda *_a: None,
            "SwapOrDepleteCore": lambda *_a: None,
            "ApplyCoreDrain": lambda *_a: None,
            "SyncTracking": lambda _p: None,
            "Reading": lambda *_a: None,
            "KwBool": lambda *_a: "true",
            "EnsureFurnPaKw": lambda *_a: "done",
            "Step20CoreDrainPulse": lambda _p: None,
            "Step50StationCheck": lambda _p: None,
            "HudHandOffEnter": self._hud_enter,
            "HudHandOffExit": self._hud_exit,
            "StartTimer": lambda sec, tid: self.timers.__setitem__(int(tid), float(sec)),
            "CancelTimer": lambda tid: self.timers.pop(int(tid), None),
            "RegisterForRemoteEvent": lambda obj, ev: self.registered.append((obj, str(ev))),
            "GetStageDone": lambda st: int(st) in self.done_stages,
        }
        for name in sorted(_PORT_STATE):
            ns[name] = False
        ns.update({
            "OrigRace": "human", "ActiveFrameRef": None, "SavedWornCount": 0, "LastSit": "", "LastCell": None,
            "LastX": 0.0, "LastY": 0.0, "LastZ": 0.0, "LastOxygen": -1.0, "LastChargeBucket": -1,
            "RoofFrameRef": None, "RoofStaticMisses": 0, "PressFrameRef": None, "PendingEnterFrame": None,
            "PressPhase": 0, "PressLayer": None, "PressStartedAt": 0.0, "ReentryHoldUntil": 0.0,
            "MinigunPropRef": None, "ExitRequestedAt": 0.0, "ExitRequestHow": "", "EnteredAt": 0.0,
            "FrameRefs": None, "FrameCharges": None, "LastFrameRef": None, "HintExitWaited": 0,
            # The fall perk has its own tests (tests/test_fix2_pa.py); here it is not the subject.
            "KeepNoFallPerk": lambda _p: None,
        })
        # Every plain value the script declares (ids, plugin names, seconds, the roof spot) comes from the script.
        for m in re.finditer(r"^(int|float|string)\s+([A-Za-z_]\w*)\s*=\s*(.+?)\s*$", text, re.M):
            kind, name, raw = m.groups()
            if name in _PORT_STATE:
                continue
            ns[name] = raw.strip('"') if kind == "string" else (int(raw, 0) if kind == "int" else float(raw))
        # Only what the script has: a test that needs a missing function fails on its own call, by name.
        wanted = [f for f in (functions or _PORT_FUNCTIONS)
                  if re.search(rf"^(?:\w+\s+)?(?:Function|Event)\s+{re.escape(f)}\s*\(", text, re.M)]
        r11._compile_papyrus(text, wanted, set(_PORT_STATE), ns)
        ns["Math"] = SimpleNamespace(
            sin=lambda d: math.sin(math.radians(d)), cos=lambda d: math.cos(math.radians(d)), Sqrt=math.sqrt)
        self.ns = ns

    def _hud_enter(self, _p, _reason):
        self.enter_count += 1

    def _hud_exit(self, _p, _reason):
        self.exit_count += 1

    def poll(self, n=1):
        for _ in range(n):
            self.ns["Poll"]()
            self.clock += 1.0

    def fire(self, timer_name):
        tid = self.ns[timer_name]
        self.assert_timer(tid)
        del self.timers[tid]
        self.ns["OnTimer"](tid)

    def assert_timer(self, tid):
        if tid not in self.timers:
            raise AssertionError(f"timer {tid} is not running: {self.timers}")

    def press(self, ref):
        self.ns["ObjectReference_OnActivate"](ref, self.player)

    @property
    def frame(self):
        return self.ns["RoofFrameRef"]

    @property
    def charge(self):
        return self.player.GetValue(self.charge_av)


def _roof_ready(with_core=True) -> _Port:
    h = _Port()
    if with_core:
        h.player.items[h.core_core] = 1
    h.poll()
    return h


class RoofFramePlacement(unittest.TestCase):
    """Step 1: the roof armor is a frame the player can press, in every mode (DIFFERENCES 3.1, card 01)."""

    def test_roof_spot_matches_the_places_note(self):
        text = PORT_PSC.read_text(encoding="utf-8")
        row = next(ln for ln in PLACES_MD.read_text(encoding="utf-8").splitlines() if "0x008913" in ln and "merged" in ln)
        merged = re.search(r"merged \*\*`\(([-\d.]+), ([-\d.]+), ([-\d.]+)\)`", row)
        self.assertIsNotNone(merged, row)
        for name, want in zip(("ROOF_X", "ROOF_Y", "ROOF_Z"), merged.groups()):
            self.assertAlmostEqual(float(_state_value(text, name)), float(want), places=2)
        self.assertEqual(int(_state_value(text, "RoofStaticRefId"), 16), 0x008913)

    def test_frame_stands_on_the_scenery_armor_and_the_scenery_is_hidden(self):
        h = _roof_ready()
        self.assertIsNotNone(h.frame)
        self.assertIs(h.frame.base, h.frame_base)
        self.assertLess(math.dist((h.frame.x, h.frame.y, h.frame.z), ROOF), 2.0)
        self.assertAlmostEqual(h.frame.heading, 351.07, places=2)
        self.assertFalse(h.frame.disabled)
        self.assertTrue(h.static.disabled)
        self.assertEqual(h.frame.blocked, (True, False))          # our handler owns the press; the prompt stays
        self.assertIn((h.frame, "OnActivate"), h.registered)

    def test_placed_once_and_the_scenery_stays_hidden(self):
        h = _roof_ready()
        first = h.frame
        h.static.disabled = False                                 # a cell reload brought the scenery back
        h.poll(5)
        self.assertIs(h.frame, first)
        self.assertEqual(len(h.player.placed), 1)
        self.assertTrue(h.static.disabled)

    def test_nothing_is_placed_far_from_the_roof_or_indoors(self):
        h = _Port()
        h.player.x -= 500.0
        h.poll(3)
        self.assertIsNone(h.frame)
        h2 = _Port()
        h2.player.interior = True
        h2.poll(3)
        self.assertIsNone(h2.frame)
        self.assertFalse(h2.static.disabled)

    def test_scenery_found_by_its_base_when_its_own_reference_does_not_resolve(self):
        h = _Port()
        h.static_ref_resolves = False
        h.poll()
        self.assertIsNotNone(h.frame)
        self.assertTrue(h.static.disabled)

    def test_placed_by_the_written_spot_when_the_scenery_is_never_found(self):
        h = _Port()
        h.static_ref_resolves = False
        h.closest_finds = False
        h.poll(4)
        self.assertIsNone(h.frame)                                # waits a few checks first
        h.poll(2)
        self.assertIsNotNone(h.frame)
        self.assertLess(math.dist((h.frame.x, h.frame.y, h.frame.z), ROOF), 0.01)
        self.assertAlmostEqual(h.frame.heading, 351.07, places=2)

    def test_never_by_the_written_spot_in_another_world(self):
        h = _Port()
        h.static_ref_resolves = False
        h.closest_finds = False
        h.player.world = "SomeOtherPlanet"
        h.poll(10)
        self.assertIsNone(h.frame)

    def test_works_without_the_mission(self):
        # D-WORLD-21: survival and Warfare run no story missions. Nothing here may read a mission stage.
        for running in (False, True):
            h = _Port()
            h.mission.running = running
            h.player.items[h.core_core] = 1
            h.poll()
            h.press(h.frame)
            h.fire("TIMER_PRESS1")
            h.press(h.frame)
            h.fire("TIMER_PRESS2")
            self.assertTrue(h.ns["InSuit"], f"mission running={running}")
        body = r11._extract_fn(_port_source(), "EnsureWorldFrames")[1] + r11._extract_fn(_port_source(), "HandleFramePress")[1]
        for banned in ("GetStage", "IsRunning", "GetStageDone", "MissionQuestId"):
            self.assertNotIn(banned, body)
        self.assertNotRegex(PORT_PSC.read_text(encoding="utf-8"), r"\bas\s+FO4SF_Min00Quest\b")


class RoofFrameTwoPresses(unittest.TestCase):
    """Step 1: Fallout 4's order on the roof armor (13 Dec run n=2271-2312)."""

    def test_press_1_takes_one_core_puts_the_weapon_away_and_locks_all_but_looking(self):
        h = _roof_ready(with_core=False)
        h.player.items[h.core_core] = 2
        h.player.weapon_drawn = True
        h.press(h.frame)
        self.assertEqual(h.player.items[h.core_core], 1)
        self.assertEqual(h.charge, 100.0)
        self.assertEqual(h.player.sheathed, 1)
        # movement, fighting, camera switch, looking, sneaking, menu, activate, journal tabs, VATS, favorites, running
        self.assertEqual(h.layers[0].disabled, (True, True, True, False, False, True, True, False, True, True, False))
        self.assertFalse(h.layers[0].jumping)
        self.assertAlmostEqual(h.timers[h.ns["TIMER_PRESS1"]], 3.4)
        self.assertAlmostEqual(h.timers[h.ns["TIMER_PRESS1_SAFETY"]], 16.0)
        self.assertFalse(h.ns["InSuit"])
        self.assertEqual([c[0] for c in h.mission.calls], ["OnPowerArmorCoreInserted"])

    def test_the_port_core_is_taken_first_and_either_core_will_do(self):
        h = _roof_ready(with_core=False)
        h.player.items[h.port_core] = 1
        h.player.items[h.core_core] = 1
        h.press(h.frame)
        self.assertEqual((h.player.items[h.port_core], h.player.items[h.core_core]), (0, 1))

    def test_press_1_is_freed_after_3_4_s_and_the_safety_timer_also_frees(self):
        h = _roof_ready()
        h.press(h.frame)
        h.fire("TIMER_PRESS1")
        self.assertEqual(h.ns["PressPhase"], 0)
        self.assertTrue(h.layers[0].deleted)
        self.assertNotIn(h.ns["TIMER_PRESS1_SAFETY"], h.timers)
        h2 = _roof_ready()
        h2.press(h2.frame)
        del h2.timers[h2.ns["TIMER_PRESS1"]]                      # the 3.4 s timer is lost
        h2.fire("TIMER_PRESS1_SAFETY")
        self.assertEqual(h2.ns["PressPhase"], 0)
        self.assertTrue(h2.layers[0].deleted)

    def test_a_second_event_during_press_1_is_not_a_second_core(self):
        h = _roof_ready(with_core=False)
        h.player.items[h.core_core] = 3
        h.press(h.frame)
        h.press(h.frame)                                          # Fallout 4's item event fires twice
        self.assertEqual(h.player.items[h.core_core], 2)
        self.assertEqual(len(h.layers), 1)
        self.assertFalse(h.ns["InSuit"])

    def test_press_2_locks_moving_camera_and_menus_for_7_1_s_then_the_suit(self):
        h = _roof_ready()
        h.press(h.frame)
        h.fire("TIMER_PRESS1")
        h.press(h.frame)
        self.assertEqual(h.layers[1].disabled, (True, False, True, False, False, True, False, False, False, False, False))
        self.assertAlmostEqual(h.timers[h.ns["TIMER_PRESS2"]], 7.1)
        self.assertFalse(h.ns["InSuit"])
        # Fallout 4 sets the stage at the press, not at the end of the climb (n=2278-2279).
        self.assertEqual([c[0] for c in h.mission.calls], ["OnPowerArmorCoreInserted", "OnPowerArmorEntering"])
        h.fire("TIMER_PRESS2")
        self.assertTrue(h.ns["InSuit"])
        self.assertTrue(h.ns["FallbackMode"])
        self.assertIs(h.ns["ActiveFrameRef"], h.frame)
        self.assertTrue(h.frame.disabled)                         # the frame is on the player now
        self.assertTrue(h.layers[1].deleted)
        self.assertEqual(h.player.items[h.core_core], 0)          # no second core taken on entry
        self.assertEqual(h.mission.calls[-1][0], "OnPowerArmorEntered")

    def test_no_core_anywhere_is_refused_with_a_line_and_no_lock(self):
        h = _roof_ready(with_core=False)
        h.press(h.frame)
        self.assertEqual(h.layers, [])
        self.assertEqual(h.timers.get(h.ns["TIMER_PRESS1"]), None)
        self.assertEqual(h.notes, ["The Power Armor needs a Fusion Core."])
        self.assertEqual(h.mission.calls, [])

    def test_a_press_in_another_suit_does_nothing(self):
        h = _roof_ready()
        h.ns["InSuit"] = True
        h.press(h.frame)
        self.assertEqual(h.layers, [])
        self.assertEqual(h.player.items[h.core_core], 1)

    def test_a_load_in_the_middle_of_a_press_frees_the_controls(self):
        text = _port_source()
        body = r11._extract_fn(text, "Actor.OnPlayerLoadGame")[1]
        self.assertIn('ReleasePress("reload")', body)
        self.assertIn("AdoptWorldFrame(RoofFrameRef)", body)
        h = _roof_ready()
        h.press(h.frame)
        h.ns["ReleasePress"]("reload")
        self.assertTrue(h.layers[0].deleted)
        self.assertEqual((h.ns["PressPhase"], h.timers), (0, {}))

    def test_a_press_whose_timers_are_all_lost_is_freed_by_the_1_s_check(self):
        # Second reader, 13 Dec: press 2 had one timer and nothing behind it. A stuck player is the worst outcome.
        for presses in (1, 2):
            h = _roof_ready()
            h.press(h.frame)
            if presses == 2:
                h.fire("TIMER_PRESS1")
                h.press(h.frame)
            h.timers.clear()                                      # every press timer is lost
            h.poll(int(float(_state_value(h.text, "PRESS_BACKSTOP_S"))))
            self.assertNotEqual(h.ns["PressPhase"], 0, "freed too early: the press's own timer comes first")
            h.poll(2)
            self.assertEqual(h.ns["PressPhase"], 0)
            self.assertTrue(h.layers[-1].deleted)
            self.assertFalse(h.ns["InSuit"])
            h.press(h.frame)                                      # and the armor can be pressed again
            self.assertEqual(h.ns["PressPhase"], 2)

    def test_the_backstop_is_longer_than_both_presses_and_the_safety_timer(self):
        text = _port_source()
        backstop = float(_state_value(text, "PRESS_BACKSTOP_S"))
        for name in ("PRESS1_LOCK_S", "PRESS1_SAFETY_S", "PRESS2_LOCK_S"):
            self.assertGreater(backstop, float(_state_value(text, name)) + 1.0)

    def test_a_dead_player_a_clock_that_ran_back_and_a_stopped_quest_free_the_controls(self):
        h = _roof_ready()
        h.press(h.frame)
        h.player.dead = True
        h.poll()
        self.assertEqual(h.ns["PressPhase"], 0)
        self.assertTrue(h.layers[0].deleted)
        h2 = _roof_ready()
        h2.press(h2.frame)
        h2.clock = 5.0                                            # the game was started again: the clock is new
        h2.poll()
        self.assertEqual(h2.ns["PressPhase"], 0)
        h3 = _roof_ready()
        h3.press(h3.frame)
        h3.ns["OnQuestShutdown"]()
        self.assertEqual((h3.ns["PressPhase"], h3.timers.get(h3.ns["TIMER_PRESS1"])), (0, None))
        self.assertTrue(h3.layers[0].deleted)

    def test_a_load_drops_a_re_entry_hold_kept_from_the_last_session(self):
        body = r11._extract_fn(_port_source(), "Actor.OnPlayerLoadGame")[1]
        self.assertRegex(body, r"ReentryHoldUntil\s*=\s*0\.0")

    def test_only_the_player_and_only_our_frames(self):
        h = _roof_ready()
        h.ns["ObjectReference_OnActivate"](h.frame, _Ref("npc"))
        h.ns["ObjectReference_OnActivate"](h.test_frame, h.player)
        self.assertEqual(h.layers, [])


class FrameExit(unittest.TestCase):
    """Step 2: leaving the suit (DIFFERENCES 3.3, card 03). Fallout 4's own order is not in the 13 Dec run."""

    def _in_suit(self) -> _Port:
        h = _roof_ready()
        h.press(h.frame)
        h.fire("TIMER_PRESS1")
        h.press(h.frame)
        h.fire("TIMER_PRESS2")
        self.assertTrue(h.ns["InSuit"])
        return h

    def test_frame_is_left_a_step_from_the_player_never_on_the_player(self):
        # fix2 (14 Dec): the frame is stood in FRONT of the player (the player at its back, Fallout 4's picture);
        # the 13 Dec build stood it behind. Which side, and the distance, are checked in tests/test_fix2_pa.py.
        for heading in (0.0, 90.0, 200.0, 351.0):
            h = self._in_suit()
            h.player.x, h.player.y, h.player.heading = -2050.0, -1650.0, heading
            self.assertTrue(h.ns["RequestExit"]("test"))
            self.assertFalse(h.ns["InSuit"])
            f = h.frame
            self.assertFalse(f.disabled)
            off = (f.x - h.player.x, f.y - h.player.y)
            self.assertGreaterEqual(math.hypot(*off), 1.0)
            self.assertAlmostEqual(math.hypot(*off), float(_state_value(h.text, "EXIT_FRAME_AHEAD")), places=3)
            self.assertAlmostEqual(f.heading, heading)

    def test_presses_are_ignored_for_2_s_after_leaving_then_one_press_enters(self):
        h = self._in_suit()
        h.ns["RequestExit"]("test")
        self.assertAlmostEqual(h.ns["ReentryHoldUntil"] - h.clock, 2.0)
        h.clock += 1.9
        h.press(h.frame)
        self.assertEqual(h.ns["PressPhase"], 0)
        self.assertNotIn(h.ns["TIMER_PRESS2"], h.timers)
        h.clock += 0.2
        h.press(h.frame)                                          # the core is still in the frame: press 2 at once
        self.assertEqual(h.ns["PressPhase"], 2)
        h.fire("TIMER_PRESS2")
        self.assertTrue(h.ns["InSuit"])
        self.assertEqual(h.player.items[h.core_core], 0)

    def test_exit_does_nothing_when_not_in_the_suit_or_mid_press(self):
        h = _roof_ready()
        self.assertFalse(h.ns["RequestExit"]("test"))
        self.assertEqual(h.exit_count, 0)
        h.press(h.frame)
        self.assertFalse(h.ns["RequestExit"]("test"))
        self.assertEqual(h.player.switch_calls, [])

    def test_no_enter_exit_loop_once_both_test_stages_were_ever_set(self):
        # The fault Gemini confirmed in text: the exit step cleared Done10/Done40 and the entry step cleared
        # Done30, while GetStageDone stays true for good, so the 1 s check ran enter, exit, enter ...
        h = _Port()
        h.player.x -= 500.0
        h.player.items[h.port_core] = 0
        h.player.SetValue(h.charge_av, 80.0)
        h.done_stages.update({40})
        h.poll(2)
        self.assertEqual(h.enter_count, 1)
        h.done_stages.add(30)
        h.poll(10)
        self.assertEqual((h.enter_count, h.exit_count), (1, 1))
        self.assertFalse(h.ns["InSuit"])

    def test_the_old_script_does_loop(self):
        # Same check on the lines this build replaces, kept here so the check is known to bite.
        old = _port_source()
        old = old.replace("    ExitSuit(p, \"exit_stage30\")\n", "    InSuit = False\n    HudHandOffExit(p, \"exit_stage30\")\n    Done10 = False\n    Done40 = False\n")
        old = old.replace("    TransitionBusy = false\n    StartTimer(RECORD_WINDOW_S, TIMER_STOP_RECORD)", "    TransitionBusy = false\n    Done30 = false\n    StartTimer(RECORD_WINDOW_S, TIMER_STOP_RECORD)")
        h = _Port(old)
        h.player.x -= 500.0
        h.player.SetValue(h.charge_av, 80.0)
        h.done_stages.update({40})
        h.poll(2)
        h.done_stages.add(30)
        h.poll(10)
        self.assertGreater(h.enter_count, 2)

    def test_no_step_gives_a_test_stage_back(self):
        text = PORT_PSC.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^\s+Done\d0\s*=\s*false", text, re.M | re.I), [])
        self.assertIn("if InSuit || TransitionBusy || PressPhase != 0", r11._extract_fn(_port_source(), "Step10NativeEnter")[1])

    def test_a_caller_that_can_only_run_global_functions_has_an_entry(self):
        text = PORT_PSC.read_text(encoding="utf-8")
        self.assertRegex(text, r"(?m)^Function RequestExitGlobal\(\) Global$")
        self.assertIn('q.RequestExit("held_use_key")', text)


class MissionRoofSteps(unittest.TestCase):
    """Step 3: four steps on four events, and the core counted at the end of Preston's talk (3.2, 3.4)."""

    def _mission(self, core=True):
        mh = r11._build_min00_harness(enable_s4=True, enable_s6_s9=True)
        mh.core = _Form(name="core_0x809")
        mh.port_core = _Form(name="core_0x80E")
        mh.minigun = _Form(name="FO4_Minigun")
        mh.notes = []
        values = {}
        mh.values = values
        base_lookup = mh.ns["LookupOptionalForm"]

        def lookup(fid, plugin):
            table = {
                (0x000809, CORE): mh.core, (0x00080E, PORT): mh.port_core,
                (0x00080F, PORT): "port_inpa", (0x000812, PORT): "port_charge",
                (0x00080A, CORE): "core_inpa", (0x00080B, CORE): "core_charge",
                (0x0008A0, "FO4SFCoreValues.esm"): mh.minigun,
            }
            hit = table.get((int(fid), plugin))
            return hit if hit is not None else base_lookup(fid, plugin)

        mh.ns["LookupOptionalForm"] = lookup
        mh.player.GetValue = lambda av: values.get(av, 0.0)
        mh.ns["Debug"] = SimpleNamespace(Notification=lambda m: mh.notes.append(str(m)), MessageBox=lambda _m: None)
        if core:
            mh.player.AddItem(mh.core, 1)
        return mh

    def test_talk_end_with_a_core_and_a_locked_gate_ends_at_50_gate_line_never_shown(self):
        mh = self._mission(core=True)
        self.assertTrue(mh.ns["AdvanceS6PrestonGroupTalk"]())
        self.assertEqual(mh.stages, [40, 45, 50])
        self.assertEqual(mh.ns["s6FullStage"], 50)
        self.assertNotIn(87, mh.obj_disp)                         # never shown ...
        self.assertIn(87, mh.obj_done)                            # ... but closed
        self.assertIn(90, mh.obj_disp)                            # shown, and ticked at once
        self.assertIn(90, mh.obj_done)
        self.assertIn(95, mh.obj_disp)

    def test_the_port_core_counts_as_a_core_too(self):
        mh = self._mission(core=False)
        mh.player.AddItem(mh.port_core, 1)
        mh.ns["AdvanceS6PrestonGroupTalk"]()
        self.assertEqual(mh.ns["s6FullStage"], 50)

    def test_talk_end_without_a_core_still_asks_for_the_gate(self):
        mh = self._mission(core=False)
        mh.ns["AdvanceS6PrestonGroupTalk"]()
        self.assertEqual(mh.stages, [40])
        self.assertIn(87, mh.obj_disp)

    def test_four_events_tick_four_lines_in_order(self):
        mh = self._mission()
        ns = mh.ns
        ns["Raiders"] = []
        ns["AdvanceS6PrestonGroupTalk"]()
        ns["OnPowerArmorCoreInserted"]("pa_port")
        self.assertEqual(ns["s6FullStage"], 55)
        self.assertIn(95, mh.obj_done)
        self.assertIn(110, mh.obj_disp)
        ns["OnPowerArmorEntering"]("pa_port")
        self.assertEqual(ns["s6FullStage"], 60)
        self.assertIn(110, mh.obj_done)
        self.assertIn(115, mh.obj_disp)
        ns["OnMinigunTaken"]("pa_port")
        self.assertEqual(ns["s6FullStage"], 65)
        self.assertIn(115, mh.obj_done)
        self.assertIn(120, mh.obj_disp)
        mh.player.x, mh.player.y, mh.player.z = -1996.0, -1722.0, 97.5     # on the roof, at the armor
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 65)                   # all dead does not count while still on the roof
        mh.player.x, mh.player.y, mh.player.z = -2016.6, -1704.8, 98.2     # where Fallout 4's "left the roof" fired
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 80)
        self.assertIn(120, mh.obj_done)
        self.assertIn(140, mh.obj_disp)
        self.assertEqual(mh.stages, [40, 45, 50, 60, 65, 80])

    def test_a_living_raider_holds_the_last_step(self):
        mh = self._mission()
        ns = mh.ns
        raider = r11._FakeActor("street_raider", -2050.0, -1650.0, 88.0)
        ns["Raiders"], ns["raiderCleared"] = [raider], [False]
        ns["AdvanceS6PrestonGroupTalk"]()
        for ev in ("OnPowerArmorCoreInserted", "OnPowerArmorEntered", "OnMinigunTaken"):
            ns[ev]("t")
        mh.player.x, mh.player.y, mh.player.z = -2030.0, -1690.0, 88.5
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 65)
        raider.dead = True
        ns["UpdateS7RoofSteps"](mh.player)
        # fix1 (14 Dec): the street raiders that come with the suit hold the step too (tests/test_fix1_pa_concord.py).
        self.assertEqual(ns["s6FullStage"], 65)
        for w in ns["s7Wave"]:
            w.dead = True
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 80)

    def test_the_minigun_is_not_needed_for_the_last_step(self):
        # Fallout 4 (QF_Min00 stages 70, 75, 80) tests the kills only. A gun never taken, or a prop that could not
        # be found, must not leave the mission at "Grab the Minigun" for good; the open line is closed at the report.
        mh = self._mission()
        ns = mh.ns
        ns["Raiders"] = []
        ns["AdvanceS6PrestonGroupTalk"]()
        ns["OnPowerArmorCoreInserted"]("t")
        ns["OnPowerArmorEntered"]("t")
        mh.player.x, mh.player.y, mh.player.z = -1996.0, -1722.0, 97.5
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 60)                   # still on the roof
        mh.player.x, mh.player.y, mh.player.z = -2030.0, -1690.0, 88.5
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 80)
        self.assertIn(140, mh.obj_disp)
        self.assertNotIn(115, mh.obj_done)
        self.assertTrue(ns["ReportS7ToPreston"](mh.player))
        self.assertIn(115, mh.obj_done)

    def test_without_the_suit_the_last_step_still_waits(self):
        mh = self._mission()
        ns = mh.ns
        ns["Raiders"] = []
        ns["AdvanceS6PrestonGroupTalk"]()
        mh.player.x, mh.player.y, mh.player.z = -2030.0, -1690.0, 88.5
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 50)

    def test_events_before_their_turn_are_kept_and_applied_in_order(self):
        mh = self._mission(core=False)
        ns = mh.ns
        ns["OnPowerArmorCoreInserted"]("early")                   # core pushed in before Preston's talk
        ns["OnPowerArmorEntered"]("early")
        self.assertEqual(ns["s6FullStage"], 0)
        ns["AdvanceS6PrestonGroupTalk"]()                         # the core is in the armor: no gate line either
        self.assertEqual(ns["s6FullStage"], 60)
        self.assertEqual(mh.stages, [40, 45, 50, 60])
        self.assertNotIn(87, mh.obj_disp)

    def test_minigun_already_held_skips_its_line(self):
        mh = self._mission()
        ns = mh.ns
        mh.player.AddItem(mh.minigun, 1)
        ns["AdvanceS6PrestonGroupTalk"]()
        ns["OnPowerArmorCoreInserted"]("t")
        ns["OnPowerArmorEntered"]("t")
        self.assertEqual(ns["s6FullStage"], 65)
        self.assertNotIn(115, mh.obj_disp)
        self.assertIn(120, mh.obj_disp)

    def test_a_lost_call_is_caught_by_the_once_a_second_check(self):
        mh = self._mission()
        ns = mh.ns
        ns["AdvanceS6PrestonGroupTalk"]()
        mh.player.x, mh.player.y, mh.player.z = -1996.0, -1722.0, 97.5
        mh.values["port_charge"] = 100.0                          # core in the frame, player not in it
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 55)
        mh.values["port_inpa"] = 1.0
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 60)
        mh.player.AddItem(mh.minigun, 1)
        ns["UpdateS7RoofSteps"](mh.player)
        self.assertEqual(ns["s6FullStage"], 65)

    def test_a_plugin_without_the_new_lines_still_counts_the_steps(self):
        # The installed mission plugin predates objectives 110, 115 and 120: the steps must not stall on that.
        # No notice in normal play (the repository's rule for mission scripts); one in test mode.
        for test_mode, want_notes in ((False, []), (True, ["New objective: Enter the Power Armor"])):
            mh = self._mission()
            ns = mh.ns
            real_show = ns["FO4SF_QuestToastUtil"].ShowObjectiveOnce
            ns["FO4SF_QuestToastUtil"] = SimpleNamespace(
                ShowObjectiveOnce=lambda q, obj, *a: False if int(obj) in (110, 115, 120) else real_show(q, obj, *a))
            ns["IsTestModeEnabled"] = lambda: test_mode
            ns["AdvanceS6PrestonGroupTalk"]()
            ns["OnPowerArmorCoreInserted"]("t")
            self.assertEqual(mh.notes, want_notes)
            self.assertIn("s7 objective 110 not_in_plugin=true", mh.logs)
            ns["OnPowerArmorEntered"]("t")
            ns["OnMinigunTaken"]("t")
            mh.player.x, mh.player.y, mh.player.z = -2030.0, -1690.0, 88.5
            ns["UpdateS7RoofSteps"](mh.player)
            self.assertEqual(ns["s6FullStage"], 80)
            self.assertIn(140, mh.obj_disp)                       # this line exists in the installed plugin

    def test_report_to_preston_runs_the_reward_step_only_at_80(self):
        mh = self._mission()
        ns = mh.ns
        ns["AdvanceS6PrestonGroupTalk"]()
        self.assertFalse(ns["ReportS7ToPreston"](mh.player))
        ns["s6FullStage"] = 80
        self.assertTrue(ns["ReportS7ToPreston"](mh.player))
        self.assertTrue(ns["s9LobbyCompleted"])
        self.assertIn(140, mh.obj_done)
        self.assertFalse(ns["ReportS7ToPreston"](mh.player))

    def test_the_mission_timer_and_prestons_press_reach_the_new_steps(self):
        text = MIN00_PSC.read_text(encoding="utf-8")
        timer = r11._extract_fn(text, "OnTimer")[1]
        self.assertIn("UpdateS7RoofSteps(player)", timer)
        # fix1 (14 Dec): the timer asks for the exit move through the settled-door test, which then starts it.
        self.assertIn("TryS9MuseumExit(player)", timer)
        self.assertIn("BeginS9MuseumExitAndPatrol(player)", r11._extract_fn(text, "TryS9MuseumExit")[1])
        self.assertIn("ReportS7ToPreston(player)", r11._extract_fn(text, "ObjectReference.OnActivate")[1])

    def test_the_plugin_builder_carries_the_three_new_lines(self):
        cs = PROGRAM_CS.read_text(encoding="utf-8")
        block = cs[cs.index("TargetsPreston)[] FullExtraObjectives ="):]
        block = block[: block.index("};")]
        got = [(int(i), t) for i, t in re.findall(r'\((\d+),\s*"([^"]+)"', block)]
        self.assertEqual([i for i, _ in got], sorted(i for i, _ in got))
        for want in ((110, "Enter the Power Armor"), (115, "Grab the Minigun"), (120, "Clear Concord of Hostiles")):
            self.assertIn(want, got)


class RoofMinigunAndNoStoryDoors(unittest.TestCase):
    """Steps 4 and 5, the parts that need no new plugin data: the minigun press and Preston's two room doors."""

    def test_minigun_needs_the_suit_and_can_be_tried_again(self):
        h = _roof_ready()
        self.assertIn((h.minigun_prop, "OnActivate"), h.registered)
        h.press(h.minigun_prop)
        self.assertFalse(h.ns["MinigunTaken"])
        self.assertFalse(h.minigun_prop.disabled)
        self.assertEqual(h.player.items.get(h.minigun, 0), 0)
        self.assertEqual(len(h.notes), 1)
        h.ns["InSuit"] = True
        h.press(h.minigun_prop)
        self.assertTrue(h.ns["MinigunTaken"])
        self.assertTrue(h.minigun_prop.disabled)
        self.assertEqual(h.player.items[h.minigun], 1)
        self.assertEqual(h.player.items[h.ammo5mm], 1290)         # 30 + 60 + 1200 (n=2317-2324)
        self.assertIn(h.minigun, h.player.equipped)
        self.assertEqual(h.mission.calls[-1][0], "OnMinigunTaken")
        h.press(h.minigun_prop)
        self.assertEqual(h.player.items[h.minigun], 1)

    def test_the_first_builds_suit_counts_and_no_mission_is_needed(self):
        h = _roof_ready()
        h.mission.running = False
        h.player.SetValue(h.core_inpa_av, 1.0)
        h.press(h.minigun_prop)
        self.assertEqual(h.player.items[h.minigun], 1)
        self.assertEqual(h.mission.calls, [])

    def test_taken_minigun_prop_stays_off(self):
        h = _roof_ready()
        h.ns["InSuit"] = True
        h.press(h.minigun_prop)
        h.minigun_prop.disabled = False
        h.poll()
        self.assertTrue(h.minigun_prop.disabled)

    def test_room_doors_are_unlocked_only_when_the_mission_does_not_run(self):
        h = _Port()
        h.player.interior, h.player.cell = True, h.museum
        h.poll()
        self.assertTrue(h.room_door.locked and h.exit_door.locked)   # story mode: the mission opens them itself
        h.mission.running = False
        h.poll()
        self.assertFalse(h.room_door.locked or h.exit_door.locked)
        self.assertEqual((h.room_door.lock_level, h.exit_door.lock_level), (0, 0))

    def test_doors_elsewhere_are_left_alone(self):
        h = _Port()
        h.mission.running = False
        h.player.interior, h.player.cell = True, "SomeOtherInterior"
        h.poll()
        self.assertTrue(h.room_door.locked and h.exit_door.locked)


class ParityLines(unittest.TestCase):
    """D-RULE-13: a line per behaviour copied from Fallout 4, each with its evidence and its known gap."""

    def test_every_copied_behaviour_has_a_parity_line_with_evidence(self):
        text = PARITY_MD.read_text(encoding="utf-8")
        rows = [ln for ln in text.splitlines() if re.match(r"\|\s*(PA|MI)-\d\d\s*\|", ln)]
        ids = [re.match(r"\|\s*((?:PA|MI)-\d\d)", ln).group(1) for ln in rows]
        for want in ("PA-01", "PA-02", "PA-03", "PA-04", "PA-05", "PA-06", "MI-01", "MI-02", "MI-03", "MI-04", "MI-05", "MI-06"):
            self.assertIn(want, ids)
        for ln in rows:
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            self.assertEqual(len(cells), 5, ln)
            self.assertTrue(all(cells), ln)
            self.assertRegex(cells[2], r"n=\d+|NOT IN THE RUN", ln)
        self.assertNotRegex(text, r"0x[0-9A-Fa-f]{7,}")           # no program addresses in Git


if __name__ == "__main__":
    unittest.main()
