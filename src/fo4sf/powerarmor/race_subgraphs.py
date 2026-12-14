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


# fix2 (14 Dec 2026): the two ways the armor race can get its weapon sets, and what each means for the archive.
#   MODE_TABLE     the race keeps its own sub-graph blocks; "FO4SFPowerArmorPort - Main.ba2" must hold the table.
#   MODE_TEMPLATE  the race names HumanRace as its sub-graph template race and holds no block of its own (the shape
#                  of Starfield's ChildRace and HumanCrowdRace, which have no table); the archive must NOT hold one.
# The plugin builder's names for the same two shapes are "own" and "template" (dotnet/PowerArmorPort/Program.cs).
MODE_TABLE = "table"
MODE_TEMPLATE = "template"
MODES = (MODE_TABLE, MODE_TEMPLATE)
BUILDER_SHAPE = {MODE_TABLE: "own", MODE_TEMPLATE: "template"}


def table_name(race_edid: str) -> str:
    return race_edid.lower() + ".txt"


def archive_entry(race_edid: str = "") -> str:
    """The table's name as an archive entry: lower case, forward slashes."""
    return (TABLE_DIR + "\\" + table_name(race_edid or PORT_RACE_EDID)).replace("\\", "/").lower()


def check_archive_names(names: Iterable[str], mode: str, race_edid: str = "") -> List[str]:
    """Problems with a packed main archive for the given mode (an empty list is a pass).
    A table in a 'template' build is a fault too: the plugin and the archive would then say two different things."""
    if mode not in MODES:
        return ["unknown race sub-graph mode %r (want one of %s)" % (mode, ", ".join(MODES))]
    want = archive_entry(race_edid)
    have = sum(1 for n in names if n.replace("\\", "/").lower() == want)
    if mode == MODE_TABLE and have != 1:
        return ["mode=table: the archive holds %d entries named %s (want 1); guns in the suit would have no "
                "animation set" % (have, want)]
    if mode == MODE_TEMPLATE and have != 0:
        return ["mode=template: the archive holds %s, but a race with a template race has no table" % want]
    return []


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


def table_for_pack(mode: str, table: Optional[bytes]) -> Optional[bytes]:
    """What the packer puts into the main archive for the given mode: the checked table, or nothing.
    Refuses (ValueError) a 'table' build without a table and a 'template' build that was handed one."""
    if mode not in MODES:
        raise ValueError("unknown race sub-graph mode %r (want one of %s)" % (mode, ", ".join(MODES)))
    if mode == MODE_TEMPLATE:
        if table is not None:
            raise ValueError("mode=template takes no table: the race reads its template race's sets")
        return None
    if table is None:
        raise ValueError("mode=table needs the table (give --animations-ba2 or --race-table): without it no gun "
                         "has an animation set in the suit")
    return clone_table(table)
