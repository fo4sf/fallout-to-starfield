"""Unit tests for scripts/testing/check_install_fit.py (synthetic fixtures only)."""
from __future__ import annotations

import importlib.util
import os
import unittest


def _load_module():
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    mod_path = os.path.join(repo_root, "scripts", "testing", "check_install_fit.py")
    spec = importlib.util.spec_from_file_location("check_install_fit", mod_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CheckInstallFitTests(unittest.TestCase):
    def test_selftest_passes_and_catches_all_eight_faults(self) -> None:
        mod = _load_module()
        rc = mod.run_selftest()
        self.assertEqual(rc, 0)

    def test_parse_tes4_masters_reads_all_mast_entries(self) -> None:
        import tempfile
        mod = _load_module()
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "Sample.esm")
            with open(p, "wb") as f:
                f.write(mod._make_minimal_tes4(["Starfield.esm", "Core.esm", "Weapons.esm"]))
            self.assertEqual(mod.parse_tes4_masters(p), ["Starfield.esm", "Core.esm", "Weapons.esm"])

    def test_ba2_regex_recognizes_plugin_opened_suffixes(self) -> None:
        mod = _load_module()
        self.assertIsNotNone(mod._RE_BA2_PLUGIN_ARCHIVE.match("MyPlugin - Main.ba2"))
        self.assertIsNotNone(mod._RE_BA2_PLUGIN_ARCHIVE.match("MyPlugin - Textures.ba2"))
        self.assertIsNotNone(mod._RE_BA2_PLUGIN_ARCHIVE.match("MyPlugin - Voices_en.ba2"))
        self.assertIsNone(mod._RE_BA2_PLUGIN_ARCHIVE.match("StandaloneRandom.ba2"))
        self.assertIsNone(mod._RE_BA2_PLUGIN_ARCHIVE.match("MyPlugin - Extra.ba2"))


if __name__ == "__main__":
    unittest.main()
