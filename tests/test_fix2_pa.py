"""Fix batch "fix2" (14 Dec 2026), lane "pa": power armor made usable.

Pure stdlib, synthetic data only (the plugin tests build from the builder's own synthetic fixture and are skipped
without the dotnet SDK). The Papyrus functions under test are the real ones, run through the same translator and
fakes as tests/test_trace_pa_concord.py. Every class here fails on the tree as it stood at the fix1 integration
head and passes after this batch:

  1. the packer packs the armor race's weapon animation table itself (fix1 put it into the archive by hand, so a
     rebuild from the repository lost it), and refuses the two wrong combinations
  2. the plugin builder can give the armor race Starfield's own "template race" shape, and gives the frame
     first-person arms (a stand-in until Fallout 4's own first-person frame mesh is converted)
  3. the frame keeps its own core: another frame's core does not count
  4. leaving the suit stands the frame in front of the player (the player at its back), by Fallout 4's distance
  5. the two entry hints, shown once each, the second counted by the 1 s check
  6. the fall rule is read back and a lost perk is put back
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts" / "powerarmor"))

from fo4sf.powerarmor import port_spec  # noqa: E402
from fo4sf.powerarmor import race_subgraphs as rs  # noqa: E402
import make_power_armor_port as mport  # noqa: E402
from tests import test_pa_race_subgraphs as trs  # noqa: E402
from tests import test_r11_cell_independent_quest as r11  # noqa: E402
from tests import test_trace_pa_concord as t  # noqa: E402

PORT_PSC = REPO_ROOT / "scripts" / "powerarmor" / "port" / "FO4SF_PAPortQuest.psc"
PROGRAM_CS = REPO_ROOT / "dotnet" / "PowerArmorPort" / "Program.cs"
CSPROJ = REPO_ROOT / "dotnet" / "PowerArmorPort" / "PowerArmorPort.csproj"
PARITY_MD = REPO_ROOT / "docs" / "powerarmor" / "PARITY.md"
TABLE_ENTRY = "meshes/animtextdata/generatedsubgraphdata/fo4sf_parace.txt"


def _lines(h, word):
    return [ln for ln in h.logs if ln.startswith(word)]


def _in_suit(h=None) -> t._Port:
    h = h or t._roof_ready()
    h.press(h.frame)
    h.fire("TIMER_PRESS1")
    h.press(h.frame)
    h.fire("TIMER_PRESS2")
    assert h.ns["InSuit"]
    return h


# ----------------------------------------------------------------------------------------------- 1. the packer

class RaceTableRules(unittest.TestCase):
    def test_the_entry_name_is_the_one_the_game_builds_from_the_race_editor_id(self):
        self.assertEqual(rs.archive_entry(), TABLE_ENTRY)
        self.assertEqual(rs.archive_entry("HumanRace"), "meshes/animtextdata/generatedsubgraphdata/humanrace.txt")

    def test_table_mode_needs_exactly_one_table_and_template_mode_none(self):
        other = ["scripts/fo4sf_paportquest.pex", "meshes/fo4sf/powerarmor/frame.nif"]
        self.assertEqual(rs.check_archive_names(other + [TABLE_ENTRY], rs.MODE_TABLE), [])
        self.assertEqual(rs.check_archive_names(other, rs.MODE_TEMPLATE), [])
        self.assertTrue(rs.check_archive_names(other, rs.MODE_TABLE))
        self.assertTrue(rs.check_archive_names(other + [TABLE_ENTRY], rs.MODE_TEMPLATE))
        # the name is compared the way an archive stores it: any case, either slash
        self.assertEqual(rs.check_archive_names(["Meshes\\AnimTextData\\GeneratedSubgraphData\\FO4SF_PARace.txt"],
                                                rs.MODE_TABLE), [])
        self.assertTrue(rs.check_archive_names(other, "something_else"))

    def test_what_goes_into_the_pack_for_each_mode(self):
        self.assertEqual(rs.table_for_pack(rs.MODE_TABLE, trs.FULL), trs.FULL)
        self.assertIsNone(rs.table_for_pack(rs.MODE_TEMPLATE, None))
        with self.assertRaises(ValueError):
            rs.table_for_pack(rs.MODE_TABLE, None)                 # the fault fix1 left open: a pack with no table
        with self.assertRaises(ValueError):
            rs.table_for_pack(rs.MODE_TEMPLATE, trs.FULL)
        with self.assertRaises(ValueError):
            rs.table_for_pack(rs.MODE_TABLE, rs.HEADER.encode("cp1252"))   # a table without our three guns

    def test_the_two_mode_names_map_to_the_builders_two_shapes(self):
        self.assertEqual(rs.BUILDER_SHAPE, {"table": "own", "template": "template"})
        text = PROGRAM_CS.read_text(encoding="utf-8")
        self.assertIn('RaceSubgraphsOwn = "own", RaceSubgraphsTemplate = "template"', text)


class _Synthetic:
    """A made-up extracted pack root and a made-up compile folder (no game data)."""

    def __init__(self, tmp: Path, with_old_table=True):
        self.assets = tmp / "assets"
        self.pex = tmp / "pex"
        for rel in port_spec.EXPECTED_PA_NIFS:
            p = self.assets / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"Gamebryo File Format synthetic " + rel.encode())
        (self.assets / "interface").mkdir()
        (self.assets / port_spec.REQUIRED_HUD_SWF).write_bytes(b"FWS synthetic")
        (self.assets / "geometries" / "aa").mkdir(parents=True)
        (self.assets / "geometries" / "aa" / "bb.mesh").write_bytes(b"mesh")
        (self.assets / "materials").mkdir()
        (self.assets / "materials" / "m.mat").write_bytes(b"{}")
        (self.assets / "scripts").mkdir()
        self.pex.mkdir()
        for rel in port_spec.REQUIRED_PEX_FILES:
            name = Path(rel).name
            (self.assets / "scripts" / name).write_bytes(b"OLD " + name.encode())
            (self.pex / name).write_bytes(b"NEW " + name.encode())
        if with_old_table:
            old = self.assets.joinpath(*TABLE_ENTRY.split("/"))
            old.parent.mkdir(parents=True, exist_ok=True)
            old.write_bytes(b"STALE TABLE")


class MainArchivePack(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="fo4sf-fix2-pa-")
        self.tmp = Path(self._td.name)
        self.syn = _Synthetic(self.tmp)

    def tearDown(self):
        self._td.cleanup()

    def test_table_mode_packs_the_new_table_and_the_new_scripts(self):
        root = self.tmp / "pack-a"
        info = mport.assemble_main_pack(self.syn.assets, self.syn.pex, root, rs.MODE_TABLE, trs.FULL)
        self.assertEqual(info["problems"], [])
        self.assertIn(TABLE_ENTRY, info["entries"])
        self.assertEqual(root.joinpath(*TABLE_ENTRY.split("/")).read_bytes(), trs.FULL)   # never the stale one
        for rel in port_spec.REQUIRED_PEX_FILES:
            self.assertTrue(root.joinpath(*rel.split("/")).read_bytes().startswith(b"NEW "), rel)
        self.assertEqual(len(info["entries"]), len(port_spec.EXPECTED_PA_NIFS) + 1 + 2 + 3 + 1)

    def test_template_mode_packs_no_table_even_when_the_old_pack_had_one(self):
        root = self.tmp / "pack-b"
        info = mport.assemble_main_pack(self.syn.assets, self.syn.pex, root, rs.MODE_TEMPLATE, None)
        self.assertEqual(info["problems"], [])
        self.assertNotIn(TABLE_ENTRY, info["entries"])
        self.assertFalse(root.joinpath(*TABLE_ENTRY.split("/")).exists())

    def test_a_pack_root_is_never_reused_and_a_missing_script_is_named(self):
        root = self.tmp / "pack-c"
        mport.assemble_main_pack(self.syn.assets, self.syn.pex, root, rs.MODE_TEMPLATE, None)
        with self.assertRaises(FileExistsError):
            mport.assemble_main_pack(self.syn.assets, self.syn.pex, root, rs.MODE_TEMPLATE, None)
        (self.syn.pex / "fo4sf_paportquest.pex").unlink()
        with self.assertRaises(FileNotFoundError):
            mport.assemble_main_pack(self.syn.assets, self.syn.pex, self.tmp / "pack-d", rs.MODE_TEMPLATE, None)

    def _run(self, *extra):
        calls = []

        def fake_build(_exe, root_dir, folders, out_ba2, fmt):
            calls.append((sorted(mport.pack_root_entries(Path(root_dir))), list(folders), fmt))
            Path(out_ba2).parent.mkdir(parents=True, exist_ok=True)
            Path(out_ba2).write_bytes(b"BTDX synthetic")

        keep = (mport.build_ba2, mport.archive_names)
        mport.build_ba2 = fake_build
        mport.archive_names = lambda _p: calls[-1][0]
        try:
            rc = mport.main(["main-archive", "--assets-root", str(self.syn.assets), "--pex-dir", str(self.syn.pex),
                             "--work-dir", str(self.tmp / "work"), "--out-dir", str(self.tmp / "out"),
                             "--archive2", str(self.tmp / "no-archive2.exe"), *extra])
        finally:
            mport.build_ba2, mport.archive_names = keep
        return rc, calls

    def test_command_refuses_a_table_build_without_a_table_before_anything_is_packed(self):
        rc, calls = self._run("--race-subgraphs", "table")
        self.assertEqual((rc, calls), (2, []))
        self.assertFalse((self.tmp / "out").exists())

    def test_command_packs_the_table_in_table_mode_and_refuses_it_in_template_mode(self):
        table = self.tmp / "table.txt"
        table.write_bytes(trs.FULL)
        rc, calls = self._run("--race-subgraphs", "table", "--race-table", str(table))
        self.assertEqual(rc, 0)
        entries, folders, fmt = calls[0]
        self.assertIn(TABLE_ENTRY, entries)
        self.assertEqual((sorted(f.lower() for f in folders), fmt),
                         (["geometries", "interface", "materials", "meshes", "scripts"], "General"))
        self._td2 = tempfile.TemporaryDirectory(prefix="fo4sf-fix2-pa-")
        self.addCleanup(self._td2.cleanup)
        self.tmp = Path(self._td2.name)
        self.syn = _Synthetic(self.tmp)
        rc, calls = self._run("--race-subgraphs", "template", "--race-table", str(table))
        self.assertEqual((rc, calls), (2, []))


class FullStagePacksTheTable(unittest.TestCase):
    """The full stage command (plugins, both archives, installer files) on synthetic folders."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory(prefix="fo4sf-fix2-pa-stage-")
        self.tmp = Path(self._td.name)
        self.syn = _Synthetic(self.tmp, with_old_table=False)
        self.build = self.tmp / "build"
        (self.build / "plugins").mkdir(parents=True)
        for name in (port_spec.PORT_PLUGIN, port_spec.DFOB_PLUGIN):
            (self.build / "plugins" / name).write_bytes(b"TES4 synthetic " + name.encode())
        shutil.copytree(self.syn.pex, self.build / "scripts")
        (self.build / "pack_data" / "textures" / "fo4sf").mkdir(parents=True)
        (self.build / "pack_data" / "textures" / "fo4sf" / "x.dds").write_bytes(b"DDS ")
        self.calls = []

    def tearDown(self):
        self._td.cleanup()

    def _stage(self, **race):
        def fake_build(_exe, root_dir, folders, out_ba2, fmt):
            self.calls.append((sorted(mport.pack_root_entries(Path(root_dir))), [f.lower() for f in folders], fmt))
            Path(out_ba2).write_bytes(b"BTDX synthetic " + fmt.encode())

        keep = mport.build_ba2
        mport.build_ba2 = fake_build
        try:
            return mport.stage_all(SimpleNamespace(
                build_dir=str(self.build), stage_dir=str(self.tmp / "stage"),
                reuse_assets_dir=str(self.syn.assets), parig_assets_dir=str(self.syn.assets),
                archive2=str(self.tmp / "no-archive2.exe"), install_work_dir=str(self.tmp / "iw"),
                removed_root=str(self.tmp / "removed"), private_header_text="", **race))
        finally:
            mport.build_ba2 = keep

    def test_stage_puts_the_table_into_the_main_archive(self):
        table = self.tmp / "table.txt"
        table.write_bytes(trs.FULL)
        self.assertEqual(self._stage(race_subgraphs="table", race_table=str(table), animations_ba2=""), 0)
        main_call = next(c for c in self.calls if c[2] == "General")
        self.assertIn(TABLE_ENTRY, main_call[0])
        self.assertIn("meshes", main_call[1])
        packed = (self.build / "pack_data").joinpath(*TABLE_ENTRY.split("/"))
        self.assertEqual(packed.read_bytes(), trs.FULL)

    def test_stage_refuses_a_table_build_without_a_table_and_packs_nothing(self):
        self.assertEqual(self._stage(race_subgraphs="table", race_table="", animations_ba2=""), 2)
        self.assertEqual(self.calls, [])

    def test_stage_in_template_mode_packs_no_table(self):
        self.assertEqual(self._stage(race_subgraphs="template", race_table="", animations_ba2=""), 0)
        main_call = next(c for c in self.calls if c[2] == "General")
        self.assertNotIn(TABLE_ENTRY, main_call[0])


# ----------------------------------------------------------------------------------------------- 2. the plugin

def _subs(rec):
    return [(s if isinstance(s, str) else s.decode("latin-1"), d) for s, d in rec.subs]


class PluginShapes(unittest.TestCase):
    """Built from the builder's own synthetic Starfield.esm (two made-up sub-graph blocks on its HumanRace)."""

    @classmethod
    def setUpClass(cls):
        if shutil.which("dotnet") is None:
            raise unittest.SkipTest("dotnet SDK not available")
        cls._td = tempfile.TemporaryDirectory(prefix="fo4sf-fix2-pa-dotnet-")
        cls.tmp = Path(cls._td.name)
        pre = os.environ.get("FO4SF_PA_PORT_DLL")
        if pre and Path(pre).is_file():
            cls.dll = Path(pre)
        else:
            bdir = cls.tmp / "dotnet-build"
            r = subprocess.run(
                ["dotnet", "build", str(CSPROJ), "-c", "Release",
                 f"-p:BaseIntermediateOutputPath={bdir / 'obj'}{os.sep}", f"-p:BaseOutputPath={bdir / 'bin'}{os.sep}",
                 "-p:UseAppHost=false", "--nologo"], capture_output=True, text=True)
            if r.returncode != 0:
                raise AssertionError(f"dotnet build PowerArmorPort failed:\n{r.stdout}\n{r.stderr}")
            cls.dll = bdir / "bin" / "Release" / "net9.0" / "PowerArmorPort.dll"
        cls.fix = cls.tmp / "fixture"
        cls._run("fixture", str(cls.fix))
        cls.sf = cls.fix / "Starfield.esm"
        cls.out = {}
        for key, flags in (("own", ["--race-subgraphs", "own"]),
                           ("template", ["--race-subgraphs", "template"]),
                           ("noarms", ["--first-person-arms", "none"])):
            cls.out[key] = cls.tmp / ("out-" + key)
            cls._run("build", str(cls.sf), str(cls.out[key]), *flags)

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    @classmethod
    def _run(cls, *args, ok=True):
        r = subprocess.run(["dotnet", str(cls.dll), *args], capture_output=True, text=True)
        if ok and r.returncode != 0:
            raise AssertionError(f"PowerArmorPort {args[0]} failed:\n{r.stdout}\n{r.stderr}")
        return r

    def _records(self, key):
        from fo4sf.planet.esm import Plugin
        with Plugin(str(self.out[key] / port_spec.PORT_PLUGIN)) as p:
            return {(r.sig.decode("latin-1"), r.formid & 0xFFFFFF): _subs(r) for r in port_spec.iter_all_records(p)}

    def test_own_shape_keeps_the_copied_blocks_and_names_no_template_race(self):
        race = self._records("own")[("RACE", 0x802)]
        sigs = [s for s, _ in race]
        self.assertEqual(sigs.count("SGNM"), 2)
        self.assertNotIn("SRAC", sigs)

    def test_template_shape_names_humanrace_and_holds_no_block_of_its_own(self):
        race = self._records("template")[("RACE", 0x802)]
        sigs = [s for s, _ in race]
        self.assertEqual([d for s, d in race if s == "SRAC"], [(0x0000347D).to_bytes(4, "little")])
        for sig in ("SGNM", "SAPT", "SAKD", "STKD", "SRAF"):
            self.assertNotIn(sig, sigs)

    def test_nothing_but_the_race_differs_between_the_two_shapes(self):
        own, tmpl = self._records("own"), self._records("template")
        self.assertEqual(set(own), set(tmpl))
        self.assertEqual([k for k in own if own[k] != tmpl[k] and k[0] != "TES4"], [("RACE", 0x802)])

    def test_frame_has_first_person_arms_sleeve_and_hands_and_no_other_piece_has(self):
        recs = self._records("own")
        frame_addon = dict(recs[("ARMA", 0x830)])
        self.assertIn(b"Body_1st_M", frame_addon["MOD4"])
        self.assertIn(b"Body_1st_F", frame_addon["MOD5"])
        hands = dict(recs[("ARMA", 0x838)])
        self.assertIn(b"Gloves_M", hands["MOD4"])
        addons = [int.from_bytes(d, "little") & 0xFFFFFF for s, d in recs[("ARMO", 0x808)] if s == "MODL"]
        self.assertEqual(addons, [0x830, 0x838])
        for piece in range(0x831, 0x838):
            self.assertNotIn("MOD4", dict(recs[("ARMA", piece)]), hex(piece))

    def test_without_the_arms_switch_the_frame_is_as_before(self):
        recs = self._records("noarms")
        self.assertNotIn(("ARMA", 0x838), recs)
        self.assertNotIn("MOD4", dict(recs[("ARMA", 0x830)]))

    def test_fall_perk_entry_carries_its_entry_id_field(self):
        sigs = [s for s, _ in self._records("own")[("PERK", 0x81E)]]
        self.assertEqual(sigs[sigs.index("EPFT") + 1], "EPFB")

    def test_check_passes_both_shapes_and_names_the_shape(self):
        for key in ("own", "template"):
            r = self._run("check", str(self.out[key] / port_spec.PORT_PLUGIN),
                          str(self.out[key] / port_spec.DFOB_PLUGIN), str(self.sf))
            self.assertIn("all checks pass", r.stdout)
            self.assertIn(f"shape race_subgraphs={key} first_person_arms=spacesuit", r.stdout)

    def test_selftest_refuses_the_mixed_and_the_half_built_shapes(self):
        r = self._run("selftest", str(self.tmp / "selftest"))
        self.assertIn("6 broken-copy rejections", r.stdout)
        for line in ("names a template race and still holds", "and names no template race",
                     "carries no first-person hands addon"):
            self.assertIn(line, r.stdout)

    def test_python_verifier_still_passes_the_new_plugins(self):
        for key in ("own", "template"):
            problems, _info = port_spec.verify_add_only_esm(self.out[key] / port_spec.PORT_PLUGIN)
            self.assertEqual(problems, [], key)


# ----------------------------------------------------------------------------------------------- 3. the frame's own core

class FrameKeepsItsOwnCore(unittest.TestCase):
    def test_press_1_puts_the_core_into_that_frame(self):
        h = t._roof_ready()
        h.press(h.frame)
        self.assertEqual(h.ns["FrameChargeOf"](h.frame), 100.0)
        self.assertEqual(h.charge, 100.0)                          # the mission's once-a-second look reads this
        self.assertEqual(len(_lines(h, "frame_core frame=")), 1)
        self.assertIn("why=core_in", _lines(h, "frame_core frame=")[0])

    def test_leaving_the_suit_leaves_the_charge_in_the_frame_and_on_the_number(self):
        h = _in_suit()
        h.player.SetValue(h.charge_av, 40.0)                       # used up in the suit
        self.assertTrue(h.ns["RequestExit"]("test"))
        self.assertEqual(h.ns["FrameChargeOf"](h.frame), 40.0)
        self.assertEqual(h.charge, 40.0)
        self.assertIn("core_in_frame=40.0", _lines(h, "exit_complete")[0])

    def test_another_frame_does_not_get_the_first_frames_core(self):
        h = _in_suit()
        h.ns["RequestExit"]("test")
        h.clock += 5.0
        other = t._Ref("second_frame", -1800.0, -1500.0, 90.0)
        h.ns["HandleFramePress"](other)                            # no core in the pack, none in this frame
        self.assertEqual(h.ns["PressPhase"], 0)
        self.assertEqual(len(_lines(h, "press_refused reason=no_fusion_core")), 1)
        self.assertEqual(h.ns["FrameChargeOf"](other), 0.0)
        self.assertEqual(h.ns["FrameChargeOf"](h.frame), 100.0)    # the first frame kept its core
        h.press(h.frame)                                           # and takes the player back with one press
        self.assertEqual(h.ns["PressPhase"], 2)
        self.assertEqual(h.charge, 100.0)

    def test_a_core_put_into_a_second_frame_is_that_frames_core(self):
        h = _in_suit()
        h.player.SetValue(h.charge_av, 80.0)
        h.ns["RequestExit"]("test")
        h.clock += 5.0
        h.player.items[h.port_core] = 1
        other = t._Ref("second_frame", -1800.0, -1500.0, 90.0)
        h.ns["HandleFramePress"](other)
        self.assertEqual(h.ns["PressPhase"], 1)
        self.assertEqual((h.ns["FrameChargeOf"](other), h.ns["FrameChargeOf"](h.frame)), (100.0, 80.0))
        self.assertEqual(h.player.items[h.port_core], 0)

    def test_a_save_from_before_this_build_hands_its_number_to_the_first_frame_pressed(self):
        h = t._roof_ready(with_core=False)
        h.player.SetValue(h.charge_av, 60.0)                       # old save: a core "in the frame", lists empty
        self.assertIsNone(h.ns["FrameRefs"])
        h.press(h.frame)
        self.assertEqual(h.ns["PressPhase"], 2)
        self.assertEqual(h.ns["FrameChargeOf"](h.frame), 60.0)
        self.assertEqual(len(_lines(h, "frame_core frame=")), 1)
        self.assertIn("why=taken_over_from_old_save", _lines(h, "frame_core frame=")[0])

    def test_with_every_place_taken_a_new_frame_says_so_and_still_works_on_the_number(self):
        h = t._roof_ready()
        for i in range(8):
            self.assertGreaterEqual(h.ns["FrameSlot"](t._Ref(f"frame{i}"), True), 0)
        self.assertEqual(h.ns["FrameSlot"](h.frame, True), -1)
        self.assertEqual(len(_lines(h, "frame_core no_place")), 1)
        h.press(h.frame)                                           # press 1 still takes the core
        self.assertEqual((h.ns["PressPhase"], h.charge), (1, 100.0))

    def test_a_frame_that_no_longer_exists_frees_its_place(self):
        h = t._roof_ready()
        refs = [t._Ref(f"frame{i}") for i in range(8)]
        for r in refs:
            h.ns["FrameSlot"](r, True)
        h.ns["FrameRefs"][3] = None                                # the game cleared a deleted reference
        self.assertEqual(h.ns["FrameSlot"](h.frame, True), 3)
        self.assertEqual(h.ns["FrameChargeOf"](h.frame), 0.0)

    def test_the_mission_number_is_never_zeroed_by_an_exit(self):
        # DON'T REPEAT 1 of fix2: FO4SF_Min00Quest reads the player's charge number for "a core sits in the armor".
        body = r11._extract_fn(t._port_source(), "ExitSuit")[1]
        self.assertNotRegex(body, r"SetOwnAv\(p,\s*FusionChargeAvId,\s*0")


# ----------------------------------------------------------------------------------------------- 4. where the frame is left

class FrameLeftInFront(unittest.TestCase):
    def test_frame_stands_in_front_by_the_copied_distance_facing_the_players_way(self):
        for heading in (0.0, 90.0, 200.0, 351.0):
            h = _in_suit()
            h.player.x, h.player.y, h.player.heading = -2050.0, -1650.0, heading
            self.assertTrue(h.ns["RequestExit"]("test"))
            f = h.frame
            off = (f.x - h.player.x, f.y - h.player.y)
            fwd = (math.sin(math.radians(heading)), math.cos(math.radians(heading)))
            ahead = off[0] * fwd[0] + off[1] * fwd[1]
            self.assertAlmostEqual(ahead, 1.083, places=3, msg=f"not in front at heading {heading}")
            self.assertAlmostEqual(math.hypot(*off), 1.083, places=3)
            self.assertAlmostEqual(f.heading, heading)             # the player looks at the frame's back
            self.assertFalse(f.disabled)
            line = _lines(h, "frame_left ")[0]
            self.assertIn("ahead_m=1.083", line)
            self.assertIn("player_at_frame_back=true", line)

    def test_the_distance_is_fallout_4s_core_spot_in_metres(self):
        # 75.81 units straight behind the frame is where the player stands for the core; 70 units to our metre.
        self.assertAlmostEqual(float(t._state_value(PORT_PSC.read_text(encoding="utf-8"), "EXIT_FRAME_AHEAD")),
                               75.81 / 70.0, places=3)

    def test_the_player_is_not_moved_by_the_exit(self):
        h = _in_suit()
        h.player.x, h.player.y, h.player.heading = -2050.0, -1650.0, 123.0
        h.ns["RequestExit"]("test")
        self.assertEqual((h.player.x, h.player.y, h.player.heading), (-2050.0, -1650.0, 123.0))

    def test_the_frame_stands_upright_when_the_player_looks_down(self):
        # Second reader: MoveTo with "match rotation" copies the look pitch as well; the frame must not tip over.
        h = _in_suit()
        h.player.heading, h.player.pitch = 77.0, 35.0
        self.assertTrue(h.ns["RequestExit"]("test"))
        self.assertEqual(getattr(h.frame, "pitch", 0.0), 0.0)
        self.assertAlmostEqual(h.frame.heading, 77.0)

    def test_exit_order_pieces_race_frame_outfit_core(self):
        body = r11._extract_fn(t._port_source(), "ExitSuit")[1]
        order = [body.index(word) for word in ("RemoveAllPaPieces(p)", "p.SetRace(OrigRace)", "StandFrameAtExit(p)",
                                               "RestorePriorOutfit(p)", 'SetFrameCharge(ActiveFrameRef',
                                               "ApplyNoFallPerk(p, false)", "HudHandOffExit(p, reason)",
                                               "ReentryHoldUntil =")]
        self.assertEqual(order, sorted(order))


# ----------------------------------------------------------------------------------------------- 5. the two hints

class EntryHints(unittest.TestCase):
    FALL = "Power Armor soaks up damage. Falls cannot hurt you while you wear it."
    EXIT = "Hold [E] to climb out of the Power Armor."

    def test_fall_line_on_entry_and_the_way_out_line_8_s_later(self):
        h = _in_suit()
        self.assertEqual(h.notes, [self.FALL])
        h.poll(7)
        self.assertEqual(h.notes, [self.FALL])
        h.poll(1)
        self.assertEqual(h.notes, [self.FALL, self.EXIT])
        self.assertEqual(len(_lines(h, "hint shown=")), 2)

    def test_each_line_is_shown_once_per_game(self):
        h = _in_suit()
        h.poll(10)
        h.ns["RequestExit"]("test")
        h.clock += 5.0
        h.press(h.frame)
        h.fire("TIMER_PRESS2")
        self.assertTrue(h.ns["InSuit"])
        h.poll(20)
        self.assertEqual(h.notes, [self.FALL, self.EXIT])

    def test_the_count_stops_out_of_the_suit_and_goes_on_after_a_load(self):
        h = _in_suit()
        h.poll(3)
        h.ns["RequestExit"]("test")
        h.poll(30)                                                 # out of the suit: nothing is counted
        self.assertEqual(h.notes, [self.FALL])
        h.press(h.frame)
        h.fire("TIMER_PRESS2")
        h.player.equipped.append(h.frame_item)
        h.ns["Actor_OnPlayerLoadGame"](h.player)                   # a load in the middle of the count
        self.assertTrue(h.ns["InSuit"])
        h.poll(4)
        self.assertEqual(h.notes, [self.FALL])
        h.poll(1)
        self.assertEqual(h.notes, [self.FALL, self.EXIT])

    def test_the_second_line_is_not_a_timer(self):
        text = PORT_PSC.read_text(encoding="utf-8")
        self.assertNotRegex(text, r"TIMER_HINT")
        self.assertIn("TickEntryHints()", r11._extract_fn(t._port_source(), "Poll")[1])


# ----------------------------------------------------------------------------------------------- 6. the fall rule

class FallRule(unittest.TestCase):
    def _port(self):
        h = t._Port()
        perk = t._Form("FO4SF_PANoFallDamagePerk")
        h.player.perks = set()
        h.player.HasPerk = lambda pk: pk in h.player.perks
        h.player.AddPerk = lambda pk, _notify=False: h.player.perks.add(pk)
        h.player.RemovePerk = lambda pk: h.player.perks.discard(pk)
        own = h.ns["Own"]
        h.ns["Own"] = lambda local_id: perk if int(local_id) == 0x81E else own(local_id)
        maths = h.ns["Math"]
        r11._compile_papyrus(t._port_source(), ["ApplyNoFallPerk", "KeepNoFallPerk"], set(t._PORT_STATE), h.ns)
        h.ns["Math"] = maths
        return h, perk

    def test_the_line_says_what_was_read_back(self):
        h, perk = self._port()
        h.ns["ApplyNoFallPerk"](h.player, True)
        self.assertIn(perk, h.player.perks)
        self.assertEqual(_lines(h, "no_fall ")[-1], "no_fall want=true has=true")
        h.ns["ApplyNoFallPerk"](h.player, False)
        self.assertEqual(_lines(h, "no_fall ")[-1], "no_fall want=false has=false")
        h.player.AddPerk = lambda pk, _notify=False: None           # the game refuses the perk
        h.ns["ApplyNoFallPerk"](h.player, True)
        self.assertEqual(_lines(h, "no_fall ")[-1], "no_fall want=true has=false")

    def test_a_perk_lost_in_the_suit_is_put_back_by_the_1_s_check(self):
        h, perk = self._port()
        h.player.items[h.core_core] = 1
        h.poll()
        _in_suit(h)
        self.assertIn(perk, h.player.perks)
        h.player.perks.clear()                                     # something took it away
        h.poll()
        self.assertIn(perk, h.player.perks)
        self.assertEqual(_lines(h, "no_fall lost_and_readded"), ["no_fall lost_and_readded has=true"])
        h.poll(3)
        self.assertEqual(len(_lines(h, "no_fall lost_and_readded")), 1)

    def test_out_of_the_suit_the_check_adds_nothing(self):
        h, perk = self._port()
        h.poll(3)
        self.assertEqual(h.player.perks, set())
        self.assertEqual(_lines(h, "no_fall lost_and_readded"), [])

    def test_an_exit_that_runs_during_the_check_does_not_leave_the_perk_on(self):
        # Second reader: a call on the player lets an exit run in between. Two moments are tried: the exit lands
        # while the check asks "has the perk?", and while it adds the perk.
        for moment in ("asking", "adding"):
            h, perk = self._port()
            h.ns["InSuit"] = True

            def leave():
                h.ns["InSuit"] = False
                h.player.perks.discard(perk)                       # the exit's own "perk off"

            def has(pk, moment=moment, h=h, leave=leave):
                if moment == "asking" and h.ns["InSuit"]:
                    leave()
                return pk in h.player.perks

            def add(pk, _notify=False, moment=moment, h=h, leave=leave):
                if moment == "adding" and h.ns["InSuit"]:
                    leave()
                h.player.perks.add(pk)

            h.player.HasPerk, h.player.AddPerk = has, add
            h.ns["KeepNoFallPerk"](h.player)
            self.assertEqual(h.player.perks, set(), moment)
            self.assertEqual(_lines(h, "no_fall lost_and_readded"), [], moment)

    def test_the_plugin_builder_sets_falling_damage_to_nothing(self):
        text = PROGRAM_CS.read_text(encoding="utf-8")
        self.assertRegex(text, r"EntryType\.ModFallingDamage,\s*\n\s*Modification = PerkEntryPointModifyValue\.ModificationType\.Set,\s*\n\s*Value = 0f")
        self.assertIn("PerkEntryID = 0", text)


# ----------------------------------------------------------------------------------------------- parity lines

class ParityLines(unittest.TestCase):
    def test_fix2_lines_are_in_the_parity_table_with_evidence_and_gap(self):
        text = PARITY_MD.read_text(encoding="utf-8")
        rows = {m.group(1): ln for ln in text.splitlines()
                for m in [re.match(r"\|\s*(PA-\d\d)\s*\|", ln)] if m}
        for want in ("PA-08", "PA-09", "PA-10", "PA-11", "PA-12"):
            self.assertIn(want, rows)
            cells = [c.strip() for c in rows[want].strip().strip("|").split("|")]
            self.assertEqual(len(cells), 5, want)
            self.assertTrue(all(cells), want)
        self.assertNotRegex(text, r"0x[0-9A-Fa-f]{7,}")


if __name__ == "__main__":
    unittest.main()
