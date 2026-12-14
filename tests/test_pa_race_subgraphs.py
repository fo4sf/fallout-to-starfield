"""Weapons in the power armor (fix1): the armor race is a copy of HumanRace with its own editor id, so it needs its
own generated sub-graph table (fo4sf.powerarmor.race_subgraphs). Synthetic tables only; the game-data test runs when
Starfield is installed."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from fo4sf.powerarmor import race_subgraphs as rs  # noqa: E402

SF_ANIM = r"D:\SteamLibrary\steamapps\common\Starfield\Data\Starfield - Animations.ba2"
TOOL = os.path.join(ROOT, "scripts", "powerarmor", "make_pa_race_subgraphs.py")
G1 = "AnimTextData\\Tables\\Graphs\\1stPerson_Gun.agx"
G3 = "AnimTextData\\Tables\\Graphs\\Player_Gun.agx"


def row(role, persp, akw, tkw, graph, folders):
    return "\t".join((role, persp, akw, tkw, graph, ", ".join(folders))) + "\n"


def table(sets, perspectives=("1st", "3rd")):
    """A table with one Weapon row per (keywords, perspective)."""
    out = rs.HEADER
    out += row("MT", "3rd", "AnimArchetypeAngry", "", "AnimTextData\\Tables\\Graphs\\NPC_MT_Wrapping.agx", ["a\\angry", "a"])
    for kws in sets:
        for p in perspectives:
            out += row("Weapon", p, "", ", ".join(kws), G1 if p == "1st" else G3, ["g\\" + kws[-1].lower(), "g"])
    return out.encode("cp1252")


FULL = table(list(rs.PORT_WEAPON_ANIM_KEYWORDS.values()))


class NameTests(unittest.TestCase):
    def test_table_is_named_by_the_race_editor_id_in_lower_case(self):
        self.assertEqual(rs.table_name("FO4SF_PARace"), "fo4sf_parace.txt")
        self.assertEqual(rs.table_name("HumanRace"), "humanrace.txt")
        self.assertEqual(rs.archive_path("HumanRace"), "meshes\\animtextdata\\generatedsubgraphdata\\humanrace.txt")

    def test_port_race_id_matches_the_plugin_builder_and_spec(self):
        with open(os.path.join(ROOT, "dotnet", "PowerArmorPort", "Program.cs"), encoding="utf-8") as f:
            self.assertIn('RaceEdid = "%s"' % rs.PORT_RACE_EDID, f.read())
        with open(os.path.join(ROOT, "src", "fo4sf", "powerarmor", "port_spec.py"), encoding="utf-8") as f:
            self.assertIn('("RACE", "%s")' % rs.PORT_RACE_EDID, f.read())

    def test_weapon_keywords_match_the_weapon_builder(self):
        # the animation keywords the three early weapons carry (FO4SFCoreValues.esm; donors M1919, Orion, Microgun)
        self.assertEqual(rs.PORT_WEAPON_ANIM_KEYWORDS["FO4_LaserMusket"], ("AnimGripExtendedLow", "AnimOrion"))
        self.assertEqual(rs.PORT_WEAPON_ANIM_KEYWORDS["FO4_Minigun"], ("AnimGripHeavy", "AnimMicrogun"))
        self.assertEqual(rs.PORT_WEAPON_ANIM_KEYWORDS["FO4_10mmPistol"], ("AnimGripPistol", "AnimM1919"))


class ParseTests(unittest.TestCase):
    def test_rows_and_counts(self):
        rows = rs.parse_table(FULL)
        self.assertEqual(len(rows), 7)
        self.assertEqual(rows[0].role, "MT")
        self.assertEqual(rows[1].target_keywords, ("AnimGripPistol", "AnimM1919"))
        self.assertEqual(rows[1].folders, ("g\\animm1919", "g"))
        self.assertEqual(rs.counts(rows), {("MT", "3rd"): 1, ("Weapon", "1st"): 3, ("Weapon", "3rd"): 3})

    def test_a_table_without_the_header_is_refused(self):
        with self.assertRaises(ValueError):
            rs.parse_table(b"Weapon\t1st\t\tAnimOrion\tx.agx\ta\n")
        with self.assertRaises(ValueError):
            rs.parse_table(rs.HEADER.encode("cp1252") + b"Weapon\t1st\tonly three\n")


class NeedTests(unittest.TestCase):
    def test_full_table_has_every_weapon_in_both_views(self):
        self.assertEqual(rs.missing_weapon_rows(rs.parse_table(FULL)), [])

    def test_header_only_table_lacks_all_six(self):
        # what a copied race has when nothing ships its table: the 13 Dec fault (no gun pose, no shot in the suit)
        miss = rs.missing_weapon_rows(rs.parse_table(rs.HEADER.encode("cp1252")))
        self.assertEqual(len(miss), 6)
        self.assertIn(("FO4_Minigun", "1st"), miss)
        self.assertIn(("FO4_LaserMusket", "3rd"), miss)

    def test_one_view_missing_is_named(self):
        t = table(list(rs.PORT_WEAPON_ANIM_KEYWORDS.values()), perspectives=("3rd",))
        self.assertEqual(sorted(rs.missing_weapon_rows(rs.parse_table(t))),
                         [("FO4_10mmPistol", "1st"), ("FO4_LaserMusket", "1st"), ("FO4_Minigun", "1st")])

    def test_a_row_with_an_actor_keyword_does_not_count_as_the_plain_set(self):
        t = rs.HEADER + row("Weapon", "1st", "AnimZeroG", "AnimGripHeavy, AnimMicrogun", G1, ["g"])
        miss = rs.missing_weapon_rows(rs.parse_table(t.encode("cp1252")), {"FO4_Minigun": ("AnimGripHeavy", "AnimMicrogun")})
        self.assertEqual(sorted(miss), [("FO4_Minigun", "1st"), ("FO4_Minigun", "3rd")])


class CloneTests(unittest.TestCase):
    def test_clone_is_byte_identical_and_checked(self):
        self.assertEqual(rs.clone_table(FULL), FULL)
        with self.assertRaises(ValueError):
            rs.clone_table(table([("AnimGripPistol", "AnimM1919")]))

    def test_tool_writes_the_table_under_the_port_race_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "humanrace.txt")
            with open(src, "wb") as f:
                f.write(FULL)
            out = os.path.join(tmp, "stage")
            res = subprocess.run([sys.executable, "-I", TOOL, "--source-file", src, "--out", out],
                                 capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            dst = os.path.join(out, "Meshes", "AnimTextData", "GeneratedSubgraphData", "fo4sf_parace.txt")
            with open(dst, "rb") as f:
                self.assertEqual(f.read(), FULL)
            self.assertIn("sha256=", res.stdout)
            self.assertIn("missing=0", res.stdout)

    def test_tool_refuses_a_table_that_lacks_a_weapon(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "humanrace.txt")
            with open(src, "wb") as f:
                f.write(rs.HEADER.encode("cp1252"))
            out = os.path.join(tmp, "stage")
            res = subprocess.run([sys.executable, "-I", TOOL, "--source-file", src, "--out", out],
                                 capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            self.assertFalse(os.path.exists(os.path.join(out, "Meshes")))


@unittest.skipUnless(os.path.isfile(SF_ANIM), "Starfield is not installed")
class GameDataTests(unittest.TestCase):
    def test_humanrace_table_holds_the_three_weapons_and_no_table_exists_for_the_port_race(self):
        from fo4sf.ba2 import Ba2
        b = Ba2(SF_ANIM)
        rows = rs.parse_table(b.read(rs.archive_path(rs.SOURCE_RACE_EDID)))
        self.assertEqual(rs.missing_weapon_rows(rows), [])
        self.assertIsNone(b.find(rs.archive_path(rs.PORT_RACE_EDID)))


if __name__ == "__main__":
    unittest.main()
