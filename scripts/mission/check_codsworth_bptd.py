"""fix3b offline check: Codsworth's body part data carries Fallout 4's own Mr. Handy part types.

  python check_codsworth_bptd.py <FO4SFMission.esm> --fo4 <Fallout4.esm>

Reads both files, changes nothing. Compares FO4SF_CodsworthBodyPartData with Fallout 4's Mr. Handy body part data node
by node (Arm1|0 and Arm1_0 are the same node; a part of ours that Fallout 4's record lacks keeps its own type and is
only required to be unique). Exit 0: every part type equals Fallout 4's, no two parts share a type, exactly one head
part and it is not the chest. Exit 1 otherwise. The printed table holds Fallout 4 values: keep the output private.
"""
import argparse
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "src"))
from fo4sf import handy_race as hr  # noqa: E402
from fo4sf.planet import esm  # noqa: E402

CODSWORTH_BPTD_EDID = "FO4SF_CodsworthBodyPartData"
HEAD_TYPE = 1


def compare(ours, fo4_table, own=hr.OWN_PART_NODES):
    """ours: [(node, type)] of our record; fo4_table: {part_key: type}. Returns the list of problems (empty: pass)."""
    problems = []
    got = {}
    for node, t in ours:
        k = hr.part_key(node)
        if k in got:
            problems.append(f"node {node} twice in our record")
        got[k] = t
    for k, want in sorted(fo4_table.items()):
        if k not in got:
            problems.append(f"Fallout 4 part {k} has no part in our record")
        elif got[k] != want:
            problems.append(f"part {k}: type {got[k]}, Fallout 4 has {want}")
    for k in sorted(set(got) - set(fo4_table)):
        if k not in own:
            problems.append(f"our part {k} is not in Fallout 4's record and is not one of ours {list(own)}")
    types = list(got.values())
    if len(set(types)) != len(types):
        dup = sorted({t for t in types if types.count(t) > 1})
        problems.append(f"parts share a part type: {dup} ({sum(types.count(t) for t in dup)} parts)")
    heads = [k for k, t in got.items() if t == HEAD_TYPE]
    if len(heads) != 1 or heads == ["chest"]:
        problems.append(f"head parts: {heads} (want exactly one, not the chest)")
    return problems


def read(mission_esm, fo4_esm):
    with esm.Plugin(mission_esm) as p:
        rec = next((r for r in p.records("BPTD") if r.edid == CODSWORTH_BPTD_EDID), None)
    if rec is None:
        raise SystemExit(f"FAIL {mission_esm} has no BPTD {CODSWORTH_BPTD_EDID}")
    with esm.Plugin(fo4_esm) as p:
        src = next((r for r in p.records("BPTD") if r.formid == hr.FO4_HANDY_BPTD), None)
    if src is None:
        raise SystemExit(f"FAIL {fo4_esm} has no BPTD {hr.FO4_HANDY_BPTD:08X}")
    return rec, hr.part_types(rec), hr.fo4_part_types(src)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("mission_esm")
    ap.add_argument("--fo4", required=True, help="the player's Fallout4.esm")
    a = ap.parse_args(argv)
    rec, ours, table = read(a.mission_esm, a.fo4)
    print(f"{CODSWORTH_BPTD_EDID} {rec.formid:08X}: {len(ours)} parts; Fallout 4 {hr.FO4_HANDY_BPTD:08X}: {len(table)} parts")
    for node, t in ours:
        want = table.get(hr.part_key(node))
        mark = "ours" if want is None else ("ok" if want == t else "DIFF")
        print(f"  {node:<10} type={t:<3} fo4={'-' if want is None else want:<3} {mark}")
    problems = compare(ours, table)
    for x in problems:
        print("  problem:", x)
    print(f"CHECK codsworth body parts: {'PASS' if not problems else 'FAIL (%d)' % len(problems)} {a.mission_esm}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
