"""Offline stager for the Phase 3 Port-First (D-RULE-11) Power Armor candidate.

Stages into --stage-dir (never touches the Starfield game folder or Plugins.txt):
  - FO4SFPowerArmorPort.esm            (ADD-ONLY, 0 Starfield overrides)
  - FO4SFPowerArmorDFOBPatch.esm       (EXACT 4 DFOB overrides; BLOCKED ON OWNER YES)
  - FO4SFPowerArmorPort - Main.ba2     (PEX + PowerArmorHUDMenu.swf + NIF + .mesh + .mat)
  - FO4SFPowerArmorPort - Textures.ba2 (DX10 DDS textures)
  - FO4SFPAHud.ini                     (HUD hand-off contract)
  - install-pa.ps1                     (bridge-safe, 26 GiB floor, explicit -IncludeDfobOverride gate)
  - restore-pa.ps1                     (move-only rollback, zero deletes)
  - Plugins.txt.order.txt
  - README.md
  - SHA256.txt

Hard-links converted PA assets from --reuse-assets-dir and --parig-assets-dir (0 extra bytes).

fix2 (14 Dec 2026): the main archive also carries the armor race's weapon animation table
(meshes\\animtextdata\\generatedsubgraphdata\\fo4sf_parace.txt), made at pack time from the game's own
"Starfield - Animations.ba2" (--animations-ba2) or from a file (--race-table). --race-subgraphs table (default)
refuses to pack without it; --race-subgraphs template (plugin built with the template race) refuses to pack with it.
"main-archive" rebuilds only the main archive from an extracted pack root and freshly compiled scripts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
from typing import Dict, List, Set

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "src"))

from fo4sf.powerarmor import port_spec  # noqa: E402
from fo4sf.powerarmor import race_subgraphs  # noqa: E402

def _code_header(text_hdr: str) -> str:
    return (f"# {text_hdr}\n") if text_hdr else ""


def _text_header(text_hdr: str) -> str:
    return (f"{text_hdr}\n") if text_hdr else ""

REUSED_PA_NIFS = (
    "meshes/fo4sf/powerarmor/powerarmorfurniture.nif",
    "meshes/fo4sf/powerarmor/fusioncore.nif",
    "meshes/fo4sf/powerarmor/frame.nif",
    "meshes/fo4sf/powerarmor/frame_exo.nif",
    "meshes/fo4sf/powerarmor/t45_body.nif",
    "meshes/fo4sf/powerarmor/t45_helmet.nif",
    "meshes/fo4sf/powerarmor/t45_larm.nif",
    "meshes/fo4sf/powerarmor/t45_rarm.nif",
    "meshes/fo4sf/powerarmor/t45_lleg.nif",
    "meshes/fo4sf/powerarmor/t45_rleg.nif",
)

PARIG_NIF = "meshes/fo4sf/powerarmor/parig02.nif"

_NIF_STR_RE = re.compile(rb"(?:geometries|materials|meshes)[\\/][A-Za-z0-9_./\\-]+\.(?:mesh|mat|nif)", re.I)
_GEO_HASH_RE = re.compile(rb"[0-9a-f]{20}[\\/][0-9a-f]{20}", re.I)


def sha256_file(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def link_or_copy(src: pathlib.Path, dst: pathlib.Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        if sha256_file(src) == sha256_file(dst):
            return "existing"
        raise FileExistsError(f"Refusing to overwrite differing file {dst} (move-only policy)")
    try:
        os.link(src, dst)
        return "hardlink"
    except OSError:
        shutil.copyfile(src, dst)
        return "copy"


def collect_nif_closure(root: pathlib.Path, nif_rel: str) -> Set[str]:
    found: Set[str] = {nif_rel.replace("\\", "/").lower()}
    nif_path = root / nif_rel
    if not nif_path.is_file():
        raise FileNotFoundError(f"Missing NIF {nif_path}")
    raw = nif_path.read_bytes()
    mats: Set[str] = set()
    for m in _NIF_STR_RE.finditer(raw):
        dep = m.group(0).decode("latin1").replace("\\", "/").lower()
        if dep.endswith(".mat"):
            if "fo4sf/" not in dep:
                continue  # Starfield base material lives in Starfield - Materials.ba2
            found.add(dep)
            mats.add(dep)
        elif dep.endswith(".mesh"):
            found.add(dep)
    for m in _GEO_HASH_RE.finditer(raw):
        gh = "geometries/" + m.group(0).decode("latin1").replace("\\", "/").lower() + ".mesh"
        if (root / gh).is_file():
            found.add(gh)
    for mat_rel in sorted(mats):
        mp = root / mat_rel
        if not mp.is_file():
            raise FileNotFoundError(f"Missing material {mp} referenced by {nif_rel}")
        txt = mp.read_text(encoding="utf-8-sig")
        for dds in re.findall(r"(?:Data\\\\)?Textures\\\\[^\"']+\.dds", txt, re.I):
            norm = dds.replace("\\\\", "/").lower()
            if norm.startswith("data/"):
                norm = norm[5:]
            if "fo4sf/" in norm:
                found.add(norm)
    return found


# ---------------------------------------------------------------------------------------------------------------
# The armor race's weapon animation table (fix2, 14 Dec 2026).
# fix1 put "fo4sf_parace.txt" into the archive by hand; a rebuild through this packer lost it, and with it every
# gun's animation set in the suit. The packer now owns it: in mode "table" the archive is refused without it, in
# mode "template" (the race reads HumanRace's sets through its template race) the archive is refused with it.
# The table is Starfield's own data: it is read from the owner's game files at pack time and never kept in Git.
# ---------------------------------------------------------------------------------------------------------------

def read_race_table(mode: str, animations_ba2: str = "", race_table: str = "") -> "bytes | None":
    """The table to pack for this mode, checked, or None. Raises ValueError with the reason when it must refuse."""
    if animations_ba2 and race_table:
        raise ValueError("give one of --animations-ba2 / --race-table, not both")
    source = None
    if race_table:
        source = pathlib.Path(race_table).read_bytes()
    elif animations_ba2:
        from fo4sf.ba2 import Ba2
        source = Ba2(str(animations_ba2)).read(race_subgraphs.archive_path(race_subgraphs.SOURCE_RACE_EDID))
    return race_subgraphs.table_for_pack(mode, source)


def place_race_table(pack_root: pathlib.Path, table: "bytes | None") -> "pathlib.Path | None":
    """Write the table into the pack root under the name the game looks for. Refuses to replace a different one.
    With table None it checks that no table lies in the pack root (a 'template' build must not ship one)."""
    rel = race_subgraphs.archive_entry()
    present = [p for p in pack_root.rglob("*") if p.is_file()
               and p.relative_to(pack_root).as_posix().lower() == rel]
    if table is None:
        if present:
            raise FileExistsError(f"mode=template but the pack root holds {present[0]}")
        return None
    if present:
        if present[0].read_bytes() != table:
            raise FileExistsError(f"Refusing to overwrite differing table {present[0]}")
        return present[0]
    # Reuse the pack root's own spelling of each folder (Archive2 packs what is on disk).
    cur = pack_root
    parts = rel.split("/")
    for part in parts[:-1]:
        have = [d.name for d in cur.iterdir() if d.is_dir() and d.name.lower() == part] if cur.is_dir() else []
        cur = cur / (have[0] if have else part)
        cur.mkdir(parents=True, exist_ok=True)
    dst = cur / parts[-1]
    dst.write_bytes(table)
    return dst


def archive_names(ba2_path: pathlib.Path) -> List[str]:
    """Entry names of a packed archive, read back from the file (lower case, forward slashes)."""
    from fo4sf.ba2 import Ba2
    return sorted(n.replace("\\", "/").lower() for n in Ba2(str(ba2_path)).names)


def pack_root_entries(pack_root: pathlib.Path) -> List[str]:
    """Archive entry names (lower case, forward slashes) of every file under the pack root."""
    return sorted(p.relative_to(pack_root).as_posix().lower() for p in pack_root.rglob("*") if p.is_file())


def build_ba2(archive2_exe: pathlib.Path, root_dir: pathlib.Path, folders: List[str], out_ba2: pathlib.Path, fmt: str) -> None:
    out_ba2.parent.mkdir(parents=True, exist_ok=True)
    # Write directly to fresh path (caller uses a clean stage dir or temp file on D:)
    cmd = [
        str(archive2_exe),
        ",".join(folders),
        f"-create={out_ba2}",
        f"-root={root_dir}",
        f"-format={fmt}",
        "-compression=None",
    ]
    r = subprocess.run(cmd, cwd=str(root_dir), capture_output=True, text=True)
    if r.returncode != 0 or not out_ba2.is_file():
        raise RuntimeError(f"Archive2 failed ({r.returncode}): {r.stdout}\n{r.stderr}")
    with open(out_ba2, "rb") as f:
        if f.read(4) != b"BTDX":
            raise RuntimeError(f"Invalid BA2 magic in {out_ba2}")


def render_install_ps1(
    stage_dir: pathlib.Path,
    hashes: Dict[str, str],
    work_dir: pathlib.Path,
    private_header_text: str = "",
) -> str:
    hdr = _code_header(private_header_text)
    return f"""{hdr}# Bridge-safe manual installer for Phase 3 Port-First Power Armor (check.md A1, A2, A3).
# Works while FO4SFBridge.esm is held off (NEVER calls exp_install.py or plugin_toggle.py on).
# Defaults to ADD-ONLY FO4SFPowerArmorPort.esm (0 Starfield overrides, D-RULE-12 change 3 compliant).
# Companion 4-DFOB override patch FO4SFPowerArmorDFOBPatch.esm is BLOCKED ON OWNER YES (D-RULE-12 change 3)
# and is ONLY installed when BOTH -IncludeDfobOverride AND -OwnerYesDfob are passed explicitly.
# Deletes nothing. Undo with restore-pa.ps1 (move-only).
param(
    [switch]$WhatIf,
    [switch]$IncludeDfobOverride,
    [switch]$OwnerYesDfob,
    [string]$GameDir = 'D:\\SteamLibrary\\steamapps\\common\\Starfield',
    [string]$Baseline = 'D:\\FO4SF-Owner-Tests\\review-20261128\\baseline\\installed-2i-r3-baseline.json',
    [string]$BaselineTool = 'D:\\FO4SF-Owner-Tests\\tools\\baseline.ps1',
    [string]$Py = (Join-Path $env:LOCALAPPDATA 'Python\\pythoncore-3.14-64\\python.exe')
)
$ErrorActionPreference = 'Stop'

$stage = '{stage_dir}'
$work = '{work_dir}'
$data = Join-Path $GameDir 'Data'
$pt = Join-Path $env:LOCALAPPDATA 'Starfield\\Plugins.txt'
$ptBak = Join-Path $work 'Plugins.txt.before-pa-port'
$stopDir = Join-Path $env:USERPROFILE 'Desktop\\codehell'
$minFreeGiB = 26.0

$esmPort = '{port_spec.PORT_PLUGIN}'
$esmDfob = '{port_spec.DFOB_PLUGIN}'
$ba2Main = '{port_spec.PORT_MAIN_BA2}'
$ba2Tex  = '{port_spec.PORT_TEX_BA2}'

$files = @(
    @{{ name = $esmPort; sha = '{hashes[port_spec.PORT_PLUGIN].upper()}' }},
    @{{ name = $ba2Main; sha = '{hashes[port_spec.PORT_MAIN_BA2].upper()}' }},
    @{{ name = $ba2Tex;  sha = '{hashes[port_spec.PORT_TEX_BA2].upper()}' }}
)
$pluginsToAppend = @('*' + $esmPort)

if ($IncludeDfobOverride) {{
    if (-not $OwnerYesDfob) {{
        'REFUSED: FO4SFPowerArmorDFOBPatch.esm (4 DFOB overrides: 0005C254, 0022BC97, 00140C44, 0015503E) is BLOCKED ON OWNER YES (D-RULE-12 change 3). Pass -IncludeDfobOverride -OwnerYesDfob ONLY after explicit owner approval.'
        exit 1
    }}
    $files += @{{ name = $esmDfob; sha = '{hashes[port_spec.DFOB_PLUGIN].upper()}' }}
    $pluginsToAppend += ('*' + $esmDfob)
}}

function Sha([string]$p) {{ return (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToUpperInvariant() }}
function Stamp {{ return (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ') }}
function ActiveList {{ return @(Get-Content -LiteralPath $pt | Where-Object {{ $_ -match '^\\*' }} | ForEach-Object {{ $_.Substring(1).Trim() }}) }}
function StopControl {{
    $l = @((Join-Path $env:LOCALAPPDATA 'fo4-ai-team\\state\\testqueue.STOP'), (Join-Path $stopDir 'pc-test-inbox\\GAME.STOP'))
    if (Test-Path -LiteralPath $stopDir -PathType Container) {{
        $l += @(Get-ChildItem -LiteralPath $stopDir -File | Where-Object {{ $_.Name -match '^(STOP|GUARDIAN|OWNER-IDLE|RECOVERY)' }} | ForEach-Object {{ $_.FullName }})
    }}
    foreach ($s in $l) {{ if ($s -and (Test-Path -LiteralPath $s)) {{ return $s }} }}
    return $null
}}

"install-pa.ps1$(if ($WhatIf) {{ ' -WhatIf (dry-run, nothing changed)' }})$(if ($IncludeDfobOverride) {{ ' [WITH 4-DFOB PATCH - OWNER YES CONFIRMED]' }} else {{ ' [ADD-ONLY MODE - 0 OVERRIDES]' }})"

# 1. Process, STOP control, and 26 GiB disk floor checks
if (Get-Process Starfield, sfse_loader, CreationKit, Archive2 -ErrorAction SilentlyContinue) {{ 'REFUSED: Starfield or a modding tool is running'; exit 3 }}
$stop = StopControl
if ($stop) {{ "REFUSED: STOP control present: $stop"; exit 1 }}
foreach ($drv in @('C', 'D')) {{
    $freeGiB = [math]::Round((Get-PSDrive $drv).Free / 1GB, 2)
    if ($freeGiB -lt $minFreeGiB) {{ "REFUSED: Drive ${{drv}}: has ${{freeGiB}} GiB free (< ${{minFreeGiB}} GiB floor)"; exit 1 }}
    "disk floor ok: ${{drv}}: ${{freeGiB}} GiB free (>= ${{minFreeGiB}} GiB)"
}}

# 2. Verify staged file hashes
foreach ($f in $files) {{
    $p = Join-Path $stage $f.name
    if (-not (Test-Path -LiteralPath $p -PathType Leaf)) {{ "REFUSED: missing staged file $p"; exit 1 }}
    $h = Sha $p
    if ($h -ne $f.sha) {{ "REFUSED: $p sha256 $h != expected $($f.sha)"; exit 1 }}
    "stage file ok: $($f.name) sha256 $h"
}}

if (-not (Test-Path -LiteralPath $pt -PathType Leaf)) {{ "REFUSED: $pt not found"; exit 1 }}
$before = ActiveList
"Plugins.txt ok: $($before.Count) active plugins, last=$($before[$before.Count - 1])"

if ($WhatIf) {{
    'WHATIF: bridge hold on FO4SFBridge.esm stays untouched (neither exp_install.py nor plugin_toggle.py is called)'
    foreach ($f in $files) {{ "WHATIF: would copy $(Join-Path $stage $f.name) -> $(Join-Path $data $f.name)" }}
    "WHATIF: would back up $pt -> $ptBak and append [$($pluginsToAppend -join ', ')] LAST"
    'WHATIF DONE'
    exit 0
}}

foreach ($f in $files) {{
    if (Test-Path -LiteralPath (Join-Path $data $f.name)) {{ "REFUSED: Data already holds $($f.name) (run restore-pa.ps1 first)"; exit 1 }}
}}
if (Test-Path -LiteralPath $ptBak) {{ "REFUSED: $ptBak already exists (run restore-pa.ps1 first)"; exit 1 }}

$blOut = @(& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $BaselineTool -Do check -Baseline $Baseline -Py $Py 2>&1 | ForEach-Object {{ "$_" }})
$blOut | Select-Object -Last 2
if (-not ($blOut | Where-Object {{ $_ -match '^RESULT: PASS' }})) {{ 'REFUSED: pre-install baseline check did not print RESULT: PASS'; exit 1 }}

New-Item -ItemType Directory -Force $work | Out-Null
$bytes = [IO.File]::ReadAllBytes($pt)
[IO.File]::WriteAllBytes($ptBak, $bytes)
$shaPtBefore = Sha $pt
if ((Sha $ptBak) -ne $shaPtBefore) {{ 'FAILED: Plugins.txt byte backup mismatch'; exit 2 }}

foreach ($f in $files) {{
    $dst = Join-Path $data $f.name
    Copy-Item -LiteralPath (Join-Path $stage $f.name) -Destination $dst
    if ((Sha $dst) -ne $f.sha) {{ "FAILED: $dst hash mismatch after copy (run restore-pa.ps1)"; exit 2 }}
    "copied: $dst"
}}

$text = [Text.Encoding]::ASCII.GetString($bytes)
$eol = if ($text.Contains("`r`n")) {{ "`r`n" }} else {{ "`n" }}
$endsEol = ($bytes.Length -gt 0 -and $bytes[$bytes.Length - 1] -eq 10)
$add = if ($endsEol) {{ '' }} else {{ $eol }}
$add += ($pluginsToAppend -join $eol)
if ($endsEol) {{ $add += $eol }}
$ab = [Text.Encoding]::ASCII.GetBytes($add)
$nb = New-Object byte[] ($bytes.Length + $ab.Length)
[Array]::Copy($bytes, 0, $nb, 0, $bytes.Length)
[Array]::Copy($ab, 0, $nb, $bytes.Length, $ab.Length)
[IO.File]::WriteAllBytes($pt, $nb)

$rec = [ordered]@{{
    kind = 'pa-port-phase3'; stamp = (Stamp); include_dfob = [bool]$IncludeDfobOverride
    files = $files; plugins_appended = $pluginsToAppend; plugins_txt_sha256_before = $shaPtBefore
    plugins_txt_sha256_after = (Sha $pt); byte_copy = $ptBak; baseline = $Baseline
}}
[IO.File]::WriteAllText((Join-Path $work 'install-pa.json'), ($rec | ConvertTo-Json -Depth 4))
'INSTALLED: Phase 3 Power Armor Port staged files copied and appended LAST to Plugins.txt.'
exit 0
"""


def render_restore_ps1(
    work_dir: pathlib.Path,
    removed_root: pathlib.Path,
    private_header_text: str = "",
) -> str:
    hdr = _code_header(private_header_text)
    return f"""{hdr}# Move-only rollback for Phase 3 Port-First Power Armor (check.md A3).
# ZERO deletes anywhere: moves every installed PA port file to {removed_root}\\<stamp>\\,
# writes Plugins.txt back byte-for-byte from backup, and verifies baseline check prints RESULT: PASS.
param(
    [switch]$WhatIf,
    [string]$GameDir = 'D:\\SteamLibrary\\steamapps\\common\\Starfield',
    [string]$Baseline = 'D:\\FO4SF-Owner-Tests\\review-20261128\\baseline\\installed-2i-r3-baseline.json',
    [string]$BaselineTool = 'D:\\FO4SF-Owner-Tests\\tools\\baseline.ps1',
    [string]$Py = (Join-Path $env:LOCALAPPDATA 'Python\\pythoncore-3.14-64\\python.exe')
)
$ErrorActionPreference = 'Stop'

$work = '{work_dir}'
$removedRoot = '{removed_root}'
$data = Join-Path $GameDir 'Data'
$pt = Join-Path $env:LOCALAPPDATA 'Starfield\\Plugins.txt'
$ptBak = Join-Path $work 'Plugins.txt.before-pa-port'
$stopDir = Join-Path $env:USERPROFILE 'Desktop\\codehell'

$names = @(
    '{port_spec.PORT_PLUGIN}',
    '{port_spec.DFOB_PLUGIN}',
    '{port_spec.PORT_MAIN_BA2}',
    '{port_spec.PORT_TEX_BA2}'
)

function Sha([string]$p) {{ return (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToUpperInvariant() }}
function Stamp {{ return (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ') }}
function StopControl {{
    $l = @((Join-Path $env:LOCALAPPDATA 'fo4-ai-team\\state\\testqueue.STOP'), (Join-Path $stopDir 'pc-test-inbox\\GAME.STOP'))
    if (Test-Path -LiteralPath $stopDir -PathType Container) {{
        $l += @(Get-ChildItem -LiteralPath $stopDir -File | Where-Object {{ $_.Name -match '^(STOP|GUARDIAN|OWNER-IDLE|RECOVERY)' }} | ForEach-Object {{ $_.FullName }})
    }}
    foreach ($s in $l) {{ if ($s -and (Test-Path -LiteralPath $s)) {{ return $s }} }}
    return $null
}}

"restore-pa.ps1$(if ($WhatIf) {{ ' -WhatIf (dry-run, nothing changed)' }})"
if (Get-Process Starfield, sfse_loader, CreationKit, Archive2 -ErrorAction SilentlyContinue) {{ 'REFUSED: Starfield or a tool is running'; exit 3 }}
$stop = StopControl
if ($stop) {{ "REFUSED: STOP control present: $stop"; exit 1 }}

$stamp = Stamp
$keep = Join-Path $removedRoot $stamp
$hasBak = Test-Path -LiteralPath $ptBak -PathType Leaf

if ($WhatIf) {{
    foreach ($n in $names) {{ "WHATIF: would Move-Item $(Join-Path $data $n) (if present) -> $(Join-Path $keep $n)" }}
    if ($hasBak) {{ "WHATIF: would restore $pt from $ptBak and Move-Item backup to .restored-$stamp" }}
    "WHATIF: would run $BaselineTool -Do check -Full -Baseline $Baseline (must print RESULT: PASS)"
    'WHATIF DONE'
    exit 0
}}

foreach ($n in $names) {{
    $src = Join-Path $data $n
    if (Test-Path -LiteralPath $src -PathType Leaf) {{
        New-Item -ItemType Directory -Force $keep | Out-Null
        $h = Sha $src
        $dst = Join-Path $keep $n
        Move-Item -LiteralPath $src -Destination $dst
        if (Test-Path -LiteralPath $src) {{ "FAILED: $src still present after Move-Item"; exit 2 }}
        "moved: $src -> $dst (sha256 $h)"
    }}
}}

if ($hasBak) {{
    [IO.File]::WriteAllBytes($pt, [IO.File]::ReadAllBytes($ptBak))
    if ((Sha $pt) -ne (Sha $ptBak)) {{ 'FAILED: Plugins.txt differs from backup after write'; exit 2 }}
    Move-Item -LiteralPath $ptBak -Destination ($ptBak + '.restored-' + $stamp)
    "restored Plugins.txt from byte backup (sha256 $(Sha $pt))"
}}

New-Item -ItemType Directory -Force $work | Out-Null
$o = @(& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $BaselineTool -Do check -Full -Baseline $Baseline -Py $Py 2>&1 | ForEach-Object {{ "$_" }})
[IO.File]::WriteAllLines((Join-Path $work ('baseline-after-restore-' + $stamp + '.txt')), [string[]]$o)
$o | Select-Object -Last 3
if (-not ($o | Where-Object {{ $_ -match '^RESULT: PASS' }})) {{ 'RESTORE INCOMPLETE: baseline check did not print RESULT: PASS'; exit 2 }}
'RESTORED: Move-only rollback complete and full baseline check printed RESULT: PASS.'
exit 0
"""


def stage_all(args: argparse.Namespace) -> int:
    build_dir = pathlib.Path(args.build_dir).resolve()
    stage_dir = pathlib.Path(args.stage_dir).resolve()
    reuse_dir = pathlib.Path(args.reuse_assets_dir).resolve()
    parig_dir = pathlib.Path(args.parig_assets_dir).resolve()
    archive2 = pathlib.Path(args.archive2).resolve()

    plugins_dir = build_dir / "plugins"
    scripts_dir = build_dir / "scripts"
    pack_root = build_dir / "pack_data"
    pack_root.mkdir(parents=True, exist_ok=True)
    stage_dir.mkdir(parents=True, exist_ok=True)

    # 1. Hard-link compiled .pex scripts
    link_counts = {"hardlink": 0, "copy": 0, "existing": 0}
    for rel_pex in port_spec.REQUIRED_PEX_FILES:
        src = scripts_dir / pathlib.Path(rel_pex).name
        if not src.is_file():
            raise FileNotFoundError(f"Missing compiled PEX: {src}")
        kind = link_or_copy(src, pack_root / rel_pex)
        link_counts[kind] += 1

    # 2. Hard-link extracted PowerArmorHUDMenu.swf
    swf_src = parig_dir / port_spec.REQUIRED_HUD_SWF
    if not swf_src.is_file():
        raise FileNotFoundError(f"Missing extracted HUD SWF: {swf_src}")
    link_counts[link_or_copy(swf_src, pack_root / port_spec.REQUIRED_HUD_SWF)] += 1

    # 3. Hard-link reused PA meshes + transitive closure (ZERO Minigun/5mm files!)
    reused_files: Set[str] = set()
    for nif_rel in REUSED_PA_NIFS:
        reused_files |= collect_nif_closure(reuse_dir, nif_rel)
    for rel in sorted(reused_files):
        src = reuse_dir / rel
        if not src.is_file():
            raise FileNotFoundError(f"Missing reused PA asset: {src}")
        link_counts[link_or_copy(src, pack_root / rel)] += 1

    # 4. Hard-link freshly converted PArig02.nif + transitive closure
    parig_files = collect_nif_closure(parig_dir, PARIG_NIF)
    for rel in sorted(parig_files):
        src = parig_dir / rel
        if not src.is_file():
            raise FileNotFoundError(f"Missing converted PArig02 asset: {src}")
        link_counts[link_or_copy(src, pack_root / rel)] += 1

    # 4b. The armor race's weapon animation table (mode "table"), or the check that none is packed ("template").
    mode = getattr(args, "race_subgraphs", race_subgraphs.MODE_TABLE)
    try:
        table = read_race_table(mode, getattr(args, "animations_ba2", "") or "", getattr(args, "race_table", "") or "")
    except ValueError as exc:
        print("REFUSED: " + str(exc))
        return 2
    placed = place_race_table(pack_root, table)
    problems = race_subgraphs.check_archive_names(pack_root_entries(pack_root), mode)
    if problems:
        print("REFUSED: " + "; ".join(problems))
        return 2
    print(f"race_subgraphs mode={mode} table={'none' if placed is None else placed} "
          f"bytes={0 if table is None else len(table)}")

    # 5. Stage both ESMs (hard-link from build/plugins)
    for esm_name in (port_spec.PORT_PLUGIN, port_spec.DFOB_PLUGIN):
        link_counts[link_or_copy(plugins_dir / esm_name, stage_dir / esm_name)] += 1

    # 6. Build Main.ba2 (General) & Textures.ba2 (DDS) directly into stage_dir
    main_folders = [d for d in ("Scripts", "Interface", "Meshes", "Geometries", "Materials") if (pack_root / d.lower()).is_dir() or (pack_root / d).is_dir()]
    # Use actual casing on disk
    actual_dirs = {p.name.lower(): p.name for p in pack_root.iterdir() if p.is_dir()}
    main_args = [actual_dirs[k] for k in ("scripts", "interface", "meshes", "geometries", "materials") if k in actual_dirs]
    tex_args = [actual_dirs["textures"]] if "textures" in actual_dirs else []
    if not tex_args:
        raise RuntimeError("No textures directory assembled for Textures.ba2")

    build_ba2(archive2, pack_root, main_args, stage_dir / port_spec.PORT_MAIN_BA2, "General")
    build_ba2(archive2, pack_root, tex_args, stage_dir / port_spec.PORT_TEX_BA2, "DDS")

    # 7. Stage HUD contract INI with optional private header
    priv_hdr = getattr(args, "private_header_text", "") or ""
    hud_src = HERE / "port" / "FO4SFPAHud.ini"
    hud_txt = hud_src.read_text(encoding="utf-8").replace("\r\n", "\n")
    (stage_dir / "FO4SFPAHud.ini").write_text(_code_header(priv_hdr) + hud_txt, encoding="utf-8", newline="\n")

    # 8. Compute hashes for the 4 game artifacts
    artifact_hashes = {
        name: sha256_file(stage_dir / name)
        for name in (port_spec.PORT_PLUGIN, port_spec.DFOB_PLUGIN, port_spec.PORT_MAIN_BA2, port_spec.PORT_TEX_BA2)
    }

    # 9. Render bridge-safe install-pa.ps1 & move-only restore-pa.ps1
    work_dir = pathlib.Path(args.install_work_dir)
    removed_root = pathlib.Path(args.removed_root)
    (stage_dir / "install-pa.ps1").write_text(
        render_install_ps1(stage_dir, artifact_hashes, work_dir, private_header_text=priv_hdr),
        encoding="utf-8",
        newline="\n",
    )
    (stage_dir / "restore-pa.ps1").write_text(
        render_restore_ps1(work_dir, removed_root, private_header_text=priv_hdr),
        encoding="utf-8",
        newline="\n",
    )

    # 10. Plugins.txt load-order reference
    order_lines = ([priv_hdr] if priv_hdr else []) + [
        "# Append LAST to %LOCALAPPDATA%\\Starfield\\Plugins.txt (MapMarkers remains 0x11; Bridge remains unticked).",
        "# Default ADD-ONLY mode (D-RULE-12 change 3 compliant, 0 Starfield overrides):",
        f"*{port_spec.PORT_PLUGIN}",
        "",
        "# Optional 4-DFOB Companion Patch — BLOCKED ON OWNER YES (D-RULE-12 change 3):",
        "# Append ONLY after explicit owner approval via install-pa.ps1 -IncludeDfobOverride -OwnerYesDfob:",
        f"# *{port_spec.DFOB_PLUGIN}",
        "",
    ]
    (stage_dir / "Plugins.txt.order.txt").write_text("\n".join(order_lines), encoding="utf-8", newline="\n")

    # 11. Stage README.md
    readme_lines = ([priv_hdr] if priv_hdr else []) + [
        "# Phase 3 Port-First Power Armor Stage Bundle (DO NOT INSTALL WITHOUT OWNER RELEASE)",
        "",
        "- **Main Add-Only Plugin (`0` overrides):** `FO4SFPowerArmorPort.esm` (D-RULE-12 change 3 compliant)",
        "- **Companion 4-DFOB Patch (`BLOCKED ON OWNER YES`):** `FO4SFPowerArmorDFOBPatch.esm` (overrides ONLY `0005C254`, `0022BC97`, `00140C44`, `0015503E`)",
        "- **Archives:** `FO4SFPowerArmorPort - Main.ba2` + `FO4SFPowerArmorPort - Textures.ba2`",
        "- **HUD Contract:** `FO4SFPAHud.ini` (paired with `Interface\\PowerArmorHUDMenu.swf` inside Main BA2)",
        "- **Install (bridge-safe, 26 GiB floor):** `powershell -NoProfile -ExecutionPolicy Bypass -File install-pa.ps1 -WhatIf`",
        "- **Rollback (move-only, 0 deletes):** `powershell -NoProfile -ExecutionPolicy Bypass -File restore-pa.ps1 -WhatIf`",
        "",
        "## Console Commands (ZERO M/N/V — check.md A4)",
        "",
        "```text",
        *port_spec.CANONICAL_CONSOLE_COMMANDS,
        "```",
        "",
    ]
    (stage_dir / "README.md").write_text("\n".join(readme_lines), encoding="utf-8", newline="\n")

    # 12. Write SHA256.txt for every file in stage_dir (except SHA256.txt itself)
    sha_lines = [priv_hdr] if priv_hdr else []
    for p in sorted(stage_dir.iterdir(), key=lambda x: x.name.lower()):
        if p.is_file() and p.name != "SHA256.txt":
            sha_lines.append(f"{sha256_file(p)}  {p.name}")
    (stage_dir / "SHA256.txt").write_text("\n".join(sha_lines) + "\n", encoding="utf-8", newline="\n")

    print(
        f"staged {stage_dir}: links={link_counts}, reused_files={len(reused_files)}, "
        f"parig_files={len(parig_files)}, artifacts={list(artifact_hashes.keys())}"
    )
    return 0


def _copy_tree_no_junctions(src_root: pathlib.Path, dst_root: pathlib.Path, skip: Set[str]) -> int:
    """Copy every file under src_root to dst_root (plain copies, never links), except entries named in skip
    (lower case, forward slashes). A folder that is a junction or link is not entered."""
    def is_link(path: str) -> bool:
        if os.path.islink(path):
            return True
        attrs = getattr(os.stat(path, follow_symlinks=False), "st_file_attributes", 0)
        return bool(attrs & 0x400)                       # Windows reparse point (junction)

    copied = 0
    for cur, dirs, files in os.walk(src_root):
        dirs[:] = [d for d in dirs if not is_link(os.path.join(cur, d))]
        for name in files:
            src = pathlib.Path(cur) / name
            rel = src.relative_to(src_root)
            if rel.as_posix().lower() in skip:
                continue
            dst = dst_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            copied += 1
    return copied


def assemble_main_pack(assets_root: pathlib.Path, pex_dir: pathlib.Path, pack_root: pathlib.Path,
                       mode: str, table: "bytes | None") -> Dict[str, object]:
    """Lay out the pack root of "FO4SFPowerArmorPort - Main.ba2" for a fix batch: the meshes, materials and the
    HUD file of an existing pack root, the three scripts as compiled now, and the race table as the mode says.
    The scripts and any old table of the assets root are never carried over."""
    if pack_root.exists() and any(pack_root.iterdir()):
        raise FileExistsError(f"pack root {pack_root} is not empty (never overwrite a pack)")
    pack_root.mkdir(parents=True, exist_ok=True)
    skip = set(port_spec.REQUIRED_PEX_FILES) | {race_subgraphs.archive_entry()}
    copied = _copy_tree_no_junctions(assets_root, pack_root, skip)
    # Reuse the assets root's spelling of the scripts folder when it had one.
    scripts_dirs = [d.name for d in assets_root.iterdir() if d.is_dir() and d.name.lower() == "scripts"]
    scripts_dir = pack_root / (scripts_dirs[0] if scripts_dirs else "scripts")
    for rel_pex in port_spec.REQUIRED_PEX_FILES:
        want = pathlib.Path(rel_pex).name
        hits = [p for p in pex_dir.iterdir() if p.is_file() and p.name.lower() == want]
        if len(hits) != 1:
            raise FileNotFoundError(f"Missing compiled PEX {want} in {pex_dir}")
        scripts_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(hits[0], scripts_dir / want)
    placed = place_race_table(pack_root, table)
    names = pack_root_entries(pack_root)
    problems = race_subgraphs.check_archive_names(names, mode)
    for rel in tuple(port_spec.REQUIRED_PEX_FILES) + (port_spec.REQUIRED_HUD_SWF,) + tuple(port_spec.EXPECTED_PA_NIFS):
        if rel.replace("\\", "/").lower() not in names:
            problems.append(f"pack root lacks {rel}")
    if any(n.startswith("textures/") for n in names):
        problems.append("pack root holds textures: they belong in the textures archive")
    return {"entries": names, "copied_assets": copied, "table": placed, "problems": problems}


def main_archive(args: argparse.Namespace) -> int:
    """Build only "FO4SFPowerArmorPort - Main.ba2" (a fix batch changes scripts and the table, never textures)."""
    mode = args.race_subgraphs
    try:
        table = read_race_table(mode, args.animations_ba2 or "", args.race_table or "")
    except ValueError as exc:
        print("REFUSED: " + str(exc))
        return 2
    pack_root = pathlib.Path(args.work_dir).resolve()
    out_dir = pathlib.Path(args.out_dir).resolve()
    out = out_dir / port_spec.PORT_MAIN_BA2
    if out.exists():
        print(f"REFUSED: {out} exists (never overwrite a staged archive)")
        return 2
    info = assemble_main_pack(pathlib.Path(args.assets_root).resolve(), pathlib.Path(args.pex_dir).resolve(),
                              pack_root, mode, table)
    if info["problems"]:
        print("REFUSED: " + "; ".join(info["problems"]))
        return 2
    actual_dirs = {p.name.lower(): p.name for p in pack_root.iterdir() if p.is_dir()}
    folders = [actual_dirs[k] for k in ("scripts", "interface", "meshes", "geometries", "materials") if k in actual_dirs]
    extra = sorted(set(actual_dirs) - {"scripts", "interface", "meshes", "geometries", "materials"})
    if extra:
        print("REFUSED: pack root holds folders this archive does not take: " + ", ".join(extra))
        return 2
    build_ba2(pathlib.Path(args.archive2).resolve(), pack_root, folders, out, "General")
    packed = archive_names(out)
    problems = race_subgraphs.check_archive_names(packed, mode)
    if packed != info["entries"]:
        problems.append(f"archive entries differ from the pack root ({len(packed)} against {len(info['entries'])})")
    if problems:
        print("FAILED after packing: " + "; ".join(problems))
        return 1
    print(f"packed {out} mode={mode} entries={len(packed)} table={'yes' if table is not None else 'no'} "
          f"bytes={out.stat().st_size} sha256={sha256_file(out).upper()}")
    return 0


def _add_race_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--race-subgraphs", choices=race_subgraphs.MODES, default=race_subgraphs.MODE_TABLE,
                   help="table: pack the armor race's weapon animation table (plugin built with --race-subgraphs own). "
                        "template: pack none (plugin built with --race-subgraphs template).")
    p.add_argument("--animations-ba2", default="", help="the game's 'Starfield - Animations.ba2' (source of the table)")
    p.add_argument("--race-table", default="", help="a table file made by make_pa_race_subgraphs.py")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    ma = sub.add_parser("main-archive", help=main_archive.__doc__)
    ma.add_argument("--assets-root", required=True, help="an extracted pack root of the present main archive")
    ma.add_argument("--pex-dir", required=True, help="folder with the three compiled scripts")
    ma.add_argument("--work-dir", required=True, help="new, empty pack root to assemble")
    ma.add_argument("--out-dir", required=True)
    ma.add_argument("--archive2", default=r"D:\SteamLibrary\steamapps\common\Starfield\Tools\Archive2\Archive2.exe")
    _add_race_args(ma)
    st = sub.add_parser("stage")
    _add_race_args(st)
    st.add_argument("--build-dir", required=True)
    st.add_argument("--stage-dir", required=True)
    st.add_argument("--reuse-assets-dir", required=True)
    st.add_argument("--parig-assets-dir", required=True)
    st.add_argument("--archive2", default=r"D:\SteamLibrary\steamapps\common\Starfield\Tools\Archive2\Archive2.exe")
    st.add_argument("--install-work-dir", required=True)
    st.add_argument("--removed-root", required=True)
    st.add_argument("--private-header-text", default="")
    a = ap.parse_args(argv)
    if a.cmd == "stage":
        return stage_all(a)
    if a.cmd == "main-archive":
        return main_archive(a)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
