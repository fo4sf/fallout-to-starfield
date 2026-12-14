"""Sanctuary Hills and Red Rocket discover on approach (trace-world lane, 13 Dec 2026; scripts/mapmarkers/PARITY.md).

Two halves:
  1. the radius: the core's fixed markers carry Fallout 4's own radii for the two places (the template gave all 30 m);
  2. being listed: FO4SF_MapMarkers puts the two markers into the arrival world as soon as the player stands outdoors
     after the new game's ride asked (SuppressArrivalDarkHold), which is before the ride's hidden trip lists the world's
     markers. Nothing is marked by script.

The production Papyrus bodies run through tests/psc_mini.py. The game's side is a stand-in of two rules the Fix B lane
read in the game program (private notes): the list of markers the game checks is rebuilt, from what is in the world
then, when the player's cell becomes an interior; a marker is discovered when it is listed, enabled, not already
discovered, and the player is within its radius. The stand-in is not the game.
"""
import math
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import psc_mini  # noqa: E402

sys.path.insert(0, os.path.join(psc_mini.source_root(), "src"))
sys.path.insert(0, os.path.join(psc_mini.source_root(), "scripts", "terrain"))
from fo4sf import map_markers  # noqa: E402

FLOAT_MAX = 3.4028234663852886e38
OFFSET = (-1200.0, -2700.0)
# Local (written) positions, metres: the installed core plugin's three markers and the lift exit spot (read 13 Dec).
RED_ROCKET = (-989.2571, 1146.5143, 107.1429)
SANCTUARY = (-1153.8313, 1259.64, 110.2632)
VAULT111 = (-1275.314, 1305.2758, 127.2107)
EXIT_SPOT = (-1267.781, 1293.075, 128.110)
EXIT_ANCHOR = (5000.0, 5000.0, 100.0)                         # the ride's first stop: outside the merged footprint


def script():
    return psc_mini.read_script("mapmarkers", "FO4SF_MapMarkers.psc")


def merged(p):
    return (p[0] + OFFSET[0], p[1] + OFFSET[1], p[2])


class Ref:
    def __init__(self, fid, pos, world="core", name=""):
        self.fid, self.world, self.name = fid, world, name
        self.x, self.y, self.z = pos
        self.enabled, self.discovered_by_script, self.radius = False, False, 30.0
        self.interior, self.loaded = False, True
        self.moves = 0

    def GetFormID(self): return self.fid
    def GetPositionX(self): return self.x
    def GetPositionY(self): return self.y
    def GetPositionZ(self): return self.z
    def GetWorldSpace(self): return None if self.interior else self.world
    def IsInInterior(self): return self.interior
    def Is3DLoaded(self): return self.loaded
    def IsMapMarkerVisible(self): return True
    def Enable(self, fade=False): self.enabled = True

    def GetDistance(self, other):
        if other.world != self.world or self.interior or other.interior:
            return FLOAT_MAX
        return math.dist((self.x, self.y, self.z), (other.x, other.y, other.z))

    def MoveTo(self, target, dx=0.0, dy=0.0, dz=0.0, match=True, rot=False):
        if Ref.refuse_moves:
            return
        self.world, self.interior = target.world, target.interior
        self.x, self.y, self.z = target.x + dx, target.y + dy, target.z + dz
        self.moves += 1

    def SetPosition(self, x, y, z):
        self.x, self.y, self.z = x, y, z

    def SetMarkerDiscovered(self): self.discovered_by_script = True
    def AddToMap(self, travel=False): self.discovered_by_script = self.discovered_by_script or travel


Ref.refuse_moves = False


class Engine:
    """The stand-in game: one list, rebuilt at interior entry from the world just left; discovery by radius."""

    def __init__(self, refs):
        self.refs, self.listed, self.banners, self.last_world = refs, [], [], None

    def enter_interior(self, player):
        world = player.world
        player.interior = True
        self.listed = [r for r in self.refs if r.world == world]

    def leave_interior(self, player, world, pos):
        player.interior, player.world = False, world
        player.x, player.y, player.z = pos

    def walk(self, player, pos):
        player.x, player.y, player.z = pos
        for r in self.listed:
            if r.enabled and r.world == player.world and r.name not in self.banners and not r.discovered_by_script:
                if math.dist((r.x, r.y, r.z), pos) <= r.radius:
                    self.banners.append(r.name)


def harness(quest_low=2048, **over):
    rr = Ref(0x010A7759, RED_ROCKET, name="Red Rocket")
    sanct = Ref(0x010A775A, SANCTUARY, name="Sanctuary Hills")
    v111 = Ref(0x010A775B, VAULT111, name="Vault 111")
    other = Ref(0x010A775C, (-861.2, 1042.5, 90.0), name="Concord")
    markers = [rr, sanct, v111, other]
    player = Ref(0x14, (0.0, 0.0, 0.0), world=None)
    player.interior = True                                    # in the vault
    log, timers, clock = [], [], [100.0]
    ns = {
        "Markers": markers, "LocalX": [m.x for m in markers], "LocalY": [m.y for m in markers],
        "LocalZ": [m.z for m in markers], "MergeOffsetX": OFFSET[0], "MergeOffsetY": OFFSET[1],
        "Tolerance": 5.0, "ZTolerance": 0.05, "SameWorld": 100000.0,
        "ArrivalSetIdA": 0x0A775A, "ArrivalSetIdB": 0x0A7759, "ArrivalWatchSeconds": 90.0, "ArrivalWatchInterval": 0.1,
        "arrivalIdxA": -1, "arrivalIdxB": -1, "arrivalResolved": False, "arrivalWatch": False,
        "arrivalRefused": False, "arrivalWatchAt": 0.0, "moves": 0, "late": False,
        "ArrivalNearRadius": 0.0,                             # fix1's near set is off here: tests/test_fix1_world_markers.py
        "suppressNextDarkHold": False, "holding": False,
        "Trace": log.append, "Release": lambda why: None,
        "SignalQuest": lambda: quest_low == 2048,
        "StartTimer": lambda seconds, timer_id: timers.append((seconds, timer_id)),
        "Utility": type("U", (), {"GetCurrentRealTime": staticmethod(lambda: clock[0])}),
        "Game": type("G", (), {"GetPlayer": staticmethod(lambda: player)}),
    }
    ns.update(over)
    Ref.refuse_moves = False
    psc_mini.load(script(), ("SuppressArrivalDarkHold", "ArmArrivalSet", "ArrivalWatchTick", "ResolveArrivalSet",
                             "PlaceArrivalSet", "PlaceArrivalOne"), ns)
    return ns, player, markers, log, timers, clock


def arrive_outdoors(player, pos=EXIT_ANCHOR):
    player.interior, player.world = False, "runtime"
    player.x, player.y, player.z = pos


class RadiusTests(unittest.TestCase):
    def test_fixed_markers_carry_fallout_4s_radii_for_the_two_places(self):
        entries = map_markers.overlay_markers((RED_ROCKET[0], RED_ROCKET[1], RED_ROCKET[2]), (-3200.0, 3200.0),
                                              lambda x, y: 100.0)
        by = {e["tag"]: e for e in entries}
        self.assertAlmostEqual(by["Sanctuary"]["radius"], 50.0, delta=1.0)
        self.assertAlmostEqual(by["RedRocket"]["radius"], 25.7, delta=1.0)
        self.assertNotIn("radius", by["Vault111"])            # keeps the template's 30 m: the exit's arithmetic uses it
        self.assertNotIn("radius", by["Concord"])
        self.assertEqual(map_markers.TEMPLATE_RADIUS_M, 30.0)

    def test_only_vault_111_is_in_range_at_the_lift_exit_with_the_new_radii(self):
        """D-WORLD-05: nothing but Vault 111 may discover where the lift lets the player out."""
        self.assertLess(math.dist(EXIT_SPOT, VAULT111), map_markers.TEMPLATE_RADIUS_M)
        self.assertGreater(math.dist(EXIT_SPOT[:2], SANCTUARY[:2]), map_markers.DISCOVERY_RADIUS_M["Sanctuary"] + 50.0)
        self.assertGreater(math.dist(EXIT_SPOT[:2], RED_ROCKET[:2]), map_markers.DISCOVERY_RADIUS_M["RedRocket"] + 250.0)

    def test_the_writer_and_its_check_take_the_radius(self):
        with open(os.path.join(psc_mini.source_root(), "dotnet", "TerrainOverlays", "Program.cs"), encoding="utf-8") as fh:
            writer = fh.read()
        self.assertIn('m.TryGetProperty("radius", out var rj)', writer)
        self.assertIn("marker.Radius = radius.Value;", writer)
        with open(os.path.join(psc_mini.source_root(), "scripts", "terrain", "make_core64c.py"), encoding="utf-8") as fh:
            checker = fh.read()
        self.assertIn('discovery radius XRDS', checker)


def _sub(sig, data):
    return sig + struct.pack("<H", len(data)) + data


def _marker(fid, name, radius, compressed=False):
    body = (_sub(b"NAME", struct.pack("<I", 0x10)) + _sub(b"XRDS", struct.pack("<f", radius)) + _sub(b"XMRK", b"")
            + _sub(b"FULL", name.encode() + b"\0") + _sub(b"DATA", struct.pack("<6f", 1, 2, 3, 0, 0, 0)))
    flags = 0x400
    if compressed:
        import zlib
        body = struct.pack("<I", len(body)) + zlib.compress(body)
        flags |= 0x40000
    return b"REFR" + struct.pack("<IIIIHH", len(body), flags, fid, 0, 576, 0) + body


def _plugin(radius=30.0, compressed=False, drop=None):
    recs = b""
    for i, (tag, name, *_rest) in enumerate(map_markers.COMMONWEALTH_MARKERS):
        if tag != drop:
            recs += _marker(0x010A7759 + i, name, radius, compressed and tag == "Sanctuary")
    recs += _marker(0x01000900, "Some Other Place", 30.0)
    grup = b"GRUP" + struct.pack("<I4sIII", 24 + len(recs), b"CELL", 0, 0, 0) + recs
    tes4_body = _sub(b"HEDR", struct.pack("<fII", 0.96, 6, 0x900))
    return b"TES4" + struct.pack("<IIIIHH", len(tes4_body), 1, 0, 0, 576, 0) + tes4_body + grup


class RadiusPatchToolTests(unittest.TestCase):
    """scripts/terrain/patch_marker_radius.py on a synthetic plugin (no game file)."""

    @classmethod
    def setUpClass(cls):
        try:
            import patch_marker_radius as tool
        except ImportError as ex:                             # the build before this lane has no such tool
            raise AssertionError(f"scripts/terrain/patch_marker_radius.py missing: {ex}")
        cls.tool = tool

    def test_a_plugin_from_the_template_fails_the_check(self):
        bad, rows = self.tool.problems(_plugin())
        self.assertEqual(len(rows), 4)
        self.assertEqual(sorted(p.split(":")[0] for p in bad), ["RedRocket", "Sanctuary"])

    def test_the_patch_sets_the_two_radii_and_changes_nothing_else(self):
        raw = _plugin()
        new = self.tool.patched(raw)
        self.assertEqual(self.tool.problems(new)[0], [])
        runs = self.tool.differing_ranges(raw, new)
        self.assertEqual(len(runs), 2)
        self.assertTrue(all(end - start <= 4 for start, end in runs))
        radii = {m["name"]: m["radius"] for m in self.tool.marker_fields(new)}
        self.assertAlmostEqual(radii["Sanctuary Hills"], 50.0, places=3)
        self.assertAlmostEqual(radii["Red Rocket Truck Stop"], 1800.0 / 70.0, places=3)
        self.assertEqual((radii["Vault 111"], radii["Concord"], radii["Some Other Place"]), (30.0, 30.0, 30.0))

    def test_a_compressed_or_missing_marker_is_refused(self):
        with self.assertRaises(ValueError):
            self.tool.patched(_plugin(compressed=True))
        with self.assertRaises(ValueError):
            self.tool.patched(_plugin(drop="Sanctuary"))


class ArrivalSetTests(unittest.TestCase):
    def test_the_rides_call_arms_the_watch_on_the_first_quest_only(self):
        ns, player, markers, log, timers, clock = harness()
        ns["SuppressArrivalDarkHold"]()
        self.assertTrue(ns["suppressNextDarkHold"])           # what the call did before is kept
        self.assertTrue(ns["arrivalWatch"])
        self.assertEqual(timers, [(0.1, 2)])
        ns, player, markers, log, timers, clock = harness(quest_low=2049)
        ns["SuppressArrivalDarkHold"]()
        self.assertFalse(ns["arrivalWatch"])
        self.assertEqual(timers, [])

    def test_nothing_moves_while_the_player_is_indoors(self):
        ns, player, markers, log, timers, clock = harness()
        ns["SuppressArrivalDarkHold"]()
        for _ in range(20):
            clock[0] += 0.1
            ns["ArrivalWatchTick"]()
        self.assertEqual([m.moves for m in markers], [0, 0, 0, 0])
        self.assertEqual(len(timers), 21)                     # it keeps watching

    def test_the_two_markers_go_to_their_spots_the_moment_the_player_is_outdoors(self):
        ns, player, markers, log, timers, clock = harness()
        rr, sanct, v111, other = markers
        ns["SuppressArrivalDarkHold"]()
        clock[0] += 3.0
        arrive_outdoors(player)
        ns["ArrivalWatchTick"]()
        self.assertEqual((rr.world, sanct.world), ("runtime", "runtime"))
        self.assertEqual((sanct.x, sanct.y, sanct.z), merged(SANCTUARY))
        self.assertEqual((rr.x, rr.y, rr.z), merged(RED_ROCKET))
        self.assertTrue(rr.enabled and sanct.enabled)
        self.assertEqual((v111.moves, other.moves), (0, 0))   # Vault 111 is the new game's, the rest Place's
        self.assertFalse(ns["arrivalWatch"])
        self.assertEqual(ns["moves"], 0)                      # outside Place's move budget
        self.assertFalse(ns["late"])
        self.assertTrue(any("arrival set: moved=2 refused=False" in line for line in log), log)

    def test_nothing_is_marked_by_script(self):
        ns, player, markers, log, timers, clock = harness()
        ns["SuppressArrivalDarkHold"]()
        arrive_outdoors(player)
        ns["ArrivalWatchTick"]()
        self.assertFalse(any(m.discovered_by_script for m in markers))
        for name in ("ArmArrivalSet", "ArrivalWatchTick", "ResolveArrivalSet", "PlaceArrivalSet", "PlaceArrivalOne"):
            body = psc_mini.function_text(script(), name)[1]
            self.assertNotIn("SetMarkerDiscovered", body, name)
            self.assertNotIn("AddToMap", body, name)

    def test_the_second_call_on_the_way_back_moves_nothing_again(self):
        ns, player, markers, log, timers, clock = harness()
        ns["SuppressArrivalDarkHold"]()
        arrive_outdoors(player)
        ns["ArrivalWatchTick"]()
        ns["SuppressArrivalDarkHold"]()                       # Surface() again, from the start room
        clock[0] += 2.0
        arrive_outdoors(player, merged(EXIT_SPOT))
        ns["ArrivalWatchTick"]()
        self.assertEqual([m.moves for m in markers], [1, 1, 0, 0])
        self.assertEqual(sum("already at its spot" in line for line in log), 2)

    def test_a_refused_move_is_tried_again_until_the_watch_ends(self):
        ns, player, markers, log, timers, clock = harness()
        ns["SuppressArrivalDarkHold"]()
        arrive_outdoors(player)
        Ref.refuse_moves = True
        ns["ArrivalWatchTick"]()
        self.assertTrue(ns["arrivalWatch"])
        self.assertTrue(any("refused" in line for line in log))
        Ref.refuse_moves = False
        clock[0] += 0.1
        ns["ArrivalWatchTick"]()
        self.assertFalse(ns["arrivalWatch"])
        self.assertEqual([m.moves for m in markers], [1, 1, 0, 0])

    def test_the_watch_gives_up_after_its_time(self):
        ns, player, markers, log, timers, clock = harness()
        ns["SuppressArrivalDarkHold"]()
        clock[0] += 91.0
        ns["ArrivalWatchTick"]()
        self.assertFalse(ns["arrivalWatch"])
        self.assertTrue(any("watch ended" in line for line in log))
        arrive_outdoors(player)
        ns["ArrivalWatchTick"]()
        self.assertEqual([m.moves for m in markers], [0, 0, 0, 0])

    def test_a_caller_can_ask_for_it_directly(self):
        ns, player, markers, log, timers, clock = harness()
        self.assertEqual(ns["PlaceArrivalSet"](player), 0)    # indoors: nothing
        arrive_outdoors(player)
        self.assertEqual(ns["PlaceArrivalSet"](player), 2)
        self.assertEqual(ns["PlaceArrivalSet"](player), 0)

    def test_ids_switched_off_or_not_in_the_list(self):
        ns, player, markers, log, timers, clock = harness(ArrivalSetIdA=0, ArrivalSetIdB=0)
        ns["SuppressArrivalDarkHold"]()
        self.assertEqual(timers, [])
        ns, player, markers, log, timers, clock = harness(ArrivalSetIdA=0x123456)
        arrive_outdoors(player)
        self.assertEqual(ns["PlaceArrivalSet"](player), 1)    # Red Rocket only
        self.assertEqual(ns["arrivalIdxA"], -1)

    def test_timer_two_runs_the_watch_and_a_new_build_looks_the_set_up_again(self):
        text = script()
        self.assertRegex(psc_mini.function_text(text, "OnTimer")[1], r"elseif aiTimerID == 2\s*\n\s*ArrivalWatchTick\(\)")
        self.assertIn("arrivalResolved = False", psc_mini.function_text(text, "ResetBudget")[1])
        self.assertRegex(text, r"(?m)^int Property ArrivalSetIdA = 0x0A775A Auto Const")
        self.assertRegex(text, r"(?m)^int Property ArrivalSetIdB = 0x0A7759 Auto Const")


class WalkTests(unittest.TestCase):
    """The whole order against the stand-in game: ride, hidden trip, landing, the walk."""

    def run_opening(self, with_arrival_set, radii):
        ns, player, markers, log, timers, clock = harness()
        rr, sanct, v111, other = markers
        sanct.radius, rr.radius = radii
        engine = Engine(markers)
        if with_arrival_set:
            ns["SuppressArrivalDarkHold"]()                   # Surface(): the ride is about to move the player
        arrive_outdoors(player)                               # the first stop, outdoors
        if with_arrival_set:
            clock[0] += 0.1
            ns["ArrivalWatchTick"]()
        # the new game's arrival hop: its own marker in, the trip to the start room and back (Fix B, unchanged)
        v111.MoveTo(player, 0, 0, 0)
        v111.SetPosition(*merged(VAULT111))
        v111.enabled = True
        engine.enter_interior(player)
        if with_arrival_set:
            ns["SuppressArrivalDarkHold"]()
        engine.leave_interior(player, "runtime", merged(EXIT_SPOT))
        if with_arrival_set:
            clock[0] += 0.1
            ns["ArrivalWatchTick"]()
        engine.walk(player, merged(EXIT_SPOT))
        at_exit = list(engine.banners)
        # Place moves every other marker in after the landing, as it always did (too late to be listed)
        for m in markers:
            if m.world != "runtime":
                local = (m.x, m.y, m.z)
                m.MoveTo(player, 0, 0, 0)
                m.SetPosition(*merged(local))
                m.enabled = True
        return engine, player, at_exit

    def walk_to(self, engine, player, target, stop_short):
        tx, ty, tz = merged(target)
        engine.walk(player, (tx + stop_short, ty, tz))

    def test_at_the_exit_only_vault_111_is_discovered(self):
        engine, player, at_exit = self.run_opening(True, (50.0, 25.7143))
        self.assertEqual(at_exit, ["Vault 111"])

    def test_sanctuary_discovers_at_50_m_and_red_rocket_at_25_7_m(self):
        engine, player, at_exit = self.run_opening(True, (50.0, 25.7143))
        self.walk_to(engine, player, SANCTUARY, 51.0)
        self.assertNotIn("Sanctuary Hills", engine.banners)
        self.walk_to(engine, player, SANCTUARY, 49.0)
        self.assertIn("Sanctuary Hills", engine.banners)
        self.walk_to(engine, player, RED_ROCKET, 27.0)
        self.assertNotIn("Red Rocket", engine.banners)
        self.walk_to(engine, player, RED_ROCKET, 25.0)
        self.assertEqual(engine.banners, ["Vault 111", "Sanctuary Hills", "Red Rocket"])

    def test_without_the_arrival_set_neither_place_discovers_on_the_walk(self):
        """The build before: the markers come in after the landing and are not listed (the owner's walk of 13 Dec)."""
        engine, player, at_exit = self.run_opening(False, (30.0, 30.0))
        self.walk_to(engine, player, SANCTUARY, 1.0)
        self.walk_to(engine, player, RED_ROCKET, 1.0)
        self.assertEqual(engine.banners, ["Vault 111"])


if __name__ == "__main__":
    unittest.main()
