"""Check or set the discovery radius of the core plugin's fixed map markers without rebuilding the terrain plugin.

The terrain writer (dotnet/TerrainOverlays) now writes the radius a "map_markers" entry asks for, but a full terrain
build is hours of work and needs the private Fallout 4 data. This tool does the same change on an already built
FO4TerrainCore.esm: it finds each MapMarker reference by its map name and rewrites the four bytes of its radius field
(XRDS, metres) in a COPY. Record sizes, FormIDs and every other byte stay as they were.

usage:
  python patch_marker_radius.py check <FO4TerrainCore.esm>
      prints every fixed marker's radius; exit 1 when one differs from src/fo4sf/map_markers.py DISCOVERY_RADIUS_M
      (a tag not named there must still carry the template's 30 m).
  python patch_marker_radius.py patch <FO4TerrainCore.esm> --out <dir>
      writes <dir>/<plugin name> with the radii set, then checks the copy and compares it byte for byte with the
      source outside the patched fields. Refuses an existing output file and an output folder that holds the source.

Nothing here installs anything. The plugin holds converted game data: the output never goes into Git.
"""
import argparse
import hashlib
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "src"))
from fo4sf import map_markers  # noqa: E402

MAPMARKER_STAT = 0x00000010
TOLERANCE_M = 1e-3


def wanted_radii():
    """{map name: (tag, radius in metres)} for the core's fixed markers."""
    out = {}
    for tag, name, *_ in map_markers.COMMONWEALTH_MARKERS:
        out[name] = (tag, float(map_markers.DISCOVERY_RADIUS_M.get(tag, map_markers.TEMPLATE_RADIUS_M)))
    return out


def marker_fields(raw):
    """[{name, fid, compressed, xrds_at (file offset of the float, or None), radius}] of every MapMarker reference."""
    found = []

    def walk(pos, end):
        while pos < end:
            sig = raw[pos:pos + 4]
            size, flags, fid = struct.unpack_from("<III", raw, pos + 4)
            if sig == b"GRUP":
                walk(pos + 24, pos + size)
                pos += size
                continue
            if sig == b"REFR":
                compressed = bool(flags & 0x40000)
                data = raw[pos + 24:pos + 24 + size]
                if compressed:
                    data = zlib.decompress(data[4:])
                base, name, xrds_at, radius, at = None, None, None, None, 0
                while at + 6 <= len(data):
                    typ = data[at:at + 4]
                    n = struct.unpack_from("<H", data, at + 4)[0]
                    body = data[at + 6:at + 6 + n]
                    if typ == b"NAME" and n == 4:
                        base = struct.unpack("<I", body)[0]
                    elif typ == b"FULL":
                        name = body.rstrip(b"\0").decode("utf-8", "replace")
                    elif typ == b"XRDS" and n == 4:
                        radius = struct.unpack("<f", body)[0]
                        xrds_at = None if compressed else pos + 24 + at + 6
                    at += 6 + n
                if base == MAPMARKER_STAT and name is not None:
                    found.append({"name": name, "fid": fid, "compressed": compressed, "xrds_at": xrds_at,
                                  "radius": radius})
            pos += 24 + size

    walk(0, len(raw))
    return found


def problems(raw):
    """What is wrong with the fixed markers' radii in this plugin, and the table rows for printing."""
    want = wanted_radii()
    rows, out = [], []
    by_name = {}
    for m in marker_fields(raw):
        if m["name"] in want:
            by_name.setdefault(m["name"], []).append(m)
    for name, (tag, radius) in want.items():
        hits = by_name.get(name, [])
        if len(hits) != 1:
            out.append(f"{tag}: {len(hits)} MapMarker references named {name!r} (1 wanted)")
            continue
        m = hits[0]
        rows.append((tag, name, m["fid"], m["radius"], radius))
        if m["radius"] is None:
            out.append(f"{tag}: no radius field (XRDS)")
        elif abs(m["radius"] - radius) > TOLERANCE_M:
            out.append(f"{tag}: radius {m['radius']:.4f} m, wanted {radius:.4f} m")
    return out, rows


def patched(raw):
    """A copy of raw with every fixed marker's radius set. Raises ValueError when a marker cannot be patched in place."""
    want = wanted_radii()
    out = bytearray(raw)
    seen = {}
    for m in marker_fields(raw):
        if m["name"] not in want:
            continue
        tag, radius = want[m["name"]]
        if tag in seen:
            raise ValueError(f"{tag}: more than one MapMarker reference named {m['name']!r}")
        seen[tag] = True
        if m["compressed"] or m["xrds_at"] is None:
            raise ValueError(f"{tag}: record {m['fid']:08X} is compressed or has no radius field; rebuild the plugin instead")
        struct.pack_into("<f", out, m["xrds_at"], radius)
    missing = [tag for tag, _ in want.values() if tag not in seen]
    if missing:
        raise ValueError(f"no MapMarker reference for {missing}")
    return bytes(out)


def differing_ranges(a, b):
    """[(start, end)] of the byte runs in which two equally long buffers differ."""
    if len(a) != len(b):
        raise ValueError("lengths differ")
    runs, start = [], None
    for i in range(len(a)):
        if a[i] != b[i]:
            if start is None:
                start = i
        elif start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(a)))
    return runs


def show(rows):
    for tag, name, fid, have, want in rows:
        have_s = "none" if have is None else f"{have:.4f}"
        print(f"  {tag:<10} {name!r:<26} REFR {fid:08X} radius {have_s} m (wanted {want:.4f} m)")


def cmd_check(a):
    raw = open(a.plugin, "rb").read()
    bad, rows = problems(raw)
    print(f"{a.plugin}: sha256 {hashlib.sha256(raw).hexdigest()}")
    show(rows)
    for p in bad:
        print("FAIL  " + p)
    print("check " + ("FAIL" if bad else "pass"))
    return 1 if bad else 0


def cmd_patch(a):
    src = os.path.abspath(a.plugin)
    out_dir = os.path.abspath(a.out)
    if os.path.normcase(out_dir) == os.path.normcase(os.path.dirname(src)):
        sys.exit("refused: the output folder holds the source plugin")
    if os.path.normcase(out_dir + os.sep).startswith(os.path.normcase(REPO + os.sep)):
        sys.exit("refused: the output folder is inside the repository (converted game data never goes into Git)")
    dst = os.path.join(out_dir, os.path.basename(src))
    if os.path.exists(dst):
        sys.exit(f"refused: {dst} exists")
    raw = open(src, "rb").read()
    try:
        new = patched(raw)
    except ValueError as e:
        sys.exit(f"refused: {e}")
    runs = differing_ranges(raw, new)
    allowed = {m["xrds_at"] for m in marker_fields(raw) if m["name"] in wanted_radii() and m["xrds_at"] is not None}
    stray = [r for r in runs if not any(at <= r[0] and r[1] <= at + 4 for at in allowed)]
    if stray:
        sys.exit(f"refused: bytes outside the radius fields would change: {stray}")
    bad, rows = problems(new)
    if bad:
        sys.exit("refused: the patched copy does not check: " + "; ".join(bad))
    os.makedirs(out_dir, exist_ok=True)
    with open(dst, "wb") as f:
        f.write(new)
    print(f"source {src}: sha256 {hashlib.sha256(raw).hexdigest()} ({len(raw)} bytes)")
    print(f"wrote  {dst}: sha256 {hashlib.sha256(new).hexdigest()} ({len(new)} bytes), {len(runs)} byte run(s) changed")
    show(rows)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("plugin")
    c.set_defaults(func=cmd_check)
    p = sub.add_parser("patch")
    p.add_argument("plugin")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_patch)
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
