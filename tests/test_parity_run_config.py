"""Synthetic unit tests for scripts/actone/parity_run.py --config, core-base refs, and zero-NVPP checks.

Uses purely synthetic temporary fixtures with zero game files or external assets.
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO_SRC = REPO_ROOT / "src"
if str(REPO_SRC) not in sys.path:
    sys.path.insert(0, str(REPO_SRC))

PARITY_RUN_PATH = REPO_ROOT / "scripts" / "actone" / "parity_run.py"


def _load_parity_run():
    spec = importlib.util.spec_from_file_location("parity_run", str(PARITY_RUN_PATH))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["parity_run"] = mod
    spec.loader.exec_module(mod)
    return mod


parity_run = _load_parity_run()


def _tmp_root() -> str:
    return os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()


class TestParityRunConfig(unittest.TestCase):
    def _write_cfg_json(self, root: Path, cfg: parity_run.RunConfig, *, relative: bool = False) -> Path:
        def fmt(p: Path | None) -> str:
            if p is None:
                return ""
            return os.path.relpath(p, root) if relative else str(p)

        cfg_doc = {
            "_comment": "synthetic test config",
            "source_esm": fmt(cfg.source_esm),
            "parity_dir": fmt(cfg.parity_dir),
            "actone_esm": fmt(cfg.actone_esm),
            "interiors_spec": fmt(cfg.interiors_spec),
            "core_esm": fmt(cfg.core_esm),
            "sf_data": fmt(cfg.sf_data_dir),
            "fix2_receipt": fmt(cfg.fix2_receipt),
            "main_ba2": fmt(cfg.main_ba2),
            "tex_ba2": fmt(cfg.tex_ba2),
            "id_maps": [fmt(p) for p in cfg.id_maps],
            "quest_json": fmt(cfg.port_quest_json),
            "pex": fmt(cfg.pex_path),
            "quest_edid": cfg.quest_edid,
            "gate_glob_edid": cfg.gate_glob_edid,
            "script_name": cfg.script_name,
            "sf_master": cfg.expected_sf_master,
            "core_master": cfg.expected_core_master or "",
        }
        cfg_path = root / "parity_config.json"
        cfg_path.write_text(json.dumps(cfg_doc, indent=2) + "\n", encoding="utf-8")
        return cfg_path

    def test_config_single_command_passes_absolute_and_relative(self) -> None:
        for use_rel in (False, True):
            with self.subTest(relative=use_rel):
                with tempfile.TemporaryDirectory(prefix="ut_prun_cfg_", dir=_tmp_root()) as td:
                    root = Path(td)
                    cfg = parity_run.build_synthetic_suite(root)
                    cfg_path = self._write_cfg_json(root, cfg, relative=use_rel)
                    out_file = root / "report.txt"
                    buf = io.StringIO()
                    with redirect_stdout(buf):
                        rc = parity_run.main(["--config", str(cfg_path), "--out", str(out_file)])
                    text = buf.getvalue()
                    self.assertEqual(rc, 0, msg=text)
                    self.assertIn("OVERALL | PASS |", text)
                    self.assertIn("nvpp=0", text)
                    self.assertTrue(out_file.is_file())
                    self.assertEqual(out_file.read_text(encoding="utf-8"), text)

    def test_cli_flag_overrides_config(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_prun_ovr_", dir=_tmp_root()) as td:
            root = Path(td)
            cfg = parity_run.build_synthetic_suite(root)
            cfg_path = self._write_cfg_json(root, cfg)

            # Corrupt quest_edid in config JSON, then override with valid value via CLI
            doc = json.loads(cfg_path.read_text(encoding="utf-8"))
            doc["quest_edid"] = "WrongQuestEdid"
            doc["sf_master"] = "WrongBase.esm"
            cfg_path.write_text(json.dumps(doc), encoding="utf-8")

            buf_bad = io.StringIO()
            with redirect_stdout(buf_bad):
                rc_bad = parity_run.main(["--config", str(cfg_path)])
            self.assertEqual(rc_bad, 1, msg=buf_bad.getvalue())

            buf_ok = io.StringIO()
            with redirect_stdout(buf_ok):
                rc_ok = parity_run.main([
                    "--config", str(cfg_path),
                    "--quest-edid", cfg.quest_edid,
                    "--sf-master", "Starfield.esm",
                ])
            self.assertEqual(rc_ok, 0, msg=buf_ok.getvalue())

    def test_config_errors_exit_nonzero(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_prun_err_", dir=_tmp_root()) as td:
            root = Path(td)
            # 1. Missing file
            err_buf = io.StringIO()
            with redirect_stderr(err_buf):
                rc1 = parity_run.main(["--config", str(root / "does_not_exist.json")])
            self.assertEqual(rc1, 2)
            self.assertIn("CONFIG ERROR", err_buf.getvalue())

            # 2. Malformed JSON
            bad_json = root / "bad.json"
            bad_json.write_text("{not valid json", encoding="utf-8")
            err_buf2 = io.StringIO()
            with redirect_stderr(err_buf2):
                rc2 = parity_run.main(["--config", str(bad_json)])
            self.assertEqual(rc2, 2)

            # 3. Unknown key rejected
            unk_json = root / "unknown.json"
            unk_json.write_text(json.dumps({"bogus_key": "value"}), encoding="utf-8")
            err_buf3 = io.StringIO()
            with redirect_stderr(err_buf3):
                rc3 = parity_run.main(["--config", str(unk_json)])
            self.assertEqual(rc3, 2)
            self.assertIn("unknown parity_run config key", err_buf3.getvalue())

    def test_navi_nvpp_detected_and_fails(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_prun_nvpp_", dir=_tmp_root()) as td:
            root = Path(td)
            cfg = parity_run.build_synthetic_suite(root)
            assert cfg.actone_esm is not None
            bad_esm = root / "with_nvpp.esm"

            def add_nvpp(flags, subs):
                return flags, subs + [(b"NVPP", bytes(8))]

            hits = parity_run.mutate_esm_records(
                cfg.actone_esm,
                bad_esm,
                [(b"NAVI", lambda r: r.formid == parity_run.check_actone.NAVI_FID, add_nvpp)],
            )
            self.assertEqual(hits, [1])
            rows = parity_run.run_all_checks(parity_run._clone_cfg(cfg, actone_esm=bad_esm))
            ok, _tot, _good, bad, skipped = parity_run.evaluate_rows(rows)
            self.assertFalse(ok)
            self.assertEqual((bad, skipped), (1, 0))
            nav_row = next(r for r in rows if r.row_id == "actone.navmesh")
            self.assertFalse(nav_row.effective_ok)
            self.assertEqual(nav_row.metrics["nvpp"], 1)

    def test_core_base_ref_validation_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory(prefix="ut_prun_core_", dir=_tmp_root()) as td:
            root = Path(td)
            cfg = parity_run.build_synthetic_suite(root)
            assert cfg.core_esm and cfg.actone_esm and cfg.interiors_spec

            # Append a synthetic core STAT 0x01001001 to SynthCore.esm
            core_stat = parity_run.check_actone._pack_rec(b"STAT", 0x01001001, 0, [(b"EDID", b"SynthCoreProp\x00")])
            cfg.core_esm.write_bytes(
                cfg.core_esm.read_bytes() + parity_run.check_actone._pack_grup(b"STAT", 0, core_stat)
            )

            # Mutate REFR 0x02021000 in SynthActOne.esm to point to core STAT 0x01001001
            act_core = root / "actone_core_ref.esm"

            def set_core_name(flags, subs):
                return flags, [(s, struct.pack("<I", 0x01001001) if s == b"NAME" else d) for s, d in subs]

            hits = parity_run.mutate_esm_records(
                cfg.actone_esm,
                act_core,
                [(b"REFR", lambda r: r.formid == 0x02021000, set_core_name)],
            )
            self.assertEqual(hits, [1])

            # Update interiors_spec.json to declare base_kind="core", base_local_id="0x001001"
            spec_doc = json.loads(cfg.interiors_spec.read_text(encoding="utf-8"))
            spec_doc["cells"][0]["copied_refs"][0]["base_kind"] = "core"
            spec_doc["cells"][0]["copied_refs"][0]["base_local_id"] = "0x001001"
            spec_ok = root / "spec_core_ok.json"
            spec_ok.write_text(json.dumps(spec_doc), encoding="utf-8")

            rows_ok = parity_run.run_all_checks(
                parity_run._clone_cfg(cfg, actone_esm=act_core, interiors_spec=spec_ok)
            )
            ok1, _t, _g, b1, s1 = parity_run.evaluate_rows(rows_ok)
            self.assertTrue(ok1, msg="\n".join(parity_run.format_report(rows_ok)[1]))
            self.assertEqual((b1, s1), (0, 0))

            # Point spec to a non-existent core base -> must FAIL!
            spec_doc["cells"][0]["copied_refs"][0]["base_local_id"] = "0x009999"
            spec_bad = root / "spec_core_bad.json"
            spec_bad.write_text(json.dumps(spec_doc), encoding="utf-8")
            rows_bad = parity_run.run_all_checks(
                parity_run._clone_cfg(cfg, actone_esm=act_core, interiors_spec=spec_bad)
            )
            ok2, _t, _g, b2, s2 = parity_run.evaluate_rows(rows_bad)
            self.assertFalse(ok2)
            self.assertEqual((b2, s2), (1, 0))


if __name__ == "__main__":
    unittest.main()
