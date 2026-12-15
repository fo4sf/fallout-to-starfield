"""Offline weapon iron-sight aim-line measurement and ZOOM CameraOffset calibration tool.

Reads converted weapon NIFs (from BA2 archives or loose disk trees) alongside modular donor
weapon NIFs (receiver + attached barrel/slide/cover/optic part NIFs) and donor ZOOM records
from a Starfield master plugin, extracts geometric sight-line Z above the weapon root origin
directly from 3D mesh vertices and X-Z triangle silhouettes, and computes calibrated
CameraOffset (X, Y, Z) values for plugin-owned iron-sight ZOOM records.

Coordinate & sign convention (verified across vanilla iron-vs-reflex ZOOM pairs):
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

# Fallback vertical-span constants (used only when geometry is too sparse for silhouette landmarks).
APERTURE_HEIGHT_THRESHOLD_M = 0.030
POST_SIGHT_FRACTION = 0.85
APERTURE_SIGHT_FRACTION = 0.60
CENTERLINE_HALF_WIDTH_M = 0.018

# Geometric silhouette & longitudinal cluster thresholds (meters).
MIN_REAR_FRONT_Y_GAP_M = 0.030
MIN_APERTURE_HEIGHT_M = 0.0020
MIN_APERTURE_WIDTH_M = 0.0020
APERTURE_SCAN_STEP_M = 0.00025
APERTURE_SCAN_MAX_STEPS = 80
APERTURE_CORE_HEIGHT_FRACTION = 0.80
APERTURE_EDGE_BISECT_STEPS = 8
INTERVAL_WELD_TOL_M = 0.00015
NOTCH_EAR_DELTA_M = 0.0015
FLANK_EAR_OFFSETS_M = (0.0015, 0.0020, 0.0030, 0.0050, 0.0080, 0.0110)
GUARDED_POST_VALLEY_OFFSETS_M = (0.0010, 0.0015, 0.0020, 0.0025, 0.0030)
PROTRUDING_POST_MAX_WIDTH_M = 0.025
PROTRUDING_POST_MAX_LEN_M = 0.080
PROTRUDING_POST_MAX_XMID_M = 0.006
PROTRUDING_POST_MIN_RISE_M = 0.003
BAKED_FRONT_MIN_GAP_M = 0.150
BAKED_FRONT_MAX_LEN_M = 0.120
BAKED_FRONT_MIN_RISE_M = 0.005
BAKED_FRONT_ALIGN_TOL_M = 0.012
BAKED_BARREL_EXCLUDE_TOKENS = (
    "magazine",
    "mag",
    "bullet",
    "casing",
    "shell",
    "stock",
    "grip",
    "trigger",
    "bolt",
    "hammer",
    "spring",
    "crank",
)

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

Point3 = tuple[float, float, float]
Tri3 = tuple[Point3, Point3, Point3]
Xform = tuple[Point3, tuple[float, ...], float]


@dataclass(frozen=True)
class SightMeasurement:
    sight_z: float
    method: str  # "READ-RETICLE" | "READ-APERTURE" | "READ-NOTCH-POST" | "READ-PART-NIF" | "READ-BOUNDS-FALLBACK"
    detail: str
    z_min: float
    z_max: float
    vertex_count: int
    rear_z: float | None = None
    front_z: float | None = None
    aim_line_z: float | None = None

    def __post_init__(self) -> None:
        if self.aim_line_z is None:
            object.__setattr__(self, "aim_line_z", self.sight_z)


@dataclass(frozen=True)
class ClusterLandmark:
    kind: str  # "aperture" | "notch" | "post" | "fallback"
    z: float
    notch_floor_z: float | None
    ear_top_z: float | None
    detail: str
    upper_notch_floor_z: float | None = None
    upper_notch_ear_z: float | None = None


@dataclass(frozen=True)
class ZoomData:
    form_id: int
    edid: str
    imagespace_mod: int
    camera_offset: tuple[float, float, float]
    fov_mult: float
    overlay: int


@dataclass(frozen=True)
class _ShapeEntry:
    block_idx: int
    name: str
    parent_idx: int | None
    parent_name: str
    pts: list[Point3]
    tris: list[tuple[int, int, int]]
    from_part: bool = False
    part_is_sight: bool = False
    cp_label: str = ""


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


def mat_vec(r: Sequence[float], v: Point3) -> Point3:
    return (
        r[0] * v[0] + r[1] * v[1] + r[2] * v[2],
        r[3] * v[0] + r[4] * v[1] + r[5] * v[2],
        r[6] * v[0] + r[7] * v[1] + r[8] * v[2],
    )


def compose_xform(parent: Xform, local: Xform) -> Xform:
    (tp, rp, sp), (tl, rl, sl) = parent, local
    r = tuple(
        sum(rp[3 * a + k] * rl[3 * k + b] for k in range(3))
        for a in range(3)
        for b in range(3)
    )
    rv = mat_vec(rp, tl)
    t = (tp[0] + sp * rv[0], tp[1] + sp * rv[1], tp[2] + sp * rv[2])
    return t, r, sp * sl


def transform_point(xform: Xform, pt: Point3) -> Point3:
    t, r, s = xform
    rv = mat_vec(r, pt)
    return (t[0] + s * rv[0], t[1] + s * rv[1], t[2] + s * rv[2])


def parse_connect_points_parents(
    blk: bytes,
) -> list[tuple[str, str, tuple[float, float, float, float], Point3, float]]:
    """Parse BSConnectPoint::Parents block into (parent_node, cp_name, quat_wxyz, trans_xyz, scale)."""
    out: list[tuple[str, str, tuple[float, float, float, float], Point3, float]] = []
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
    """Fallback aim-line estimate from a vertical span [z_min, z_max] when silhouette geometry is sparse.

    Used only when a shape lacks enough triangle geometry for direct aperture or notch/post
    extraction (for example, bounding-box-only fallbacks or degenerate low-polygon fixtures).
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
    (verified across vanilla iron-vs-reflex pairs), a taller target sight (delta_z > 0)
    requires shifting CameraOffset.Z negatively by -delta_z.
    """
    delta_z = target_sight_z - donor_sight_z
    cx, cy, cz = donor_camera_offset
    return (round(cx, decimals), round(cy, decimals), round(cz - delta_z, decimals))


def _box_corners(box: Sequence[float]) -> list[Point3]:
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
    root_xform: Xform = IDENTITY_XFORM,
) -> tuple[
    dict[int, tuple[str, Xform]],
    dict[str, Xform],
    list[tuple[int, str, int | None, str, list[Point3], list[tuple[int, int, int]]]],
    dict[int, int],
]:
    """Parse a BS 173/175 NIF into world-space nodes, connect points, shape vertex/triangle lists, and parent links."""
    nf = nif.parse(nif_bytes)
    world_fn = nif.world_transforms(nf, placed=False)

    parent_of: dict[int, int] = {}
    nodes: dict[int, tuple[str, Xform]] = {}
    node_by_name: dict[str, Xform] = {}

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

    cps: dict[str, Xform] = {}
    shapes: list[tuple[int, str, int | None, str, list[Point3], list[tuple[int, int, int]]]] = []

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
            pts: list[Point3] = []
            tris: list[tuple[int, int, int]] = []
            if mref is not None:
                mpath = mref.path.decode("latin-1", "replace")
                rel_mesh = norm_rel_path(
                    "geometries\\" + mpath + ("" if mpath.lower().endswith(".mesh") else ".mesh")
                )
                mb = mesh_loader(rel_mesh)
                if mb is not None:
                    pm = sfmesh.parse(mb)
                    pts = [transform_point(wx, sfmesh.decode_position(qp, pm.scale)) for qp in pm.positions]
                    tris = [(int(a), int(b), int(c)) for a, b, c in pm.triangles]
            if not pts:
                for corner in _box_corners(g.box):
                    pts.append(transform_point(wx, corner))
            pidx = parent_of.get(i)
            pnm = nodes[pidx][0] if pidx is not None and pidx in nodes else ""
            shapes.append((i, gnm, pidx, pnm, pts, tris))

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


def z_intervals_at_x(world_tris: Sequence[Tri3], x0: float) -> list[tuple[float, float]]:
    """Compute merged vertical [z_lo, z_hi] intervals of 2D X-Z projected triangles along x = x0."""
    segs: list[tuple[float, float]] = []
    for p0, p1, p2 in world_tris:
        xlo = min(p0[0], p1[0], p2[0])
        xhi = max(p0[0], p1[0], p2[0])
        if x0 < xlo - 1e-9 or x0 > xhi + 1e-9:
            continue
        zs: list[float] = []
        for a, b in ((p0, p1), (p1, p2), (p2, p0)):
            dx = b[0] - a[0]
            if abs(dx) < 1e-12:
                if abs(a[0] - x0) <= 1e-7:
                    zs.append(a[2])
                    zs.append(b[2])
            else:
                t = (x0 - a[0]) / dx
                if -1e-7 <= t <= 1.0 + 1e-7:
                    t = max(0.0, min(1.0, t))
                    zs.append(a[2] + t * (b[2] - a[2]))
        if len(zs) >= 2:
            segs.append((min(zs), max(zs)))
    if not segs:
        return []
    segs.sort()
    merged: list[list[float]] = [[segs[0][0], segs[0][1]]]
    for lo, hi in segs[1:]:
        if lo <= merged[-1][1] + INTERVAL_WELD_TOL_M:
            if hi > merged[-1][1]:
                merged[-1][1] = hi
        else:
            merged.append([lo, hi])
    return [(a, b) for a, b in merged]


def _estimate_cluster_xc(world_tris: Sequence[Tri3]) -> float:
    pts = [p for t in world_tris for p in t]
    xs_all = [p[0] for p in pts]
    # Compact off-center sight cluster (does not straddle x = 0): keep its true horizontal center
    if min(xs_all) > -0.002 or max(xs_all) < 0.002:
        if max(xs_all) - min(xs_all) <= 0.025:
            return 0.5 * (min(xs_all) + max(xs_all))
    cpts = [p for p in pts if abs(p[0]) <= CENTERLINE_HALF_WIDTH_M] or pts
    zmin = min(p[2] for p in cpts)
    zmax = max(p[2] for p in cpts)
    dz = zmax - zmin
    top = [p for p in cpts if abs(p[0]) <= 0.014 and p[2] >= zmin + 0.5 * dz] or cpts
    xs_top = [p[0] for p in top]
    xc_raw = 0.5 * (min(xs_top) + max(xs_top))
    near_bore = [p for p in top if abs(p[0]) <= 0.005]
    if abs(xc_raw) > 0.004 and near_bore:
        return 0.5 * (min(p[0] for p in near_bore) + max(p[0] for p in near_bore))
    return max(-0.004, min(0.004, xc_raw))


def split_longitudinal_clusters(
    world_tris: Sequence[Tri3],
    min_gap_m: float = MIN_REAR_FRONT_Y_GAP_M,
) -> tuple[list[Tri3], list[Tri3]] | None:
    """Split triangles into (rear, front) clusters along barrel axis +Y when a clear longitudinal gap exists."""
    if len(world_tris) < 8:
        return None
    tagged = sorted(((t[0][1] + t[1][1] + t[2][1]) / 3.0, t) for t in world_tris)
    best_gap = 0.0
    best_idx = -1
    for i in range(len(tagged) - 1):
        g = tagged[i + 1][0] - tagged[i][0]
        if g > best_gap:
            best_gap = g
            best_idx = i
    if best_gap >= min_gap_m and best_idx + 1 >= 4 and len(tagged) - (best_idx + 1) >= 4:
        return [t for _, t in tagged[: best_idx + 1]], [t for _, t in tagged[best_idx + 1 :]]
    return None


def _probe_flanking_top(
    tris: Sequence[Tri3],
    xc: float,
    center_top: float | None,
) -> tuple[float | None, float | None, float | None, bool]:
    """Probe flanking ear heights around xc and detect whether center_top is a guarded post peak."""
    left_samples: list[tuple[float, float]] = []
    right_samples: list[tuple[float, float]] = []
    for dx in FLANK_EAR_OFFSETS_M:
        livs = z_intervals_at_x(tris, xc - dx)
        if livs:
            left_samples.append((dx, livs[-1][1]))
        rivs = z_intervals_at_x(tris, xc + dx)
        if rivs:
            right_samples.append((dx, rivs[-1][1]))

    left_max = max((v for _, v in left_samples), default=None)
    right_max = max((v for _, v in right_samples), default=None)
    ear_top: float | None = None
    if left_max is not None and right_max is not None:
        ear_top = 0.5 * (left_max + right_max)
    elif left_max is not None:
        ear_top = left_max
    elif right_max is not None:
        ear_top = right_max

    is_guarded_post = False
    if (
        center_top is not None
        and left_max is not None
        and right_max is not None
        and min(left_max, right_max) >= center_top + NOTCH_EAR_DELTA_M
    ):
        left_ear_dx = max(left_samples, key=lambda item: item[1])[0]
        right_ear_dx = max(right_samples, key=lambda item: item[1])[0]

        def _min_valley(direction: float, ear_dx: float) -> float | None:
            inner_dxs = [d for d in GUARDED_POST_VALLEY_OFFSETS_M if d < ear_dx - 1e-6]
            if not inner_dxs:
                return None
            vals: list[float] = []
            for d in inner_dxs:
                xivs = z_intervals_at_x(tris, xc + direction * d)
                vals.append(xivs[-1][1] if xivs else -1e9)
            return min(vals)

        lv = _min_valley(-1.0, left_ear_dx)
        rv = _min_valley(+1.0, right_ear_dx)
        if lv is not None and rv is not None and lv <= center_top - NOTCH_EAR_DELTA_M and rv <= center_top - NOTCH_EAR_DELTA_M:
            is_guarded_post = True

    return left_max, right_max, ear_top, is_guarded_post


def analyze_sight_cluster(
    world_tris: Sequence[Tri3],
    *,
    ref_z: float | None = None,
) -> ClusterLandmark:
    """Classify a sight cluster's X-Z silhouette into aperture, open U/V-notch, front post, or fallback."""
    pts = [p for t in world_tris for p in t]
    cpts = [p for p in pts if abs(p[0]) <= CENTERLINE_HALF_WIDTH_M] or pts
    zmin = min(p[2] for p in cpts)
    zmax = max(p[2] for p in cpts)
    x_min = min(p[0] for p in pts)
    x_max = max(p[0] for p in pts)
    xc = _estimate_cluster_xc(world_tris)
    ctris = [
        t
        for t in world_tris
        if min(p[0] for p in t) <= xc + 0.016 and max(p[0] for p in t) >= xc - 0.016
    ]
    if len(ctris) < 4:
        return ClusterLandmark("fallback", zmax, None, None, f"sparse(tris={len(ctris)})")

    # 1. Detect enclosed optical aperture opening along cluster centerline xc
    step = APERTURE_SCAN_STEP_M
    max_steps = APERTURE_SCAN_MAX_STEPS
    seed_xs: list[float] = [xc, xc + 0.0003, xc - 0.0003]

    for x_seed in seed_xs:
        ivs_seed = z_intervals_at_x(ctris, x_seed)
        holes = [
            (ivs_seed[k][1], ivs_seed[k + 1][0])
            for k in range(len(ivs_seed) - 1)
            if ivs_seed[k + 1][0] - ivs_seed[k][1] >= MIN_APERTURE_HEIGHT_M
        ]
        if not holes:
            continue
        if ref_z is not None:
            h_lo, h_hi = min(holes, key=lambda h: abs(0.5 * (h[0] + h[1]) - ref_z))
        else:
            h_lo, h_hi = holes[-1]
        h_mid = 0.5 * (h_lo + h_hi)

        def _hole_span_at(x: float, min_h: float = 0.0010) -> tuple[float, float] | None:
            x_ivs = z_intervals_at_x(ctris, x)
            for k in range(len(x_ivs) - 1):
                lo, hi = x_ivs[k][1], x_ivs[k + 1][0]
                if lo < h_mid < hi and (hi - lo) >= min_h:
                    return lo, hi
            return None

        left_full: list[tuple[float, float, float]] = []
        right_full: list[tuple[float, float, float]] = []
        for s in range(1, max_steps + 1):
            sp = _hole_span_at(x_seed - s * step)
            if sp is None:
                break
            left_full.append((x_seed - s * step, sp[0], sp[1]))
        for s in range(1, max_steps + 1):
            sp = _hole_span_at(x_seed + s * step)
            if sp is None:
                break
            right_full.append((x_seed + s * step, sp[0], sp[1]))

        all_full = list(reversed(left_full)) + [(x_seed, h_lo, h_hi)] + right_full
        hole_w = all_full[-1][0] - all_full[0][0]
        if hole_w < MIN_APERTURE_WIDTH_M:
            continue

        # Recenter horizontally on hole midpoint & bisect the 80% core contour for step-invariant bounds
        x_ctr = 0.5 * (all_full[0][0] + all_full[-1][0])
        if ref_z is not None and abs(x_ctr - xc) > 0.003:
            continue
        csp = _hole_span_at(x_ctr) or (h_lo, h_hi)
        h_ctr = csp[1] - csp[0]
        min_core_h = max(0.0010, APERTURE_CORE_HEIGHT_FRACTION * h_ctr)

        def _walk_core(direction: float) -> list[tuple[float, float, float]]:
            out: list[tuple[float, float, float]] = []
            last_x = x_ctr
            for s in range(1, max_steps + 1):
                x = x_ctr + direction * s * step
                sp = _hole_span_at(x, min_h=min_core_h)
                if sp is None:
                    a_x, b_x = last_x, x
                    best_edge: tuple[float, float, float] | None = None
                    for _ in range(APERTURE_EDGE_BISECT_STEPS):
                        m_x = 0.5 * (a_x + b_x)
                        msp = _hole_span_at(m_x, min_h=min_core_h)
                        if msp is not None:
                            best_edge = (m_x, msp[0], msp[1])
                            a_x = m_x
                        else:
                            b_x = m_x
                    if best_edge is not None:
                        out.append(best_edge)
                    break
                out.append((x, sp[0], sp[1]))
                last_x = x
            return out

        lc = _walk_core(-1.0)
        rc = _walk_core(+1.0)
        r_sym = min(
            abs(lc[-1][0] - x_ctr) if lc else 0.0,
            abs(rc[-1][0] - x_ctr) if rc else 0.0,
        )
        core: list[tuple[float, float, float]] = [(x_ctr, csp[0], csp[1])]
        core.extend(sp for sp in lc if abs(sp[0] - x_ctr) <= r_sym + 1e-6)
        core.extend(sp for sp in rc if abs(sp[0] - x_ctr) <= r_sym + 1e-6)
        for sx in (x_ctr - r_sym, x_ctr + r_sym):
            ssp = _hole_span_at(sx, min_h=min_core_h)
            if ssp is not None:
                core.append((sx, ssp[0], ssp[1]))

        clear_lo = max(lo for _, lo, _ in core)
        clear_hi = min(hi for _, _, hi in core)
        ap_z = 0.5 * (clear_lo + clear_hi) if clear_hi > clear_lo else 0.5 * (csp[0] + csp[1])

        # Also check whether this sight carries an upper open battle-notch above the enclosed hole
        ctr_ivs = z_intervals_at_x(ctris, x_ctr)
        top_at_ctr = ctr_ivs[-1][1] if ctr_ivs else None
        up_l, up_r, up_ear, up_guarded = _probe_flanking_top(ctris, x_ctr, top_at_ctr)
        upper_floor: float | None = None
        upper_ears: float | None = None
        if (
            top_at_ctr is not None
            and up_l is not None
            and up_r is not None
            and not up_guarded
            and min(up_l, up_r) >= top_at_ctr + NOTCH_EAR_DELTA_M
            and top_at_ctr > csp[1] + 0.0005
        ):
            upper_floor = top_at_ctr
            upper_ears = up_ear

        return ClusterLandmark(
            kind="aperture",
            z=ap_z,
            notch_floor_z=clear_lo,
            ear_top_z=clear_hi,
            detail=f"aperture(xc={x_ctr*1000:+.1f}mm,w={hole_w*1000:.1f}mm,clear=[{clear_lo:.4f},{clear_hi:.4f}],ctr={ap_z:.4f})",
            upper_notch_floor_z=upper_floor,
            upper_notch_ear_z=upper_ears,
        )

    # 2. Check flanking rear-sight ears vs centerline peak / guarded front post
    ivs = z_intervals_at_x(ctris, xc)
    if not ivs:
        ivs = z_intervals_at_x(ctris, xc + 0.0003) or z_intervals_at_x(ctris, xc - 0.0003)
    center_top = ivs[-1][1] if ivs else None
    left_max, right_max, ear_top, is_guarded_post = _probe_flanking_top(ctris, xc, center_top)

    if is_guarded_post and center_top is not None:
        return ClusterLandmark(
            kind="post",
            z=center_top,
            notch_floor_z=None,
            ear_top_z=ear_top,
            detail=f"guarded_post(xc={xc*1000:+.1f}mm,tip={center_top:.4f},guards={ear_top:.4f})",
        )
    if (
        center_top is not None
        and left_max is not None
        and right_max is not None
        and min(left_max, right_max) >= center_top + NOTCH_EAR_DELTA_M
    ):
        return ClusterLandmark(
            kind="notch",
            z=center_top,
            notch_floor_z=center_top,
            ear_top_z=ear_top,
            detail=f"notch(xc={xc*1000:+.1f}mm,floor={center_top:.4f},ears={ear_top:.4f})",
        )
    if center_top is not None:
        return ClusterLandmark(
            kind="post",
            z=center_top,
            notch_floor_z=None,
            ear_top_z=ear_top,
            detail=f"post(xc={xc*1000:+.1f}mm,tip={center_top:.4f})",
        )
    if ear_top is not None:
        return ClusterLandmark(
            kind="notch",
            z=ear_top,
            notch_floor_z=zmin,
            ear_top_z=ear_top,
            detail=f"open_notch(xc={xc*1000:+.1f}mm,ears={ear_top:.4f})",
        )
    return ClusterLandmark("fallback", zmax, None, None, f"zmax={zmax:.4f}")


def _shape_world_tris(entry: _ShapeEntry) -> list[Tri3]:
    pts = entry.pts
    n = len(pts)
    return [(pts[a], pts[b], pts[c]) for a, b, c in entry.tris if a < n and b < n and c < n]


def _detect_protruding_part_sight_shapes(part_shapes: Sequence[_ShapeEntry]) -> list[_ShapeEntry]:
    """Find compact centerline front-sight shapes protruding above a barrel/slide part NIF."""
    body_tops: list[float] = []
    for entry in part_shapes:
        if not entry.pts:
            continue
        xs = [p[0] for p in entry.pts]
        ys = [p[1] for p in entry.pts]
        yw = max(ys) - min(ys)
        if yw <= 0.12:
            continue
        if max(xs) < -CENTERLINE_HALF_WIDTH_M or min(xs) > CENTERLINE_HALF_WIDTH_M:
            continue
        cpts = [p for p in entry.pts if abs(p[0]) <= CENTERLINE_HALF_WIDTH_M + 1e-4]
        body_tops.append(max(p[2] for p in (cpts if cpts else entry.pts)))
    if not body_tops:
        return []
    btop = max(body_tops)
    hits: list[_ShapeEntry] = []
    for entry in part_shapes:
        if not entry.pts or any(ex in entry.name.lower() for ex in SIGHT_EXCLUDE_TOKENS):
            continue
        xs = [p[0] for p in entry.pts]
        ys = [p[1] for p in entry.pts]
        zs = [p[2] for p in entry.pts]
        xw = max(xs) - min(xs)
        yw = max(ys) - min(ys)
        xmid = 0.5 * (min(xs) + max(xs))
        if (
            xw <= PROTRUDING_POST_MAX_WIDTH_M
            and yw <= PROTRUDING_POST_MAX_LEN_M
            and abs(xmid) <= PROTRUDING_POST_MAX_XMID_M
            and max(zs) >= btop + PROTRUDING_POST_MIN_RISE_M
        ):
            hits.append(entry)
    return hits


def _detect_baked_forward_front_sight(
    sight_entries: Sequence[_ShapeEntry],
    all_entries: Sequence[_ShapeEntry],
    rear_lm: ClusterLandmark,
) -> tuple[ClusterLandmark, str] | None:
    """Detect a barrel-baked muzzle front sight ahead of a compact rear-only sight cluster."""
    sight_pts = [p for e in sight_entries for p in e.pts]
    if not sight_pts:
        return None
    rear_y_min = min(p[1] for p in sight_pts)
    rear_y_max = max(p[1] for p in sight_pts)
    if rear_y_max - rear_y_min > 0.080:
        return None

    sight_ids = {id(e) for e in sight_entries}
    candidates: list[tuple[float, ClusterLandmark, str]] = []
    ref_zs = [rear_lm.z]
    if rear_lm.upper_notch_ear_z is not None:
        ref_zs.append(rear_lm.upper_notch_ear_z)
    if rear_lm.ear_top_z is not None and rear_lm.kind != "aperture":
        ref_zs.append(rear_lm.ear_top_z)

    for entry in all_entries:
        if id(entry) in sight_ids or not entry.pts or len(entry.tris) < 8:
            continue
        low = entry.name.lower()
        plow = entry.parent_name.lower()
        if any(ex in low or ex in plow for ex in SIGHT_EXCLUDE_TOKENS) or any(
            ex in low or ex in plow for ex in BAKED_BARREL_EXCLUDE_TOKENS
        ):
            continue
        cpts = [p for p in entry.pts if abs(p[0]) <= CENTERLINE_HALF_WIDTH_M and p[1] >= rear_y_max + BAKED_FRONT_MIN_GAP_M]
        if len(cpts) < 12:
            continue
        ymin = min(p[1] for p in cpts)
        ymax = max(p[1] for p in cpts)
        if ymax - ymin < 0.080:
            continue

        # Estimate forward barrel tube baseline height from Y-binned centerline triangle tops
        fwd_tris = [
            t
            for t in _shape_world_tris(entry)
            if max(p[1] for p in t) >= rear_y_max + BAKED_FRONT_MIN_GAP_M
            and min(abs(p[0]) for p in t) <= CENTERLINE_HALF_WIDTH_M
        ]
        if len(fwd_tris) < 4:
            continue
        nbins = 12
        step = (ymax - ymin) / nbins
        bin_tops: list[float] = []
        for b in range(nbins):
            y0 = ymin + b * step
            y1 = y0 + step + 1e-6
            y_mid = 0.5 * (y0 + y1)
            bp = [p[2] for p in cpts if y0 <= p[1] < y1]
            for t in fwd_tris:
                ty0 = min(p[1] for p in t)
                ty1 = max(p[1] for p in t)
                if ty0 <= y_mid <= ty1:
                    bp.append(max(p[2] for p in t))
            if bp:
                bin_tops.append(max(bp))
        if len(bin_tops) < 2:
            continue
        bin_tops.sort()
        z_med = bin_tops[(len(bin_tops) - 1) // 2]
        z_peak = max(bin_tops)
        if z_peak < z_med + BAKED_FRONT_MIN_RISE_M:
            continue

        # Isolate protruding centerline triangles above the barrel baseline and take the forwardmost cluster
        wtris = [
            t
            for t in fwd_tris
            if (t[0][1] + t[1][1] + t[2][1]) / 3.0 >= rear_y_max + BAKED_FRONT_MIN_GAP_M
            and max(p[2] for p in t) >= z_med + 0.003
        ]
        if len(wtris) < 4:
            continue
        while True:
            sp = split_longitudinal_clusters(wtris, min_gap_m=0.050)
            if sp is None:
                break
            wtris = sp[1]
        fpts = [p for t in wtris for p in t]
        fy_span = max(p[1] for p in fpts) - min(p[1] for p in fpts)
        if fy_span > BAKED_FRONT_MAX_LEN_M:
            continue
        flm = analyze_sight_cluster(wtris, ref_z=rear_lm.z)
        if flm.kind not in ("post", "aperture"):
            continue
        # Only accept if aligned with rear sight aim line or upper battle-notch
        min_diff = min(abs(flm.z - rz) for rz in ref_zs)
        if min_diff <= BAKED_FRONT_ALIGN_TOL_M:
            candidates.append((max(p[1] for p in fpts), flm, entry.name))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    _, flm, ename = candidates[0]
    return flm, ename


def _extract_upper_rail_tris(pool: Sequence[_ShapeEntry]) -> tuple[list[Tri3], list[Point3]]:
    cpts = [p for e in pool for p in e.pts if abs(p[0]) <= CENTERLINE_HALF_WIDTH_M]
    if not cpts:
        cpts = [p for e in pool for p in e.pts]
    if not cpts:
        return [], []
    ztop = max(p[2] for p in cpts)
    ymin = min(p[1] for p in cpts)
    ymax = max(p[1] for p in cpts)
    bin_max: list[float] = []
    if ymax > ymin:
        step = (ymax - ymin) / 16.0
        for b in range(16):
            y0 = ymin + b * step
            y1 = y0 + step + 1e-6
            bp = [p[2] for p in cpts if y0 <= p[1] < y1]
            if bp:
                bin_max.append(max(bp))
    bin_max.sort()
    z_med = bin_max[len(bin_max) // 2] if bin_max else (ztop - 0.010)
    z_cut = max(z_med + 0.001, ztop - 0.010)
    wtris: list[Tri3] = []
    for e in pool:
        for tri in _shape_world_tris(e):
            if max(p[2] for p in tri) >= z_cut and min(abs(p[0]) for p in tri) <= CENTERLINE_HALF_WIDTH_M:
                wtris.append(tri)
    return wtris, cpts


def _measure_entries(
    sight_entries: list[_ShapeEntry],
    part_entries: list[_ShapeEntry],
    all_entries: list[_ShapeEntry],
    sight_helper_nodes: list[tuple[int, str, Xform]],
    *,
    used_part_protrusion: bool = False,
    cp_prefix: str = "",
) -> SightMeasurement:
    def _fmt_detail(text: str) -> str:
        return f"{cp_prefix} -> {text}" if cp_prefix else text

    # 1. Explicit reticle / tritium / projected aim quads (READ-RETICLE)
    if sight_entries:
        reticles = [
            e
            for e in sight_entries
            if any(tok in e.name.lower() for tok in ("tritium", "reticle", "aim"))
        ]
        has_reflex = any(
            any(tok in e.name.lower() or tok in e.parent_name.lower() for tok in ("reflex", "holo"))
            for e in sight_entries
        )
        if not reticles and has_reflex:
            reticles = [e for e in sight_entries if e.name.lower().startswith("plane") and len(e.pts) <= 8]
        if reticles:
            rpts = [p for e in reticles for p in e.pts]
            ys = sorted(p[1] for p in rpts)
            best_g = 0.0
            best_y: float | None = None
            for i in range(len(ys) - 1):
                if ys[i + 1] - ys[i] > best_g:
                    best_g = ys[i + 1] - ys[i]
                    best_y = 0.5 * (ys[i] + ys[i + 1])
            z_min = min(p[2] for p in rpts)
            z_max = max(p[2] for p in rpts)
            if best_g >= MIN_REAR_FRONT_Y_GAP_M and best_y is not None:
                rp = [p for p in rpts if p[1] <= best_y]
                fp = [p for p in rpts if p[1] > best_y]
                rear_z = 0.5 * (min(p[2] for p in rp) + max(p[2] for p in rp))
                front_z = 0.5 * (min(p[2] for p in fp) + max(p[2] for p in fp))
                aim_z = 0.5 * (rear_z + front_z)
            else:
                rear_z = None
                front_z = None
                aim_z = 0.5 * (z_min + z_max)
            names = ",".join(e.name for e in reticles[:4])
            return SightMeasurement(
                sight_z=aim_z,
                method="READ-RETICLE",
                detail=_fmt_detail(f"reticle[{names}] z=[{z_min:.4f},{z_max:.4f}]"),
                z_min=z_min,
                z_max=z_max,
                vertex_count=len(rpts),
                rear_z=rear_z,
                front_z=front_z,
                aim_line_z=aim_z,
            )

    # 2. Direct 3D silhouette extraction on explicit sight shapes (including protruding part-NIF front posts)
    if sight_entries:
        wtris = [t for e in sight_entries for t in _shape_world_tris(e)]
        raw_pts = [p for e in sight_entries for p in e.pts]
        center_pts = [p for p in raw_pts if abs(p[0]) <= CENTERLINE_HALF_WIDTH_M]
        all_pts = center_pts if center_pts else raw_pts
        z_min = min(p[2] for p in all_pts)
        z_max = max(p[2] for p in all_pts)
        from_non_sight_part = used_part_protrusion or any(e.from_part and not e.part_is_sight for e in sight_entries)
        names = ",".join(e.name for e in sight_entries[:4])

        if len(wtris) >= 4:
            split = split_longitudinal_clusters(wtris)
            if split is not None:
                rear_t, front_t = split
                ra = analyze_sight_cluster(rear_t)
                fa = analyze_sight_cluster(front_t)
                if ra.kind != "fallback" or fa.kind != "fallback":
                    rz = ra.z
                    fz = fa.z
                    if fa.kind == "fallback":
                        az = rz
                        fz_out: float | None = None
                        method = "READ-PART-NIF" if from_non_sight_part else (
                            "READ-APERTURE" if ra.kind == "aperture" else "READ-NOTCH-POST"
                        )
                    elif (
                        ra.kind == "aperture"
                        and ra.upper_notch_floor_z is not None
                        and ra.upper_notch_ear_z is not None
                        and fa.kind == "post"
                        and ra.ear_top_z is not None
                        and fz > ra.ear_top_z
                        and abs(fz - ra.upper_notch_ear_z) <= 0.003
                    ):
                        rz = ra.upper_notch_floor_z
                        az = fz
                        fz_out = fz
                        method = "READ-PART-NIF" if from_non_sight_part else "READ-NOTCH-POST"
                    elif ra.kind == "aperture" and fa.kind in ("post", "aperture") and abs(rz - fz) <= 0.010:
                        az = 0.5 * (rz + fz)
                        fz_out = fz
                        method = "READ-PART-NIF" if from_non_sight_part else "READ-APERTURE"
                    elif fa.kind == "post":
                        az = fz
                        fz_out = fz
                        method = "READ-PART-NIF" if from_non_sight_part else "READ-NOTCH-POST"
                    elif ra.kind == "aperture":
                        az = rz
                        fz_out = fz
                        method = "READ-PART-NIF" if from_non_sight_part else "READ-APERTURE"
                    else:
                        az = fz
                        fz_out = fz
                        method = "READ-PART-NIF" if from_non_sight_part else "READ-NOTCH-POST"
                    return SightMeasurement(
                        sight_z=az,
                        method=method,
                        detail=_fmt_detail(f"shapes[{names}] rear={ra.detail} | front={fa.detail}"),
                        z_min=z_min,
                        z_max=z_max,
                        vertex_count=len(all_pts),
                        rear_z=rz if ra.kind != "fallback" else None,
                        front_z=fz_out,
                        aim_line_z=az,
                    )
            else:
                sa = analyze_sight_cluster(wtris)
                baked_front = (
                    _detect_baked_forward_front_sight(sight_entries, all_entries, sa)
                    if sa.kind in ("aperture", "notch")
                    else None
                )
                if baked_front is not None:
                    fa, bname = baked_front
                    rz = sa.z
                    fz = fa.z
                    if (
                        sa.kind == "aperture"
                        and sa.upper_notch_floor_z is not None
                        and sa.upper_notch_ear_z is not None
                        and fa.kind == "post"
                        and sa.ear_top_z is not None
                        and fz > sa.ear_top_z
                        and abs(fz - sa.upper_notch_ear_z) <= 0.003
                    ):
                        rz = sa.upper_notch_floor_z
                        az = fz
                        method = "READ-PART-NIF" if from_non_sight_part else "READ-NOTCH-POST"
                        rear_desc = f"upper_notch(floor={rz:.4f},ears={sa.upper_notch_ear_z:.4f};lower_{sa.detail})"
                    elif sa.kind == "aperture" and fa.kind in ("post", "aperture") and abs(rz - fz) <= 0.010:
                        az = 0.5 * (rz + fz)
                        method = "READ-PART-NIF" if from_non_sight_part else "READ-APERTURE"
                        rear_desc = sa.detail
                    elif fa.kind == "post":
                        az = fz
                        method = "READ-PART-NIF" if from_non_sight_part else "READ-NOTCH-POST"
                        rear_desc = sa.detail
                    else:
                        az = rz
                        method = "READ-PART-NIF" if from_non_sight_part else (
                            "READ-APERTURE" if sa.kind == "aperture" else "READ-NOTCH-POST"
                        )
                        rear_desc = sa.detail
                    return SightMeasurement(
                        sight_z=az,
                        method=method,
                        detail=_fmt_detail(f"shapes[{names}+{bname}] rear={rear_desc} | front={fa.detail}"),
                        z_min=z_min,
                        z_max=z_max,
                        vertex_count=len(all_pts),
                        rear_z=rz,
                        front_z=fz,
                        aim_line_z=az,
                    )
                if sa.kind == "aperture":
                    method = "READ-PART-NIF" if from_non_sight_part else "READ-APERTURE"
                    return SightMeasurement(
                        sight_z=sa.z,
                        method=method,
                        detail=_fmt_detail(f"shapes[{names}] {sa.detail}"),
                        z_min=z_min,
                        z_max=z_max,
                        vertex_count=len(all_pts),
                        rear_z=sa.z,
                        front_z=None,
                        aim_line_z=sa.z,
                    )
                if sa.kind == "post":
                    method = "READ-PART-NIF" if from_non_sight_part else "READ-NOTCH-POST"
                    return SightMeasurement(
                        sight_z=sa.z,
                        method=method,
                        detail=_fmt_detail(f"shapes[{names}] {sa.detail}"),
                        z_min=z_min,
                        z_max=z_max,
                        vertex_count=len(all_pts),
                        rear_z=None,
                        front_z=sa.z,
                        aim_line_z=sa.z,
                    )
                if sa.kind == "notch":
                    method = "READ-PART-NIF" if from_non_sight_part else "READ-NOTCH-POST"
                    return SightMeasurement(
                        sight_z=sa.z,
                        method=method,
                        detail=_fmt_detail(f"shapes[{names}] {sa.detail}"),
                        z_min=z_min,
                        z_max=z_max,
                        vertex_count=len(all_pts),
                        rear_z=sa.z,
                        front_z=None,
                        aim_line_z=sa.z,
                    )

        # Sparse sight-node fallback (fewer than 4 triangles: e.g. bounding-box-only or minimal synthetic mesh)
        is_reflex_housing = any(
            any(tok in e.name.lower() or tok in e.parent_name.lower() for tok in ("reflex", "holo"))
            for e in sight_entries
        )
        sight_z = sight_z_from_vertical_span(z_min, z_max, is_reflex=is_reflex_housing)
        return SightMeasurement(
            sight_z=sight_z,
            method="READ-BOUNDS-FALLBACK",
            detail=_fmt_detail(f"sparse_sight_shapes[{names}] z=[{z_min:.4f},{z_max:.4f}]"),
            z_min=z_min,
            z_max=z_max,
            vertex_count=len(all_pts),
            rear_z=None,
            front_z=None,
            aim_line_z=sight_z,
        )

    # 3. Pure helper/marker sight node without child BSGeometry
    if sight_helper_nodes:
        z_vals = [wx[0][2] for _, _, wx in sight_helper_nodes]
        sight_z = sum(z_vals) / len(z_vals)
        names_str = ",".join(nm for _, nm, _ in sight_helper_nodes[:4])
        return SightMeasurement(
            sight_z=sight_z,
            method="READ-RETICLE",
            detail=_fmt_detail(f"sight_helper_nodes[{names_str}]"),
            z_min=min(z_vals),
            z_max=max(z_vals),
            vertex_count=0,
            rear_z=None,
            front_z=None,
            aim_line_z=sight_z,
        )

    # 4. No explicit sight shapes: scan upper centerline rail for rear notch + front post (e.g. slide/barrel irons)
    pool = part_entries if part_entries else all_entries
    if not pool:
        raise ValueError("NIF contains no measurable geometry or sight nodes")

    from_non_sight_part = bool(part_entries)
    rail_tris, rail_cpts = _extract_upper_rail_tris(pool)
    if not rail_cpts:
        raise ValueError("NIF contains no measurable geometry or sight nodes")
    z_min_all = min(p[2] for p in rail_cpts)
    z_max_all = max(p[2] for p in rail_cpts)

    if len(rail_tris) >= 4:
        split = split_longitudinal_clusters(rail_tris)
        if split is not None:
            rear_t, front_t = split
            ra = analyze_sight_cluster(rear_t)
            fa = analyze_sight_cluster(front_t)
            if ra.kind != "fallback" or fa.kind != "fallback":
                az = ra.z if fa.kind == "fallback" else fa.z
                method = "READ-PART-NIF" if from_non_sight_part else "READ-NOTCH-POST"
                return SightMeasurement(
                    sight_z=az,
                    method=method,
                    detail=_fmt_detail(f"rail rear={ra.detail} | front={fa.detail}"),
                    z_min=z_min_all,
                    z_max=z_max_all,
                    vertex_count=len(rail_cpts),
                    rear_z=ra.z if ra.kind != "fallback" else None,
                    front_z=fa.z if fa.kind != "fallback" else None,
                    aim_line_z=az,
                )
        else:
            sa = analyze_sight_cluster(rail_tris)
            if sa.kind in ("aperture", "post", "notch"):
                method = "READ-PART-NIF" if from_non_sight_part else (
                    "READ-APERTURE" if sa.kind == "aperture" else "READ-NOTCH-POST"
                )
                return SightMeasurement(
                    sight_z=sa.z,
                    method=method,
                    detail=_fmt_detail(f"rail {sa.detail}"),
                    z_min=z_min_all,
                    z_max=z_max_all,
                    vertex_count=len(rail_cpts),
                    rear_z=sa.z if sa.kind in ("aperture", "notch") else None,
                    front_z=sa.z if sa.kind == "post" else None,
                    aim_line_z=sa.z,
                )

    # 5. Upper-rail centerline bounds fallback (READ-BOUNDS-FALLBACK)
    return SightMeasurement(
        sight_z=z_max_all,
        method="READ-BOUNDS-FALLBACK",
        detail=_fmt_detail(f"centerline_rail(|x|<={CENTERLINE_HALF_WIDTH_M:.3f}m) z=[{z_min_all:.4f},{z_max_all:.4f}]"),
        z_min=z_min_all,
        z_max=z_max_all,
        vertex_count=len(rail_cpts),
        rear_z=None,
        front_z=None,
        aim_line_z=z_max_all,
    )


def measure_nif_sight_height(
    nif_bytes: bytes,
    mesh_loader: Callable[[str], bytes | None],
    root_xform: Xform = IDENTITY_XFORM,
    prefer_all_shapes_as_sight: bool = False,
) -> SightMeasurement:
    """Measure iron-sight aim-line Z (meters above weapon root) from a single Starfield NIF."""
    nodes, _cps, shapes, parent_of = _extract_nif_world_geometry(nif_bytes, mesh_loader, root_xform=root_xform)
    sight_nodes = [(idx, nm, wx) for idx, (nm, wx) in nodes.items() if is_sight_name(nm)]
    sight_node_ids = {idx for idx, _, _ in sight_nodes}

    sight_entries: list[_ShapeEntry] = []
    all_entries: list[_ShapeEntry] = []
    for idx, gnm, pidx, pnm, pts, tris in shapes:
        if not pts:
            continue
        entry = _ShapeEntry(idx, gnm, pidx, pnm, pts, tris, from_part=False, part_is_sight=prefer_all_shapes_as_sight)
        all_entries.append(entry)
        if any(ex in gnm.lower() for ex in SIGHT_EXCLUDE_TOKENS):
            continue
        if prefer_all_shapes_as_sight or (
            pidx in sight_node_ids
            or _has_ancestor_in(idx, sight_node_ids, parent_of)
            or is_sight_name(pnm)
            or is_sight_name(gnm)
        ):
            sight_entries.append(entry)

    return _measure_entries(sight_entries, [], all_entries, sight_nodes)


def measure_assembled_sight_height(
    receiver_nif_bytes: bytes,
    part_specs: Sequence[tuple[bytes, str | None, bool]],
    mesh_loader: Callable[[str], bytes | None],
) -> SightMeasurement:
    """Measure a modular weapon's aim-line Z by assembling receiver + attached part NIFs at their connect points.

    Each item in ``part_specs`` is ``(part_nif_bytes, connect_point_name, part_is_sight)``.
    """
    if not part_specs:
        return measure_nif_sight_height(receiver_nif_bytes, mesh_loader)

    rnodes, rcps, rshapes, rparent = _extract_nif_world_geometry(receiver_nif_bytes, mesh_loader)
    rsight_nodes = [(idx, nm, wx) for idx, (nm, wx) in rnodes.items() if is_sight_name(nm)]
    rsight_ids = {idx for idx, _, _ in rsight_nodes}

    sight_entries: list[_ShapeEntry] = []
    part_entries: list[_ShapeEntry] = []
    all_entries: list[_ShapeEntry] = []
    helper_nodes: list[tuple[int, str, Xform]] = list(rsight_nodes)

    for idx, gnm, pidx, pnm, pts, tris in rshapes:
        if not pts:
            continue
        entry = _ShapeEntry(idx, gnm, pidx, pnm, pts, tris, from_part=False, part_is_sight=False)
        all_entries.append(entry)
        if any(ex in gnm.lower() for ex in SIGHT_EXCLUDE_TOKENS):
            continue
        if (
            pidx in rsight_ids
            or _has_ancestor_in(idx, rsight_ids, rparent)
            or is_sight_name(pnm)
            or is_sight_name(gnm)
        ):
            sight_entries.append(entry)

    cp_tags: list[str] = []
    used_part_protrusion = False
    for part_bytes, cp_name, part_is_sight in part_specs:
        root_xform = IDENTITY_XFORM
        if cp_name:
            cp_match = None
            for k, v in rcps.items():
                if k.lower() == cp_name.lower():
                    cp_match = v
                    break
            if cp_match is None:
                raise ValueError(
                    f"Receiver NIF missing connect point {cp_name!r}; available={sorted(rcps.keys())}"
                )
            root_xform = cp_match
            cp_tag = f"cp={cp_name}@{root_xform[0][2]:+.4f}"
        else:
            cp_tag = "root"
        cp_tags.append(cp_tag)

        pnodes, _pcps, pshapes, pparent = _extract_nif_world_geometry(part_bytes, mesh_loader, root_xform=root_xform)
        psight_nodes = [(idx, nm, wx) for idx, (nm, wx) in pnodes.items() if is_sight_name(nm)]
        psight_ids = {idx for idx, _, _ in psight_nodes}
        helper_nodes.extend(psight_nodes)

        cur_part_shapes: list[_ShapeEntry] = []
        part_had_explicit = False
        for idx, gnm, pidx, pnm, pts, tris in pshapes:
            if not pts:
                continue
            entry = _ShapeEntry(
                idx, gnm, pidx, pnm, pts, tris, from_part=True, part_is_sight=part_is_sight, cp_label=cp_tag
            )
            cur_part_shapes.append(entry)
            part_entries.append(entry)
            all_entries.append(entry)
            if any(ex in gnm.lower() for ex in SIGHT_EXCLUDE_TOKENS):
                continue
            if part_is_sight or (
                pidx in psight_ids
                or _has_ancestor_in(idx, psight_ids, pparent)
                or is_sight_name(pnm)
                or is_sight_name(gnm)
            ):
                sight_entries.append(entry)
                part_had_explicit = True

        if not part_had_explicit and not part_is_sight:
            protrusions = _detect_protruding_part_sight_shapes(cur_part_shapes)
            if protrusions:
                sight_entries.extend(protrusions)
                used_part_protrusion = True

    return _measure_entries(
        sight_entries,
        part_entries,
        all_entries,
        helper_nodes,
        used_part_protrusion=used_part_protrusion,
        cp_prefix="+".join(cp_tags),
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
    return measure_assembled_sight_height(
        receiver_nif_bytes,
        [(part_nif_bytes, connect_point_name, part_is_sight_nif)],
        mesh_loader,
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


def _resolve_part_specs(
    dcfg: dict,
    resolver: AssetResolver,
) -> tuple[list[tuple[bytes, str | None, bool]], list[str]]:
    raw_parts = dcfg.get("part_nifs")
    if raw_parts is None:
        part_nif = dcfg.get("part_nif")
        if part_nif:
            raw_parts = [
                {
                    "nif": part_nif,
                    "connect_point": dcfg.get("connect_point"),
                    "is_sight": bool(dcfg.get("part_is_sight", False)),
                }
            ]
        else:
            raw_parts = []
    specs: list[tuple[bytes, str | None, bool]] = []
    labels: list[str] = []
    for pcfg in raw_parts:
        pnif = pcfg["nif"]
        pbytes = resolver.read(pnif)
        if pbytes is None:
            raise RuntimeError(f"Missing part NIF: {pnif}")
        specs.append((pbytes, pcfg.get("connect_point"), bool(pcfg.get("is_sight", False))))
        labels.append(pnif)
    return specs, labels


def validate_optic_pairs(
    resolver: AssetResolver,
    zooms_by_fid: dict[int, ZoomData],
    pair_specs: Sequence[dict],
) -> tuple[list[dict], float, float]:
    """Cross-validate measured sight-height deltas against vanilla Starfield ZOOM CameraOffset.Z pairs."""
    results: list[dict] = []
    sq_sum = 0.0
    max_abs = 0.0
    for ps in pair_specs:
        name = ps["name"]
        rec_bytes = resolver.read(ps["receiver_nif"])
        if rec_bytes is None:
            raise RuntimeError(f"Validation pair {name!r} missing receiver NIF {ps['receiver_nif']!r}")
        p1_specs, p1_labels = _resolve_part_specs({"part_nifs": ps.get("optic1_parts", [])}, resolver)
        p2_specs, p2_labels = _resolve_part_specs({"part_nifs": ps.get("optic2_parts", [])}, resolver)
        m1 = measure_assembled_sight_height(rec_bytes, p1_specs, resolver.read)
        m2 = measure_assembled_sight_height(rec_bytes, p2_specs, resolver.read)
        z1_fid = int(str(ps["zoom1_fid"]), 16) if isinstance(ps["zoom1_fid"], str) else int(ps["zoom1_fid"])
        z2_fid = int(str(ps["zoom2_fid"]), 16) if isinstance(ps["zoom2_fid"], str) else int(ps["zoom2_fid"])
        z1 = zooms_by_fid[z1_fid]
        z2 = zooms_by_fid[z2_fid]
        pred_dcam = -(m2.sight_z - m1.sight_z)
        act_dcam = z2.camera_offset[2] - z1.camera_offset[2]
        err = pred_dcam - act_dcam
        sq_sum += err * err
        if abs(err) > max_abs:
            max_abs = abs(err)
        results.append(
            {
                "name": name,
                "zoom1_fid": f"{z1_fid:08X}",
                "zoom1_edid": z1.edid,
                "zoom2_fid": f"{z2_fid:08X}",
                "zoom2_edid": z2.edid,
                "optic1_parts": p1_labels,
                "optic2_parts": p2_labels,
                "optic1_z": m1.sight_z,
                "optic1_rear_z": m1.rear_z,
                "optic1_front_z": m1.front_z,
                "optic1_method": m1.method,
                "optic1_detail": m1.detail,
                "optic2_z": m2.sight_z,
                "optic2_method": m2.method,
                "optic2_detail": m2.detail,
                "cam1_z": z1.camera_offset[2],
                "cam2_z": z2.camera_offset[2],
                "pred_dcam_z": pred_dcam,
                "actual_dcam_z": act_dcam,
                "err_z": err,
            }
        )
    rmse = math.sqrt(sq_sum / len(results)) if results else 0.0
    return results, rmse, max_abs


def _auto_discover_donor_entry(
    sf_plg: Plugin,
    donor_weap,
    omods_by_fid: dict[int, object],
    zooms_by_fid: dict[int, ZoomData],
) -> dict:
    """Fallback auto-discovery of donor receiver + sight/barrel NIFs and ZOOM from Starfield.esm."""
    waim = donor_weap.get(b"WAIM")
    zoom_fid = struct.unpack_from("<I", waim, 4)[0] if waim and len(waim) >= 12 else 0
    obts = donor_weap.get(b"OBTS") or b""
    found_omods = []
    for off in range(0, max(0, len(obts) - 3)):
        val = struct.unpack_from("<I", obts, off)[0]
        if val in omods_by_fid and val not in found_omods:
            found_omods.append(val)

    rec_nif = None
    part_nifs: list[dict] = []
    for oid in found_omods[:16]:
        om = omods_by_fid[oid]
        ml = zstring(om.get(b"MODL")) if om.get(b"MODL") else ""
        if not ml:
            continue
        ed_low = (om.edid or "").lower()
        rel = norm_rel_path("meshes\\" + ml if not norm_rel_path(ml).startswith("meshes\\") else ml)
        if "receiver" in ed_low and rec_nif is None:
            rec_nif = rel
        elif "optics" in ed_low or "sight" in ed_low:
            part_nifs.append({"nif": rel, "connect_point": "P-Scope", "is_sight": True})
        elif "slide" in ed_low:
            part_nifs.append({"nif": rel, "connect_point": "P-Slide", "is_sight": False})
        elif "barrel" in ed_low and "null" not in ed_low and "dummy" not in ml.lower():
            part_nifs.append({"nif": rel, "connect_point": "P-Barrel", "is_sight": False})

    if rec_nif is None:
        ml = zstring(donor_weap.get(b"MODL")) if donor_weap.get(b"MODL") else ""
        if ml:
            rec_nif = norm_rel_path("meshes\\" + ml if not norm_rel_path(ml).startswith("meshes\\") else ml)

    return {
        "receiver_nif": rec_nif or "",
        "part_nifs": part_nifs,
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


def _fmt_opt_m(val: float | None) -> str:
    return f"{val:.5f}" if val is not None else "-"


def run_calibration(args: argparse.Namespace) -> int:
    data_dir = Path(args.sf_data)
    sf_esm = data_dir / "Starfield.esm"
    config = json.loads(Path(args.config).read_text(encoding="utf-8-sig")) if args.config else {}

    ba2_names = config.get(
        "ba2_archives",
        [
            "Starfield - MeshesPatch.ba2",
            "Starfield - Meshes01.ba2",
            "Starfield - Meshes02.ba2",
        ],
    )
    resolver = AssetResolver(data_dir, ba2_names)

    with Plugin(str(sf_esm)) as sf:
        zooms_by_fid = {
            r.formid: decode_zoom_record(r)
            for r in sf.records("ZOOM")
            if r.get(b"ZNAM") and len(r.get(b"ZNAM")) >= 21
        }
        sf_weaps_by_edid = {r.edid.lower(): r for r in sf.records("WEAP") if r.edid}
        sf_omods_by_fid = {r.formid: r for r in sf.records("OMOD")}

    if args.validation_out and config.get("validation_pairs"):
        vrows, rmse, max_abs = validate_optic_pairs(resolver, zooms_by_fid, config["validation_pairs"])
        vout = Path(args.validation_out)
        vout.parent.mkdir(parents=True, exist_ok=True)
        payload: dict = {}
        if args.json_private_value:
            payload["_private"] = args.json_private_value
        payload["pair_count"] = len(vrows)
        payload["rmse_m"] = round(rmse, 6)
        payload["rmse_mm"] = round(rmse * 1000.0, 3)
        payload["max_abs_err_m"] = round(max_abs, 6)
        payload["max_abs_err_mm"] = round(max_abs * 1000.0, 3)
        payload["pairs"] = vrows
        vout.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"Validated {len(vrows)} vanilla optic pairs: RMSE={rmse*1000:.2f} mm, max |err|={max_abs*1000:.2f} mm")

    donor_map: dict[str, dict] = {k.lower(): v for k, v in config.get("donors", {}).items()}
    weapon_donor_map: dict[str, str] = {k.lower(): v for k, v in config.get("weapon_donors", {}).items()}
    weapon_parts_map: dict[str, list[dict]] = {k.lower(): v for k, v in config.get("weapon_part_nifs", {}).items()}
    extra_exempt: list[str] = list(config.get("exempt_edids", []))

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
        rig_zfid = int(str(dcfg["rig_zoom_fid"]), 16) if isinstance(dcfg["rig_zoom_fid"], str) else int(dcfg["rig_zoom_fid"])
        tpl_zfid = (
            int(str(dcfg.get("template_zoom_fid", rig_zfid)), 16)
            if isinstance(dcfg.get("template_zoom_fid", rig_zfid), str)
            else int(dcfg.get("template_zoom_fid", rig_zfid))
        )

        rec_bytes = resolver.read(rec_nif)
        if rec_bytes is None:
            raise RuntimeError(f"Missing donor receiver NIF: {rec_nif}")
        part_specs, part_labels = _resolve_part_specs(dcfg, resolver)
        dmeas = measure_assembled_sight_height(rec_bytes, part_specs, resolver.read)
        rig_zoom = zooms_by_fid[rig_zfid]
        tpl_zoom = zooms_by_fid[tpl_zfid]
        donor_nif_label = " + ".join([rec_nif, *part_labels]) if part_labels else rec_nif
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
            target_nif_rel = norm_rel_path("meshes\\" + w["model"]) if w["model"] else ""
            if exempt_reason is not None:
                rows.append(
                    {
                        "plugin": w["plugin"],
                        "form_id": f"{w['form_id']:08X}",
                        "edid": edid,
                        "donor_edid": donor_edid or "-",
                        "target_nif": target_nif_rel or "-",
                        "donor_nif": "-",
                        "rear_z": "-",
                        "front_z": "-",
                        "aim_line_z": "-",
                        "donor_rear_z": "-",
                        "donor_front_z": "-",
                        "donor_sight_z": "-",
                        "donor_method": "-",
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
            nif_bytes = resolver.read(target_nif_rel)
            if nif_bytes is None:
                raise RuntimeError(f"Missing weapon NIF for {edid}: {target_nif_rel}")

            w_part_cfg = weapon_parts_map.get(edid.lower())
            if w_part_cfg:
                w_part_specs, w_part_labels = _resolve_part_specs({"part_nifs": w_part_cfg}, resolver)
                fmeas = measure_assembled_sight_height(nif_bytes, w_part_specs, resolver.read)
                target_nif_label = " + ".join([target_nif_rel, *w_part_labels])
            else:
                fmeas = measure_nif_sight_height(nif_bytes, resolver.read)
                target_nif_label = target_nif_rel

            dmeas, rig_zoom, tpl_zoom, donor_nif_label = resolve_donor(donor_edid)
            new_cam = compute_calibrated_camera_offset(fmeas.sight_z, dmeas.sight_z, rig_zoom.camera_offset)

            if tag == "WeaponsEarly":
                suffix = edid.split("_WE_", 1)[1] if "_WE_" in edid else edid
                prefix = edid.split("_WE_", 1)[0] + "_WE_ZM_" if "_WE_" in edid else "ZM_"
                owned_edid = f"{prefix}{suffix}"
            else:
                parts = edid.split("_", 1)
                owned_edid = f"{parts[0]}_ZM_{parts[1]}" if len(parts) == 2 else f"ZM_{edid}"

            rows.append(
                {
                    "plugin": w["plugin"],
                    "form_id": f"{w['form_id']:08X}",
                    "edid": edid,
                    "donor_edid": donor_edid,
                    "target_nif": target_nif_label,
                    "donor_nif": donor_nif_label,
                    "rear_z": _fmt_opt_m(fmeas.rear_z),
                    "front_z": _fmt_opt_m(fmeas.front_z),
                    "aim_line_z": f"{fmeas.sight_z:.5f}",
                    "donor_rear_z": _fmt_opt_m(dmeas.rear_z),
                    "donor_front_z": _fmt_opt_m(dmeas.front_z),
                    "donor_sight_z": f"{dmeas.sight_z:.5f}",
                    "donor_method": dmeas.method,
                    "donor_zoom": f"{rig_zoom.form_id:08X} ({rig_zoom.edid}; tpl {tpl_zoom.form_id:08X})",
                    "donor_cam_offset": f"({rig_zoom.camera_offset[0]:+.5f}, {rig_zoom.camera_offset[1]:+.5f}, {rig_zoom.camera_offset[2]:+.5f})",
                    "owned_zoom_edid": owned_edid,
                    "computed_cam_offset": f"({new_cam[0]:+.5f}, {new_cam[1]:+.5f}, {new_cam[2]:+.5f})",
                    "method": fmeas.method,
                    "detail": f"target={fmeas.detail} | donor={dmeas.detail}",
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

    if args.tsv_out:
        tsv_path = Path(args.tsv_out)
        tsv_path.parent.mkdir(parents=True, exist_ok=True)
        cols = [
            "plugin",
            "form_id",
            "edid",
            "donor_edid",
            "target_nif",
            "donor_nif",
            "rear_z",
            "front_z",
            "aim_line_z",
            "donor_rear_z",
            "donor_front_z",
            "donor_sight_z",
            "donor_method",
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
        payload = {}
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
    ap = argparse.ArgumentParser(description="Measure weapon iron-sight aim lines and calibrate ZOOM CameraOffset.")
    ap.add_argument("--sf-data", required=True, help="Path to Starfield Data directory (read-only)")
    ap.add_argument("--we-esm", help="Path to WeaponsEarly plugin (read-only)")
    ap.add_argument("--cv-esm", help="Path to CoreValues plugin (read-only)")
    ap.add_argument("--we-spec", help="Input WeaponsEarly spec JSON (read-only)")
    ap.add_argument("--config", help="Calibration donor/exemption/validation config JSON")
    ap.add_argument("--tsv-out", help="Output sight-height-table.tsv path")
    ap.add_argument("--we-spec-out", help="Output updated WeaponsEarly spec JSON path")
    ap.add_argument("--cv-zooms-out", help="Output CoreValues sight-zooms JSON path")
    ap.add_argument("--validation-out", help="Output vanilla optic cross-validation JSON path")
    ap.add_argument("--header-comment", help="Optional line-1 comment written to TSV output")
    ap.add_argument("--json-private-value", help="Optional _private first key value written to JSON outputs")
    args = ap.parse_args(argv)
    return run_calibration(args)


if __name__ == "__main__":
    raise SystemExit(main())
