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
    def test_selftest_passes_and_catches_all_five_faults(self) -> None:
        mod = _load_module()
        rc = mod.run_selftest()
        self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
