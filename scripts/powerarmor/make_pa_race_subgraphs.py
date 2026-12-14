"""Writes the power armor race's generated sub-graph table from the owner's own Starfield files (fix1).

    python -I make_pa_race_subgraphs.py --animations-ba2 "<Data>\\Starfield - Animations.ba2" --out <stage Data folder>
    python -I make_pa_race_subgraphs.py --source-file <humanrace.txt> --out <stage Data folder>
    python -I make_pa_race_subgraphs.py --check <fo4sf_parace.txt>

Output: <out>\\Meshes\\AnimTextData\\GeneratedSubgraphData\\fo4sf_parace.txt, byte-identical to HumanRace's table.
It belongs in "FO4SFPowerArmorPort - Main.ba2" (or loose under Data). Reads only; the output is Starfield's data and
never goes into Git. Why: src/fo4sf/powerarmor/race_subgraphs.py.
"""
import argparse
import hashlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "src"))
from fo4sf.powerarmor import race_subgraphs as rs  # noqa: E402


def describe(data: bytes) -> str:
    rows = rs.parse_table(data)
    c = rs.counts(rows)
    parts = ["%s_%s=%d" % (role.lower(), persp, n) for (role, persp), n in sorted(c.items())]
    return "rows=%d %s missing=%d bytes=%d sha256=%s" % (
        len(rows), " ".join(parts), len(rs.missing_weapon_rows(rows)), len(data),
        hashlib.sha256(data).hexdigest().upper())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--animations-ba2")
    ap.add_argument("--source-file")
    ap.add_argument("--out")
    ap.add_argument("--check")
    ap.add_argument("--race", default=rs.PORT_RACE_EDID)
    ap.add_argument("--source-race", default=rs.SOURCE_RACE_EDID)
    a = ap.parse_args(argv)

    if a.check:
        with open(a.check, "rb") as f:
            data = f.read()
        rows = rs.parse_table(data)
        miss = rs.missing_weapon_rows(rows)
        print("check " + describe(data))
        for name, persp in miss:
            print("MISSING weapon=%s view=%s" % (name, persp))
        return 1 if miss else 0

    if not a.out or bool(a.animations_ba2) == bool(a.source_file):
        ap.error("give --out and exactly one of --animations-ba2 / --source-file")
    if a.source_file:
        with open(a.source_file, "rb") as f:
            source = f.read()
    else:
        from fo4sf.ba2 import Ba2
        source = Ba2(a.animations_ba2).read(rs.archive_path(a.source_race))
    try:
        data = rs.clone_table(source)
    except ValueError as exc:
        print("REFUSED: " + str(exc))
        return 2
    folder = os.path.join(a.out, *rs.LOOSE_DIR)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, rs.table_name(a.race))
    with open(path, "wb") as f:
        f.write(data)
    print("wrote %s source_race=%s %s" % (path, a.source_race, describe(data)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
