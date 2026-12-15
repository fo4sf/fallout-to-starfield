"""Synthetic unit tests for scripts/newgame/make_collision_only_nif.py."""
from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "newgame"))

import make_collision_only_nif as mcon
from fo4sf import nif as fo4sf_nif, sfnif


def _make_synthetic_visible_nif(
    root_name: bytes = b"synthetic_console_proxy",
    physics_blob: bytes = b"SYNTH_HAVOK_BLOB_0123456789ABCDEF",
    shape_count: int = 3,
    child_collision_blobs: list[bytes] | None = None,
) -> bytes:
    """Build a synthetic Starfield BS 173 NIF using sfnif.build_static_nif."""
    shapes = []
    for i in range(shape_count):
        shapes.append(
            sfnif.StaticShape(
                name=f"SyntheticPart:{i}".encode("ascii"),
                mesh_path=f"{i:020x}\\{i + 1:020x}".encode("ascii"),
                indices_size=12,
                num_verts=8,
                material_path=f"materials\\synthetic\\part_{i}.mat",
                sphere=(0.0, 0.0, 0.0, 1.0),
                box=(0.0, 0.0, 0.0, 0.5, 0.5, 0.5),
            )
        )
    nf = sfnif.build_static_nif(
        node_name=root_name,
        shapes=shapes,
        bs_version=173,
        collision_blob=physics_blob,
        child_collision_blobs=child_collision_blobs,
    )
    return fo4sf_nif.serialize(nf)


class MakeCollisionOnlyNifTests(unittest.TestCase):
    def test_strips_geometry_and_preserves_four_collision_blocks(self):
        blob = b"TAG0_SYNTHETIC_COLLISION_PAYLOAD_" + bytes(range(64))
        visible = _make_synthetic_visible_nif(physics_blob=blob, shape_count=4)
        before = mcon.inspect_nif(visible)
        self.assertEqual(before["block_count"], 4 + 3 * 4)
        self.assertEqual(before["geometry_blocks"], 4)
        self.assertFalse(before["is_collision_only"])

        stripped = mcon.strip_geometry_to_collision_only(visible)
        self.assertTrue(stripped.startswith(b"Gamebryo File Format, Version 20.2.0.7\n"))

        after = mcon.inspect_nif(stripped)
        self.assertTrue(after["is_collision_only"])
        self.assertEqual(after["block_count"], 4)
        self.assertEqual(after["geometry_blocks"], 0)
        self.assertEqual(after["collision_objects"], 1)
        self.assertEqual(after["physics_systems"], 1)
        self.assertEqual(
            after["type_counts"],
            {"NiNode": 1, "BSXFlags": 1, "bhkNPCollisionObject": 1, "bhkPhysicsSystem": 1},
        )
        self.assertEqual(after["strings"], ["synthetic_console_proxy", "BSX"])
        self.assertEqual(after["roots"], [0])

        # Cross-verify with fo4sf.nif.parse and inspect exact block links & physics bytes.
        parsed = fo4sf_nif.parse(stripped)
        self.assertEqual(len(parsed.blocks), 4)
        self.assertEqual(parsed.max_string_len, len(b"synthetic_console_proxy"))
        self.assertEqual(fo4sf_nif.node_children(parsed, 0), [])
        self.assertEqual(fo4sf_nif.footer_roots(parsed), [0])

        # Verify bhkNPCollisionObject target=0, data=3 and bhkPhysicsSystem payload byte-identical.
        tgt, fl, data_ref, body_id = struct.unpack_from("<iHiI", parsed.blocks[2], 0)
        self.assertEqual((tgt, fl, data_ref, body_id), (0, 0x80, 3, 0))
        self.assertEqual(parsed.blocks[3], struct.pack("<I", len(blob)) + blob)

        # Verify BSXFlags kept flags=0x2 and remapped string index 1 ("BSX").
        bsx_ni, bsx_fl = struct.unpack_from("<iI", parsed.blocks[1], 0)
        self.assertEqual(parsed.strings[bsx_ni], b"BSX")
        self.assertEqual(bsx_fl, 2)

    def test_idempotent_on_already_collision_only_nif(self):
        visible = _make_synthetic_visible_nif(shape_count=2)
        once = mcon.strip_geometry_to_collision_only(visible)
        twice = mcon.strip_geometry_to_collision_only(once)
        self.assertEqual(once, twice)

    def test_preserves_child_collision_nodes_and_remaps_indices(self):
        root_blob = b"ROOT_PHYSICS_PAYLOAD"
        child_blob = b"CHILD_PHYSICS_PAYLOAD_XYZ"
        visible = _make_synthetic_visible_nif(
            physics_blob=root_blob,
            shape_count=2,
            child_collision_blobs=[child_blob],
        )
        stripped = mcon.strip_geometry_to_collision_only(visible)
        after = mcon.inspect_nif(stripped)
        self.assertTrue(after["is_collision_only"])
        self.assertEqual(after["geometry_blocks"], 0)
        self.assertEqual(after["block_count"], 7)  # 4 root + 3 child (NiNode, bhkNPCollisionObject, bhkPhysicsSystem)
        self.assertEqual(after["collision_objects"], 2)
        self.assertEqual(after["physics_systems"], 2)

        parsed = fo4sf_nif.parse(stripped)
        self.assertEqual(fo4sf_nif.node_children(parsed, 0), [4])
        child_tgt, _fl, child_data, _bid = struct.unpack_from("<iHiI", parsed.blocks[5], 0)
        self.assertEqual((child_tgt, child_data), (4, 6))
        self.assertEqual(parsed.blocks[3], struct.pack("<I", len(root_blob)) + root_blob)
        self.assertEqual(parsed.blocks[6], struct.pack("<I", len(child_blob)) + child_blob)

    def test_prunes_geometry_only_child_ninode(self):
        # Build a NIF with root NiNode (with collision) -> child NiNode (geometry only, no collision).
        nf = fo4sf_nif.NifFile(
            endian=1, user_version=12, bs_version=173, author=b"\x00", unknown_int=0,
            export_script=b"\x00", sf_data=b"\x7a\x00",
        )
        s_root = nf.string_index(b"Root")
        s_bsx = nf.string_index(b"BSX")
        s_geom_node = nf.string_index(b"VisualOnlyBranch")
        s_shape = nf.string_index(b"DummyShape")
        ident = struct.pack("<3f9ff", 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1.0)
        # 0: Root NiNode (extra=[1], coll=2, children=[4])
        nf.add_block("NiNode", struct.pack("<iIiiI", s_root, 1, 1, -1, 0xE) + ident + struct.pack("<iIi", 2, 1, 4))
        # 1: BSXFlags
        nf.add_block("BSXFlags", struct.pack("<iI", s_bsx, 2))
        # 2: bhkNPCollisionObject
        nf.add_block("bhkNPCollisionObject", struct.pack("<iHiI", 0, 0x80, 3, 0))
        # 3: bhkPhysicsSystem
        blob = b"ONLY_ROOT_COLLISION"
        nf.add_block("bhkPhysicsSystem", struct.pack("<I", len(blob)) + blob)
        # 4: VisualOnlyBranch NiNode (no collision, child=[5])
        nf.add_block("NiNode", struct.pack("<iIiI", s_geom_node, 0, -1, 0xE) + ident + struct.pack("<iIi", -1, 1, 5))
        # 5: BSGeometry
        g = sfnif.BSGeometry(name_idx=s_shape)
        nf.add_block("BSGeometry", sfnif.build_bsgeometry(g))
        nf.footer = struct.pack("<II", 1, 0)

        stripped = mcon.strip_geometry_to_collision_only(fo4sf_nif.serialize(nf))
        after = mcon.inspect_nif(stripped)
        self.assertEqual(after["block_count"], 4)
        self.assertEqual(after["strings"], ["Root", "BSX"])
        self.assertEqual(after["geometry_blocks"], 0)
        self.assertTrue(after["is_collision_only"])

    def test_refuses_invalid_or_collisionless_inputs(self):
        with self.assertRaises(mcon.NifFormatError):
            mcon.strip_geometry_to_collision_only(b"not a nif at all")

        # Non-Starfield BS 130 header refused
        fo4_hdr = fo4sf_nif.NifFile(bs_version=130)
        with self.assertRaises(mcon.NifFormatError):
            mcon.strip_geometry_to_collision_only(fo4sf_nif.serialize(fo4_hdr))

        # Starfield NIF with geometry but no collision refused
        no_coll = sfnif.build_static_nif(
            node_name=b"NoCollisionProp",
            shapes=[
                sfnif.StaticShape(
                    name=b"Box",
                    mesh_path=b"00000000000000000001\\00000000000000000002",
                    indices_size=6,
                    num_verts=4,
                    material_path="materials\\synthetic\\box.mat",
                    sphere=(0.0, 0.0, 0.0, 1.0),
                    box=(0.0, 0.0, 0.0, 0.5, 0.5, 0.5),
                )
            ],
            bs_version=173,
            collision_blob=None,
        )
        with self.assertRaises(mcon.NifFormatError):
            mcon.strip_geometry_to_collision_only(fo4sf_nif.serialize(no_coll))

    def test_cli_convert_and_check_fail_then_pass(self):
        script = ROOT / "scripts" / "newgame" / "make_collision_only_nif.py"
        with tempfile.TemporaryDirectory(prefix="fo4sf-coll-nif-") as td:
            in_path = Path(td) / "visible.nif"
            out_path = Path(td) / "collision_only.nif"
            in_path.write_bytes(_make_synthetic_visible_nif(shape_count=2))

            # --check MUST FAIL on visible NIF
            r_fail = subprocess.run([sys.executable, "-I", "-B", str(script), "--check", str(in_path)],
                                    capture_output=True, text=True)
            self.assertEqual(r_fail.returncode, 1)
            self.assertIn("FAIL:", r_fail.stderr)

            # Convert
            r_conv = subprocess.run([sys.executable, "-I", "-B", str(script), str(in_path), str(out_path), "--json"],
                                    capture_output=True, text=True)
            self.assertEqual(r_conv.returncode, 0, msg=r_conv.stderr)
            info = json.loads(r_conv.stdout)
            self.assertTrue(info["is_collision_only"])
            self.assertEqual(info["block_count"], 4)

            # --check MUST PASS on stripped NIF
            r_pass = subprocess.run([sys.executable, "-I", "-B", str(script), "--check", str(out_path)],
                                    capture_output=True, text=True)
            self.assertEqual(r_pass.returncode, 0, msg=r_pass.stderr)
            self.assertIn("PASS:", r_pass.stdout)

    def test_refuses_animated_controller_and_behavior_graph_nifs(self):
        clean = mcon.strip_geometry_to_collision_only(_make_synthetic_visible_nif(shape_count=1))

        # Attached NiControllerManager on root NiNode must be refused
        nf_ctrl = fo4sf_nif.parse(clean)
        ctrl_idx = nf_ctrl.add_block("NiControllerManager", b"\x00" * 16)
        nv = mcon._parse_ninode(nf_ctrl.blocks[0])
        nv.controller = ctrl_idx
        nf_ctrl.blocks[0] = mcon._build_ninode(nv)
        with self.assertRaises(mcon.NifFormatError):
            mcon.strip_geometry_to_collision_only(fo4sf_nif.serialize(nf_ctrl))

        # BSBehaviorGraphExtraData must be refused
        nf_bg = fo4sf_nif.parse(clean)
        bg_idx = nf_bg.add_block("BSBehaviorGraphExtraData", struct.pack("<iiB", 0, 0, 0))
        nv_bg = mcon._parse_ninode(nf_bg.blocks[0])
        nv_bg.extra_refs.append(bg_idx)
        nf_bg.blocks[0] = mcon._build_ninode(nv_bg)
        with self.assertRaises(mcon.NifFormatError):
            mcon.strip_geometry_to_collision_only(fo4sf_nif.serialize(nf_bg))

    def test_refuses_corrupted_physics_system_framing(self):
        clean = mcon.strip_geometry_to_collision_only(_make_synthetic_visible_nif(shape_count=1))

        # Empty 0-byte bhkPhysicsSystem payload refused
        nf_empty = fo4sf_nif.parse(clean)
        nf_empty.blocks[3] = struct.pack("<I", 0)
        with self.assertRaises(mcon.NifFormatError):
            mcon.strip_geometry_to_collision_only(fo4sf_nif.serialize(nf_empty))

        # Mismatched length prefix refused
        nf_badlen = fo4sf_nif.parse(clean)
        nf_badlen.blocks[3] = struct.pack("<I", 9999) + b"SHORT"
        with self.assertRaises(mcon.NifFormatError):
            mcon.strip_geometry_to_collision_only(fo4sf_nif.serialize(nf_badlen))

    def test_check_rejects_structurally_corrupted_collision_only_nifs(self):
        clean = mcon.strip_geometry_to_collision_only(_make_synthetic_visible_nif(shape_count=1))
        self.assertTrue(mcon.inspect_nif(clean)["is_collision_only"])
        self.assertEqual(mcon.inspect_nif(clean)["validation_errors"], [])

        cases = []

        # 1. Orphaned BSLightingShaderProperty
        nf1 = fo4sf_nif.parse(clean)
        nf1.add_block("BSLightingShaderProperty", struct.pack("<iIi", 0, 0, -1))
        cases.append(("orphaned shader", fo4sf_nif.serialize(nf1)))

        # 2. Broken bhkNPCollisionObject target and out-of-bounds data_ref
        nf2 = fo4sf_nif.parse(clean)
        nf2.blocks[2] = mcon._build_bhk_collision_object(-1, 0x80, 999, 0, b"")
        cases.append(("broken bhkNPCollisionObject", fo4sf_nif.serialize(nf2)))

        # 3. Detached collision + dangling child index
        nf3 = fo4sf_nif.parse(clean)
        nv3 = mcon._parse_ninode(nf3.blocks[0])
        nv3.collision_ref = -1
        nv3.children = [99]
        nf3.blocks[0] = mcon._build_ninode(nv3)
        cases.append(("detached collision & dangling child", fo4sf_nif.serialize(nf3)))

        # 4. Empty 0-byte bhkPhysicsSystem payload
        nf4 = fo4sf_nif.parse(clean)
        nf4.blocks[3] = struct.pack("<I", 0)
        cases.append(("empty physics payload", fo4sf_nif.serialize(nf4)))

        # 5. Header max_string_len mismatch
        nf5 = fo4sf_nif.parse(clean)
        nf5.max_string_len = 999
        cases.append(("max_string_len mismatch", fo4sf_nif.serialize(nf5)))

        # 6. Cyclic NiNode child reference
        nf6 = fo4sf_nif.parse(clean)
        nv6 = mcon._parse_ninode(nf6.blocks[0])
        nv6.children = [0]
        nf6.blocks[0] = mcon._build_ninode(nv6)
        cases.append(("node cycle", fo4sf_nif.serialize(nf6)))

        script = ROOT / "scripts" / "newgame" / "make_collision_only_nif.py"
        with tempfile.TemporaryDirectory(prefix="fo4sf-coll-corrupt-") as td:
            for idx, (label, payload) in enumerate(cases):
                info = mcon.inspect_nif(payload)
                self.assertFalse(info["is_collision_only"], msg=f"case {label!r} unexpectedly passed inspect_nif")
                self.assertTrue(info["validation_errors"], msg=f"case {label!r} produced no validation_errors")
                bad_path = Path(td) / f"bad_{idx}.nif"
                bad_path.write_bytes(payload)
                res = subprocess.run([sys.executable, "-I", "-B", str(script), "--check", str(bad_path)],
                                     capture_output=True, text=True)
                self.assertEqual(res.returncode, 1, msg=f"CLI --check did not reject {label!r}")


if __name__ == "__main__":
    unittest.main()
