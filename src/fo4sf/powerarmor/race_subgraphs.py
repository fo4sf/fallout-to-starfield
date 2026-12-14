"""The generated sub-graph table of the power armor race (fix1, "no weapon fires in the suit").

Starfield keeps a race's weapon-specific animation sets outside the RACE record, in one text table per race:

    meshes\\animtextdata\\generatedsubgraphdata\\<race editor id, lower case>.txt

(tab table: Role, Perspective, Actor Keyword(s), Target Keyword(s), Behavior Path, Animation Path(s); see
docs/actors/robot-animation.md). HumanRace's RACE record holds only generic gun sets; every set keyed by a weapon's
animation keywords (grip + weapon family, first and third person) is a row of humanrace.txt.

FO4SF_PARace is a copy of HumanRace under another editor id, and nothing shipped a table under that name. So in the
suit a gun had no animation set of its own: wrong pose, and no fire clip to release a shot. The table's rows name
folders and graphs only (never the race), and the clip lists are keyed by (graph, folders), so the copy's table is
HumanRace's table byte for byte under the copy's name.

The table is Starfield's own data: it is made on the owner's machine from his game files and never goes into Git.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

TABLE_DIR = "meshes\\animtextdata\\generatedsubgraphdata"
LOOSE_DIR = ("Meshes", "AnimTextData", "GeneratedSubgraphData")
HEADER = "Role\tPerspective\tActor Keyword(s)\tTarget Keyword(s)\tBehavior Path\tAnimation Path(s)\n"

SOURCE_RACE_EDID = "HumanRace"
PORT_RACE_EDID = "FO4SF_PARace"

# The animation keywords of the early weapons (FO4SFCoreValues.esm), from their Starfield donors.
PORT_WEAPON_ANIM_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "FO4_10mmPistol": ("AnimGripPistol", "AnimM1919"),
    "FO4_LaserMusket": ("AnimGripExtendedLow", "AnimOrion"),
    "FO4_Minigun": ("AnimGripHeavy", "AnimMicrogun"),
}
PERSPECTIVES = ("1st", "3rd")


@dataclass(frozen=True)
class Row:
    role: str
    perspective: str
    actor_keywords: Tuple[str, ...]
    target_keywords: Tuple[str, ...]
    graph: str
    folders: Tuple[str, ...]


def table_name(race_edid: str) -> str:
    return race_edid.lower() + ".txt"


def archive_path(race_edid: str) -> str:
    return TABLE_DIR + "\\" + table_name(race_edid)


def _split(cell: str) -> Tuple[str, ...]:
    return tuple(p.strip() for p in cell.split(",") if p.strip())


def parse_table(data: bytes) -> List[Row]:
    text = data.decode("cp1252")
    if not text.startswith(HEADER):
        raise ValueError("not a generated sub-graph table: header line differs")
    rows: List[Row] = []
    for n, line in enumerate(text[len(HEADER):].split("\n"), start=2):
        line = line.rstrip("\r")
        if not line:
            continue
        cells = line.split("\t")
        if len(cells) != 6:
            raise ValueError("line %d has %d columns, 6 wanted" % (n, len(cells)))
        rows.append(Row(cells[0], cells[1], _split(cells[2]), _split(cells[3]), cells[4], _split(cells[5])))
    return rows


def counts(rows: Iterable[Row]) -> Dict[Tuple[str, str], int]:
    out: Dict[Tuple[str, str], int] = {}
    for r in rows:
        key = (r.role, r.perspective)
        out[key] = out.get(key, 0) + 1
    return out


def missing_weapon_rows(rows: Sequence[Row],
                        weapons: Optional[Dict[str, Tuple[str, ...]]] = None) -> List[Tuple[str, str]]:
    """(weapon, perspective) pairs with no plain Weapon row: no actor keyword, target keywords exactly the weapon's
    animation keywords. That row is the set a standing player with that gun gets."""
    weapons = PORT_WEAPON_ANIM_KEYWORDS if weapons is None else weapons
    have = {(frozenset(r.target_keywords), r.perspective)
            for r in rows if r.role == "Weapon" and not r.actor_keywords}
    return [(name, p) for name, kws in weapons.items() for p in PERSPECTIVES if (frozenset(kws), p) not in have]


def clone_table(source: bytes, weapons: Optional[Dict[str, Tuple[str, ...]]] = None) -> bytes:
    """The copy race's table: the source race's bytes, after a check that the weapons we ship are in it."""
    miss = missing_weapon_rows(parse_table(source), weapons)
    if miss:
        raise ValueError("source table lacks weapon rows: " + ", ".join("%s/%s" % m for m in miss))
    return source
