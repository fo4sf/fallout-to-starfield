"""Synthetic unit tests for dotnet/DoorConsole (clean 1-record animated activator override)."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "dotnet" / "DoorConsole"
PROGRAM_CS = PROJECT / "Program.cs"
HAS_DOTNET = shutil.which("dotnet") is not None


class DoorConsoleSourceTests(unittest.TestCase):
    def test_builder_has_no_quest_and_enforces_one_override_zero_added(self):
        src = PROGRAM_CS.read_text(encoding="utf-8")
        self.assertIn("FO4SFDoorConsole.esm", src)
        self.assertIn("all.Count == 1", src)
        self.assertIn("own.Count == 0", src)
        self.assertIn("!mod.Quests.Any()", src)
        self.assertNotIn("MakeQuest", src)
        self.assertNotIn("FO4Port_acti_091a48_fallout4", src)


@unittest.skipUnless(HAS_DOTNET, ".NET SDK not installed")
class DoorConsoleDotnetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        res = subprocess.run(
            ["dotnet", "build", "-c", "Release", str(PROJECT)],
            capture_output=True,
            text=True,
        )
        if res.returncode != 0:
            raise RuntimeError(f"dotnet build DoorConsole failed:\n{res.stdout}\n{res.stderr}")

    def _run_tool(self, *args):
        return subprocess.run(
            ["dotnet", "run", "-c", "Release", "--no-build", "--project", str(PROJECT), "--", *args],
            capture_output=True,
            text=True,
        )

    def test_selftest_and_cli_contract(self):
        with tempfile.TemporaryDirectory(prefix="fo4sf-door-console-test-") as td:
            r = self._run_tool("selftest", td)
            self.assertEqual(r.returncode, 0, msg=f"stdout:\n{r.stdout}\nstderr:\n{r.stderr}")
            self.assertIn("selftest pass", r.stdout)

    def test_missing_edid_flag_refused(self):
        with tempfile.TemporaryDirectory(prefix="fo4sf-door-console-cli-") as td:
            fix = Path(td) / "fix"
            self.assertEqual(self._run_tool("fixture", str(fix)).returncode, 0)
            r = self._run_tool("info", str(fix / "FO4Port.esm"), str(fix / "Starfield.esm"))
            self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
