"""Synthetic unit tests for scripts/actone/check_actone.py and dotnet/ActOne builder.

Uses purely synthetic plugins and JSON specs inside a temporary directory (zero game files
or proprietary strings).
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(TESTS_DIR)
ACTONE_SCRIPT_DIR = os.path.join(REPO_ROOT, "scripts", "actone")
for _p in (ACTONE_SCRIPT_DIR, os.path.join(REPO_ROOT, "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import check_actone  # noqa: E402


class TestActOneChecks(unittest.TestCase):
    def test_selftest_all_controls(self) -> None:
        base_tmp = os.environ.get("TEMP") or tempfile.gettempdir()
        with tempfile.TemporaryDirectory(prefix="test_actone_", dir=base_tmp) as td:
            rc = check_actone.run_selftest(td)
            self.assertEqual(rc, 0)

    def test_decode_beth_refl_roundtrip(self) -> None:
        raw = check_actone._make_synth_refl_bytes(1.25)
        vals = check_actone.decode_beth_refl_floats(raw)
        self.assertAlmostEqual(vals["TESImageSpace.Settings.Cinematic.Brightness.Value"], 1.25, places=5)

    def test_validate_sf_nvnm_accepts_valid_and_rejects_empty(self) -> None:
        valid = check_actone._make_synth_nvnm(0x02020001)
        nv, nt, nd = check_actone.validate_sf_nvnm_stdlib(valid, 0x02020001)
        self.assertEqual((nv, nt, nd), (3, 1, 0))
        with self.assertRaises(ValueError):
            check_actone.validate_sf_nvnm_stdlib(valid, 0x02029999)
        with self.assertRaises(ValueError):
            check_actone.validate_sf_nvnm_stdlib(b"\x00" * 10, 0x02020001)

    def test_dotnet_actone_selftest_if_built(self) -> None:
        dll = os.environ.get(
            "ACTONE_DLL",
            r"D:\FO4SF-Owner-Tests\gemini-port-batch-20261215\tmp_env\dotnet_build\ActOne\bin\ActOne.dll",
        )
        if not os.path.isfile(dll):
            self.skipTest("ActOne.dll not prebuilt in env")
        base_tmp = os.environ.get("TEMP") or tempfile.gettempdir()
        with tempfile.TemporaryDirectory(prefix="test_actone_dotnet_", dir=base_tmp) as td:
            res = subprocess.run(["dotnet", "exec", dll, "--selftest", "--work-dir", td], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertIn("SELFTEST PASS", res.stdout)


if __name__ == "__main__":
    unittest.main()
