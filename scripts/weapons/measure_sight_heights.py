"""Offline weapon iron-sight height measurement and ZOOM CameraOffset calibration tool.

Reads converted weapon NIFs (from BA2 archives or loose disk trees) alongside donor weapon
NIFs and donor ZOOM records from a Starfield master plugin, measures sight-line Z above the
weapon root origin, and computes calibrated CameraOffset (X, Y, Z) values for plugin-owned
iron-sight ZOOM records.

Coordinate & sign convention (measured across vanilla iron-sight vs reflex-sight ZOOM pairs):
  * NIF coordinates are in meters (+Y forward along barrel, +Z up from weapon grip/root).
  * In Starfield ZOOM.ZNAM, CameraOffset is stored at byte offset +4 as 3 little-endian floats
    (X, Y, Z) in meters; raising a sight (+delta_z on the weapon mesh) shifts CameraOffset.Z
    negatively (-delta_z) to lower the weapon relative to the camera eye line:
        new_cam_z = donor_cam_z - (target_sight_z - donor_sight_z)
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fo4sf import nif, sfmesh, sfnif  # noqa: E402
from fo4sf.ba2 import Ba2  # noqa: E402
from fo4sf.planet.esm import Plugin, zstring  # noqa: E402

IDENTITY_ROT: tuple[float, ...] = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
IDENTITY_XFORM = ((0.0, 0.0, 0.0), IDENTITY_ROT, 1.0)

SIGHT_INCLUDE_TOKENS = (
    "sight",
    "optic",
    "aim",
    "tritium",
    "reticle",
    "ironsight",
    "frontsight",
    "rearsight",
    "reflex",
)
SIGHT_EXCLUDE_TOKENS = (
    "carryhandle",
    "mount",
    "decal",
    "glass",
    "lens",
    "frontglow",
    "glowmesh",
)

# Threshold separating shallow post/blade/notch sights from tall ring/hooded aperture sights (m).
APERTURE_HEIGHT_THRESHOLD_M = 0.030
POST_SIGHT_FRACTION = 0.85
APERTURE_SIGHT_FRACTION = 0.60
CENTERLINE_HALF_WIDTH_M = 0.018

EXEMPT_HIP_FIRE_TOKENS = (
    "minigun",
    "microgun",
    "flamer",
    "arcwelder",
    "fatman",
    "missilelauncher",
    "grenade",
    "mine",
    "molotov",
    "unarmed",
    "baton",
    "baseballbat",
    "knife",
    "switchblade",
    "machete",
    "knuckles",
    "poolcue",
    "tireiron",
    "axe",
    "cutlass",
)


@dataclass(frozen=True)
class SightMeasurement:
    sight_z: float
    method: str  # "READ-NODE" | "READ-BOUNDS"
    detail: str
    z_min: float
    z_max: float
    vertex_count: int


@dataclass(frozen=True)
class ZoomData:
    form_id: int
    edid: str
    imagespace_mod: int
    camera_offset: tuple[float, float, float]
    fov_mult: float
    overlay: int


def norm_rel_path(path: str) -> str:
    s = path.strip().replace("/", "\\").lower().lstrip("\\")
    while "\\\\" in s:
        s = s.replace("\\\\", "\\")
    if s.startswith("data\\"):
        s = s[5:]
    return s


def quat_to_mat(q: tuple[float, float, float, float]) -> tuple[float, ...]:
    """Convert NIF (w, x, y, z) quaternion to a 9-element row-major 3x3 rotation matrix."""
    w, x, y, z = q
    n = math.sqrt(w * w + x * x + y * y + z * z)
    if n > 1e-8:
        w, x, y, z = w / n, x / n, y / n, z / n
    else:
        return IDENTITY_ROT
    return (
        1.0 - 2.0 * (y * y + z * z),
        2.0 * (x * y - w * z),
        2.0 * (x * z + w * y),
        2.0 * (x * y + w * z),
        1.0 - 2.0 * (x * x + z * z),
        2.0 * (y * z - w * x),
        2.0 * (x * z - w * y),
        2.0 * (y * z + w * x),
        1.0 - 2.0 * (x * x + y * y),
    )


def mat_vec(r: Sequence[float], v: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        r[0] * v[0] + r[1] * v[1] + r[2] * v[2],
        r[3] * v[0] + r[4] * v[1] + r[5] * v[2],
        r[6] * v[0] + r[7] * v[1] + r[8] * v[2],
    )


def compose_xform(
    parent: tuple[tuple[float, float, float], tuple[float, ...], float],
    local: tuple[tuple[float, float, float], tuple[float, ...], float],
) -> tuple[tuple[float, float, float], tuple[float, ...], float]:
    (tp, rp, sp), (tl, rl, sl) = parent, local
    r = tuple(
        sum(rp[3 * a + k] * rl[3 * k + b] for k in range(3))
        for a in range(3)
        for b in range(3)
    )
    rv = mat_vec(rp, tl)
    t = (tp[0] + sp * rv[0], tp[1] + sp * rv[1], tp[2] + sp * rv[2])
    return t, r, sp * sl


def transform_point(
    xform: tuple[tuple[float, float, float], tuple[float, ...], float],
    pt: tuple[float, float, float],
) -> tuple[float, float, float]:
    t, r, s = xform
    rv = mat_vec(r, pt)
    return (t[0] + s * rv[0], t[1] + s * rv[1], t[2] + s * rv[2])


def parse_connect_points_parents(blk: bytes) -> list[tuple[str, str, tuple[float, float, float, float], tuple[float, float, float], float]]:
    """Parse BSConnectPoint::Parents block into (parent_node, cp_name, quat_wxyz, trans_xyz, scale)."""
    out: list[tuple[str, str, tuple[float, float, float, float], tuple[float, float, float], float]] = []
    if len(blk) < 8:
        return out
    _, cnt = struct.unpack_from("<iI", blk, 0)
    p = 8
    for _ in range(cnt):
        if p + 4 > len(blk):
            break
        (plen,) = struct.unpack_from("<I", blk, p)
        p += 4
        if p + plen + 4 > len(blk):
            break
        par = blk[p : p + plen].decode("latin-1", "replace")
        p += plen
        (nlen,) = struct.unpack_from("<I", blk, p)
        p += 4
        if p + nlen + 32 > len(blk):
            break
        nam = blk[p : p + nlen].decode("latin-1", "replace")
        p += nlen
        quat = struct.unpack_from("<4f", blk, p)
        p += 16
        tr = struct.unpack_from("<3f", blk, p)
        p += 12
        (sc,) = struct.unpack_from("<f", blk, p)
        p += 4
        out.append((par, nam, quat, tr, sc))
    return out


def is_sight_name(name: str) -> bool:
    low = name.lower()
    if any(ex in low for ex in SIGHT_EXCLUDE_TOKENS):
        return False
    return any(tok in low for tok in SIGHT_INCLUDE_TOKENS)


def sight_z_from_vertical_span(z_min: float, z_max: float, *, is_reflex: bool = False) -> float:
    """Compute aim-line Z from a sight shape's vertical span [z_min, z_max].

    Shallow post/blade/tritium sights (span <= 30 mm) place the aim line near the post tip
    (85% up from base); tall ring/hooded aperture sights (span > 30 mm) and reflex/holo optic
    housings place the aim line through the aperture/window center (60% up from base).
    """
    dz = z_max - z_min
    if dz <= 0.0:
        return z_max
    if is_reflex:
        return z_min + APERTURE_SIGHT_FRACTION * dz
    frac = POST_SIGHT_FRACTION if dz <= APERTURE_HEIGHT_THRESHOLD_M else APERTURE_SIGHT_FRACTION
    return z_min + frac * dz


def compute_calibrated_camera_offset(
    target_sight_z: float,
    donor_sight_z: float,
    donor_camera_offset: tuple[float, float, float],
    decimals: int = 5,
) -> tuple[float, float, float]:
    """Compute calibrated ZOOM CameraOffset (X, Y, Z) from measured sight heights.

    Because positive ZOOM CameraOffset.Z elevates the weapon relative to the ADS camera
    (verified across 12 vanilla iron-vs-reflex pairs), a taller target sight (delta_z > 0)
    requires shifting CameraOffset.Z negatively by -delta_z.
    """
    delta_z = target_sight_z - donor_sight_z
    cx, cy, cz = donor_camera_offset
    return (round(cx, decimals), round(cy, decimals), round(cz - delta_z, decimals))


def _box_corners(box: Sequence[float]) -> list[tuple[float, float, float]]:
    cx, cy, cz, ex, ey, ez = box[:6]
    return [
        (cx + sx * ex, cy + sy * ey, cz + sz * ez)
        for sx in (-1.0, 1.0)
        for sy in (-1.0, 1.0)
        for sz in (-1.0, 1.0)
    ]


def _extract_nif_world_geometry(
    nif_bytes: bytes,
    mesh_loader: Callable[[str], bytes | None],
    root_xform: tuple[tuple[float, float, float], tuple[float, ...], float] = IDENTITY_XFORM,
) -> tuple[
    dict[int, tuple[str, tuple[tuple[float, float, float], tuple[float, ...], float]]],
    dict[str, tuple[tuple[float, float, float], tuple[float, ...], float]],
    list[tuple[int, str, int | None, str, list[tuple[float, float, float]]]],
    dict[int, int],
]:
    """Parse a BS 173/175 NIF into world-space nodes, connect points, shape vertex lists, and parent links."""
    nf = nif.parse(nif_bytes)
    world_fn = nif.world_transforms(nf, placed=False)

    parent_of: dict[int, int] = {}
    nodes: dict[int, tuple[str, tuple[tuple[float, float, float], tuple[float, ...], float]]] = {}
    node_by_name: dict[str, tuple[tuple[float, float, float], tuple[float, ...], float]] = {}

    for i in range(len(nf.blocks)):
        bt = nf.type_of(i)
        if bt.endswith("Node") and bt != "BSFaceGenNiNode":
            nidx = struct.unpack_from("<i", nf.blocks[i], 0)[0]
            nnm = nf.strings[nidx].decode("latin-1", "replace") if 0 <= nidx < len(nf.strings) else ""
            wx = compose_xform(root_xform, world_fn(i))
            nodes[i] = (nnm, wx)
            if nnm and nnm not in node_by_name:
                node_by_name[nnm] = wx
            for child in nif.node_children(nf, i):
                parent_of.setdefault(child, i)

    cps: dict[str, tuple[tuple[float, float, float], tuple[float, ...], float]] = {}
    shapes: list[tuple[int, str, int | None, str, list[tuple[float, float, float]]]] = []

    for i in range(len(nf.blocks)):
        bt = nf.type_of(i)
        if bt == "BSConnectPoint::Parents":
            for par, nam, quat, tr, sc in parse_connect_points_parents(nf.blocks[i]):
                local_cp = (tr, quat_to_mat(quat), sc)
                if par and par in node_by_name:
                    cps[nam] = compose_xform(node_by_name[par], local_cp)
                else:
                    cps[nam] = compose_xform(root_xform, local_cp)
        elif bt == "BSGeometry":
            g = sfnif.parse_bsgeometry(nf.blocks[i])
            gnm = nf.strings[g.name_idx].decode("latin-1", "replace") if 0 <= g.name_idx < len(nf.strings) else ""
            wx = compose_xform(root_xform, world_fn(i))
            mref = next((m for m in g.meshes if m is not None), None)
            pts: list[tuple[float, float, float]] = []
            if mref is not None:
                mpath = mref.path.decode("latin-1", "replace")
                rel_mesh = norm_rel_path(
                    "geometries\\" + mpath + ("" if mpath.lower().endswith(".mesh") else ".mesh")
                )
                mb = mesh_loader(rel_mesh)
                if mb is not None:
                    pm = sfmesh.parse(mb)
                    for qp in pm.positions:
                        lp = sfmesh.decode_position(qp, pm.scale)
                        pts.append(transform_point(wx, lp))
            if not pts:
                for corner in _box_corners(g.box):
                    pts.append(transform_point(wx, corner))
            pidx = parent_of.get(i)
            pnm = nodes[pidx][0] if pidx is not None and pidx in nodes else ""
            shapes.append((i, gnm, pidx, pnm, pts))

    return nodes, cps, shapes, parent_of


def _has_ancestor_in(block_idx: int, target_ids: set[int], parent_of: dict[int, int]) -> bool:
    seen: set[int] = set()
    cur = parent_of.get(block_idx)
    while cur is not None and cur not in seen:
        if cur in target_ids:
            return True
        seen.add(cur)
        cur = parent_of.get(cur)
    return False


def measure_nif_sight_height(
    nif_bytes: bytes,
    mesh_loader: Callable[[str], bytes | None],
    root_xform: tuple[tuple[float, float, float], tuple[float, ...], float] = IDENTITY_XFORM,
    prefer_all_shapes_as_sight: bool = False,
) -> SightMeasurement:
    """Measure iron-sight Z (meters above weapon root) from a Starfield NIF."""
    nodes, _cps, shapes, parent_of = _extract_nif_world_geometry(nif_bytes, mesh_loader, root_xform=root_xform)

    # 1. Explicit sight/optic/aim nodes & shapes (READ-NODE)
    sight_nodes = [(idx, nm, wx) for idx, (nm, wx) in nodes.items() if is_sight_name(nm)]
    sight_node_ids = {idx for idx, _, _ in sight_nodes}

    # Build descendant check for sight nodes (walking full ancestor chain, not just direct parent)
    sight_shapes: list[tuple[str, list[tuple[float, float, float]]]] = []
    for idx, gnm, pidx, pnm, pts in shapes:
        if not pts:
            continue
        if prefer_all_shapes_as_sight:
            if not any(ex in gnm.lower() for ex in SIGHT_EXCLUDE_TOKENS):
                sight_shapes.append((gnm, pts))
        elif (
            pidx in sight_node_ids
            or _has_ancestor_in(idx, sight_node_ids, parent_of)
            or is_sight_name(pnm)
            or is_sight_name(gnm)
        ) and not any(ex in gnm.lower() for ex in SIGHT_EXCLUDE_TOKENS):
            sight_shapes.append((gnm, pts))

    if sight_shapes:
        # Prefer explicit reticle/tritium/aim shapes if present (e.g., glowing sight dots)
        reticle_shapes = [
            (nm, pts)
            for nm, pts in sight_shapes
            if any(tok in nm.lower() for tok in ("tritium", "reticle", "aim"))
        ]
        # Also detect projected reflex reticle quads (4..8 vertex Plane* shapes paired with a reflex/holo housing)
        has_reflex_sibling = any(
            any(tok in nm.lower() for tok in ("reflex", "holo"))
            for nm, _ in sight_shapes
        )
        if not reticle_shapes and has_reflex_sibling:
            plane_reticles = [
                (nm, pts)
                for nm, pts in sight_shapes
                if nm.lower().startswith("plane") and len(pts) <= 8
            ]
            if plane_reticles:
                reticle_shapes = plane_reticles

        if reticle_shapes:
            chosen = reticle_shapes
        else:
            named_sight_shapes = [(nm, pts) for nm, pts in sight_shapes if is_sight_name(nm)]
            chosen = named_sight_shapes if named_sight_shapes else sight_shapes
        raw_pts = [p for _, pts in chosen for p in pts]
        if reticle_shapes:
            all_pts = raw_pts
        else:
            # Restrict non-reticle sight spans to centerline to exclude off-axis mounting brackets
            center_pts = [p for p in raw_pts if abs(p[0]) <= CENTERLINE_HALF_WIDTH_M]
            all_pts = center_pts if center_pts else raw_pts
        z_min = min(p[2] for p in all_pts)
        z_max = max(p[2] for p in all_pts)
        if reticle_shapes:
            sight_z = 0.5 * (z_min + z_max)
        else:
            is_reflex_housing = any(
                any(tok in nm.lower() for tok in ("reflex", "holo"))
                for nm, _ in chosen
            )
            sight_z = sight_z_from_vertical_span(z_min, z_max, is_reflex=is_reflex_housing)
        names_str = ",".join(nm for nm, _ in chosen[:4])
        return SightMeasurement(
            sight_z=sight_z,
            method="READ-NODE",
            detail=f"sight_shapes[{names_str}] z=[{z_min:.4f},{z_max:.4f}]",
            z_min=z_min,
            z_max=z_max,
            vertex_count=len(all_pts),
        )

    if sight_nodes:
        # Pure helper/marker sight node without child BSGeometry
        z_vals = [wx[0][2] for _, _, wx in sight_nodes]
        sight_z = sum(z_vals) / len(z_vals)
        names_str = ",".join(nm for _, nm, _ in sight_nodes[:4])
        return SightMeasurement(
            sight_z=sight_z,
            method="READ-NODE",
            detail=f"sight_helper_nodes[{names_str}]",
            z_min=min(z_vals),
            z_max=max(z_vals),
            vertex_count=0,
        )

    # 2. Upper-rail centerline geometry fallback (READ-BOUNDS)
    all_pts = [p for _, _, _, _, pts in shapes for p in pts]
    if not all_pts:
        raise ValueError("NIF contains no measurable geometry or sight nodes")

    center_pts = [p for p in all_pts if abs(p[0]) <= CENTERLINE_HALF_WIDTH_M]
    rail_pts = center_pts if center_pts else all_pts
    z_min = min(p[2] for p in rail_pts)
    z_max = max(p[2] for p in rail_pts)
    return SightMeasurement(
        sight_z=z_max,
        method="READ-BOUNDS",
        detail=f"centerline_rail(|x|<={CENTERLINE_HALF_WIDTH_M:.3f}m) z=[{z_min:.4f},{z_max:.4f}]",
        z_min=z_min,
        z_max=z_max,
        vertex_count=len(rail_pts),
    )


def measure_donor_assembled_sight_height(
    receiver_nif_bytes: bytes,
    part_nif_bytes: bytes | None,
    connect_point_name: str | None,
    mesh_loader: Callable[[str], bytes | None],
    part_is_sight_nif: bool = False,
) -> SightMeasurement:
    """Measure a modular donor weapon's iron-sight Z by placing its sight/barrel NIF at its connect point."""
    if part_nif_bytes is None:
        return measure_nif_sight_height(receiver_nif_bytes, mesh_loader)

    _nodes, cps, _shapes, _parent_of = _extract_nif_world_geometry(receiver_nif_bytes, mesh_loader)
    root_xform = IDENTITY_XFORM
    if connect_point_name:
        cp_match = None
        for k, v in cps.items():
            if k.lower() == connect_point_name.lower():
                cp_match = v
                break
        if cp_match is None:
            raise ValueError(
                f"Receiver NIF missing connect point {connect_point_name!r}; available={sorted(cps.keys())}"
            )
        root_xform = cp_match

    meas = measure_nif_sight_height(
        part_nif_bytes,
        mesh_loader,
        root_xform=root_xform,
        prefer_all_shapes_as_sight=part_is_sight_nif,
    )
    cp_tag = f"cp={connect_point_name}@{root_xform[0][2]:+.4f}" if connect_point_name else "root"
    return SightMeasurement(
        sight_z=meas.sight_z,
        method=meas.method,
        detail=f"{cp_tag} -> {meas.detail}",
        z_min=meas.z_min,
        z_max=meas.z_max,
        vertex_count=meas.vertex_count,
    )


def decode_zoom_record(rec) -> ZoomData:
    znam = rec.get(b"ZNAM")
    if not znam or len(znam) < 21:
        raise ValueError(f"ZOOM 0x{rec.formid:08X} ({rec.edid}) missing or truncated ZNAM")
    imad = struct.unpack_from("<I", znam, 0)[0]
    cam = struct.unpack_from("<3f", znam, 4)
    fov = struct.unpack_from("<f", znam, 16)[0]
    ovl = znam[20]
    return ZoomData(
        form_id=rec.formid,
        edid=rec.edid or "",
        imagespace_mod=imad,
        camera_offset=(float(cam[0]), float(cam[1]), float(cam[2])),
        fov_mult=float(fov),
        overlay=int(ovl),
    )


def classify_weapon_exemption(
    edid: str,
    non_playable: bool,
    has_scope: bool,
    zoom_fid: int,
    extra_exempt_edids: Iterable[str] = (),
) -> str | None:
    """Return exemption reason string, or None if the weapon is a playable iron-sight firearm."""
    if non_playable:
        return "EXEMPT (non-playable)"
    if zoom_fid == 0:
        return "EXEMPT (melee/hip-fire)"
    if has_scope:
        return "EXEMPT (scoped)"
    low = edid.lower()
    if any(low == x.lower() for x in extra_exempt_edids):
        return "EXEMPT (melee/hip-fire)"
    if any(tok in low for tok in EXEMPT_HIP_FIRE_TOKENS):
        return "EXEMPT (melee/hip-fire)"
    return None


class AssetResolver:
    """Read-only BA2 + loose-file asset resolver for NIF and .mesh files."""

    def __init__(self, data_dir: Path, ba2_names: Sequence[str]):
        self.data_dir = data_dir
        self.ba2s: list[tuple[str, Ba2]] = []
        for nm in ba2_names:
            p = data_dir / nm
            if p.is_file():
                self.ba2s.append((nm, Ba2(str(p))))

    def read(self, rel: str) -> bytes | None:
        n = norm_rel_path(rel)
        loose = self.data_dir / Path(*n.split("\\"))
        if loose.is_file():
            return loose.read_bytes()
        for _nm, b in self.ba2s:
            idx = b.find(n)
            if idx is not None:
                return b.read(idx)
        return None


def _auto_discover_donor_entry(
    sf_plg: Plugin,
    donor_weap,
    omods_by_fid: dict[int, object],
    zooms_by_fid: dict[int, ZoomData],
) -> dict:
    """Fallback auto-discovery of donor receiver + sight/barrel NIF and ZOOM from Starfield.esm."""
    waim = donor_weap.get(b"WAIM")
    zoom_fid = struct.unpack_from("<I", waim, 4)[0] if waim and len(waim) >= 12 else 0
    obts = donor_weap.get(b"OBTS") or b""
    found_omods = []
    for off in range(0, max(0, len(obts) - 3)):
        val = struct.unpack_from("<I", obts, off)[0]
        if val in omods_by_fid and val not in found_omods:
            found_omods.append(val)

    rec_nif = None
    part_nif = None
    cp_name = None
    part_is_sight = False
    for oid in found_omods[:16]:
        om = omods_by_fid[oid]
        ml = zstring(om.get(b"MODL")) if om.get(b"MODL") else ""
        if not ml:
            continue
        ed_low = (om.edid or "").lower()
        rel = norm_rel_path("meshes\\" + ml if not norm_rel_path(ml).startswith("meshes\\") else ml)
        if "receiver" in ed_low and rec_nif is None:
            rec_nif = rel
        elif ("optics" in ed_low or "sight" in ed_low) and part_nif is None:
            part_nif = rel
            cp_name = "P-Scope"
            part_is_sight = True
        elif "slide" in ed_low and part_nif is None:
            part_nif = rel
            cp_name = "P-Slide"
        elif "barrel" in ed_low and "null" not in ed_low and "dummy" not in ml.lower() and part_nif is None:
            part_nif = rel
            cp_name = "P-Barrel"

    if rec_nif is None:
        ml = zstring(donor_weap.get(b"MODL")) if donor_weap.get(b"MODL") else ""
        if ml:
            rec_nif = norm_rel_path("meshes\\" + ml if not norm_rel_path(ml).startswith("meshes\\") else ml)

    return {
        "receiver_nif": rec_nif or "",
        "part_nif": part_nif,
        "connect_point": cp_name,
        "part_is_sight": part_is_sight,
        "rig_zoom_fid": zoom_fid,
        "template_zoom_fid": zoom_fid,
    }


def _read_plugin_weapons(esm_path: Path) -> list[dict]:
    out: list[dict] = []
    with Plugin(str(esm_path)) as plg:
        for r in plg.records("WEAP"):
            modl = zstring(r.get(b"MODL")) if r.get(b"MODL") else ""
            waim = r.get(b"WAIM")
            zoom_fid = 0
            has_scope = False
            if waim and len(waim) >= 14:
                zoom_fid = struct.unpack_from("<I", waim, 4)[0]
                has_scope = bool(waim[13])
            out.append(
                {
                    "plugin": esm_path.name,
                    "form_id": r.formid,
                    "local_id": r.formid & 0xFFFFFF,
                    "edid": r.edid or "",
                    "non_playable": bool(r.flags & 0x4),
                    "has_scope": has_scope,
                    "zoom_fid": zoom_fid,
                    "model": modl,
                }
            )
    return out


def run_calibration(args: argparse.Namespace) -> int:
    data_dir = Path(args.sf_data)
    sf_esm = data_dir / "Starfield.esm"
    config = json.loads(Path(args.config).read_text(encoding="utf-8-sig")) if args.config else {}

    ba2_names = config.get(
        "ba2_archives",
        [
            "FO4SFWeaponsEarly - Main.ba2",
            "FO4ActorRaider - Main.ba2",
            "FO4Port - Main.ba2",
            "Starfield - MeshesPatch.ba2",
            "Starfield - Meshes01.ba2",
            "Starfield - Meshes02.ba2",
        ],
    )
    resolver = AssetResolver(data_dir, ba2_names)

    with Plugin(str(sf_esm)) as sf:
        zooms_by_fid = {r.formid: decode_zoom_record(r) for r in sf.records("ZOOM") if r.get(b"ZNAM") and len(r.get(b"ZNAM")) >= 21}
        sf_weaps_by_edid = {r.edid.lower(): r for r in sf.records("WEAP") if r.edid}
        sf_omods_by_fid = {r.formid: r for r in sf.records("OMOD")}

    donor_map: dict[str, dict] = {k.lower(): v for k, v in config.get("donors", {}).items()}
    weapon_donor_map: dict[str, str] = {k.lower(): v for k, v in config.get("weapon_donors", {}).items()}
    extra_exempt: list[str] = list(config.get("exempt_edids", []))

    # Also infer weapon -> donor from weapons_early_spec.json if provided
    we_spec = None
    if args.we_spec:
        we_spec = json.loads(Path(args.we_spec).read_text(encoding="utf-8-sig"))
        for ws in we_spec.get("weapons", []):
            weapon_donor_map.setdefault(ws["edid_out"].lower(), ws["sf_donor_edid"])

    plugin_inputs: list[tuple[str, Path]] = []
    if args.we_esm:
        plugin_inputs.append(("WeaponsEarly", Path(args.we_esm)))
    if args.cv_esm:
        plugin_inputs.append(("CoreValues", Path(args.cv_esm)))

    donor_cache: dict[str, tuple[SightMeasurement, ZoomData, ZoomData, str]] = {}

    def resolve_donor(donor_edid: str) -> tuple[SightMeasurement, ZoomData, ZoomData, str]:
        key = donor_edid.lower()
        if key in donor_cache:
            return donor_cache[key]
        dcfg = donor_map.get(key)
        if dcfg is None:
            dw = sf_weaps_by_edid.get(key)
            if dw is None:
                raise RuntimeError(f"Donor WEAP {donor_edid!r} not found in Starfield.esm or config")
            with Plugin(str(sf_esm)) as sf_inner:
                dcfg = _auto_discover_donor_entry(sf_inner, dw, sf_omods_by_fid, zooms_by_fid)
        rec_nif = dcfg["receiver_nif"]
        part_nif = dcfg.get("part_nif")
        cp_name = dcfg.get("connect_point")
        part_is_sight = bool(dcfg.get("part_is_sight", False))
        rig_zfid = int(str(dcfg["rig_zoom_fid"]), 16) if isinstance(dcfg["rig_zoom_fid"], str) else int(dcfg["rig_zoom_fid"])
        tpl_zfid = int(str(dcfg.get("template_zoom_fid", rig_zfid)), 16) if isinstance(dcfg.get("template_zoom_fid", rig_zfid), str) else int(dcfg.get("template_zoom_fid", rig_zfid))

        rec_bytes = resolver.read(rec_nif)
        if rec_bytes is None:
            raise RuntimeError(f"Missing donor receiver NIF: {rec_nif}")
        part_bytes = resolver.read(part_nif) if part_nif else None
        if part_nif and part_bytes is None:
            raise RuntimeError(f"Missing donor part NIF: {part_nif}")

        dmeas = measure_donor_assembled_sight_height(
            rec_bytes, part_bytes, cp_name, resolver.read, part_is_sight_nif=part_is_sight
        )
        rig_zoom = zooms_by_fid[rig_zfid]
        tpl_zoom = zooms_by_fid[tpl_zfid]
        donor_nif_label = f"{rec_nif} + {part_nif}" if part_nif else rec_nif
        donor_cache[key] = (dmeas, rig_zoom, tpl_zoom, donor_nif_label)
        return donor_cache[key]

    rows: list[dict] = []
    we_zoom_updates: dict[str, dict] = {}
    cv_zoom_entries: list[dict] = []
    cv_next_zoom_id = int(str(config.get("cv_zoom_start_id", "0x0008E0")), 16)

    for tag, esm_path in plugin_inputs:
        for w in _read_plugin_weapons(esm_path):
            edid = w["edid"]
            donor_edid = weapon_donor_map.get(edid.lower(), "")
            exempt_reason = classify_weapon_exemption(
                edid=edid,
                non_playable=w["non_playable"],
                has_scope=w["has_scope"],
                zoom_fid=w["zoom_fid"],
                extra_exempt_edids=extra_exempt,
            )
            fo4_nif_rel = norm_rel_path("meshes\\" + w["model"]) if w["model"] else ""
            if exempt_reason is not None:
                rows.append(
                    {
                        "plugin": w["plugin"],
                        "form_id": f"{w['form_id']:08X}",
                        "edid": edid,
                        "donor_edid": donor_edid or "-",
                        "fo4_nif": fo4_nif_rel or "-",
                        "donor_nif": "-",
                        "fo4_sight_z": "-",
                        "donor_sight_z": "-",
                        "donor_zoom": f"{w['zoom_fid']:08X}" if w["zoom_fid"] else "-",
                        "donor_cam_offset": "-",
                        "owned_zoom_edid": "-",
                        "computed_cam_offset": "-",
                        "method": exempt_reason,
                        "detail": "-",
                    }
                )
                continue

            if not donor_edid:
                raise RuntimeError(f"No donor_edid configured for playable iron-sight weapon {edid} ({w['plugin']})")
            nif_bytes = resolver.read(fo4_nif_rel)
            if nif_bytes is None:
                raise RuntimeError(f"Missing weapon NIF for {edid}: {fo4_nif_rel}")

            fmeas = measure_nif_sight_height(nif_bytes, resolver.read)
            dmeas, rig_zoom, tpl_zoom, donor_nif_label = resolve_donor(donor_edid)
            new_cam = compute_calibrated_camera_offset(fmeas.sight_z, dmeas.sight_z, rig_zoom.camera_offset)

            owned_edid = f"FO4_WE_ZM_{edid.removeprefix('FO4_WE_')}" if tag == "WeaponsEarly" else f"FO4_ZM_{edid.removeprefix('FO4_')}"
            rows.append(
                {
                    "plugin": w["plugin"],
                    "form_id": f"{w['form_id']:08X}",
                    "edid": edid,
                    "donor_edid": donor_edid,
                    "fo4_nif": fo4_nif_rel,
                    "donor_nif": donor_nif_label,
                    "fo4_sight_z": f"{fmeas.sight_z:.5f}",
                    "donor_sight_z": f"{dmeas.sight_z:.5f}",
                    "donor_zoom": f"{rig_zoom.form_id:08X} ({rig_zoom.edid}; tpl {tpl_zoom.form_id:08X})",
                    "donor_cam_offset": f"({rig_zoom.camera_offset[0]:+.5f}, {rig_zoom.camera_offset[1]:+.5f}, {rig_zoom.camera_offset[2]:+.5f})",
                    "owned_zoom_edid": owned_edid,
                    "computed_cam_offset": f"({new_cam[0]:+.5f}, {new_cam[1]:+.5f}, {new_cam[2]:+.5f})",
                    "method": fmeas.method,
                    "detail": f"fo4={fmeas.detail} | donor={dmeas.detail}",
                }
            )

            if tag == "WeaponsEarly":
                we_zoom_updates[edid] = {
                    "edid_out": owned_edid,
                    "donor_zoom_form_id": f"0x{tpl_zoom.form_id:08X}",
                    "rig_zoom_form_id": f"0x{rig_zoom.form_id:08X}",
                    "camera_offset": [new_cam[0], new_cam[1], new_cam[2]],
                    "fov_mult": 0.0,
                    "overlay": 0,
                }
            else:
                cv_zoom_entries.append(
                    {
                        "id": f"{cv_next_zoom_id:06X}",
                        "edid": owned_edid,
                        "weapon_id": f"{w['local_id']:06X}",
                        "weapon_edid": edid,
                        "donor_zoom_id": f"{tpl_zoom.form_id:08X}",
                        "rig_zoom_id": f"{rig_zoom.form_id:08X}",
                        "camera_offset": [new_cam[0], new_cam[1], new_cam[2]],
                        "fov_mult": 0.0,
                        "overlay": 0,
                    }
                )
                cv_next_zoom_id += 1

    # Write sight-height-table.tsv
    if args.tsv_out:
        tsv_path = Path(args.tsv_out)
        tsv_path.parent.mkdir(parents=True, exist_ok=True)
        cols = [
            "plugin",
            "form_id",
            "edid",
            "donor_edid",
            "fo4_nif",
            "donor_nif",
            "fo4_sight_z",
            "donor_sight_z",
            "donor_zoom",
            "donor_cam_offset",
            "owned_zoom_edid",
            "computed_cam_offset",
            "method",
            "detail",
        ]
        lines = []
        if args.header_comment:
            lines.append(args.header_comment)
        lines.append("\t".join(cols))
        for r in rows:
            lines.append("\t".join(str(r[c]) for c in cols))
        tsv_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    if args.cv_zooms_out:
        out_p = Path(args.cv_zooms_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        payload: dict = {}
        if args.json_private_value:
            payload["_private"] = args.json_private_value
        payload["zooms"] = cv_zoom_entries
        out_p.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")

    if args.we_spec_out and we_spec is not None:
        out_p = Path(args.we_spec_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        ap_names: dict[str, str] = config.get("ap_full_names", {})
        for ks in we_spec.get("keywords", []):
            if ks.get("kind", "").lower() == "ap" and ks["edid_out"] in ap_names:
                ks["full_name"] = ap_names[ks["edid_out"]]
        for ws in we_spec.get("weapons", []):
            if ws["edid_out"] in we_zoom_updates:
                ws["owned_zoom"] = we_zoom_updates[ws["edid_out"]]
            else:
                ws.pop("owned_zoom", None)
        out_p.write_text(json.dumps(we_spec, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")

    calibrated = sum(1 for r in rows if not r["method"].startswith("EXEMPT"))
    exempt = len(rows) - calibrated
    print(f"Measured {len(rows)} weapons: calibrated={calibrated}, exempt={exempt}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Measure weapon iron-sight heights and calibrate ZOOM CameraOffset.")
    ap.add_argument("--sf-data", required=True, help="Path to Starfield Data directory (read-only)")
    ap.add_argument("--we-esm", help="Path to FO4SFWeaponsEarly.esm (read-only)")
    ap.add_argument("--cv-esm", help="Path to FO4SFCoreValues.esm (read-only)")
    ap.add_argument("--we-spec", help="Input WeaponsEarly spec JSON (read-only)")
    ap.add_argument("--config", help="Calibration donor/exemption config JSON")
    ap.add_argument("--tsv-out", help="Output sight-height-table.tsv path")
    ap.add_argument("--we-spec-out", help="Output updated WeaponsEarly spec JSON path")
    ap.add_argument("--cv-zooms-out", help="Output CoreValues sight-zooms JSON path")
    ap.add_argument("--header-comment", help="Optional line-1 comment written to TSV output")
    ap.add_argument("--json-private-value", help="Optional _private first key value written to JSON outputs")
    args = ap.parse_args(argv)
    return run_calibration(args)


if __name__ == "__main__":
    raise SystemExit(main())
