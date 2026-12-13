"""The yellow Vault 111 gate gives way when walked into (trace-world lane, 13 Dec 2026;
scripts/newgame/PARITY-vault-gate.md).

Three parts, all offline and all on synthetic data (no game file):
  1. the one-piece gate model is split into two leaf models whose origin is the hinge, each with its own collision;
  2. FO4SFVaultGate.esm places the leaves at their hinges, switches the one-piece gate off and starts the quest;
  3. the quest's own Papyrus (through tests/psc_mini.py) opens the leaves away from the player, from either side, and
     shuts them again. The stand-in references turn the way the engine's heading does (a positive Z angle is clockwise
     seen from above). Whether Starfield moves a static's collision with SetAngle is a game row, not shown here.
"""
import math
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import psc_mini  # noqa: E402

SRC = psc_mini.source_root()
sys.path.insert(0, os.path.join(SRC, "src"))
sys.path.insert(0, os.path.join(SRC, "scripts", "probes"))
sys.path.insert(0, os.path.join(SRC, "scripts", "newgame"))

HINGE_A = (-7.0, -0.05, 0.85)                                 # the one-piece model's frame, metres
HINGE_B = (-7.0, 2.65, 0.85)
ROT_A = (0.0, 1.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
ROT_B = (0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0)
GATE_POS = (-55.0, -2.75, 0.0)
GATE_ROT = (0.0, 0.0, math.pi)


def tools():
    try:
        import make_vault_gate as gate
        import probe_common as pc
        from fo4sf import nif, sfnif
    except ImportError as ex:                                 # the build before this lane has no gate kit
        raise AssertionError(f"gate kit missing: {ex}")
    return gate, pc, nif, sfnif


def one_piece_model():
    gate, pc, nif, sfnif = tools()
    shapes = [
        sfnif.StaticShape(b"GateL:7", b"bbbbbbbbbbbbbbbbbbbb\\bbbbbbbbbbbbbbbbbbbb", 450, 110, "materials\\x\\trim.mat",
                          (-7.0, 2.0, 0.85, 0.76), (-7.0, 2.0, 0.85, 0.05, 0.68, 0.33)),
        sfnif.StaticShape(b"GateR:7", b"aaaaaaaaaaaaaaaaaaaa\\aaaaaaaaaaaaaaaaaaaa", 450, 110, "materials\\x\\trim.mat",
                          (-7.0, 0.6, 0.85, 0.76), (-7.0, 0.6, 0.85, 0.05, 0.68, 0.33)),
    ]
    ident = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
    bodies = [(b"ROOT-HELPER", (0.0, 0.0, 0.0), ident), (b"A-TOP-RAIL", HINGE_A, ROT_A), (b"A-STUB", HINGE_A, ROT_A),
              (b"B-TOP-RAIL", HINGE_B, ROT_B), (b"B-STUB", HINGE_B, ROT_B)]
    return nif.serialize(sfnif.build_static_nif(b"gate_one_piece", shapes, child_collision_blobs=bodies))


def port_plugin(rot=GATE_ROT, compressed=False):
    """A stand-in FO4Port.esm: the gate's static, its cell under interior block 5 / 9, and the gate in it."""
    gate, pc, nif, sfnif = tools()
    stat = pc.rec_bytes(b"STAT", 0x0100DE69, [
        (b"EDID", b"FO4Port_V111GearRoomGate01_xrgd_e3c6933a65\0"), (b"OBND", b"\0" * 24), (b"ODTY", b"\0" * 4),
        (b"MODL", b"fo4port\\interiors\\vault\\vault111\\rooms\\" + gate.GATE_MODEL_TAIL.encode() + b"\0"),
        (b"DNAM", b"\0" * 16)])
    cell = pc.rec_bytes(b"CELL", gate.GATE_CELL, [(b"EDID", b"FO4Port_Vault111Cryo\0"), (b"DATA", struct.pack("<I", 1))])
    ref = pc.rec_bytes(b"REFR", gate.GATE_REF, [(b"NAME", struct.pack("<I", 0x0100DE69)),
                                                (b"DATA", struct.pack("<6f", *GATE_POS, *rot))])
    other = pc.rec_bytes(b"REFR", 0x01001318, [(b"NAME", struct.pack("<I", 0x0100DE69)),
                                               (b"DATA", struct.pack("<6f", 1, 2, 3, 0, 0, 0))])
    label = struct.pack("<I", gate.GATE_CELL)
    children = pc.grup_bytes(label, 6, pc.grup_bytes(label, 9, ref + other))
    cells = pc.grup_bytes(struct.pack("<i", 5), 2, pc.grup_bytes(struct.pack("<i", 9), 3, cell + children))
    body = pc.grup_bytes(b"STAT", 0, stat) + pc.grup_bytes(b"CELL", 0, cells)
    return pc.build_esm(("Starfield.esm",), body, 0xEFAB)


class LeafModelTests(unittest.TestCase):
    def test_the_one_piece_model_splits_into_two_leaves_on_their_hinges(self):
        gate, pc, nif, sfnif = tools()
        leaves = gate.split_leaves(one_piece_model())
        self.assertEqual(sorted(leaves), ["a", "b"])
        self.assertEqual(leaves["a"]["shape"]["name"], b"GateR:7")       # by position, not by block order
        self.assertEqual(leaves["b"]["shape"]["name"], b"GateL:7")
        for got, want in ((leaves["a"]["hinge"], HINGE_A), (leaves["b"]["hinge"], HINGE_B)):
            self.assertLess(max(abs(u - v) for u, v in zip(got, want)), 1e-5)
        self.assertEqual(sorted(b["blob"] for b in leaves["a"]["bodies"]), [b"A-STUB", b"A-TOP-RAIL"])
        self.assertEqual(sorted(b["blob"] for b in leaves["b"]["bodies"]), [b"B-STUB", b"B-TOP-RAIL"])

    def test_a_leaf_model_has_its_origin_on_the_hinge_and_keeps_its_collision(self):
        gate, pc, nif, sfnif = tools()
        leaves = gate.split_leaves(one_piece_model())
        for leaf, hinge in (("a", HINGE_A), ("b", HINGE_B)):
            data = gate.build_leaf_model(leaf, leaves[leaf])
            self.assertEqual(gate.leaf_model_problems(leaf, data, leaves[leaf]), [])
            n = nif.parse(data)
            kinds = [n.type_of(i) for i in range(len(n.blocks))]
            self.assertEqual(kinds.count("bhkPhysicsSystem"), 2)         # the root helper is left out
            self.assertEqual(kinds.count("BSGeometry"), 1)
            g = sfnif.parse_bsgeometry(n.blocks[kinds.index("BSGeometry")])
            self.assertLess(max(abs(u + v) for u, v in zip(g.translation, hinge)), 1e-5)
            # a point of the leaf, turned about the leaf model's origin, stays at its distance from the hinge
            centre = [c + t for c, t in zip(leaves[leaf]["shape"]["sphere"][:3], g.translation)]
            self.assertAlmostEqual(math.hypot(centre[0], centre[1]),
                                   math.dist(leaves[leaf]["shape"]["sphere"][:2], hinge[:2]), places=5)

    def test_the_check_catches_a_leaf_off_its_hinge_or_without_collision(self):
        gate, pc, nif, sfnif = tools()
        leaves = gate.split_leaves(one_piece_model())
        wrong = dict(leaves["a"], hinge=(0.0, 0.0, 0.0))
        self.assertTrue(gate.leaf_model_problems("a", gate.build_leaf_model("a", wrong), leaves["a"]))
        bare = dict(leaves["a"], bodies=[])
        self.assertTrue(any("collision" in p for p in
                            gate.leaf_model_problems("a", gate.build_leaf_model("a", bare), leaves["a"])))
        self.assertTrue(gate.leaf_model_problems("a", gate.build_leaf_model("b", leaves["b"]), leaves["a"]))

    def test_a_model_that_is_not_the_gate_is_refused(self):
        gate, pc, nif, sfnif = tools()
        one = sfnif.StaticShape(b"Only:0", b"cccccccccccccccccccc\\cccccccccccccccccccc", 3, 3, "m.mat",
                                (0, 0, 0, 1), (0, 0, 0, 1, 1, 1))
        with self.assertRaises(ValueError):
            gate.split_leaves(nif.serialize(sfnif.build_static_nif(b"x", [one])))


class PluginTests(unittest.TestCase):
    def setUp(self):
        self.gate, self.pc, _nif, _sfnif = tools()
        self.port = port_plugin()
        self.leaves = self.gate.split_leaves(one_piece_model())
        self.plugin = self.gate.build_plugin(self.port, self.leaves)

    def test_before_the_kit_the_gate_is_one_frozen_static(self):
        self.assertEqual(len(self.gate.one_piece_problems(self.port)), 1)
        placement = self.gate.gate_placement(self.port)
        self.assertEqual(placement["ref"]["flags"] & self.gate.INITIALLY_DISABLED, 0)

    def test_the_plugin_checks_clean(self):
        self.assertEqual(self.gate.plugin_problems(self.plugin, self.port, self.leaves), [])
        self.assertEqual(self.gate.find_tes4_masters(self.plugin), ["Starfield.esm", "FO4Port.esm"])

    def test_leaves_stand_on_their_hinges_in_the_cell_and_the_one_piece_gate_is_off(self):
        own = self.gate.OWN << 24
        recs = self.gate.find_records(self.plugin, {own | 0x802, own | 0x803, self.gate.GATE_REF, own | 0x804})
        a = struct.unpack("<6f", dict(recs[own | 0x802]["subs"])[b"DATA"])
        b = struct.unpack("<6f", dict(recs[own | 0x803]["subs"])[b"DATA"])
        # the gate is turned half a turn: a model point (x, y) stands at gate position - (x, y)
        self.assertAlmostEqual(a[0], GATE_POS[0] - HINGE_A[0], places=4)
        self.assertAlmostEqual(a[1], GATE_POS[1] - HINGE_A[1], places=4)
        self.assertAlmostEqual(b[1], GATE_POS[1] - HINGE_B[1], places=4)
        self.assertAlmostEqual(a[2], HINGE_A[2], places=4)
        self.assertAlmostEqual(a[5], math.pi, places=4)
        self.assertAlmostEqual(math.dist(a[:2], b[:2]), 2.7, places=3)
        self.assertTrue(recs[self.gate.GATE_REF]["flags"] & self.gate.INITIALLY_DISABLED)
        self.assertTrue(recs[own | 0x802]["flags"] & self.gate.PERSISTENT)
        scripts = self.pc.decode_vmad_v6(dict(recs[own | 0x804]["subs"])[b"VMAD"])
        self.assertEqual(scripts[0]["name"], "FO4SF_VaultGateQuest")

    def test_only_the_gate_is_overridden(self):
        recs = self.gate.find_records(self.plugin, {0x01001318})
        self.assertEqual(recs, {})                             # the cell's other reference is not touched

    def test_the_check_catches_a_gate_left_on_and_a_leaf_in_the_wrong_place(self):
        own = self.gate.OWN << 24
        on = self.plugin.replace(struct.pack("<II", self.gate.INITIALLY_DISABLED, self.gate.GATE_REF),
                                 struct.pack("<II", 0, self.gate.GATE_REF))
        self.assertNotEqual(on, self.plugin)
        self.assertTrue(any("Initially Disabled" in p for p in self.gate.plugin_problems(on, self.port, self.leaves)))
        moved = dict(self.leaves, a=dict(self.leaves["a"], hinge=(-6.0, -0.05, 0.85)))
        self.assertTrue(any("its hinge is at" in p for p in self.gate.plugin_problems(self.plugin, self.port, moved)))
        self.assertTrue(own)

    def test_a_gate_turned_by_anything_but_zero_or_half_a_turn_is_refused(self):
        with self.assertRaises(ValueError):
            self.gate.build_plugin(port_plugin(rot=(0.0, 0.0, 1.0)), self.leaves)


# ---- the quest's script against stand-in references ----

class Leaf:
    """A reference that turns the way the engine's heading does: +Z angle is clockwise seen from above."""

    def __init__(self, x, y, z, angle, free_local, cell="vault"):
        self.x, self.y, self.z, self.angle, self.free_local, self.cell = x, y, z, angle, free_local, cell
        self.disabled, self.angles = False, []

    def GetPositionX(self): return self.x
    def GetPositionY(self): return self.y
    def GetPositionZ(self): return self.z
    def GetAngleZ(self): return self.angle
    def GetParentCell(self): return self.cell
    def IsDisabled(self): return self.disabled
    def EnableNoWait(self, fade=False): self.disabled = False
    def DisableNoWait(self, fade=False): self.disabled = True

    def SetAngle(self, ax, ay, az):
        self.angle = az
        self.angles.append(az)

    def free_end(self, length=1.3):
        t = math.radians(self.angle)
        lx, ly = self.free_local
        return (self.x + length * (lx * math.cos(t) + ly * math.sin(t)),
                self.y + length * (-lx * math.sin(t) + ly * math.cos(t)))


class Player(Leaf):
    def __init__(self, x, y, z=0.0, cell="vault"):
        super().__init__(x, y, z, 0.0, (0.0, 1.0), cell)


def gate_harness(**over):
    # as staged from the installed files: both hinges at x = -47.776, the gate turned half a turn
    leaf_a = Leaf(-47.776, -2.699, 0.866, 180.0, (0.0, 1.0))
    leaf_b = Leaf(-47.776, -5.405, 0.866, 180.0, (0.0, -1.0))
    old = Leaf(-54.857, -2.743, 0.0, 180.0, (0.0, 1.0))
    log, clock, waits = [], [50.0], []

    class Utility:
        @staticmethod
        def GetCurrentRealTime(): return clock[0]

        @staticmethod
        def Wait(seconds):
            waits.append(seconds)
            clock[0] += seconds

    ns = {
        "LeafA": leaf_a, "LeafB": leaf_b, "OldGateId": 0x1317, "OldGatePlugin": "FO4Port.esm",
        "OpenRadius": 2.2, "CloseRadius": 3.5, "SideReach": 1.0, "HeightBand": 2.5, "OpenAngle": 85.0,
        "SwingSteps": 4, "SwingStepSeconds": 0.04, "CloseDelay": 2.0, "NearInterval": 0.1, "FarInterval": 2.0,
        "ClockwiseAngles": True, "captured": False, "closedA": 0.0, "closedB": 0.0, "open": False, "openSide": 0,
        "leftAt": -1.0, "busy": False, "oldGateOff": False, "swings": 0,
        "Utility": Utility, "Math": type("M", (), {"Sqrt": staticmethod(math.sqrt)}),
        "Game": type("G", (), {"GetFormFromFile": staticmethod(lambda fid, plugin: old)}),
        "Trace": log.append,
    }
    ns.update(over)
    psc_mini.load(psc_mini.read_script("newgame", "FO4SF_VaultGateQuest.psc"),
                  ("Look", "GateHalfWidth", "GateAlong", "GateAcross", "LeafTurn", "Swing", "KeepOldGateOff"), ns)
    return ns, leaf_a, leaf_b, old, log, clock, waits


class GateScriptTests(unittest.TestCase):
    def closed(self, leaf_a, leaf_b):
        return abs(leaf_a.angle - 180.0) < 1e-6 and abs(leaf_b.angle - 180.0) < 1e-6

    def test_closed_the_leaves_meet_between_the_hinges(self):
        ns, a, b, old, log, clock, waits = gate_harness()
        self.assertLess(math.dist(a.free_end(1.35), b.free_end(1.35)), 0.01)
        self.assertAlmostEqual(a.free_end()[0], -47.776, places=5)

    def test_it_stays_shut_until_the_player_walks_at_it(self):
        ns, a, b, old, log, clock, waits = gate_harness()
        self.assertEqual(ns["Look"](Player(-44.0, -4.0)), 0.1)             # 3.8 m off: shut, looking fast
        self.assertTrue(self.closed(a, b))
        self.assertEqual(a.angles, [])

    def test_both_leaves_swing_away_from_the_player_from_either_side(self):
        for start_x in (-45.7, -49.8):                                     # 2.1 m off the line, one side then the other
            ns, a, b, old, log, clock, waits = gate_harness()
            player = Player(start_x, -4.0)
            ns["Look"](player)
            self.assertTrue(ns["open"], start_x)
            player_side = 1.0 if start_x > -47.776 else -1.0
            for leaf in (a, b):
                end_x = leaf.free_end()[0] - (-47.776)
                self.assertLess(end_x * player_side, -1.2, (start_x, leaf.angle))   # well on the far side
                self.assertEqual(len(leaf.angles), 4)                      # in steps, not one jump
            self.assertAlmostEqual(abs(a.angle - 180.0), 85.0, places=4)
            self.assertAlmostEqual(a.angle - 180.0, -(b.angle - 180.0), places=4)
            self.assertEqual(len(waits), 3)
            self.assertTrue(any("open side=" in line for line in log))

    def test_the_way_is_clear_once_open(self):
        ns, a, b, old, log, clock, waits = gate_harness()
        ns["Look"](Player(-45.7, -4.0))
        # the walkway's middle line (y = -4.05) crosses the gate at x = -47.776: no leaf is within 1 m of it now
        for leaf in (a, b):
            for k in range(1, 14):
                end = leaf.free_end(0.1 * k)
                if abs(end[0] + 47.776) < 0.3:
                    self.assertGreater(abs(end[1] + 4.05), 1.0)

    def test_it_shuts_again_after_the_player_has_gone_through(self):
        ns, a, b, old, log, clock, waits = gate_harness()
        player = Player(-45.7, -4.0)
        ns["Look"](player)
        player.x = -47.8                                                   # in the gate: stays open
        ns["Look"](player)
        self.assertTrue(ns["open"])
        player.x = -52.0                                                   # through and away
        ns["Look"](player)
        self.assertTrue(ns["open"])                                        # the delay first
        clock[0] += 1.0
        ns["Look"](player)
        self.assertTrue(ns["open"])
        clock[0] += 1.1
        ns["Look"](player)
        self.assertFalse(ns["open"])
        self.assertTrue(self.closed(a, b))
        self.assertTrue(any(line.startswith("closed") for line in log))

    def test_not_from_beside_the_gate_another_floor_or_another_cell(self):
        for player in (Player(-46.5, -9.5), Player(-46.5, -4.0, z=5.0), Player(-46.5, -4.0, cell="elsewhere")):
            ns, a, b, old, log, clock, waits = gate_harness()
            ns["Look"](player)
            self.assertFalse(ns["open"])
            self.assertTrue(self.closed(a, b))

    def test_leaving_the_cell_shuts_it_and_slows_the_look(self):
        ns, a, b, old, log, clock, waits = gate_harness()
        player = Player(-45.7, -4.0)
        ns["Look"](player)
        player.cell = "surface"
        self.assertEqual(ns["Look"](player), 2.0)
        self.assertFalse(ns["open"])
        self.assertTrue(self.closed(a, b))

    def test_the_one_piece_gate_is_kept_off_and_the_leaves_on(self):
        ns, a, b, old, log, clock, waits = gate_harness()
        a.disabled = True
        ns["Look"](Player(-40.0, -4.0))
        self.assertTrue(old.disabled)
        self.assertFalse(a.disabled)

    def test_the_other_angle_rule_is_one_switch(self):
        ns, a, b, old, log, clock, waits = gate_harness(ClockwiseAngles=False)
        ns["Look"](Player(-45.7, -4.0))
        self.assertAlmostEqual(a.angle - 180.0, -85.0, places=4)           # the opposite turn, as the switch says
        text = psc_mini.read_script("newgame", "FO4SF_VaultGateQuest.psc")
        self.assertRegex(text, r"(?m)^bool Property ClockwiseAngles = True Auto Const")

    def test_no_mission_stage_is_read(self):
        text = psc_mini.read_script("newgame", "FO4SF_VaultGateQuest.psc")
        body = text.split("string LogName", 1)[1]
        for word in ("GetStage", "SetStage", "GetStageDone", "IsObjectiveDisplayed"):
            self.assertNotIn(word, body)


if __name__ == "__main__":
    unittest.main()
