"""Stage the swinging Vault 111 gate: FO4SFVaultGate.esm, two leaf models and its script (offline only).

The converted gate (FO4Port.esm reference 001317, one static model) holds both leaves frozen, each with its own two
collision bodies on a node at its hinge. This tool takes that model apart, without touching any geometry file:

  - each leaf becomes a model of its own whose origin is its hinge: the leaf's shape (the same mesh files, moved by
    minus the hinge position) and its two collision bodies (their node moved to the origin, rotation kept). The
    root helper body of the one-piece model is left out;
  - FO4SFVaultGate.esm (masters Starfield.esm, FO4Port.esm) adds one static per leaf, places each at its hinge in the
    gate's cell with the gate's own rotation (persistent, so the script can hold them), overrides the one-piece gate
    as Initially Disabled, and adds the start-game-enabled quest FO4SF_VaultGate with FO4SF_VaultGateQuest.psc, which
    turns the leaves about their hinges when the player walks at them.

usage:
  python make_vault_gate.py stage --out <dir> [--port-esm <FO4Port.esm>] [--port-archive <"FO4Port - Main.ba2">]
                                  [--pex <FO4SF_VaultGateQuest.pex>]
      reads the two installed files (read only), writes <dir> (must not exist): FO4SFVaultGate.esm,
      Data/Meshes/<leaf models>, Data/Scripts/FO4SF_VaultGateQuest.pex when --pex is given, plan.json. Then runs check.
  python make_vault_gate.py check --stage <dir> [--port-esm <FO4Port.esm>]
      the staged plugin and models against the rules above; exit 1 on any problem.

Nothing here installs anything. The stage holds converted game data: it never goes into Git.
"""
import argparse
import hashlib
import json
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "scripts", "probes"))
from fo4sf import ba2, nif, sfnif  # noqa: E402
import probe_common as pc  # noqa: E402

PLUGIN = "FO4SFVaultGate.esm"
SCRIPT = "FO4SF_VaultGateQuest"
MASTERS = ("Starfield.esm", "FO4Port.esm")
PORT = 0x01                                  # FO4Port.esm's place among the masters; this plugin's own records are 0x02
OWN = 0x02
GATE_REF = (PORT << 24) | 0x001317           # the one-piece converted gate (Fallout 4 reference 0002FE24)
GATE_CELL = (PORT << 24) | 0x0011F3          # FO4Port_Vault111Cryo
GATE_CELL_BLOCK, GATE_CELL_SUBBLOCK = 5, 9   # the interior block and sub-block FO4Port.esm files that cell under
GATE_MODEL_TAIL = "v111gearroomgate01_xrgd_e3c6933a65.nif"
MODEL_DIR = "fo4sf\\vaultgate"               # under Meshes\
LEAVES = ("a", "b")
STAT_ID = {"a": 0x800, "b": 0x801}
REF_ID = {"a": 0x802, "b": 0x803}
QUEST_ID = 0x804
NEXT_ID = 0x805
INITIALLY_DISABLED, PERSISTENT = 0x800, 0x400
QUEST_FLAGS = 0x00000009                     # StartGameEnabled | AllowRepeatedStages, as the repo's other raw quests
QUEST_VMAD_TAIL = b"\x03\x00\x00\x00\x00\x00\x00"
DEFAULT_DATA = r"D:\SteamLibrary\steamapps\common\Starfield\Data"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------------------------- the model

def _node_name(n, i):
    idx = struct.unpack_from("<i", n.blocks[i], 0)[0]
    return n.strings[idx] if 0 <= idx < len(n.strings) else b""


def read_gate_model(data):
    """The one-piece gate model's parts: {"shapes": [{name, mesh, material, sphere, box}], "bodies": [{translation,
    rotation, blob}]} (bodies on a node that is not at the origin: the root helper is left out). Raises ValueError
    when the model is not laid out as the converter writes it."""
    n = nif.parse(data)
    if not n.blocks or n.type_of(0) != "NiNode":
        raise ValueError("gate model: no root node")
    shapes, bodies = [], []
    for child in nif.node_children(n, 0):
        if child < 0:
            continue
        kind = n.type_of(child)
        if kind == "BSGeometry":
            g = sfnif.parse_bsgeometry(n.blocks[child])
            mesh = g.meshes[0]
            if mesh is None or any(m is not None for m in g.meshes[1:]) or mesh.flags != 0x40:
                raise ValueError(f"gate model: shape {child} is not one external mesh")
            if any(abs(v) > 1e-6 for v in g.translation) or g.shader < 0 or n.type_of(g.shader) != "BSLightingShaderProperty":
                raise ValueError(f"gate model: shape {child} is moved or has no material")
            mat_idx = struct.unpack_from("<i", n.blocks[g.shader], 0)[0]
            shapes.append({"name": n.strings[g.name_idx], "mesh": mesh, "material": n.strings[mat_idx].decode("latin-1"),
                           "sphere": tuple(g.sphere), "box": tuple(g.box)})
        elif kind == "NiNode":
            translation, rotation, scale = nif._av_transform(n.blocks[child])
            coll = [i for i in range(len(n.blocks)) if n.type_of(i) == "bhkNPCollisionObject"
                    and struct.unpack_from("<i", n.blocks[i], 0)[0] == child]
            if len(coll) != 1 or abs(scale - 1.0) > 1e-6:
                raise ValueError(f"gate model: node {child} does not carry exactly one collision object at scale 1")
            data_ref = struct.unpack_from("<iHiI", n.blocks[coll[0]], 0)[2]
            if n.type_of(data_ref) != "bhkPhysicsSystem":
                raise ValueError(f"gate model: node {child}'s collision data is not a physics system")
            size = struct.unpack_from("<I", n.blocks[data_ref], 0)[0]
            blob = n.blocks[data_ref][4:]
            if size != len(blob):
                raise ValueError(f"gate model: physics system {data_ref} length")
            if max(abs(v) for v in translation) > 1e-6:           # the root helper sits at the origin: left out
                bodies.append({"translation": tuple(translation), "rotation": tuple(rotation), "blob": blob,
                               "name": _node_name(n, child)})
    return {"shapes": shapes, "bodies": bodies, "bs_version": n.bs_version}


def split_leaves(data):
    """{"a": leaf, "b": leaf}: each {"hinge": (x, y, z) in the one-piece model's frame, "shape": ..., "bodies": [...]}.
    A hinge is where a leaf's collision nodes sit; a shape belongs to the hinge nearest its centre. Leaf a is the one
    whose hinge has the smaller y (Fallout 4's GateR), so the naming does not depend on block order."""
    model = read_gate_model(data)
    hinges = {}
    for body in model["bodies"]:
        key = tuple(round(v, 3) for v in body["translation"])
        hinges.setdefault(key, []).append(body)
    if len(model["shapes"]) != 2 or len(hinges) != 2:
        raise ValueError(f"gate model: {len(model['shapes'])} shapes and {len(hinges)} hinges (2 and 2 wanted)")
    out = {}
    for key in sorted(hinges, key=lambda k: k[1]):
        bodies = hinges[key]
        hinge = bodies[0]["translation"]
        if any(max(abs(u - v) for u, v in zip(b["translation"], hinge)) > 1e-4 for b in bodies):
            raise ValueError("gate model: a hinge's bodies are not on one point")
        out[LEAVES[len(out)]] = {"hinge": tuple(hinge), "bodies": bodies}
    taken = {}
    for shape in model["shapes"]:
        centre = shape["sphere"][:3]
        leaf = min(out, key=lambda k: math.dist(centre[:2], out[k]["hinge"][:2]))
        if leaf in taken:
            raise ValueError("gate model: both shapes are nearest the same hinge")
        taken[leaf] = True
        out[leaf]["shape"] = shape
    for leaf in out.values():
        leaf["bs_version"] = model["bs_version"]
    return out


def leaf_model_name(leaf):
    return f"v111gate_leaf_{leaf}.nif"


def build_leaf_model(leaf, part):
    """One leaf as a model whose origin is its hinge. Returns the file's bytes."""
    shape, hinge = part["shape"], part["hinge"]
    static = sfnif.StaticShape(name=shape["name"], mesh_path=shape["mesh"].path, indices_size=shape["mesh"].indices_size,
                               num_verts=shape["mesh"].num_verts, material_path=shape["material"],
                               sphere=shape["sphere"], box=shape["box"])
    bodies = [(b["blob"], (0.0, 0.0, 0.0), b["rotation"]) for b in part["bodies"]]
    out = sfnif.build_static_nif(("v111gate_leaf_" + leaf).encode("ascii"), [static], bs_version=part["bs_version"],
                                 child_collision_blobs=bodies)
    at = next(i for i in range(len(out.blocks)) if out.type_of(i) == "BSGeometry")
    geometry = sfnif.parse_bsgeometry(out.blocks[at])
    geometry.translation = (-hinge[0], -hinge[1], -hinge[2])      # the mesh keeps its coordinates; the shape is moved
    out.blocks[at] = sfnif.build_bsgeometry(geometry)
    return nif.serialize(out)


def leaf_model_problems(leaf, data, part):
    """A staged leaf model against the part it was made from."""
    problems = []
    try:
        n = nif.parse(data)
    except Exception as ex:  # noqa: BLE001
        return [f"leaf {leaf}: model does not parse: {ex}"]
    kinds = [n.type_of(i) for i in range(len(n.blocks))]
    if kinds.count("BSGeometry") != 1:
        problems.append(f"leaf {leaf}: {kinds.count('BSGeometry')} shapes (1 wanted)")
        return problems
    g = sfnif.parse_bsgeometry(n.blocks[kinds.index("BSGeometry")])
    want = tuple(-v for v in part["hinge"])
    if max(abs(u - v) for u, v in zip(g.translation, want)) > 1e-5:
        problems.append(f"leaf {leaf}: shape moved by {g.translation}, wanted {want}")
    if g.meshes[0] is None or g.meshes[0].path != part["shape"]["mesh"].path:
        problems.append(f"leaf {leaf}: mesh file differs from the one-piece gate's")
    bodies = [i for i in range(len(n.blocks)) if kinds[i] == "bhkPhysicsSystem"]
    if len(bodies) != len(part["bodies"]) or len(bodies) < 1:
        problems.append(f"leaf {leaf}: {len(bodies)} collision bodies, {len(part['bodies'])} wanted (a leaf with none is not a gate)")
    blobs = sorted(n.blocks[i][4:] for i in bodies)
    if blobs != sorted(b["blob"] for b in part["bodies"]):
        problems.append(f"leaf {leaf}: collision bodies are not the one-piece gate's own")
    for i in range(1, len(n.blocks)):
        if kinds[i] == "NiNode":
            translation, _rotation, _scale = nif._av_transform(n.blocks[i])
            if max(abs(v) for v in translation) > 1e-6:
                problems.append(f"leaf {leaf}: collision node {i} is not on the hinge (the origin): {translation}")
    flags = [struct.unpack_from("<iI", n.blocks[i], 0)[1] for i in range(len(n.blocks)) if kinds[i] == "BSXFlags"]
    if flags != [2]:
        problems.append(f"leaf {leaf}: BSX flags {flags} (2 = has collision wanted)")
    return problems


# ---------------------------------------------------------------------------------------------- the plugin

def find_records(raw, wanted):
    """{fid: {"sig", "flags", "subs": [(type, payload)], "groups": [(type, label)]}} of the wanted FormIDs."""
    out = {}

    def walk(pos, end, stack):
        while pos < end:
            sig = raw[pos:pos + 4]
            size, flags, fid = struct.unpack_from("<III", raw, pos + 4)
            if sig == b"GRUP":
                gtype = struct.unpack_from("<I", raw, pos + 12)[0]
                walk(pos + 24, pos + size, stack + [(gtype, flags)])
                pos += size
                continue
            if fid in wanted and sig != b"TES4":
                if flags & 0x40000:
                    raise ValueError(f"record {fid:08X} is compressed")
                subs, at, data = [], 0, raw[pos + 24:pos + 24 + size]
                while at + 6 <= len(data):
                    n = struct.unpack_from("<H", data, at + 4)[0]
                    subs.append((bytes(data[at:at + 4]), bytes(data[at + 6:at + 6 + n])))
                    at += 6 + n
                out[fid] = {"sig": sig.decode("ascii"), "flags": flags, "subs": subs, "groups": list(stack),
                            "raw": bytes(raw[pos:pos + 24 + size])}
            pos += 24 + size

    walk(0, len(raw), [])
    return out


def gate_placement(port_raw):
    """The one-piece gate as FO4Port.esm places it: {"ref": record, "base": record, "cell": record, "pos", "rot"}."""
    recs = find_records(port_raw, {GATE_REF, GATE_CELL})
    if GATE_REF not in recs or recs[GATE_REF]["sig"] != "REFR":
        raise ValueError(f"FO4Port.esm has no reference {GATE_REF:08X}")
    if GATE_CELL not in recs or recs[GATE_CELL]["sig"] != "CELL":
        raise ValueError(f"FO4Port.esm has no cell {GATE_CELL:08X}")
    ref = recs[GATE_REF]
    if (6, GATE_CELL) not in ref["groups"]:
        raise ValueError(f"reference {GATE_REF:08X} is not in cell {GATE_CELL:08X}")
    fields = dict(ref["subs"])
    base_id = struct.unpack("<I", fields[b"NAME"])[0]
    base = find_records(port_raw, {base_id}).get(base_id)
    if base is None or base["sig"] != "STAT":
        raise ValueError(f"the gate's base {base_id:08X} is not a static")
    model = dict(base["subs"]).get(b"MODL", b"").rstrip(b"\0").decode("latin-1")
    if not model.lower().endswith(GATE_MODEL_TAIL):
        raise ValueError(f"the gate's base names {model!r}, not ...{GATE_MODEL_TAIL}")
    values = struct.unpack("<6f", fields[b"DATA"])
    if any(abs(v) > 1e-4 for v in values[3:5]) or abs(math.sin(values[5])) > 1e-3:
        # a half turn or none is the same under either angle rule; anything else would need the rule known
        raise ValueError(f"the gate's rotation {values[3:]} is not a plain 0 or half turn about z")
    cell_groups = recs[GATE_CELL]["groups"]
    if (2, GATE_CELL_BLOCK) not in cell_groups or (3, GATE_CELL_SUBBLOCK) not in cell_groups:
        raise ValueError(f"cell {GATE_CELL:08X} is not under interior block {GATE_CELL_BLOCK} / {GATE_CELL_SUBBLOCK}")
    return {"ref": ref, "base": base, "base_id": base_id, "cell": recs[GATE_CELL], "pos": values[:3], "rot": values[3:],
            "model": model}


def hinge_world(placement, hinge):
    """A hinge of the one-piece model in the cell's coordinates (the gate is turned 0 or half a turn about z)."""
    c = math.cos(placement["rot"][2])
    c = 1.0 if c > 0 else -1.0
    return (placement["pos"][0] + c * hinge[0], placement["pos"][1] + c * hinge[1], placement["pos"][2] + hinge[2])


def build_plugin(port_raw, leaves):
    """FO4SFVaultGate.esm's bytes."""
    placement = gate_placement(port_raw)
    own = OWN << 24
    stats, refs = b"", b""
    base_fields = placement["base"]["subs"]
    for leaf in LEAVES:
        model = MODEL_DIR + "\\" + leaf_model_name(leaf)
        subs = []
        for typ, payload in base_fields:                       # the gate's own static, field for field
            if typ == b"EDID":
                payload = f"FO4SF_V111GateLeaf{leaf.upper()}".encode("ascii") + b"\0"
            elif typ == b"MODL":
                payload = model.encode("ascii") + b"\0"
            subs.append((typ, payload))
        stats += pc.rec_bytes(b"STAT", own | STAT_ID[leaf], subs, flags=placement["base"]["flags"])
        pos = hinge_world(placement, leaves[leaf]["hinge"])
        refs += pc.rec_bytes(b"REFR", own | REF_ID[leaf], [
            (b"EDID", f"FO4SF_V111GateLeaf{leaf.upper()}Ref".encode("ascii") + b"\0"),
            (b"NAME", struct.pack("<I", own | STAT_ID[leaf])),
            (b"DATA", struct.pack("<6f", *pos, *placement["rot"]))], flags=PERSISTENT)
    old = pc.rec_bytes(b"REFR", GATE_REF, placement["ref"]["subs"], flags=placement["ref"]["flags"] | INITIALLY_DISABLED)
    label = struct.pack("<I", GATE_CELL)
    children = pc.grup_bytes(label, 6, pc.grup_bytes(label, 8, refs) + pc.grup_bytes(label, 9, old))
    cells = pc.grup_bytes(struct.pack("<i", GATE_CELL_BLOCK), 2,
                          pc.grup_bytes(struct.pack("<i", GATE_CELL_SUBBLOCK), 3, placement["cell"]["raw"] + children))
    props = [
        {"name": "LeafA", "type": pc.VMAD_T_OBJECT, "status": 1, "value": {"form": own | REF_ID["a"], "alias": -1}},
        {"name": "LeafB", "type": pc.VMAD_T_OBJECT, "status": 1, "value": {"form": own | REF_ID["b"], "alias": -1}},
    ]
    vmad = pc.encode_vmad_v6([{"name": SCRIPT, "status": 0, "properties": props}]) + QUEST_VMAD_TAIL
    quest = pc.rec_bytes(b"QUST", own | QUEST_ID, [
        (b"EDID", b"FO4SF_VaultGate\0"), (b"VMAD", vmad), (b"FULL", b"Vault 111 gate\0"),
        (b"DNAM", struct.pack("<III", QUEST_FLAGS, 50, 0)), (b"QTYP", struct.pack("<I", 0x00047600)),
        (b"INDX", struct.pack("<I", 10)), (b"QSDT", b"\x00")], flags=0, version=581)
    body = pc.grup_bytes(b"STAT", 0, stats) + pc.grup_bytes(b"CELL", 0, cells) + pc.grup_bytes(b"QUST", 0, quest)
    return pc.build_esm(MASTERS, body, NEXT_ID, author="fo4-to-starfield")


def plugin_problems(plugin_raw, port_raw, leaves):
    """The staged plugin against FO4Port.esm and the leaves it was made for."""
    problems = []
    own = OWN << 24
    header = find_tes4_masters(plugin_raw)
    if header != list(MASTERS):
        problems.append(f"masters {header} != {list(MASTERS)}")
    placement = gate_placement(port_raw)
    want = {own | STAT_ID[k] for k in LEAVES} | {own | REF_ID[k] for k in LEAVES} | {own | QUEST_ID, GATE_REF, GATE_CELL}
    recs = find_records(plugin_raw, want)
    for fid in sorted(want - set(recs)):
        problems.append(f"record {fid:08X} missing")
    if problems:
        return problems
    for leaf in LEAVES:
        stat, ref = recs[own | STAT_ID[leaf]], recs[own | REF_ID[leaf]]
        model = dict(stat["subs"]).get(b"MODL", b"").rstrip(b"\0").decode("latin-1")
        if stat["sig"] != "STAT" or model != MODEL_DIR + "\\" + leaf_model_name(leaf):
            problems.append(f"leaf {leaf}: static names {model!r}")
        fields = dict(ref["subs"])
        if ref["sig"] != "REFR" or struct.unpack("<I", fields.get(b"NAME", b"\0" * 4))[0] != own | STAT_ID[leaf]:
            problems.append(f"leaf {leaf}: its reference is not of its static")
        if not ref["flags"] & PERSISTENT or ref["flags"] & INITIALLY_DISABLED:
            problems.append(f"leaf {leaf}: reference flags 0x{ref['flags']:X} (persistent and enabled wanted)")
        if (6, GATE_CELL) not in ref["groups"] or (8, GATE_CELL) not in ref["groups"]:
            problems.append(f"leaf {leaf}: not among cell {GATE_CELL:08X}'s persistent references")
        values = struct.unpack("<6f", fields[b"DATA"])
        hinge = hinge_world(placement, leaves[leaf]["hinge"])
        if max(abs(u - v) for u, v in zip(values[:3], hinge)) > 1e-3:
            problems.append(f"leaf {leaf}: placed at {values[:3]}, its hinge is at {hinge}")
        if max(abs(u - v) for u, v in zip(values[3:], placement["rot"])) > 1e-5:
            problems.append(f"leaf {leaf}: rotation {values[3:]} != the gate's {placement['rot']}")
    span = math.dist(hinge_world(placement, leaves["a"]["hinge"])[:2], hinge_world(placement, leaves["b"]["hinge"])[:2])
    if not 1.0 < span < 6.0:
        problems.append(f"the hinges are {span:.3f} m apart (a walkway's width wanted)")
    old = recs[GATE_REF]
    if old["sig"] != "REFR" or not old["flags"] & INITIALLY_DISABLED:
        problems.append(f"the one-piece gate {GATE_REF:08X} is not overridden as Initially Disabled")
    if old["subs"] != placement["ref"]["subs"]:
        problems.append("the one-piece gate's override changes more than its flags")
    if (9, GATE_CELL) not in old["groups"]:
        problems.append("the one-piece gate's override is not among the cell's temporary references")
    if recs[GATE_CELL]["raw"] != placement["cell"]["raw"]:
        problems.append("the cell record is not FO4Port.esm's own, byte for byte")
    quest = recs[own | QUEST_ID]
    fields = dict(quest["subs"])
    if quest["sig"] != "QUST" or struct.unpack_from("<I", fields.get(b"DNAM", b"\0" * 4))[0] & 1 != 1:
        problems.append("the quest is not start-game-enabled")
    try:
        scripts = pc.decode_vmad_v6(fields.get(b"VMAD", b""))
    except Exception as ex:  # noqa: BLE001
        scripts = []
        problems.append(f"quest VMAD does not decode: {ex}")
    if [s.get("name") for s in scripts] != [SCRIPT]:
        problems.append(f"quest scripts {[s.get('name') for s in scripts]} != [{SCRIPT}]")
    else:
        props = {p["name"]: p.get("value") for p in scripts[0].get("properties", [])}
        for leaf, name in (("a", "LeafA"), ("b", "LeafB")):
            value = props.get(name)
            form = value.get("form") if isinstance(value, dict) else None
            if form != own | REF_ID[leaf]:
                problems.append(f"quest property {name} = {value!r}, wanted reference {own | REF_ID[leaf]:08X}")
    return problems


def find_tes4_masters(raw):
    size = struct.unpack_from("<I", raw, 4)[0]
    out, at, data = [], 0, raw[24:24 + size]
    while at + 6 <= len(data):
        n = struct.unpack_from("<H", data, at + 4)[0]
        if data[at:at + 4] == b"MAST":
            out.append(data[at + 6:at + 6 + n].rstrip(b"\0").decode("ascii"))
        at += 6 + n
    return out


# ---------------------------------------------------------------------------------------------- commands

def read_gate_model_from_archive(path):
    arc = ba2.Ba2(path)
    names = [e.name for e in arc.entries if e.name.lower().replace("/", "\\").endswith("\\" + GATE_MODEL_TAIL)]
    if len(names) != 1:
        raise ValueError(f"{path}: {len(names)} entries named ...{GATE_MODEL_TAIL} (1 wanted)")
    return names[0], arc.read(names[0])


def cmd_stage(a):
    out = os.path.abspath(a.out)
    if os.path.exists(out):
        sys.exit(f"refused: {out} exists")
    if os.path.normcase(out + os.sep).startswith(os.path.normcase(REPO + os.sep)):
        sys.exit("refused: the output folder is inside the repository (converted game data never goes into Git)")
    port_raw = open(a.port_esm, "rb").read()
    entry, model = read_gate_model_from_archive(a.port_archive)
    leaves = split_leaves(model)
    files = {}
    for leaf in LEAVES:
        files["Data/Meshes/" + MODEL_DIR.replace("\\", "/") + "/" + leaf_model_name(leaf)] = build_leaf_model(leaf, leaves[leaf])
    files[PLUGIN] = build_plugin(port_raw, leaves)
    if a.pex:
        files["Data/Scripts/" + SCRIPT + ".pex"] = open(a.pex, "rb").read()
    placement = gate_placement(port_raw)
    plan = {
        "plugin": PLUGIN, "masters": list(MASTERS), "script": SCRIPT,
        "sources": {os.path.basename(a.port_esm): sha256(port_raw), entry: sha256(model)},
        "gate": {"reference": f"{GATE_REF:08X}", "cell": f"{GATE_CELL:08X}", "position": list(placement["pos"]),
                 "rotation": list(placement["rot"])},
        "leaves": {leaf: {"hinge_model": list(leaves[leaf]["hinge"]),
                          "hinge_cell": list(hinge_world(placement, leaves[leaf]["hinge"])),
                          "shape": leaves[leaf]["shape"]["name"].decode("latin-1"),
                          "bodies": len(leaves[leaf]["bodies"])} for leaf in LEAVES},
        "files": {name: {"bytes": len(data), "sha256": sha256(data)} for name, data in sorted(files.items())},
        "install": "not installed; plugin after FO4Port.esm in Plugins.txt; models loose or in an archive of ours",
    }
    for name, data in files.items():
        path = os.path.join(out, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    with open(os.path.join(out, "plan.json"), "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=1)
    for name, info in plan["files"].items():
        print(f"staged {name} {info['bytes']} bytes sha256 {info['sha256']}")
    return run_check(out, port_raw, model)


def run_check(stage, port_raw, model=None, archive=None):
    if model is None:
        _entry, model = read_gate_model_from_archive(archive)
    leaves = split_leaves(model)
    problems = plugin_problems(open(os.path.join(stage, PLUGIN), "rb").read(), port_raw, leaves)
    for leaf in LEAVES:
        path = os.path.join(stage, "Data", "Meshes", *MODEL_DIR.split("\\"), leaf_model_name(leaf))
        if not os.path.isfile(path):
            problems.append(f"leaf {leaf}: model file missing")
        else:
            problems += leaf_model_problems(leaf, open(path, "rb").read(), leaves[leaf])
    for p in problems:
        print("FAIL  " + p)
    print("check " + ("FAIL" if problems else "pass"))
    return 1 if problems else 0


def cmd_check(a):
    return run_check(os.path.abspath(a.stage), open(a.port_esm, "rb").read(), archive=a.port_archive)


def one_piece_problems(port_raw):
    """What is wrong with the gate as FO4Port.esm alone ships it (the check that fails before this kit)."""
    placement = gate_placement(port_raw)
    return [f"the gate {GATE_REF:08X} is one static ({placement['model']}) with its leaves frozen: nothing can swing it"]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, func in (("stage", cmd_stage), ("check", cmd_check)):
        p = sub.add_parser(name)
        p.add_argument("--port-esm", default=os.path.join(DEFAULT_DATA, "FO4Port.esm"))
        p.add_argument("--port-archive", default=os.path.join(DEFAULT_DATA, "FO4Port - Main.ba2"))
        if name == "stage":
            p.add_argument("--out", required=True)
            p.add_argument("--pex", default=None)
        else:
            p.add_argument("--stage", required=True)
        p.set_defaults(func=func)
    a = ap.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
