"""Synthetic unit tests for offline weapon sight-height measurement and C# workbench/ZOOM builders."""

from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from fo4sf import nif, sfmesh, sfnif  # noqa: E402
from fo4sf.planet.esm import Plugin, zstring  # noqa: E402

MEASURE_SCRIPT = REPO / "scripts" / "weapons" / "measure_sight_heights.py"
_SPEC = importlib.util.spec_from_file_location("measure_sight_heights", MEASURE_SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
MSH = importlib.util.module_from_spec(_SPEC)
sys.modules["measure_sight_heights"] = MSH
_SPEC.loader.exec_module(MSH)

WIN_DRIVE_RE = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/]")


def _make_mesh_bytes(
    points: list[tuple[float, float, float]],
    triangles: list[tuple[int, int, int]] | None = None,
) -> bytes:
    """Build a valid serialized Starfield .mesh binary containing the given 3D vertices and triangles."""
    scale, raw_pos = sfmesh.encode_positions(points)
    if triangles is not None:
        tris = list(triangles)
    else:
        tris = [(0, min(1, len(points) - 1), min(2, len(points) - 1))] if points else []
    m = sfmesh.SfMesh(
        version=2,
        triangles=tris,
        scale=scale,
        weights_per_vertex=0,
        positions=raw_pos,
        uv1=[(0, 0)] * len(points),
        uv2=[],
        colors=[],
        normals=[sfmesh.encode_packed(0.0, 0.0, 1.0)] * len(points),
        tangents=[],
        weights=[],
        lods=[],
    )
    sfmesh.build_meshlets(m)
    return sfmesh.serialize(m)


def _quad_box(
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    z0: float,
    z1: float,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Build a watertight axis-aligned 3D box (8 vertices, 12 triangles)."""
    pts = [
        (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
        (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
    ]
    tris = [
        (0, 1, 5), (0, 5, 4),  # front (-Y)
        (2, 3, 7), (2, 7, 6),  # back (+Y)
        (0, 3, 2), (0, 2, 1),  # bottom (-Z)
        (4, 5, 6), (4, 6, 7),  # top (+Z)
        (0, 4, 7), (0, 7, 3),  # left (-X)
        (1, 2, 6), (1, 6, 5),  # right (+X)
    ]
    return pts, tris


def _merge_meshes(
    parts: list[tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]],
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    all_pts: list[tuple[float, float, float]] = []
    all_tris: list[tuple[int, int, int]] = []
    for pts, tris in parts:
        off = len(all_pts)
        all_pts.extend(pts)
        all_tris.extend((a + off, b + off, c + off) for a, b, c in tris)
    return all_pts, all_tris


def _pack_connect_points(entries: list[tuple[str, str, tuple[float, float, float, float], tuple[float, float, float], float]]) -> bytes:
    out = [struct.pack("<iI", -1, len(entries))]
    for parent, name, quat, tr, sc in entries:
        pb = parent.encode("latin-1")
        nb = name.encode("latin-1")
        out.append(struct.pack("<I", len(pb)) + pb)
        out.append(struct.pack("<I", len(nb)) + nb)
        out.append(struct.pack("<4f3ff", *quat, *tr, sc))
    return b"".join(out)


def _build_synthetic_nif(
    shapes: list[tuple],
    *,
    helper_nodes: list[tuple[str, tuple[float, float, float]]] | None = None,
    connect_points: list[tuple[str, str, tuple[float, float, float, float], tuple[float, float, float], float]] | None = None,
) -> tuple[bytes, dict[str, bytes]]:
    """Build a minimal Starfield BS 173 NIF binary and matching .mesh dictionary.

    Each item in ``shapes`` is either ``(name, mesh_rel, pts, trans)`` or
    ``(name, mesh_rel, pts, trans, tris)``.
    """
    f = nif.NifFile(
        endian=1,
        user_version=12,
        bs_version=173,
        author=b"\x00",
        unknown_int=0,
        export_script=b"\x00",
        sf_data=b"\x7a\x00",
    )
    ident = struct.pack("<3f9ff", 0.0, 0.0, 0.0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1.0)
    s_root = f.string_index(b"RootNode")
    s_matid = f.string_index(b"MaterialID")

    # Reserve block 0 for RootNode
    f.add_block("NiNode", b"")
    root_extras: list[int] = []
    if connect_points:
        cp_blk = _pack_connect_points(connect_points)
        cp_idx = f.add_block("BSConnectPoint::Parents", cp_blk)
        root_extras.append(cp_idx)

    root_children: list[int] = []
    mesh_map: dict[str, bytes] = {}

    for shape_spec in shapes:
        if len(shape_spec) == 5:
            shape_name, mesh_rel, pts, trans, tris = shape_spec
        else:
            shape_name, mesh_rel, pts, trans = shape_spec
            tris = None
        m_bytes = _make_mesh_bytes(pts, triangles=tris)
        norm_key = MSH.norm_rel_path("geometries\\" + mesh_rel + ".mesh")
        mesh_map[norm_key] = m_bytes
        sphere, box = sfnif.bounds_from_points(pts)
        mat_path = "materials\\synthetic\\test.mat"

        g_idx = len(f.blocks)
        g = sfnif.BSGeometry(
            name_idx=f.string_index(shape_name.encode("latin-1")),
            extra_refs=[g_idx + 1],
            translation=trans,
            sphere=sphere,
            box=box,
            shader=g_idx + 2,
            meshes=[sfnif.MeshRef(3, len(pts), 0x40, mesh_rel.encode("latin-1")), None, None, None],
        )
        f.add_block("BSGeometry", sfnif.build_bsgeometry(g))
        f.add_block("NiIntegerExtraData", struct.pack("<iI", s_matid, sfnif.material_id(mat_path)))
        f.add_block(
            "BSLightingShaderProperty",
            struct.pack("<iIi", f.string_index(mat_path.encode("latin-1")), 0, -1),
        )
        root_children.append(g_idx)

    for node_name, trans in helper_nodes or []:
        n_idx = f.add_block(
            "NiNode",
            struct.pack("<iIiI", f.string_index(node_name.encode("latin-1")), 0, -1, 0xE)
            + struct.pack("<3f9ff", *trans, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1.0)
            + struct.pack("<iI", -1, 0),
        )
        root_children.append(n_idx)

    f.blocks[0] = (
        struct.pack("<iI", s_root, len(root_extras))
        + struct.pack(f"<{len(root_extras)}i", *root_extras)
        + struct.pack("<iI", -1, 0xE)
        + ident
        + struct.pack("<iI", -1, len(root_children))
        + struct.pack(f"<{len(root_children)}i", *root_children)
    )
    f.footer = struct.pack("<II", 1, 0)
    return nif.serialize(f), mesh_map


def _find_prebuilt_dll(project_name: str) -> Path | None:
    build_dir = os.environ.get("FO4SF_DOTNET_BUILD_DIR")
    if build_dir:
        cand = Path(build_dir) / project_name / "bin" / f"{project_name}.dll"
        if cand.is_file():
            return cand
    cand = REPO / "dotnet" / project_name / "bin" / "Release" / "net9.0" / f"{project_name}.dll"
    return cand if cand.is_file() else None


class SightHeightMathTests(unittest.TestCase):
    def test_quat_and_xform_composition(self) -> None:
        # 90-degree rotation around +X: (w=cos(45), x=sin(45), y=0, z=0) maps (0, 1, 0) -> (0, 0, 1)
        s = math.sqrt(0.5)
        r = MSH.quat_to_mat((s, s, 0.0, 0.0))
        v = MSH.mat_vec(r, (0.0, 1.0, 0.0))
        self.assertAlmostEqual(v[0], 0.0, places=5)
        self.assertAlmostEqual(v[1], 0.0, places=5)
        self.assertAlmostEqual(v[2], 1.0, places=5)

        # Degenerate zero quaternion falls back cleanly to identity
        self.assertEqual(MSH.quat_to_mat((0.0, 0.0, 0.0, 0.0)), MSH.IDENTITY_ROT)

        parent = ((0.0, 0.1, 0.2), r, 2.0)
        local = ((0.0, 0.05, 0.0), MSH.IDENTITY_ROT, 0.5)
        comp = MSH.compose_xform(parent, local)
        pt = MSH.transform_point(comp, (0.0, 0.0, 0.0))
        self.assertAlmostEqual(pt[0], 0.0, places=5)
        self.assertAlmostEqual(pt[1], 0.1, places=5)
        self.assertAlmostEqual(pt[2], 0.3, places=5)

    def test_vertical_span_post_vs_aperture(self) -> None:
        # Shallow post sight (20 mm <= 30 mm threshold): 85% up from base
        self.assertAlmostEqual(MSH.sight_z_from_vertical_span(0.100, 0.120), 0.117, places=5)
        # Tall hooded aperture sight (50 mm > 30 mm threshold): 60% up from base
        self.assertAlmostEqual(MSH.sight_z_from_vertical_span(0.100, 0.150), 0.130, places=5)
        # Shallow reflex housing (27 mm <= 30 mm) still aims through window center (60%), not top frame (85%)
        self.assertAlmostEqual(MSH.sight_z_from_vertical_span(0.090, 0.117, is_reflex=True), 0.1062, places=5)
        # Degenerate flat geometry returns z_max
        self.assertAlmostEqual(MSH.sight_z_from_vertical_span(0.125, 0.125), 0.125, places=5)

    def test_camera_offset_sign_convention(self) -> None:
        # Raising target sight by +25 mm shifts CameraOffset.Z negatively by -25 mm
        off_tall = MSH.compute_calibrated_camera_offset(0.145, 0.120, (0.0, -0.05, 0.010))
        self.assertEqual(off_tall, (0.0, -0.05, -0.015))
        # Lowering target sight by -15 mm shifts CameraOffset.Z positively by +15 mm
        off_low = MSH.compute_calibrated_camera_offset(0.105, 0.120, (0.01, 0.0, -0.012))
        self.assertEqual(off_low, (0.01, 0.0, 0.003))

    def test_weapon_exemption_classification(self) -> None:
        self.assertEqual(MSH.classify_weapon_exemption("Synth_Rifle", True, False, 0x100), "EXEMPT (non-playable)")
        # Melee weapon with HasScope flag set on donor template but zoom_fid == 0 must classify as melee/hip-fire
        self.assertEqual(MSH.classify_weapon_exemption("Synth_Blade", False, True, 0), "EXEMPT (melee/hip-fire)")
        self.assertEqual(MSH.classify_weapon_exemption("Synth_Sniper", False, True, 0x200), "EXEMPT (scoped)")
        self.assertEqual(MSH.classify_weapon_exemption("Synth_Minigun", False, False, 0x200), "EXEMPT (melee/hip-fire)")
        self.assertEqual(MSH.classify_weapon_exemption("Synth_BaseballBat", False, False, 0x200), "EXEMPT (melee/hip-fire)")
        # Substring guard: CombatShotgun contains "bat" but is a playable iron-sight firearm
        self.assertIsNone(MSH.classify_weapon_exemption("Synth_CombatShotgun", False, False, 0x200))
        self.assertEqual(
            MSH.classify_weapon_exemption("Synth_CustomHeavy", False, False, 0x200, extra_exempt_edids=("Synth_CustomHeavy",)),
            "EXEMPT (melee/hip-fire)",
        )

    def test_decode_zoom_record_and_truncation_error(self) -> None:
        znam = struct.pack("<I3ffB14s", 0x00001234, 0.01, -0.02, -0.035, 0.0, 0, b"\x00" * 14)
        fake = SimpleNamespace(formid=0x010008E0, edid="Synth_ZM_Test", get=lambda sig: znam if sig == b"ZNAM" else None)
        zd = MSH.decode_zoom_record(fake)
        self.assertEqual(zd.imagespace_mod, 0x00001234)
        self.assertAlmostEqual(zd.camera_offset[0], 0.01, places=5)
        self.assertAlmostEqual(zd.camera_offset[1], -0.02, places=5)
        self.assertAlmostEqual(zd.camera_offset[2], -0.035, places=5)
        self.assertAlmostEqual(zd.fov_mult, 0.0, places=5)
        self.assertEqual(zd.overlay, 0)

        bad = SimpleNamespace(formid=0x010008E1, edid="Synth_ZM_Short", get=lambda sig: b"\x00" * 10)
        with self.assertRaises(ValueError):
            MSH.decode_zoom_record(bad)


class SyntheticNifMeasurementTests(unittest.TestCase):
    def test_read_node_post_vs_aperture_and_exclusions(self) -> None:
        # Aperture sight (40 mm tall: z=[0.120, 0.160]) plus excluded Lens shape rising higher (0.190)
        nif_bytes, meshes = _build_synthetic_nif([
            ("ReceiverBody:0", "synth\\body", [(0.0, 0.0, 0.0), (0.0, 0.3, 0.10), (0.01, 0.3, 0.11)], (0.0, 0.0, 0.0)),
            ("IronSightRing:0", "synth\\sight", [(0.0, 0.2, 0.12), (0.0, 0.21, 0.16), (0.005, 0.21, 0.14)], (0.0, 0.0, 0.0)),
            ("OpticLens:0", "synth\\lens", [(0.0, 0.2, 0.12), (0.0, 0.21, 0.19), (0.005, 0.21, 0.18)], (0.0, 0.0, 0.0)),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-BOUNDS-FALLBACK")
        # Sparse 3-vertex sight falls back to vertical span: 0.12 + 0.60 * 0.04 = 0.144
        self.assertAlmostEqual(meas.sight_z, 0.144, places=3)

        # GlowSight shape must NOT be excluded by FrontGlow filter
        nif_glow, meshes_glow = _build_synthetic_nif([
            ("Optic_GlowSight:0", "synth\\glowsight", [(0.0, 0.1, 0.10), (0.0, 0.11, 0.12), (0.004, 0.11, 0.11)], (0.0, 0.0, 0.0)),
        ])
        mg = MSH.measure_nif_sight_height(nif_glow, meshes_glow.get)
        self.assertEqual(mg.method, "READ-BOUNDS-FALLBACK")
        # 20 mm sparse post fallback -> 0.10 + 0.85 * 0.02 = 0.117
        self.assertAlmostEqual(mg.sight_z, 0.117, places=3)

    def test_read_node_prefers_tritium_reticle_midpoint(self) -> None:
        nif_bytes, meshes = _build_synthetic_nif([
            ("IronSightHousing:0", "synth\\housing", [(0.0, 0.2, 0.10), (0.0, 0.21, 0.16), (0.005, 0.21, 0.13)], (0.0, 0.0, 0.0)),
            ("Sight_Tritium:0", "synth\\tritium", [(0.0, 0.2, 0.140), (0.0, 0.205, 0.144), (0.002, 0.205, 0.142)], (0.0, 0.0, 0.0)),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-RETICLE")
        self.assertAlmostEqual(meas.sight_z, 0.142, places=3)

    def test_read_node_detects_reflex_plane_reticle_quad_and_shallow_reflex_housing(self) -> None:
        # Projected 4-vertex Plane002:0 reticle quad paired with a 27 mm reflex housing must yield reticle midpoint
        nif_plane, meshes_plane = _build_synthetic_nif([
            ("Synth_ReflexStandard:1", "synth\\rflx_body", [
                (-0.010, 0.0, 0.090), (0.010, 0.05, 0.117), (0.0, 0.02, 0.105),
            ], (0.0, 0.0, 0.0)),
            ("Plane002:0", "synth\\rflx_quad", [
                (-0.006, 0.04, 0.103), (0.006, 0.04, 0.103),
                (-0.006, 0.04, 0.115), (0.006, 0.04, 0.115),
            ], (0.0, 0.0, 0.0)),
        ])
        mp = MSH.measure_nif_sight_height(nif_plane, meshes_plane.get, prefer_all_shapes_as_sight=True)
        self.assertEqual(mp.method, "READ-RETICLE")
        self.assertAlmostEqual(mp.sight_z, 0.109, places=3)

        # Shallow reflex housing without reticle quad (sparse 3-vertex) falls back to 60% aperture center
        nif_housing, meshes_housing = _build_synthetic_nif([
            ("Synth_ReflexStandard:1", "synth\\rflx_only", [
                (-0.010, 0.0, 0.090), (0.010, 0.05, 0.117), (0.0, 0.02, 0.105),
            ], (0.0, 0.0, 0.0)),
        ])
        mh = MSH.measure_nif_sight_height(nif_housing, meshes_housing.get, prefer_all_shapes_as_sight=True)
        self.assertEqual(mh.method, "READ-BOUNDS-FALLBACK")
        self.assertAlmostEqual(mh.sight_z, 0.1062, places=3)

    def test_read_node_centerline_excludes_side_mount_bracket(self) -> None:
        # Sight post sits on centerline at z=[0.090, 0.105] (15 mm post -> 0.10275),
        # while an off-axis side clamp at x=+0.025 drops down to z=0.070 (would flip span to 35 mm aperture!)
        nif_bytes, meshes = _build_synthetic_nif([
            ("Synth_IronSight:0", "synth\\side_sight", [
                (0.0, 0.40, 0.090), (0.004, 0.40, 0.105), (-0.004, 0.40, 0.098),
                (0.025, 0.40, 0.070), (0.028, 0.40, 0.085),
            ], (0.0, 0.0, 0.0)),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-BOUNDS-FALLBACK")
        self.assertAlmostEqual(meas.sight_z, 0.10275, places=3)

    def test_read_node_walks_nested_sight_ancestor_chain(self) -> None:
        # Build RootNode -> SightGroup (NiNode) -> SubMount (NiNode) -> GenericMesh:0 (BSGeometry)
        nif_base, meshes = _build_synthetic_nif([])
        nf = nif.parse(nif_base)
        pts = [(0.0, 0.2, 0.100), (0.0, 0.21, 0.120), (0.004, 0.21, 0.110)]
        m_bytes = _make_mesh_bytes(pts)
        meshes[MSH.norm_rel_path("geometries\\synth\\nested.mesh")] = m_bytes
        sphere, box = sfnif.bounds_from_points(pts)
        mat_path = "materials\\synthetic\\test.mat"
        s_matid = nf.string_index(b"MaterialID")
        ident = struct.pack("<3f9ff", 0.0, 0.0, 0.0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 1.0)

        sight_grp_idx = nf.add_block("NiNode", b"")
        sub_mount_idx = nf.add_block("NiNode", b"")
        g_idx = len(nf.blocks)
        g = sfnif.BSGeometry(
            name_idx=nf.string_index(b"GenericMesh:0"),
            extra_refs=[g_idx + 1],
            translation=(0.0, 0.0, 0.0),
            sphere=sphere,
            box=box,
            shader=g_idx + 2,
            meshes=[sfnif.MeshRef(3, len(pts), 0x40, b"synth\\nested"), None, None, None],
        )
        nf.add_block("BSGeometry", sfnif.build_bsgeometry(g))
        nf.add_block("NiIntegerExtraData", struct.pack("<iI", s_matid, sfnif.material_id(mat_path)))
        nf.add_block("BSLightingShaderProperty", struct.pack("<iIi", nf.string_index(mat_path.encode("latin-1")), 0, -1))

        nf.blocks[sub_mount_idx] = (
            struct.pack("<iIiI", nf.string_index(b"SubMount"), 0, -1, 0xE) + ident + struct.pack("<iIi", -1, 1, g_idx)
        )
        nf.blocks[sight_grp_idx] = (
            struct.pack("<iIiI", nf.string_index(b"SightGroup"), 0, -1, 0xE) + ident + struct.pack("<iIi", -1, 1, sub_mount_idx)
        )
        nf.blocks[0] = (
            struct.pack("<iIiI", nf.string_index(b"RootNode"), 0, -1, 0xE) + ident + struct.pack("<iIi", -1, 1, sight_grp_idx)
        )
        meas = MSH.measure_nif_sight_height(nif.serialize(nf), meshes.get)
        self.assertEqual(meas.method, "READ-BOUNDS-FALLBACK")
        self.assertAlmostEqual(meas.sight_z, 0.117, places=3)

    def test_read_node_pure_helper_node(self) -> None:
        nif_bytes, meshes = _build_synthetic_nif(
            [("Receiver:0", "synth\\recv", [(0.0, 0.0, 0.0), (0.0, 0.2, 0.08), (0.01, 0.2, 0.09)], (0.0, 0.0, 0.0))],
            helper_nodes=[("WeaponSightPoint", (0.0, 0.15, 0.135))],
        )
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-RETICLE")
        self.assertAlmostEqual(meas.sight_z, 0.135, places=4)
        self.assertEqual(meas.vertex_count, 0)

    def test_read_bounds_centerline_ignores_off_axis_appendage(self) -> None:
        # Centerline receiver tops out at z=0.110; side-mounted drum/crank at x=0.060 rises to z=0.180
        nif_bytes, meshes = _build_synthetic_nif([
            ("ReceiverBody:0", "synth\\body", [(0.0, 0.0, 0.0), (0.0, 0.3, 0.110), (0.010, 0.3, 0.105)], (0.0, 0.0, 0.0)),
            ("SideAppendage:0", "synth\\side", [(0.055, 0.1, 0.05), (0.065, 0.15, 0.180), (0.060, 0.12, 0.175)], (0.0, 0.0, 0.0)),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-BOUNDS-FALLBACK")
        self.assertAlmostEqual(meas.sight_z, 0.110, places=3)

    def test_empty_nif_raises_value_error(self) -> None:
        nif_bytes, meshes = _build_synthetic_nif([])
        with self.assertRaises(ValueError):
            MSH.measure_nif_sight_height(nif_bytes, meshes.get)

    def test_donor_assembled_connect_point_transform_and_missing_cp(self) -> None:
        # Receiver places P-Optics at z=+0.100 with identity rotation
        recv_nif, recv_meshes = _build_synthetic_nif(
            [("Receiver:0", "synth\\drecv", [(0.0, 0.0, 0.0), (0.0, 0.2, 0.09), (0.01, 0.2, 0.09)], (0.0, 0.0, 0.0))],
            connect_points=[("RootNode", "P-Optics", (1.0, 0.0, 0.0, 0.0), (0.0, 0.12, 0.100), 1.0)],
        )
        # Sight part local z spans [0.000, 0.020] -> sparse fallback 85% = 0.017 -> world z = 0.117
        part_nif, part_meshes = _build_synthetic_nif([
            ("OpticsPart:0", "synth\\dpart", [(0.0, 0.0, 0.0), (0.0, 0.05, 0.020), (0.005, 0.05, 0.010)], (0.0, 0.0, 0.0)),
        ])
        all_meshes = {**recv_meshes, **part_meshes}

        meas = MSH.measure_donor_assembled_sight_height(
            recv_nif, part_nif, "P-Optics", all_meshes.get, part_is_sight_nif=True
        )
        self.assertEqual(meas.method, "READ-BOUNDS-FALLBACK")
        self.assertAlmostEqual(meas.sight_z, 0.117, places=3)
        self.assertIn("cp=P-Optics@+0.1000", meas.detail)

        with self.assertRaises(ValueError):
            MSH.measure_donor_assembled_sight_height(
                recv_nif, part_nif, "P-NonExistent", all_meshes.get, part_is_sight_nif=True
            )

    def test_aperture_ring_hole_centroid_distinguished_from_span_heuristic(self) -> None:
        # 24-segment circular peep ring centered at z=0.145m (r_in=6mm, r_out=10mm) mounted on a tall
        # stem extending down to z=0.100m. Total vertical span is [0.100, 0.155] (55 mm):
        # the old 60% span rule would yield 0.133m (12 mm too low!), whereas direct aperture
        # silhouette extraction must recover the exact hole center 0.145m.
        zc, rin, rout, nseg = 0.145, 0.006, 0.010, 24
        pts: list[tuple[float, float, float]] = []
        tris: list[tuple[int, int, int]] = []
        for i in range(nseg):
            a = 2.0 * math.pi * i / nseg
            pts.append((rin * math.cos(a), 0.12, zc + rin * math.sin(a)))
            pts.append((rout * math.cos(a), 0.12, zc + rout * math.sin(a)))
        for i in range(nseg):
            ni = (i + 1) % nseg
            i0, o0 = 2 * i, 2 * i + 1
            i1, o1 = 2 * ni, 2 * ni + 1
            tris.append((i0, o0, o1))
            tris.append((i0, o1, i1))
        stem_pts, stem_tris = _quad_box(-0.003, 0.003, 0.118, 0.122, 0.100, 0.135)
        ring_pts, ring_tris = _merge_meshes([(pts, tris), (stem_pts, stem_tris)])

        nif_bytes, meshes = _build_synthetic_nif([
            ("Synth_PeepSight:0", "synth\\peep_ring", ring_pts, (0.0, 0.0, 0.0), ring_tris),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-APERTURE")
        self.assertAlmostEqual(meas.aim_line_z, 0.145, places=3)
        self.assertAlmostEqual(meas.rear_z, 0.145, places=3)
        self.assertIsNone(meas.front_z)
        # Verify clearly separated from old 60% vertical-span heuristic (0.133m)
        old_heuristic = MSH.sight_z_from_vertical_span(0.100, 0.155)
        self.assertGreater(abs(meas.aim_line_z - old_heuristic), 0.010)

    def test_arched_hoop_aperture_on_tall_mount_reads_opening_center(self) -> None:
        # Flat-bottomed hoop sight with crossbar top at z=0.155m, side posts rising to z=0.185m,
        # top arch rising to z=0.192m, and mounting legs down to z=0.110m.
        # Clear opening is [0.155, 0.185] -> center 0.170m (old 60% span on [0.110, 0.192] = 0.1592m).
        bar = _quad_box(-0.012, 0.012, 0.275, 0.281, 0.151, 0.155)
        left_leg = _quad_box(-0.012, -0.009, 0.275, 0.281, 0.110, 0.185)
        right_leg = _quad_box(0.009, 0.012, 0.275, 0.281, 0.110, 0.185)
        # Top arch bridging across x=[-0.012, +0.012] from z=0.185 at sides to z=0.192 at crown
        arch_pts: list[tuple[float, float, float]] = []
        arch_tris: list[tuple[int, int, int]] = []
        steps = 12
        for k in range(steps + 1):
            t = k / steps
            ang = math.pi * (1.0 - t)
            x_in = 0.009 * math.cos(ang)
            z_in = 0.185 + 0.007 * math.sin(ang)
            x_out = 0.012 * math.cos(ang)
            z_out = 0.185 + 0.010 * math.sin(ang)
            arch_pts.append((x_in, 0.278, z_in))
            arch_pts.append((x_out, 0.278, z_out))
        for k in range(steps):
            arch_tris.append((2 * k, 2 * k + 1, 2 * k + 3))
            arch_tris.append((2 * k, 2 * k + 3, 2 * k + 2))
        hoop_pts, hoop_tris = _merge_meshes([bar, left_leg, right_leg, (arch_pts, arch_tris)])

        nif_bytes, meshes = _build_synthetic_nif([
            ("Synth_HoopIronSight:0", "synth\\hoop_sight", hoop_pts, (0.0, 0.0, 0.0), hoop_tris),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-APERTURE")
        self.assertAlmostEqual(meas.aim_line_z, 0.170, delta=0.0012)
        old_heuristic = MSH.sight_z_from_vertical_span(0.110, 0.195)
        self.assertGreater(abs(meas.aim_line_z - old_heuristic), 0.008)

    def test_multipart_receiver_notch_plus_barrel_front_post_alignment(self) -> None:
        # Receiver carries rear open U-notch (ears at z=0.140m, notch floor at z=0.134m) and P-Barrel at z=+0.070m.
        # Attached non-sight barrel NIF carries barrel body (world top z=0.125m) plus a compact protruding front
        # post shape (NOT named *sight*) peaking at world z=0.1364m.
        rear_base = _quad_box(-0.010, 0.010, -0.010, 0.025, 0.124, 0.134)
        rear_ear_l = _quad_box(-0.010, -0.003, -0.010, 0.025, 0.134, 0.140)
        rear_ear_r = _quad_box(0.003, 0.010, -0.010, 0.025, 0.134, 0.140)
        rear_pts, rear_tris = _merge_meshes([rear_base, rear_ear_l, rear_ear_r])
        recv_body_pts, recv_body_tris = _quad_box(-0.020, 0.020, -0.050, 0.120, 0.000, 0.124)

        recv_nif, recv_meshes = _build_synthetic_nif(
            [
                ("Synth_Body:0", "synth\\mp_body", recv_body_pts, (0.0, 0.0, 0.0), recv_body_tris),
                ("Synth_Sight:0", "synth\\mp_rear_sight", rear_pts, (0.0, 0.0, 0.0), rear_tris),
            ],
            connect_points=[("RootNode", "P-Barrel", (1.0, 0.0, 0.0, 0.0), (0.0, 0.120, 0.070), 1.0)],
        )

        # Barrel NIF in local coordinates (added to P-Barrel (0, 0.120, 0.070)):
        # Main barrel body spans local y=[0.0, 0.430], z=[0.0, 0.055] -> world top 0.125m
        # Protruding muzzle bead spans local y=[0.405, 0.425], x=[-0.003, +0.003], z=[0.050, 0.0664] -> world 0.1364m
        bar_pts, bar_tris = _quad_box(-0.018, 0.018, 0.000, 0.430, 0.000, 0.055)
        bead_pts, bead_tris = _quad_box(-0.003, 0.003, 0.405, 0.425, 0.050, 0.0664)
        barrel_nif, barrel_meshes = _build_synthetic_nif([
            ("BarrelMain:0", "synth\\mp_barrel", bar_pts, (0.0, 0.0, 0.0), bar_tris),
            ("BarrelMain_2:0", "synth\\mp_bead", bead_pts, (0.0, 0.0, 0.0), bead_tris),
        ])
        all_meshes = {**recv_meshes, **barrel_meshes}

        meas = MSH.measure_assembled_sight_height(
            recv_nif,
            [(barrel_nif, "P-Barrel", False)],
            all_meshes.get,
        )
        self.assertEqual(meas.method, "READ-PART-NIF")
        self.assertAlmostEqual(meas.rear_z, 0.134, places=3)
        self.assertAlmostEqual(meas.front_z, 0.1364, places=3)
        self.assertAlmostEqual(meas.aim_line_z, 0.1364, places=3)
        self.assertIn("cp=P-Barrel@+0.0700", meas.detail)

    def test_hooded_front_post_and_solid_blade_avoid_false_aperture(self) -> None:
        # Rear open U-notch (ears 0.153m, floor 0.145m) + front protected post (center post tip 0.149m
        # flanked by taller protective ears at 0.153m). Aim line must read center front post tip 0.149m,
        # NOT protective ear height 0.153m.
        rear = _merge_meshes([
            _quad_box(-0.010, 0.010, 0.040, 0.080, 0.135, 0.145),
            _quad_box(-0.010, -0.004, 0.040, 0.080, 0.145, 0.153),
            _quad_box(0.004, 0.010, 0.040, 0.080, 0.145, 0.153),
        ])
        front = _merge_meshes([
            _quad_box(-0.010, 0.010, 0.300, 0.335, 0.135, 0.140),
            _quad_box(-0.0015, 0.0015, 0.310, 0.325, 0.140, 0.149),
            _quad_box(-0.010, -0.005, 0.300, 0.335, 0.140, 0.153),
            _quad_box(0.005, 0.010, 0.300, 0.335, 0.140, 0.153),
        ])
        both_pts, both_tris = _merge_meshes([rear, front])
        nif_bytes, meshes = _build_synthetic_nif([
            ("Synth_IronSights:0", "synth\\hooded_irons", both_pts, (0.0, 0.0, 0.0), both_tris),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-NOTCH-POST")
        self.assertAlmostEqual(meas.rear_z, 0.145, places=3)
        self.assertAlmostEqual(meas.front_z, 0.149, places=3)
        self.assertAlmostEqual(meas.aim_line_z, 0.149, places=3)

        # Standalone tall solid front blade (20 mm tall) must read its blade tip (0.094m), NOT trigger a false aperture
        blade_pts, blade_tris = _quad_box(-0.0015, 0.0015, 0.120, 0.135, 0.074, 0.094)
        nif_blade, meshes_blade = _build_synthetic_nif([
            ("Synth_FrontSight:0", "synth\\solid_blade", blade_pts, (0.0, 0.0, 0.0), blade_tris),
        ])
        mb = MSH.measure_nif_sight_height(nif_blade, meshes_blade.get)
        self.assertEqual(mb.method, "READ-NOTCH-POST")
        self.assertAlmostEqual(mb.aim_line_z, 0.094, places=3)

    def test_rear_aperture_plus_front_post_averages_optical_line(self) -> None:
        # Rear circular peep ring centered at z=0.144m + front post at y=0.35m peaking at z=0.145m
        zc, rin, rout, nseg = 0.144, 0.003, 0.005, 20
        rpts: list[tuple[float, float, float]] = []
        rtris: list[tuple[int, int, int]] = []
        for i in range(nseg):
            a = 2.0 * math.pi * i / nseg
            rpts.append((rin * math.cos(a), 0.01, zc + rin * math.sin(a)))
            rpts.append((rout * math.cos(a), 0.01, zc + rout * math.sin(a)))
        for i in range(nseg):
            ni = (i + 1) % nseg
            rtris.append((2 * i, 2 * i + 1, 2 * ni + 1))
            rtris.append((2 * i, 2 * ni + 1, 2 * ni))
        fpts, ftris = _quad_box(-0.002, 0.002, 0.340, 0.360, 0.115, 0.145)
        nif_bytes, meshes = _build_synthetic_nif([
            ("Synth_RearSight:0", "synth\\rear_ap", rpts, (0.0, 0.0, 0.0), rtris),
            ("Synth_FrontSight:0", "synth\\front_post", fpts, (0.0, 0.0, 0.0), ftris),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-APERTURE")
        self.assertAlmostEqual(meas.rear_z, 0.144, places=3)
        self.assertAlmostEqual(meas.front_z, 0.145, places=3)
        self.assertAlmostEqual(meas.aim_line_z, 0.1445, places=3)

    def test_off_center_aperture_ring_and_semicircular_arch_step_invariance(self) -> None:
        # 1. Off-center circular peep ring centered at x=+6mm, z=0.145m (r_in=4mm, r_out=7mm)
        # must still be detected as READ-APERTURE (not clamped to solid rim as a post).
        xc, zc, rin, rout, nseg = 0.006, 0.145, 0.004, 0.007, 24
        rpts: list[tuple[float, float, float]] = []
        rtris: list[tuple[int, int, int]] = []
        for i in range(nseg):
            a = 2.0 * math.pi * i / nseg
            rpts.append((xc + rin * math.cos(a), 0.12, zc + rin * math.sin(a)))
            rpts.append((xc + rout * math.cos(a), 0.12, zc + rout * math.sin(a)))
        for i in range(nseg):
            ni = (i + 1) % nseg
            rtris.append((2 * i, 2 * i + 1, 2 * ni + 1))
            rtris.append((2 * i, 2 * ni + 1, 2 * ni))
        nif_off, meshes_off = _build_synthetic_nif([
            ("Synth_OffCenterPeepSight:0", "synth\\off_peep", rpts, (0.0, 0.0, 0.0), rtris),
        ])
        m_off = MSH.measure_nif_sight_height(nif_off, meshes_off.get)
        self.assertEqual(m_off.method, "READ-APERTURE")
        self.assertAlmostEqual(m_off.aim_line_z, 0.145, delta=0.0005)

        # 2. Semicircular D-arch (flat floor 0.140m, crown 0.150m; analytical 2D centroid 0.14424m)
        # must stay near 0.144m (not collapse to 0.1426m edge-pinch) and remain invariant across scan steps.
        apts: list[tuple[float, float, float]] = []
        atris: list[tuple[int, int, int]] = []
        for i in range(25):
            a = math.pi * i / 24.0
            apts.append((0.010 * math.cos(a), 0.10, 0.140 + 0.010 * math.sin(a)))
            apts.append((0.013 * math.cos(a), 0.10, 0.140 + 0.013 * math.sin(a)))
        for i in range(24):
            atris.append((2 * i, 2 * i + 1, 2 * i + 3))
            atris.append((2 * i, 2 * i + 3, 2 * i + 2))
        floor_box = _quad_box(-0.013, 0.013, 0.09, 0.11, 0.136, 0.140)
        d_pts, d_tris = _merge_meshes([(apts, atris), floor_box])
        d_world_tris = [(d_pts[a], d_pts[b], d_pts[c]) for a, b, c in d_tris]

        orig_step = MSH.APERTURE_SCAN_STEP_M
        orig_max = MSH.APERTURE_SCAN_MAX_STEPS
        try:
            zs = []
            for step in (0.00010, 0.00025, 0.00050):
                MSH.APERTURE_SCAN_STEP_M = step
                MSH.APERTURE_SCAN_MAX_STEPS = int(0.020 / step) + 2
                lm = MSH.analyze_sight_cluster(d_world_tris)
                self.assertEqual(lm.kind, "aperture")
                self.assertAlmostEqual(lm.z, 0.1440, delta=0.0005)
                zs.append(lm.z)
            self.assertLess(max(zs) - min(zs), 0.0002)
        finally:
            MSH.APERTURE_SCAN_STEP_M = orig_step
            MSH.APERTURE_SCAN_MAX_STEPS = orig_max

    def test_narrow_rear_dot_notch_avoids_fallback(self) -> None:
        # Two narrow rear dots at x=+/-2.0mm (open gap at x=0, z=0.0754m) + center front post at 0.0756m.
        # Must classify rear as open_notch (NOT fallback zmax!).
        rear = _merge_meshes([
            _quad_box(-0.0022, -0.0017, 0.027, 0.029, 0.0748, 0.0754),
            _quad_box(0.0017, 0.0022, 0.027, 0.029, 0.0748, 0.0754),
        ])
        front = _quad_box(-0.0004, 0.0004, 0.154, 0.156, 0.0745, 0.0756)
        both_pts, both_tris = _merge_meshes([rear, front])
        nif_bytes, meshes = _build_synthetic_nif([
            ("Synth_GlowSight:0", "synth\\narrow_dots", both_pts, (0.0, 0.0, 0.0), both_tris),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-NOTCH-POST")
        self.assertIn("rear=open_notch(", meas.detail)
        self.assertNotIn("zmax=", meas.detail)
        self.assertAlmostEqual(meas.rear_z, 0.0754, delta=0.0003)
        self.assertAlmostEqual(meas.front_z, 0.0756, delta=0.0003)

    def test_rear_aperture_plus_guarded_front_post_averages_optical_line(self) -> None:
        # Rear circular peep ring centered at z=0.145m + guarded front post (center post tip 0.147m,
        # flanking valleys at 0.142m, outer protective wings at 0.152m). Front must classify as guarded_post
        # (NOT notch!) so rear aperture + front post average to 0.146m.
        zc, rin, rout, nseg = 0.145, 0.003, 0.005, 20
        rpts: list[tuple[float, float, float]] = []
        rtris: list[tuple[int, int, int]] = []
        for i in range(nseg):
            a = 2.0 * math.pi * i / nseg
            rpts.append((rin * math.cos(a), 0.02, zc + rin * math.sin(a)))
            rpts.append((rout * math.cos(a), 0.02, zc + rout * math.sin(a)))
        for i in range(nseg):
            ni = (i + 1) % nseg
            rtris.append((2 * i, 2 * i + 1, 2 * ni + 1))
            rtris.append((2 * i, 2 * ni + 1, 2 * ni))
        front = _merge_meshes([
            _quad_box(-0.009, 0.009, 0.300, 0.330, 0.135, 0.142),
            _quad_box(-0.001, 0.001, 0.305, 0.325, 0.142, 0.147),
            _quad_box(-0.009, -0.004, 0.300, 0.330, 0.142, 0.152),
            _quad_box(0.004, 0.009, 0.300, 0.330, 0.142, 0.152),
        ])
        nif_bytes, meshes = _build_synthetic_nif([
            ("Synth_RearSight:0", "synth\\rear_ap_gp", rpts, (0.0, 0.0, 0.0), rtris),
            ("Synth_FrontSight:0", "synth\\guarded_fp", front[0], (0.0, 0.0, 0.0), front[1]),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-APERTURE")
        self.assertIn("guarded_post(", meas.detail)
        self.assertAlmostEqual(meas.rear_z, 0.145, places=3)
        self.assertAlmostEqual(meas.front_z, 0.147, places=3)
        self.assertAlmostEqual(meas.aim_line_z, 0.146, places=3)

    def test_baked_barrel_front_post_reconciles_dual_hole_battle_notch(self) -> None:
        # Rear sight blade with BOTH a lower circular cutout (z=[0.0655, 0.0695], ctr 0.0675m)
        # AND an upper open battle-notch (floor 0.0722m, ears 0.0740m) at y=0.080m, paired with
        # a baked barrel mesh whose muzzle front blade rises to 0.0740m at y=0.625m.
        # Must detect the barrel front post and reconcile to READ-NOTCH-POST (aim_line_z=0.0740m),
        # NOT aim 6.5mm low through the lower cutout hole.
        rear = _merge_meshes([
            _quad_box(-0.007, 0.007, 0.079, 0.083, 0.0610, 0.0655),   # lower solid base
            _quad_box(-0.007, -0.002, 0.079, 0.083, 0.0655, 0.0695),  # left of lower hole
            _quad_box(0.002, 0.007, 0.079, 0.083, 0.0655, 0.0695),    # right of lower hole
            _quad_box(-0.007, 0.007, 0.079, 0.083, 0.0695, 0.0722),   # bridge above hole / notch floor
            _quad_box(-0.007, -0.002, 0.079, 0.083, 0.0722, 0.0740),  # left battle-notch ear
            _quad_box(0.002, 0.007, 0.079, 0.083, 0.0722, 0.0740),    # right battle-notch ear
        ])
        barrel = _merge_meshes([
            _quad_box(-0.014, 0.014, 0.350, 0.640, 0.027, 0.055),     # barrel tube top=0.055m
            _quad_box(-0.002, 0.002, 0.615, 0.635, 0.055, 0.0740),    # muzzle front sight post=0.0740m
        ])
        nif_bytes, meshes = _build_synthetic_nif([
            ("Synth_RearSight:0", "synth\\dual_rear", rear[0], (0.0, 0.0, 0.0), rear[1]),
            ("Synth_BarrelStandard:0", "synth\\baked_barrel", barrel[0], (0.0, 0.0, 0.0), barrel[1]),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-NOTCH-POST")
        self.assertIn("Synth_BarrelStandard:0", meas.detail)
        self.assertAlmostEqual(meas.rear_z, 0.0722, places=3)
        self.assertAlmostEqual(meas.front_z, 0.0740, places=3)
        self.assertAlmostEqual(meas.aim_line_z, 0.0740, places=3)

    def test_single_cluster_open_notch_sets_rear_z_only(self) -> None:
        # Standalone rear open U-notch with no front post must populate rear_z and leave front_z as None.
        rear = _merge_meshes([
            _quad_box(-0.010, 0.010, 0.050, 0.070, 0.120, 0.130),
            _quad_box(-0.010, -0.003, 0.050, 0.070, 0.130, 0.138),
            _quad_box(0.003, 0.010, 0.050, 0.070, 0.130, 0.138),
        ])
        nif_bytes, meshes = _build_synthetic_nif([
            ("Synth_RearOnlySight:0", "synth\\rear_only", rear[0], (0.0, 0.0, 0.0), rear[1]),
        ])
        meas = MSH.measure_nif_sight_height(nif_bytes, meshes.get)
        self.assertEqual(meas.method, "READ-NOTCH-POST")
        self.assertAlmostEqual(meas.rear_z, 0.130, places=3)
        self.assertIsNone(meas.front_z)
        self.assertAlmostEqual(meas.aim_line_z, 0.130, places=3)


class HygieneAndBuilderContractTests(unittest.TestCase):
    def test_repo_files_have_no_bom_private_header_or_drive_paths(self) -> None:
        private_marker = "PRIV" + "ATE:"
        targets = [
            MEASURE_SCRIPT,
            Path(__file__).resolve(),
            REPO / "dotnet" / "WeaponsEarly" / "Program.cs",
            REPO / "dotnet" / "CoreValues" / "Program.cs",
        ]
        for path in targets:
            raw = path.read_bytes()
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"), f"UTF-8 BOM in {path.name}")
            text = raw.decode("utf-8")
            self.assertNotIn(private_marker, text, f"privacy banner leaked into {path.name}")
            self.assertIsNone(WIN_DRIVE_RE.search(text), f"Windows drive path leaked into {path.name}")

    def test_weapons_early_builder_kywd_obts_appr_and_step8_zoom_invariance(self) -> None:
        dll = _find_prebuilt_dll("WeaponsEarly")
        if dll is None:
            self.skipTest("WeaponsEarly.dll not prebuilt (set FO4SF_DOTNET_BUILD_DIR)")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            st_dir = root / "st"
            run_st = subprocess.run(["dotnet", "exec", str(dll), "selftest", str(st_dir)], capture_output=True, text=True)
            self.assertEqual(run_st.returncode, 0, f"selftest failed: {run_st.stdout}\n{run_st.stderr}")

            sf_path = st_dir / "sf_fixture" / "Starfield.esm"
            zoom_spec = json.loads((st_dir / "synthetic_spec.json").read_text(encoding="utf-8"))
            no_zoom_spec = json.loads(json.dumps(zoom_spec))
            for w in no_zoom_spec["weapons"]:
                w.pop("owned_zoom", None)

            spec_no_zoom = root / "spec_no_zoom.json"
            spec_with_zoom = root / "spec_with_zoom.json"
            spec_no_zoom.write_text(json.dumps(no_zoom_spec), encoding="utf-8")
            spec_with_zoom.write_text(json.dumps(zoom_spec), encoding="utf-8")

            out_a = root / "out_a"
            out_b = root / "out_b"
            for sp, od in ((spec_no_zoom, out_a), (spec_with_zoom, out_b)):
                r_b = subprocess.run(["dotnet", "exec", str(dll), "build", str(sf_path), "--spec", str(sp), str(od)], capture_output=True, text=True)
                self.assertEqual(r_b.returncode, 0, f"build failed: {r_b.stdout}\n{r_b.stderr}")
                r_c = subprocess.run(["dotnet", "exec", str(dll), "check", str(od / "FO4SFWeaponsEarly.esm"), str(sf_path), "--spec", str(sp)], capture_output=True, text=True)
                self.assertEqual(r_c.returncode, 0, f"check failed: {r_c.stdout}\n{r_c.stderr}")

            with Plugin(out_a / "FO4SFWeaponsEarly.esm") as pa, Plugin(out_b / "FO4SFWeaponsEarly.esm") as pb:
                # FormID invariance: every KYWD, AMMO, WEAP, OMOD, COBJ, LVLI keeps exact FormID when owned ZOOM is added
                for grp in ("KYWD", "AMMO", "WEAP", "OMOD", "COBJ", "LVLI"):
                    ia = [(r.formid, r.edid) for r in pa.records(grp)]
                    ib = [(r.formid, r.edid) for r in pb.records(grp)]
                    self.assertEqual(ia, ib, f"FormID shifted in group {grp!r}")

                # KYWD typing: ap has TNAM=2 + FULL; ma has neither
                kw_by_edid = {r.edid: r for r in pb.records("KYWD")}
                ap_kw = kw_by_edid["FO4_WE_ap_gun_receiver"]
                ma_kw = kw_by_edid["FO4_WE_ma_TestRifle"]
                self.assertEqual(struct.unpack("<I", ap_kw.get(b"TNAM"))[0], 2)
                self.assertEqual(zstring(ap_kw.get(b"FULL")), "Receiver")
                self.assertIsNone(ma_kw.get(b"TNAM"))
                self.assertIsNone(ma_kw.get(b"FULL"))

                # WEAP checks: TestRifle has OBTS + owned ZOOM (Step 8 FormID > LVLI FormID); TestThrown has no APPR
                w_by_edid = {r.edid: r for r in pb.records("WEAP")}
                rifle = w_by_edid["FO4_WE_TestRifle"]
                thrown = w_by_edid["FO4_WE_TestThrown"]
                self.assertIsNotNone(rifle.get(b"OBTS"))
                self.assertIsNone(thrown.get(b"APPR"))
                self.assertIsNone(thrown.get(b"OBTS"))

                zooms = list(pb.records("ZOOM"))
                lvlis = list(pb.records("LVLI"))
                self.assertEqual(len(zooms), 1)
                self.assertGreater(zooms[0].formid, max(r.formid for r in lvlis))
                waim = rifle.get(b"WAIM")
                self.assertEqual(struct.unpack_from("<I", waim, 4)[0], zooms[0].formid)
                zd = MSH.decode_zoom_record(zooms[0])
                self.assertEqual(zd.imagespace_mod, 0)
                self.assertAlmostEqual(zd.camera_offset[2], -0.015, places=4)
                self.assertAlmostEqual(zd.fov_mult, 0.0, places=4)
                self.assertEqual(zd.overlay, 0)

            # Negative: unknown default_omods reference must be refused (not silently ignored)
            bad_spec = json.loads(json.dumps(zoom_spec))
            bad_spec["weapons"][0]["default_omods"] = [{"edid_out": "FO4_WE_mod_NonExistent_Typo"}]
            bad_spec_path = root / "spec_bad_default_omod.json"
            bad_spec_path.write_text(json.dumps(bad_spec), encoding="utf-8")
            r_bad = subprocess.run(
                ["dotnet", "exec", str(dll), "build", str(sf_path), "--spec", str(bad_spec_path), str(root / "out_bad")],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(r_bad.returncode, 0, "WeaponsEarly build silently accepted unknown default_omods entry")

            # Negative: scoped weapon with iron-sight owned_zoom must be refused
            scoped_spec = json.loads(json.dumps(zoom_spec))
            scoped_spec["weapons"][0]["aim_override"]["has_scope"] = True
            scoped_spec_path = root / "spec_scoped_zoom.json"
            scoped_spec_path.write_text(json.dumps(scoped_spec), encoding="utf-8")
            r_sc = subprocess.run(
                ["dotnet", "exec", str(dll), "build", str(sf_path), "--spec", str(scoped_spec_path), str(root / "out_sc")],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(r_sc.returncode, 0, "WeaponsEarly build accepted iron-sight owned_zoom on HasScope=true weapon")

    def test_core_values_builder_no_empty_appr_and_trailing_zoom_invariance(self) -> None:
        dll = _find_prebuilt_dll("CoreValues")
        if dll is None:
            self.skipTest("CoreValues.dll not prebuilt (set FO4SF_DOTNET_BUILD_DIR)")

        with tempfile.TemporaryDirectory() as td:
            st_dir = Path(td) / "st_cv"
            run_st = subprocess.run(
                ["dotnet", "exec", str(dll), "selftest", str(st_dir)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertEqual(run_st.returncode, 0, f"CoreValues selftest failed: {run_st.stdout}\n{run_st.stderr}")

            with Plugin(st_dir / "arsenal_on" / "FO4SFCoreValues.esm") as p_base, Plugin(
                st_dir / "sight_zooms_on" / "FO4SFCoreValues.esm"
            ) as p_zoom:
                for grp in ("AVIF", "GLOB", "AMMO", "WEAP"):
                    self.assertEqual(
                        [(r.formid, r.edid) for r in p_base.records(grp)],
                        [(r.formid, r.edid) for r in p_zoom.records(grp)],
                        f"CoreValues FormID shifted in {grp!r}",
                    )

                weaps = list(p_zoom.records("WEAP"))
                self.assertEqual(len(weaps), 25)
                for w in weaps:
                    self.assertIsNone(w.get(b"APPR"), f"WEAP {w.edid} still emits APPR")
                    self.assertIsNone(w.get(b"OBTS"), f"WEAP {w.edid} unexpectedly emits OBTS")

                zooms = list(p_zoom.records("ZOOM"))
                self.assertEqual(len(zooms), 2)
                self.assertTrue(all((z.formid & 0x00FFFFFF) >= 0x0008E0 for z in zooms))
                for z in zooms:
                    zd = MSH.decode_zoom_record(z)
                    self.assertEqual(zd.imagespace_mod, 0)
                    self.assertAlmostEqual(zd.fov_mult, 0.0, places=4)
                    self.assertEqual(zd.overlay, 0)

            # Negative: CoreValues build must refuse wiring an iron-sight ZOOM onto a scoped/non-playable weapon
            sz_sf = st_dir / "sight_zooms_fixture" / "Starfield.esm"
            bad_scoped_json = Path(td) / "bad_scoped_zoom.json"
            bad_scoped_json.write_text(
                json.dumps({
                    "zooms": [{
                        "id": "0008E5",
                        "edid": "SYN_ZM_BadScoped",
                        "weapon_id": "00089E",
                        "donor_zoom_id": "001954DA",
                        "camera_offset": [0.0, 0.0, -0.01],
                        "fov_mult": 0.0,
                        "overlay": 0,
                    }]
                }),
                encoding="utf-8",
            )
            r_bad_cv = subprocess.run(
                ["dotnet", "exec", str(dll), "build", str(sz_sf), str(Path(td) / "out_bad_cv"), "--sight-zooms", str(bad_scoped_json)],
                cwd=str(REPO),
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(r_bad_cv.returncode, 0, "CoreValues build accepted iron-sight ZOOM on non-playable/scoped weapon")


if __name__ == "__main__":
    unittest.main()
