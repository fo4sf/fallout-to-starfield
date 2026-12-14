"""Fix batch "fix2" (14 Dec 2026), lane "concord": the plugin side of the street fight after the roof.

The contract between dotnet/Mission/ConcordStreetFight.cs (what the builder writes), FO4SF_Min00Quest.psc (what the
script reads) and make_mission.py (the options). Synthetic only. The C# self-test (a made-up Fallout 4 mod for the
reader, made-up points for the writer, every checked rule broken once) runs when a dotnet SDK is on PATH and
FO4SF_DOTNET_TESTS is set, as tests/test_mission.py does.

On the tree before this batch (1e197d2b) every test here fails: the builder had no street fight at all.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIGHT_CS = ROOT / "dotnet" / "Mission" / "ConcordStreetFight.cs"
PROGRAM_CS = ROOT / "dotnet" / "Mission" / "Program.cs"
MIN00_PSC = ROOT / "scripts" / "mission" / "FO4SF_Min00Quest.psc"
MAKE_PY = ROOT / "scripts" / "mission" / "make_mission.py"


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


class BuilderAndScriptAgree(unittest.TestCase):
    def test_every_property_the_builder_writes_is_one_the_script_declares_with_that_type(self):
        cs, psc = _read(FIGHT_CS), _read(MIN00_PSC)
        want = {
            "PropSwitch": ("EnableS7StreetFight", r"bool Property {} = False Auto Const"),
            "PropActors": ("S7FightActors", r"Actor\[\] Property {} Auto Const"),
            "PropSpots": ("S7FightSpots", r"float\[\] Property {} Auto Const"),
            "PropBoxes": ("S7FightBoxes", r"float\[\] Property {} Auto Const"),
            "PropPit": ("S7DeathclawPit", r"float\[\] Property {} Auto Const"),
            "PropSpot": ("S7DeathclawSpot", r"float\[\] Property {} Auto Const"),
            "PropClaw": ("S7Deathclaw", r"Actor Property {} Auto Const"),
            "PropKills": ("S7DeathclawKills", r"int Property {} = 0 Auto Const"),
            "PropTimer": ("S7DeathclawFailsafeSeconds", r"float Property {} = 0\.0 Auto Const"),
        }
        for const, (name, decl) in want.items():
            self.assertRegex(cs, rf'{const} = "{name}"')
            self.assertRegex(psc, r"(?m)^" + decl.format(name) + r"$")

    def test_property_kinds_written_match_the_declared_types(self):
        cs = _read(FIGHT_CS)
        populate = cs.split("public static Result? Populate(", 1)[1].split("// ----", 1)[0]
        self.assertIn("new SF.ScriptBoolProperty { Name = PropSwitch", populate)
        self.assertIn("new SF.ScriptObjectListProperty { Name = PropActors", populate)
        for name in ("PropSpots", "PropBoxes", "PropPit", "PropSpot"):
            self.assertIn(f"Floats({name},", populate)
        self.assertRegex(populate, r"new SF\.ScriptIntProperty\s*\{\s*Name = PropKills")
        self.assertRegex(populate, r"new SF\.ScriptFloatProperty\s*\{\s*Name = PropTimer")
        self.assertIn("Obj(PropClaw, a.FormKey)", populate)

    def test_a_box_is_ten_numbers_in_the_order_the_script_reads(self):
        cs, psc = _read(FIGHT_CS), _read(MIN00_PSC)
        self.assertIn("public const int BoxFloats = 10;", cs)
        self.assertRegex(cs, r'ev == "enter" \? 0f : 1f, 0f, p\[0\] \+ mergeX, p\[1\] \+ mergeY, p\[2\], h\[0\], h\[1\], h\[2\], '
                             r"MathF\.Cos\(turn\), MathF\.Sin\(turn\)")
        box = psc.split("bool Function S7InFightBox(", 1)[1].split("EndFunction", 1)[0]
        for idx, what in ((2, "px -"), (3, "py -"), (4, "low ="), (5, "lx <="), (6, "ly <="), (7, "S7FightBoxes[o + 4] -")):
            self.assertIn(f"S7FightBoxes[o + {idx}]", box, what)
        self.assertIn("dx * S7FightBoxes[o + 8] - dy * S7FightBoxes[o + 9]", box)
        self.assertIn("dx * S7FightBoxes[o + 9] + dy * S7FightBoxes[o + 8]", box)
        trig = psc.split("Function UpdateS7FightTriggers(", 1)[1].split("EndFunction", 1)[0]
        self.assertIn("o += 10", trig)
        self.assertIn("if S7FightBoxes[o] < 0.5", trig)          # kind 0 = enter, 1 = leave, as the builder writes

    def test_spots_are_the_placed_actors_own_positions(self):
        cs = _read(FIGHT_CS)
        self.assertIn("Floats(PropSpots, refs.SelectMany(r => new[] { r.Position.X, r.Position.Y, r.Position.Z }))", cs)


class ActorsAreTheMissionsOwnAndStartDisabled(unittest.TestCase):
    def test_ids_sit_in_a_block_nothing_else_uses(self):
        cs, prog = _read(FIGHT_CS), _read(PROGRAM_CS)
        m = re.search(r"FirstFightRefId = 0x([0-9A-F]+), DeathclawRefId = 0x([0-9A-F]+);", cs)
        first, claw = int(m.group(1), 16), int(m.group(2), 16)
        self.assertEqual((first, claw), (0xB70, 0xB75))
        self.assertIn("public const int MaxFightActors = 5;", cs)
        self.assertEqual(claw, first + 5)
        hold = int(re.search(r"MissionHoldingCellId = 0x([0-9A-F]+);", prog).group(1), 16)
        marker = int(re.search(r"S4BalconyMarkerId = 0x([0-9A-F]+)", prog).group(1), 16)
        self.assertLess(hold, first)
        self.assertLess(claw, marker)                             # between the holding cell and the 3q markers
        self.assertLess(claw, 0xBE6)                              # under the plugin's next free id: the header keeps it

    def test_persistent_and_initially_disabled_on_the_concord_raider_base(self):
        cs, prog = _read(FIGHT_CS), _read(PROGRAM_CS)
        self.assertEqual(cs.count("MajorRecordFlagsRaw |= 0x400 | 0x800;"), 2)        # the five and the Deathclaw
        self.assertIn("new FormKey(modKey, FalloutActorLooks.ConcordRaiderNpcId)", prog.split("ConcordStreetFight.Populate(", 1)[1][:400])
        check = cs.split("public static void Check(", 1)[1]
        for rule in ("is not persistent", "is not initially disabled", "is not at merged Concord coordinates",
                     "is not on the mission's Concord raider base", "stand in each other"):
            self.assertIn(rule, check)

    def test_only_with_the_full_mission_and_only_when_the_points_carry_it(self):
        prog, cs = _read(PROGRAM_CS), _read(FIGHT_CS)
        self.assertRegex(prog, r"if \(r11FullMission\)\s*\{\s*FormKey\? deathclawBase = null;")
        self.assertIn("if (!pts.TryGetProperty(PointsKey, out var sfj) || sfj.ValueKind != JsonValueKind.Object) return null;", cs)
        self.assertIn('"street fight records or properties in a build without --r11-full-mission 1"', cs)

    def test_the_check_lets_these_actors_in_and_no_other_new_one(self):
        prog = _read(PROGRAM_CS)
        self.assertIn("|| (r11FullMission && ConcordStreetFight.IsFightRefId(r.FormKey.ID))", prog)
        self.assertIn("public static bool IsFightRefId(uint id) => id >= FirstFightRefId && id <= DeathclawRefId;", _read(FIGHT_CS))


class NoCreatureIdIsMadeUp(unittest.TestCase):
    def test_the_deathclaw_actor_needs_a_named_record_that_a_master_has(self):
        prog, cs = _read(PROGRAM_CS), _read(FIGHT_CS)
        self.assertIn("m.Cache.TryResolve<SF.INpcGetter>(min00DeathclawNpc, out var clawNpc)", prog)
        self.assertIn("--min00-deathclaw-npc: no NPC_ with EditorID", prog)
        self.assertIn("if (deathclawBase is { } clawBase)", cs)
        # no creature form id of any plugin is written in the fight's builder file
        body = cs.split("public const string SyntheticPointsJson", 1)[0]
        ids = set(re.findall(r"0x[0-9A-Fa-f]{3,8}", body))
        self.assertEqual(ids - {"0xB70", "0xB75", "0x01D806", "0x400", "0x800", "0x900", "0x901", "0xA01", "0xA02", "0xA03",
                                "0xA10", "0xB01", "0xB02", "0xB03", "0xB04", "0xB05", "0x777"}, set())


class ReaderHalvesTheLibrarysFullSize(unittest.TestCase):
    def test_sizes_are_halved_once_for_boxes_and_the_ball(self):
        cs = _read(FIGHT_CS)
        export = cs.split("public static Dictionary<string, object?>? Export(", 1)[1].split("// ----", 1)[0]
        self.assertIn("float scale = (obj.Scale ?? 1f) * 0.5f;", export)
        self.assertIn('["radius"] = prim.Bounds.X * scale / units', export)
        self.assertIn('["half"] = new[] { prim.Bounds.X * scale / units, prim.Bounds.Y * scale / units, prim.Bounds.Z * scale / units }', export)

    def test_no_place_or_size_of_the_game_is_written_in_the_builder(self):
        # the only numbers with a decimal point outside the synthetic block and the self-test are small constants
        cs = _read(FIGHT_CS)
        body = cs.split("public static bool SelfTestExport()", 1)[0]
        nums = {float(x) for x in re.findall(r"(?<![\w.])(\d+\.\d+)f", body)}
        self.assertTrue(nums <= {1.5, 0.5, 0.01, 1.0}, nums)


class MakeMissionPassesTheOptions(unittest.TestCase):
    def test_options_exist_and_reach_the_writer(self):
        py = _read(MAKE_PY)
        self.assertIn('s.add_argument("--min00-street-fight", nargs="?", const=1, default=1, type=int, choices=(0, 1),', py)
        self.assertIn('s.add_argument("--min00-deathclaw-npc", default=None,', py)
        self.assertIn('r12_write_args += ["--min00-street-fight", "0"]', py)
        self.assertIn('r12_write_args += ["--min00-deathclaw-npc", a.min00_deathclaw_npc]', py)
        prog = _read(PROGRAM_CS)
        self.assertIn('Mission.BoolFlag(args, "--min00-street-fight", true)', prog)
        self.assertIn('Mission.ArgOrNull(args, "--min00-deathclaw-npc")', prog)


@unittest.skipUnless(shutil.which("dotnet") and os.environ.get("FO4SF_DOTNET_TESTS"),
                     "set FO4SF_DOTNET_TESTS=1 with a dotnet SDK on PATH to run the C# self-test")
class BuilderSelfTest(unittest.TestCase):
    def test_selftest_covers_the_street_fight(self):
        with tempfile.TemporaryDirectory() as d:
            env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1")
            r = subprocess.run(["dotnet", "run", "-c", "Release", "--project", str(ROOT / "dotnet" / "Mission"),
                                "--", "selftest", d], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])
        out = r.stdout
        self.assertIn("selftest pass", out)
        for line in ("verified: street fight reader (aliases to markers, enter / leave boxes halved, ball radius, quest numbers)",
                     "verified: street fight adds 5 initially disabled ACHRs 0xB70..0xB74 and its properties, nothing else",
                     "verified: a default build ignores the street fight (byte-identical)",
                     "verified: --min00-street-fight 0 writes the switch off",
                     "verified: --min00-deathclaw-npc places the Deathclaw's ACHR on the named record only",
                     "refused: --min00-deathclaw-npc with an EditorID no master has"):
            self.assertIn(line, out)
        self.assertEqual(len(re.findall(r"(?m)^mutation rejected: .* \(street fight\)$", out)), 22)
        self.assertEqual(len(re.findall(r"(?m)^refused: street fight reader, ", out)), 8)


if __name__ == "__main__":
    unittest.main()
