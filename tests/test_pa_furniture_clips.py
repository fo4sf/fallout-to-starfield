"""Synthetic unit tests for scripts/actors/convert_pa_furniture_clips.py and check_pa_furniture_clips.py.

Uses only synthetic skeletons, transforms, headers, sidecars, and archives — zero game data or local paths.
"""
from __future__ import annotations

import struct
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
for _p in (str(REPO / "src"), str(REPO / "scripts" / "actors")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import check_pa_furniture_clips as chk  # noqa: E402
import convert_pa_furniture_clips as conv  # noqa: E402
from fo4sf import actor_anim as aa  # noqa: E402
from fo4sf import hkanim  # noqa: E402
from fo4sf.ba2 import Ba2  # noqa: E402


def _make_synthetic_af_header(
    frames: int,
    bones: int = 3,
    version: int = 5,
    kind: int = 2,
    root_t: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bytes:
    buf = bytearray(0x40)
    struct.pack_into("<4f", buf, aa.HDR_ROOT_ROTATION, 1.0, 0.0, 0.0, 0.0)
    struct.pack_into("<3f", buf, aa.HDR_ROOT_TRANSLATION, *root_t)
    struct.pack_into("<4H", buf, aa.HDR_VERSION, version, bones, frames, kind)
    return bytes(buf)


class TestPaFurnitureClips(unittest.TestCase):
    def test_annotation_event_splitting_and_clamping(self) -> None:
        self.assertEqual(conv.split_annotation_event("SoundPlay.SynthCueA"), ("SoundPlay", "SynthCueA"))
        self.assertEqual(conv.split_annotation_event("FootStepRight"), ("FootStepRight", ""))
        self.assertEqual(conv.split_annotation_event("Toggle.NodeA:0"), ("Toggle", "NodeA:0"))

        raw = [("track0", [(0.0, "SoundPlay.Cue0"), (0.5, "FootStep"), (99.0, "EndMarker.Tail")])]
        ev = conv.annotations_to_afx_events(raw, num_frames=31, fps=30.0)
        self.assertEqual(
            ev,
            [
                (0, "SoundPlay", "Cue0"),
                (15, "FootStep", ""),
                (30, "EndMarker", "Tail"),
            ],
        )

    def test_skeleton_to_rig_bones_scaling(self) -> None:
        sk = hkanim.Skeleton(
            name="Root",
            bones=["Root", "Spine", "DoorHinge"],
            parents=[-1, 0, 1],
            lock_translation=[False, False, False],
            reference_pose=[
                ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0)),
                ((0.0, 0.0, 70.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0)),
                ((0.0, 35.0, 0.0), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0)),
            ],
        )
        bones = conv.skeleton_to_rig_bones(sk, unit=1.0 / 70.0, keys={"Root": 0})
        self.assertEqual(len(bones), 3)
        self.assertEqual(bones[0]["key"], 0)
        self.assertAlmostEqual(bones[1]["translation"][2], 1.0, places=6)
        self.assertAlmostEqual(bones[2]["translation"][1], 0.5, places=6)

    def test_rescale_root_translations(self) -> None:
        k = 0.9568
        frames = [
            [((0.0, 0.0, 0.0), aa.IDENTITY), ((0.0, 0.0, 0.94), aa.IDENTITY)],
            [((0.0, 1.08305 * k, 0.0), aa.IDENTITY), ((0.0, 0.1, 0.94), aa.IDENTITY)],
        ]
        rescaled = conv.rescale_root_translations(frames, 1.0 / k)
        # Input untouched
        self.assertAlmostEqual(frames[1][0][0][1], 1.08305 * k, places=6)
        # Root rescaled to exact 1.08305 m, non-root bone unchanged
        self.assertAlmostEqual(rescaled[1][0][0][1], 1.08305, places=6)
        self.assertEqual(rescaled[1][1], frames[1][1])
        with self.assertRaises(conv.ConvertError):
            conv.rescale_root_translations(frames, 0.0)
        with self.assertRaises(conv.ConvertError):
            conv.rescale_root_translations(frames, -1.0)

    def test_gnrl_ba2_v2_pack_verify_and_collision(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_pa_ba2_") as td:
            root = Path(td)
            ba2_a = root / "synth_a.ba2"
            ba2_b = root / "synth_b.ba2"
            ba2_c = root / "synth_c.ba2"
            entries_a = [
                ("meshes\\synth\\rig\\skeleton.rig", b"SYNTH_RIG_PAYLOAD_001"),
                ("meshes\\synth\\anim\\enter.af", _make_synthetic_af_header(31)),
                ("meshes\\synth\\anim\\enter.afx", aa.afx("Enter", "Enter.af", is_state=0)),
            ]
            rep = conv.pack_gnrl_ba2_v2(entries_a, ba2_a)
            self.assertEqual(rep["entries"], 3)
            self.assertEqual(conv.verify_ba2_entry_hashes(ba2_a), 3)

            arc = Ba2(str(ba2_a))
            self.assertEqual(len(arc.entries), 3)
            self.assertEqual(arc.read("meshes/synth/rig/skeleton.rig"), b"SYNTH_RIG_PAYLOAD_001")

            conv.pack_gnrl_ba2_v2([("meshes\\other\\clip.af", b"OTHER")], ba2_b)
            self.assertEqual(chk.check_ba2_collisions(arc.names, [ba2_a, ba2_b], self_ba2_path=ba2_a), [])

            conv.pack_gnrl_ba2_v2([("meshes\\synth\\anim\\enter.af", b"CLASH")], ba2_c)
            errs = chk.check_ba2_collisions(arc.names, [ba2_c], self_ba2_path=ba2_a)
            self.assertEqual(len(errs), 1)
            self.assertIn("collision", errs[0].lower())

            with self.assertRaises(conv.ConvertError):
                conv.pack_gnrl_ba2_v2([("meshes\\dup.af", b"A"), ("MESHES/DUP.AF", b"B")], root / "dup.ba2")

    def test_af_header_and_afx_gate_pass_and_planted_faults(self) -> None:
        src_frames = 61
        src_dur = 2.0
        src_events = [(0.0, "SoundPlay.SynthEnter"), (1.0, "FootRight")]
        src_root = (0.0, 1.08305, 0.0)
        af_ok = _make_synthetic_af_header(src_frames, bones=3, root_t=src_root)
        afx_ok = aa.afx(
            "SynthEnter",
            "SynthEnter.af",
            is_state=0,
            events=conv.hkx_events_to_afx_events(src_events, src_frames),
            flags=["Animation Driven"],
        )

        # Clean pass with required flag and matching root travel
        self.assertEqual(
            chk.check_af_against_source(
                af_ok, afx_ok, src_frames, src_dur, src_events,
                "SynthEnter.af", "SynthEnter", 0,
                expected_bones=3, calumi_frames=src_frames,
                expected_flags=["Animation Driven"],
                require_animation_driven=True,
                src_root_end_m=src_root,
                root_travel_tol_cm=0.1,
            ),
            [],
        )

        # Planted fault: missing Animation Driven flag on moving clip
        afx_no_flag = aa.afx(
            "SynthEnter", "SynthEnter.af", is_state=0,
            events=conv.hkx_events_to_afx_events(src_events, src_frames),
        )
        errs_flag = chk.check_af_against_source(
            af_ok, afx_no_flag, src_frames, src_dur, src_events,
            "SynthEnter.af", "SynthEnter", 0,
            expected_bones=3, require_animation_driven=True,
            src_root_end_m=src_root,
        )
        self.assertTrue(any("animation driven" in e.lower() for e in errs_flag))

        # Planted fault: disallowed Animation Driven flag on static clip
        errs_forbid = chk.check_af_against_source(
            _make_synthetic_af_header(src_frames, bones=3, root_t=(0.0, 0.0, 0.0)),
            afx_ok, src_frames, src_dur, src_events,
            "SynthEnter.af", "SynthEnter", 0,
            expected_bones=3, forbid_animation_driven=True,
            src_root_end_m=(0.0, 0.0, 0.0),
        )
        self.assertTrue(any("disallowed" in e.lower() for e in errs_forbid))

        # Planted fault: root travel gap > 0.1 cm (e.g. 4.67 cm shortfall)
        af_short = _make_synthetic_af_header(src_frames, bones=3, root_t=(0.0, 1.03630, 0.0))
        errs_rt = chk.check_af_against_source(
            af_short, afx_ok, src_frames, src_dur, src_events,
            "SynthEnter.af", "SynthEnter", 0,
            expected_bones=3, require_animation_driven=True,
            src_root_end_m=src_root, root_travel_tol_cm=0.1,
        )
        self.assertTrue(any("root travel" in e.lower() for e in errs_rt))

        # Planted fault: header frame count altered by +2
        af_plus2 = bytearray(af_ok)
        struct.pack_into("<H", af_plus2, aa.HDR_FRAMES, src_frames + 2)
        errs_plus2 = chk.check_af_against_source(
            bytes(af_plus2), afx_ok, src_frames, src_dur, src_events,
            "SynthEnter.af", "SynthEnter", 0, expected_bones=3, calumi_frames=src_frames,
        )
        self.assertTrue(any("frames" in e.lower() for e in errs_plus2))

        # Planted fault: CALUMI read-back frame mismatch
        errs_cal = chk.check_af_against_source(
            af_ok, afx_ok, src_frames, src_dur, src_events,
            "SynthEnter.af", "SynthEnter", 0, expected_bones=3, calumi_frames=src_frames - 1,
        )
        self.assertTrue(any("calumi" in e.lower() for e in errs_cal))

        # Planted fault: mismatched .afx filename
        afx_bad_name = aa.afx(
            "SynthEnter", "WrongName.af", is_state=0,
            events=conv.hkx_events_to_afx_events(src_events, src_frames),
        )
        errs_fn = chk.check_af_against_source(
            af_ok, afx_bad_name, src_frames, src_dur, src_events,
            "SynthEnter.af", "SynthEnter", 0, expected_bones=3,
        )
        self.assertTrue(any("filename" in e.lower() for e in errs_fn))

        # Planted fault: missing event in .afx
        afx_no_ev = aa.afx("SynthEnter", "SynthEnter.af", is_state=0, events=())
        errs_ev = chk.check_af_against_source(
            af_ok, afx_no_ev, src_frames, src_dur, src_events,
            "SynthEnter.af", "SynthEnter", 0, expected_bones=3,
        )
        self.assertTrue(any("event count" in e.lower() for e in errs_ev))

    def test_loose_stage_standalone_ba2_and_pack_tsv(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_pa_loose_") as td:
            root = Path(td)
            loose = root / "loose"
            items = [
                ("meshes\\synth\\rig\\skeleton.rig", b"SYNTH_RIG_01"),
                ("meshes\\synth\\anim\\enter.af", _make_synthetic_af_header(16)),
                ("meshes\\synth\\anim\\enter.afx", aa.afx("Enter", "Enter.af", is_state=0)),
            ]
            for rel, raw in items:
                p = loose / Path(*rel.split("\\"))
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(raw)

            tsv = root / "pack-paths.tsv"
            n_rows = conv.write_pack_paths_tsv(items, tsv)
            self.assertEqual(n_rows, 3)

            stage, ba2_hits = chk._open_loose_source(loose)
            self.assertEqual(ba2_hits, [])
            self.assertEqual(chk.find_standalone_ba2s(root), [])
            self.assertEqual(chk.check_pack_paths_tsv(tsv, stage), [])

            # Mutate one file -> pack TSV check catches digest mismatch
            (loose / "meshes" / "synth" / "rig" / "skeleton.rig").write_bytes(b"SYNTH_RIG_99")
            errs = chk.check_pack_paths_tsv(tsv, stage)
            self.assertTrue(any("sha256" in e.lower() for e in errs))

            # Drop a standalone .ba2 inside loose -> detected
            (loose / "orphan.ba2").write_bytes(b"BTDX")
            _stage2, ba2_hits2 = chk._open_loose_source(loose)
            self.assertEqual(ba2_hits2, ["orphan.ba2"])
            self.assertEqual(chk.find_standalone_ba2s(root), [str(Path("loose") / "orphan.ba2")])

    def test_measure_vanilla_afx_baseline_synthetic_ba2(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_pa_van_") as td:
            van_ba2 = Path(td) / "synth_van_anims.ba2"
            entries = [
                ("meshes\\actors\\human\\animations\\furniture\\chair\\enterfromstand.af",
                 _make_synthetic_af_header(30, bones=82, root_t=(0.0, 0.8, 0.0))),
                ("meshes\\actors\\human\\animations\\furniture\\chair\\enterfromstand.afx",
                 aa.afx("EnterFromStand", "EnterFromStand.af", is_state=0, flags=["Animation Driven"])),
                ("meshes\\actors\\human\\animations\\furniture\\chair\\exittostand.af",
                 _make_synthetic_af_header(30, bones=82, root_t=(0.0, -0.8, 0.0))),
                ("meshes\\actors\\human\\animations\\furniture\\chair\\exittostand.afx",
                 aa.afx("ExitToStand", "ExitToStand.af", is_state=0, flags=["Animation Driven"])),
                ("meshes\\actors\\human\\_1stperson\\animations\\furniture\\bench\\activate.af",
                 _make_synthetic_af_header(20, bones=76, root_t=(0.0, 0.0, 0.0))),
                ("meshes\\actors\\human\\_1stperson\\animations\\furniture\\bench\\activate.afx",
                 aa.afx("Activate", "Activate.af", is_state=0)),
                ("meshes\\furniture\\bench\\animations\\open.af",
                 _make_synthetic_af_header(20, bones=10, root_t=(0.0, 0.0, 0.0))),
                ("meshes\\furniture\\bench\\animations\\open.afx",
                 aa.afx("Open", "Open.af", is_state=0)),
            ]
            conv.pack_gnrl_ba2_v2(entries, van_ba2)
            baseline = chk.measure_vanilla_afx_baseline(Ba2(str(van_ba2)))
            self.assertTrue(baseline["require_animation_driven_on_moving_3p"])
            self.assertTrue(baseline["forbid_animation_driven_on_static_1p"])
            self.assertTrue(baseline["forbid_animation_driven_on_frame"])
            self.assertEqual(baseline["counts"]["human_3p_moving_enter_exit"]["animation_driven"], 2)

    def test_fact_sheet_speculative_tag_gate(self) -> None:
        clean = "# Synthetic Sheet\n| clip | frames | tag |\n|---|---|---|\n| enter | 31 | READ |\n| trace | 31 | MEASURED |\n"
        self.assertEqual(chk.check_fact_sheet_text(clean), [])

        bad_tok = "ASSU" + "MED"
        planted = clean + f"| exit | 15 | {bad_tok} |\n"
        errs = chk.check_fact_sheet_text(planted)
        self.assertEqual(len(errs), 1)
        self.assertIn("speculative tag", errs[0].lower())

    @unittest.skipIf(aa.find_dll() is None, "CALUMI.Animation.dll not present in environment")
    def test_synthetic_calumi_rig_and_clip_roundtrip(self) -> None:
        cal = aa.Calumi()
        bones = aa.validate_bones(
            [
                {"name": "Root", "parent": -1, "translation": (0.0, 0.0, 0.0), "rotation": aa.IDENTITY, "key": 0},
                {"name": "COM", "parent": 0, "translation": (0.0, 0.0, 1.0), "rotation": aa.IDENTITY, "key": 9},
                {"name": "Hinge", "parent": 1, "translation": (0.0, -0.2, 0.3), "rotation": aa.IDENTITY},
            ]
        )
        n_frames = 16
        poses = {
            "Hinge": [
                ((0.0, -0.2, 0.3), aa.q_from_axis_angle((1.0, 0.0, 0.0), 0.1 * f))
                for f in range(n_frames)
            ]
        }
        blocks = aa.build_blocks(bones, poses, n_frames, keys_are="local")
        with tempfile.TemporaryDirectory(prefix="test_pa_calumi_") as td:
            root = Path(td)
            rig_p = cal.write_rig(bones, root / "skeleton.rig", name="SynthRig")
            af_p = cal.write_clip(bones, blocks, n_frames, root / "synth_enter.af", name="synth_enter")
            afx_bytes = aa.afx(
                "SynthEnter", "SynthEnter.af", is_state=0,
                events=[(0, "Cue", "Open")], flags=["Animation Driven"],
            )
            rc = cal.read_clip(str(rig_p), str(af_p))
            self.assertEqual(rc["frame_count"], n_frames)
            errs = chk.check_af_against_source(
                af_p.read_bytes(), afx_bytes, n_frames, (n_frames - 1) / 30.0, [(0.0, "Cue.Open")],
                "SynthEnter.af", "SynthEnter", 0, expected_bones=3, calumi_frames=rc["frame_count"],
                expected_flags=["Animation Driven"], require_animation_driven=True,
                src_root_end_m=(0.0, 0.0, 0.0),
            )
            self.assertEqual(errs, [])


if __name__ == "__main__":
    unittest.main()
