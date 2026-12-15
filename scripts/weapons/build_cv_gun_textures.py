"""Build a non-shadowing Starfield v2 DX10 weapon texture BA2 from config.

Discovers missing .dds texture paths across target-only weapon NIFs -> .mat files:
  - Extracts, validates, and re-paths already-converted Starfield DX10 textures
    found under a configured legacy prefix in an existing texture BA2 (falling
    back to source conversion if any entry fails DX10 header/mip validation);
  - Converts all remaining missing .dds textures from source game .bgsm + texture
    BA2 archives via `fo4sf.pipeline` and `fo4sf.textures` (`_color` BC1/BC7 sRGB,
    `_normal` BC5_SNORM, `_rough` inverted gloss G -> BC4_UNORM, `_opacity`
    diffuse alpha -> BC4_UNORM);
  - Enforces hard STOP checks on archive size (> max_ba2_bytes, default 1 GiB)
    and on >= 1 shadowed installed, loose, or in-flight texture path;
  - Packs a Starfield v2 DX10 BA2 and verifies readback via `check_cv_gun_textures`.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))


def _ensure_user_site() -> None:
    """Allow isolated (`python -I`) invocations to import user-installed numpy."""
    try:
        import numpy  # noqa: F401
        return
    except ModuleNotFoundError:
        pass
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        ver = f"Python{sys.version_info.major}{sys.version_info.minor}"
        cand = os.path.join(appdata, "Python", ver, "site-packages")
        if os.path.isdir(cand) and cand not in sys.path:
            sys.path.append(cand)


_ensure_user_site()

if os.path.join(REPO, "src") not in sys.path:
    sys.path.insert(0, os.path.join(REPO, "src"))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from fo4sf import ba2 as ba2mod  # noqa: E402
from fo4sf import convert_material as cm  # noqa: E402
from fo4sf import pipeline, textures  # noqa: E402
from fo4sf.launcher.crashwatch import System  # noqa: E402
import check_cv_gun_textures as chk  # noqa: E402

MIN_FREE_DISK_BYTES = 10 * (1024 ** 3)  # 10 GiB hard floor


class BuildTexturesStopError(RuntimeError):
    """Raised when a hard STOP condition or safety guard triggers."""


def require_games_not_running() -> None:
    for exe in pipeline.GAME_EXECUTABLES:
        pids = System.pids(exe)
        if pids:
            raise BuildTexturesStopError(f"Refused to run while {exe} is running (pids={pids})")


def require_disk_floor(paths: Sequence[str], min_free_bytes: int = MIN_FREE_DISK_BYTES) -> None:
    checked_roots = set()
    for p in paths:
        if not p:
            continue
        drive = os.path.splitdrive(os.path.abspath(p))[0]
        root = (drive + os.sep) if drive else os.path.abspath(p)
        key = os.path.normcase(root)
        if key in checked_roots or not os.path.exists(root):
            continue
        checked_roots.add(key)
        free_b = shutil.disk_usage(root).free
        if free_b < min_free_bytes:
            raise BuildTexturesStopError(
                f"STOP: free disk space on {root} is {free_b / (1024 ** 3):.3f} GiB "
                f"(< {min_free_bytes / (1024 ** 3):.1f} GiB floor)"
            )


def _run_texconv_cp437_safe(
    texconv_exe: str,
    src: str,
    out_dir: str,
    fmt: str,
    extra: Sequence[str] = (),
) -> None:
    mips = () if "-m" in extra else ("-m", "0")
    proc = subprocess.run(
        [texconv_exe, "-nologo", "-y", *mips, "-dx10", "-f", fmt, *extra, "-o", out_dir, src],
        capture_output=True,
        check=False,
    )
    out_txt = proc.stdout.decode("cp437", errors="replace")
    err_txt = proc.stderr.decode("cp437", errors="replace")
    if proc.returncode != 0 or "FAILED" in out_txt:
        raise textures.DdsError(
            f"texconv failed for {src}: {out_txt.strip()[-300:]} {err_txt.strip()[-200:]}"
        )


def _derive_bgsm_spec_from_mat_rel(mat_rel: str, prefix: str) -> Tuple[str, bool, float]:
    """Map `materials/<prefix>/<stem>.mat` -> (`materials/<bgsm_stem>.bgsm`, is_decal, opacity_scale)."""
    norm_m = chk.norm_rel(mat_rel)
    expect_head = f"materials/{prefix.strip('/').lower()}/"
    if not norm_m.startswith(expect_head) or not norm_m.endswith(".mat"):
        raise BuildTexturesStopError(f"Cannot map non-{expect_head}*.mat path to BGSM: {mat_rel}")
    stem = norm_m[len(expect_head) : -4]
    if stem.startswith("decals/"):
        return f"materials/{stem[len('decals/'):]}.bgsm", True, 1.0
    if stem.startswith("vadecals/"):
        parts = stem.split("/", 2)
        if len(parts) == 3 and parts[1].startswith("a") and parts[1][1:].isdigit():
            scale = max(1, min(255, int(parts[1][1:]))) / 255.0
            return f"materials/{parts[2]}.bgsm", True, scale
    return f"materials/{stem}.bgsm", False, 1.0


def _locate_source_tex_in_archives(
    tex_archives: Sequence[ba2mod.Ba2],
    rel_tex: str,
) -> Tuple[str, str]:
    """Return `(archive_basename, stored_entry_name)` for a source `.dds` path."""
    norm_t = chk.norm_rel(rel_tex)
    if not norm_t.startswith("textures/"):
        norm_t = "textures/" + norm_t
    for arc in tex_archives:
        idx = arc.find(norm_t)
        if idx is not None:
            return os.path.basename(arc.path), arc.names[idx]
    return "unknown", norm_t


def _provenance_for_converted_dds(
    dds_rel: str,
    bgsm: cm.Bgsm,
    tex_archives: Sequence[ba2mod.Ba2],
    dxgi_code: int,
) -> Tuple[str, str, str]:
    """Determine `(source_archive, source_entry, conversion_method)` for a converted DDS."""
    low = dds_rel.lower()
    if low.endswith("_color.dds"):
        arc_nm, ent_nm = _locate_source_tex_in_archives(tex_archives, bgsm.diffuse)
        if bgsm.palette_color and bgsm.greyscale:
            p_arc, p_ent = _locate_source_tex_in_archives(tex_archives, bgsm.greyscale)
            method = (
                "fo4_diffuse_palette_to_bc7_srgb"
                if dxgi_code == 99
                else "fo4_diffuse_palette_to_bc1_srgb"
            )
            return f"{arc_nm}+{p_arc}", f"{ent_nm}+{p_ent}", method
        method = "fo4_diffuse_to_bc7_srgb" if dxgi_code == 99 else "fo4_diffuse_to_bc1_srgb"
        return arc_nm, ent_nm, method
    if low.endswith("_opacity.dds"):
        arc_nm, ent_nm = _locate_source_tex_in_archives(tex_archives, bgsm.diffuse)
        return arc_nm, ent_nm, "fo4_diffuse_alpha_to_bc4_unorm"
    if low.endswith("_normal.dds"):
        if bgsm.normal:
            arc_nm, ent_nm = _locate_source_tex_in_archives(tex_archives, bgsm.normal)
            return arc_nm, ent_nm, "fo4_normal_to_bc5_snorm"
        return "synthetic", "flat_normal", "synthetic_flat_normal_bc5_snorm"
    if low.endswith("_rough.dds"):
        if bgsm.smooth_spec:
            arc_nm, ent_nm = _locate_source_tex_in_archives(tex_archives, bgsm.smooth_spec)
            return arc_nm, ent_nm, "fo4_spec_gloss_inv_g_to_bc4_unorm"
        return "synthetic", "uniform_rough_190", "synthetic_uniform_rough_bc4_unorm"
    return "unknown", dds_rel, "converted_dds"


def write_provenance_tsv(
    tsv_path: str,
    rows: Sequence[Dict[str, Any]],
    *,
    private_notice: Optional[str] = None,
) -> None:
    pipeline.refuse_unsafe_output_dir(tsv_path, "--provenance-tsv")
    os.makedirs(os.path.dirname(os.path.abspath(tsv_path)), exist_ok=True)
    cols = (
        "target_path",
        "source_archive",
        "source_entry",
        "conversion_method",
        "dxgi_format",
        "dimensions",
        "mips",
        "dds_bytes",
        "sha256",
    )
    lines: List[str] = []
    if private_notice and str(private_notice).strip():
        lines.append(f"# {str(private_notice).strip()}")
    lines.append("\t".join(cols))
    for r in sorted(rows, key=lambda x: str(x["target_path"])):
        lines.append("\t".join(str(r[c]) for c in cols))
    with open(tsv_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def build_from_config(
    cfg: Mapping[str, Any],
    *,
    texconv_fn: Optional[Callable[..., None]] = None,
    check_processes: bool = True,
    check_disk_floor: bool = True,
) -> Dict[str, Any]:
    """Convert/re-path all missing target weapon textures, enforce STOP rules, and pack DX10 BA2."""
    if check_processes:
        require_games_not_running()

    sf_data = os.path.abspath(str(cfg["starfield_data_dir"]))
    fo4_data = os.path.abspath(str(cfg["fallout4_data_dir"]))
    out_ba2 = os.path.abspath(str(cfg["output_ba2"]))
    scratch_root = os.path.abspath(str(cfg["scratch_dir"]))
    max_bytes = int(cfg.get("max_ba2_bytes", chk.DEFAULT_MAX_BA2_BYTES))
    mat_prefix = str(cfg.get("material_target_prefix", "fo4sf")).strip("/").lower()

    pipeline.refuse_unsafe_output_dir(out_ba2, "--output-ba2")
    pipeline.refuse_unsafe_output_dir(scratch_root, "--scratch-dir")
    if check_disk_floor:
        require_disk_floor([out_ba2, scratch_root])

    weapon_nifs = chk.discover_target_weapon_nifs(cfg)
    _nif_to_mats, mat_to_dds, dds_to_nifs = chk.trace_weapon_texture_chain(cfg, weapon_nifs)
    baseline_index = chk.collect_baseline_texture_index(cfg, exclude_ba2_path=out_ba2)

    all_required_dds = sorted(dds_to_nifs.keys())
    if "force_target_dds_paths" in cfg:
        target_dds = sorted(chk.norm_rel(str(p)) for p in cfg["force_target_dds_paths"])
    else:
        target_dds = sorted(d for d in all_required_dds if d not in baseline_index)

    # Hard STOP #1: zero shadowed installed / loose / in-flight textures!
    shadowed = sorted(d for d in target_dds if d in baseline_index)
    if shadowed:
        sample = {d: baseline_index[d] for d in shadowed[:5]}
        raise BuildTexturesStopError(
            f"STOP: {len(shadowed)} target texture(s) already exist in installed/loose/in-flight baseline: {sample}"
        )

    exp_total = cfg.get("expected_missing_total")
    if exp_total is not None and len(target_dds) != int(exp_total):
        raise BuildTexturesStopError(
            f"Discovered {len(target_dds)} missing .dds path(s), expected {int(exp_total)}"
        )

    dds_to_mats: Dict[str, List[str]] = {}
    for mat_rel, dlist in mat_to_dds.items():
        for drel in dlist:
            dds_to_mats.setdefault(drel, []).append(mat_rel)

    repath_ba2_cfg = cfg.get("repath_source_ba2")
    repath_from = chk.norm_rel(str(cfg.get("repath_from_prefix", "")))
    if repath_from and not repath_from.endswith("/"):
        repath_from += "/"
    repath_to = chk.norm_rel(str(cfg.get("repath_to_prefix", "")))
    if repath_to and not repath_to.endswith("/"):
        repath_to += "/"

    repath_arc: Optional[ba2mod.Ba2] = None
    if repath_ba2_cfg:
        repath_ba2_path = chk.resolve_plugin_path(sf_data, str(repath_ba2_cfg))
        repath_arc = ba2mod.Ba2(repath_ba2_path)

    packed_dds: Dict[str, bytes] = {}
    provenance_rows: List[Dict[str, Any]] = []
    need_fo4_conversion: List[str] = []
    repathed_count = 0
    repath_fallback_count = 0

    for dds_rel in target_dds:
        got_repath = False
        if repath_arc is not None and repath_to and repath_from and dds_rel.startswith(repath_to):
            cand_rel = repath_from + dds_rel[len(repath_to) :]
            idx = repath_arc.find(cand_rel)
            if idx is not None:
                try:
                    raw_dds = repath_arc.read(idx)
                    meta = chk.parse_and_validate_dx10_dds(
                        raw_dds,
                        label=f"{os.path.basename(repath_arc.path)}::{cand_rel}",
                    )
                    packed_dds[dds_rel] = raw_dds
                    provenance_rows.append(
                        {
                            "target_path": dds_rel,
                            "source_archive": os.path.basename(repath_arc.path),
                            "source_entry": repath_arc.names[idx],
                            "conversion_method": "repath_dx10_from_installed_ba2",
                            "dxgi_format": meta["dxgi_name"],
                            "dimensions": f"{meta['width']}x{meta['height']}",
                            "mips": meta["mips"],
                            "dds_bytes": meta["total_bytes"],
                            "sha256": hashlib.sha256(raw_dds).hexdigest().upper(),
                        }
                    )
                    repathed_count += 1
                    got_repath = True
                except Exception:  # noqa: BLE001
                    repath_fallback_count += 1
        if not got_repath:
            need_fo4_conversion.append(dds_rel)

    converted_count = 0
    os.makedirs(scratch_root, exist_ok=True)
    work_sub = tempfile.mkdtemp(dir=scratch_root, prefix="cv_tex_build_")
    orig_texconv = textures.texconv
    orig_tempdir = tempfile.tempdir
    textures.texconv = texconv_fn or _run_texconv_cp437_safe
    tempfile.tempdir = work_sub
    try:
        if need_fo4_conversion:
            cr_zip = str(cfg.get("content_resources_zip", ""))
            tc_exe = str(cfg.get("texconv_exe", ""))
            if not cr_zip or not os.path.isfile(cr_zip):
                raise FileNotFoundError(f"Configured content_resources_zip not found: {cr_zip!r}")
            if texconv_fn is None and (not tc_exe or not os.path.isfile(tc_exe)):
                raise FileNotFoundError(f"Configured texconv_exe not found: {tc_exe!r}")

            conv_stage = os.path.join(work_sub, "conv_stage")
            os.makedirs(conv_stage, exist_ok=True)
            fo4_src = pipeline.Fo4Archives(fo4_data)
            conv = pipeline.Converter(
                fo4_src,
                conv_stage,
                tc_exe,
                cr_zip,
                prefix=mat_prefix,
            )

            converted_mats: Dict[str, cm.Bgsm] = {}
            for dds_rel in need_fo4_conversion:
                owning_mats = dds_to_mats.get(dds_rel, [])
                if not owning_mats:
                    raise BuildTexturesStopError(f"No owning .mat found for missing texture {dds_rel}")
                mat_rel = sorted(owning_mats)[0]
                if mat_rel not in converted_mats:
                    bgsm_path, is_decal, op_scale = _derive_bgsm_spec_from_mat_rel(mat_rel, mat_prefix)
                    raw_bgsm = fo4_src.material(bgsm_path)
                    if raw_bgsm is None:
                        raise FileNotFoundError(f"Source BGSM missing from archives: {bgsm_path} (for {mat_rel})")
                    parsed_bgsm = cm.parse_bgsm(raw_bgsm)
                    if is_decal:
                        out_mat = conv.decal_material(bgsm_path, opacity_scale=op_scale)
                    else:
                        out_mat = conv.material(bgsm_path)
                    if out_mat is None:
                        err_detail = conv.material_errors.get(bgsm_path, "unknown conversion error")
                        raise BuildTexturesStopError(f"Material conversion failed on {bgsm_path}: {err_detail}")

                    # If a non-decal alpha-blended material has no separate _opacity slot, upgrade _color to BC7_UNORM_SRGB
                    has_opacity_ref = any(x.endswith("_opacity.dds") for x in mat_to_dds.get(mat_rel, []))
                    if parsed_bgsm.alpha_blend and not is_decal and not has_opacity_ref:
                        color_candidates = [x for x in mat_to_dds.get(mat_rel, []) if x.endswith("_color.dds")]
                        for c_rel in color_candidates:
                            src_d = fo4_src.texture(parsed_bgsm.diffuse)
                            if src_d is not None:
                                bc7_tmp = os.path.join(work_sub, "bc7_tmp")
                                os.makedirs(bc7_tmp, exist_ok=True)
                                in_p = os.path.join(bc7_tmp, "c.dds")
                                with open(in_p, "wb") as dfh:
                                    dfh.write(src_d)
                                textures.texconv(tc_exe, in_p, bc7_tmp, "BC7_UNORM_SRGB", ("-srgbi",))
                                dst_p = os.path.join(conv_stage, *c_rel.split("/"))
                                with open(os.path.join(bc7_tmp, "c.dds"), "rb") as bfh:
                                    pipeline.write_staged(dst_p, bfh.read())

                    converted_mats[mat_rel] = parsed_bgsm

                staged_dds_path = os.path.join(conv_stage, *dds_rel.split("/"))
                if not os.path.isfile(staged_dds_path):
                    raise FileNotFoundError(
                        f"Expected converted DDS not produced at {staged_dds_path} (from {mat_rel})"
                    )
                with open(staged_dds_path, "rb") as sfh:
                    dds_bytes = sfh.read()
                meta = chk.parse_and_validate_dx10_dds(dds_bytes, label=dds_rel)
                bgsm_info = converted_mats[mat_rel]
                src_arc, src_ent, method = _provenance_for_converted_dds(
                    dds_rel, bgsm_info, fo4_src.textures, int(meta["dxgi"])
                )
                packed_dds[dds_rel] = dds_bytes
                provenance_rows.append(
                    {
                        "target_path": dds_rel,
                        "source_archive": src_arc,
                        "source_entry": src_ent,
                        "conversion_method": method,
                        "dxgi_format": meta["dxgi_name"],
                        "dimensions": f"{meta['width']}x{meta['height']}",
                        "mips": meta["mips"],
                        "dds_bytes": meta["total_bytes"],
                        "sha256": hashlib.sha256(dds_bytes).hexdigest().upper(),
                    }
                )
                converted_count += 1

        exp_repath = cfg.get("expected_repathed_count")
        if exp_repath is not None and repathed_count != int(exp_repath):
            raise BuildTexturesStopError(
                f"Re-pathed count {repathed_count} != expected_repathed_count {int(exp_repath)}"
            )
        exp_conv = cfg.get("expected_converted_count")
        if exp_conv is not None and converted_count != int(exp_conv):
            raise BuildTexturesStopError(
                f"Converted count {converted_count} != expected_converted_count {int(exp_conv)}"
            )

        # Pack into scratch BA2 first so an oversized archive is refused before touching output_ba2
        tmp_ba2 = os.path.join(work_sub, "staged_textures.ba2")
        pack_info = chk.pack_dx10_ba2_bytes(packed_dds, tmp_ba2, compress=True)
        if pack_info["bytes"] > max_bytes:
            raise BuildTexturesStopError(
                f"STOP: Packed BA2 size {pack_info['bytes']:,} B exceeds ceiling {max_bytes:,} B"
            )

        os.makedirs(os.path.dirname(out_ba2), exist_ok=True)
        shutil.copyfile(tmp_ba2, out_ba2)
    finally:
        textures.texconv = orig_texconv
        tempfile.tempdir = orig_tempdir
        shutil.rmtree(work_sub, ignore_errors=True)

    # Write provenance TSV if configured
    prov_tsv = cfg.get("provenance_tsv")
    if prov_tsv:
        write_provenance_tsv(
            str(prov_tsv),
            provenance_rows,
            private_notice=cfg.get("_private"),
        )

    # Full readback & gate verification
    rc, gate_rep = chk.evaluate_config(cfg, baseline_only=False)
    if rc != 0:
        raise BuildTexturesStopError(f"Post-build check_cv_gun_textures failed: {gate_rep['errors']}")

    return {
        "output_ba2": out_ba2,
        "bytes": pack_info["bytes"],
        "sha256": pack_info["sha256"],
        "entry_count": pack_info["entry_count"],
        "repathed_count": repathed_count,
        "repath_fallback_count": repath_fallback_count,
        "converted_count": converted_count,
        "dxgi_counts": gate_rep["ba2"]["dxgi_counts"],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build and verify plugin-scoped Starfield DX10 weapon texture BA2.")
    ap.add_argument("--config", required=True, help="Path to JSON configuration file")
    args = ap.parse_args(argv)

    cfg = chk.load_json_bom_safe(args.config)
    res = build_from_config(cfg)
    print(
        f"BUILT_BA2: {res['output_ba2']} "
        f"(entries={res['entry_count']}, repathed={res['repathed_count']}, "
        f"converted={res['converted_count']}, bytes={res['bytes']:,}, "
        f"sha256={res['sha256']}, dxgi={res['dxgi_counts']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
