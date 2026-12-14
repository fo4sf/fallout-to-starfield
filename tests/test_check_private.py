"""Unit tests for scripts/papyrus/check_private.py using synthetic temporary git repos only."""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECK_PRIVATE_PATH = ROOT / "scripts" / "papyrus" / "check_private.py"
_SPEC = importlib.util.spec_from_file_location("check_private", CHECK_PRIVATE_PATH)
assert _SPEC is not None and _SPEC.loader is not None
cp = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = cp
_SPEC.loader.exec_module(cp)

_PRIV_HDR = "".join(("PRIV", "ATE", ":"))
_TOK_SCRIPTNAME = "".join(("Script", "name"))
_TOK_FUNCTION = "".join(("Func", "tion"))
_TOK_ENDFUNCTION = "".join(("End", "Function"))


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "-c",
            "user.name=unit",
            "-c",
            "user.email=unit@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return proc.stdout.decode("utf-8", "replace")


class CheckPrivateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="test_check_private_")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        (self.repo / ".gitignore").write_text("*.pex\n", encoding="utf-8")
        (self.repo / "src" / "fo4sf").mkdir(parents=True)
        (self.repo / "src" / "fo4sf" / "clean.py").write_text('"""Clean."""\nX = 42\n', encoding="utf-8")
        _git(self.repo, "add", ".gitignore", "src/fo4sf/clean.py")
        _git(self.repo, "commit", "-q", "-m", "initial")
        self.base_sha = _git(self.repo, "rev-parse", "HEAD").strip()

        self.priv_tree = self.root / "priv"
        self.priv_tree.mkdir()
        self.priv_line = "synthetic_telemetry_channel_4091 = compute_checksum(19, 37)"
        (self.priv_tree / "SynthOnly.psc").write_text(
            f"; invented test script\n    {self.priv_line}\nshort = 1\n",
            encoding="utf-8",
        )
        self.priv_hashes = cp.build_private_line_hashes([self.priv_tree])

    def test_selftest_passes_all_cases(self) -> None:
        results = cp.run_selftest()
        self.assertGreaterEqual(len(results), 6)
        for name, ok, detail in results:
            self.assertTrue(ok, f"selftest {name} failed: {detail}")

    def test_papyrus_code_markers_fail_in_staged_diff(self) -> None:
        p = self.repo / "src" / "fo4sf" / "bad_markers.py"
        p.write_text(
            f'A = "{_TOK_SCRIPTNAME} Alpha extends Quest"\n'
            f'B = "{_TOK_FUNCTION} Run()"\n'
            f'C = "{_TOK_ENDFUNCTION}"\n',
            encoding="utf-8",
        )
        _git(self.repo, "add", "src/fo4sf/bad_markers.py")
        findings = cp.check_staged(self.repo, private_hashes=self.priv_hashes)
        rules = [f.rule for f in findings]
        self.assertEqual(rules.count("papyrus-marker"), 3)

    def test_private_header_fails_even_in_parser_test(self) -> None:
        tests_dir = self.repo / "tests"
        tests_dir.mkdir(exist_ok=True)
        p = tests_dir / "test_papyrus_header.py"
        p.write_text(f"# {_PRIV_HDR} should fail\n", encoding="utf-8")
        _git(self.repo, "add", "tests/test_papyrus_header.py")
        findings = cp.check_staged(self.repo, private_hashes=self.priv_hashes)
        self.assertTrue(any(f.rule == "private-header" for f in findings))

    def test_private_tree_normalized_line_hash_fails_when_copied(self) -> None:
        p = self.repo / "scripts" / "tool.py"
        p.parent.mkdir(parents=True, exist_ok=True)
        # Re-cased, extra whitespace, inside a comment and string: still caught
        mangled = "  " + self.priv_line.upper().replace(" ", "   ") + "  "
        p.write_text(f"# {mangled}\n", encoding="utf-8")
        _git(self.repo, "add", "scripts/tool.py")
        findings = cp.check_staged(self.repo, private_hashes=self.priv_hashes)
        self.assertTrue(any(f.rule == "private-tree-match" for f in findings))

    def test_short_lines_under_25_chars_not_hashed(self) -> None:
        p = self.repo / "src" / "fo4sf" / "ok_short.py"
        p.write_text("short = 1\n", encoding="utf-8")
        _git(self.repo, "add", "src/fo4sf/ok_short.py")
        findings = cp.check_staged(self.repo, private_hashes=self.priv_hashes)
        self.assertEqual(findings, [])

    def test_untracked_forbidden_exts_and_ignored_pex_fail(self) -> None:
        cases = [
            ("x.psc", "text", "untracked-forbidden-ext"),
            ("x.tsv", "a\tb\n", "untracked-forbidden-ext"),
            ("x.json", "{}\n", "untracked-forbidden-ext"),
            ("compiled.pex", b"\xfa\x57\xc0\xde\x00\x00", "ignored-forbidden-ext"),
        ]
        for fname, content, expected_rule in cases:
            fp = self.repo / fname
            if isinstance(content, bytes):
                fp.write_bytes(content)
            else:
                fp.write_text(content, encoding="utf-8")
            findings = cp.check_git_status(self.repo, private_hashes=self.priv_hashes)
            self.assertTrue(
                any(f.rule == expected_rule and f.location == fname for f in findings),
                f"{fname}: expected {expected_rule}, got {findings}",
            )
            fp.unlink()

    def test_disallowed_new_file_types_and_allowed_index_md(self) -> None:
        docs_dir = self.repo / "docs" / "papyrus"
        docs_dir.mkdir(parents=True)
        bad_md = docs_dir / "notes.md"
        bad_md.write_text("# Notes\n", encoding="utf-8")
        findings = cp.check_git_status(self.repo, private_hashes=self.priv_hashes)
        self.assertTrue(any(f.rule == "disallowed-new-file" for f in findings))
        bad_md.unlink()

        bad_bin = self.repo / "src" / "fo4sf" / "raw.dat"
        bad_bin.write_bytes(b"\x00\x01\x02\x03")
        findings = cp.check_git_status(self.repo, private_hashes=self.priv_hashes)
        self.assertTrue(any(f.rule == "untracked-binary" for f in findings))
        self.assertTrue(any(f.rule == "disallowed-new-file" for f in findings))
        bad_bin.unlink()

        ok_md = docs_dir / "script-prep-index.md"
        ok_md.write_text("# Script Prep Index\n", encoding="utf-8")
        self.assertEqual(cp.check_git_status(self.repo, private_hashes=self.priv_hashes), [])

        dotnet_dir = self.repo / "dotnet" / "SampleBuilder"
        dotnet_dir.mkdir(parents=True)
        (dotnet_dir / "SampleBuilder.csproj").write_text("<Project Sdk=\"Microsoft.NET.Sdk\"></Project>\n", encoding="utf-8")
        cs_file = dotnet_dir / "Program.cs"
        cs_file.write_text("Console.WriteLine(\"clean\");\n", encoding="utf-8")
        self.assertEqual(cp.check_git_status(self.repo, private_hashes=self.priv_hashes), [])

        cs_file.write_text(f"// {_PRIV_HDR} leak\n", encoding="utf-8")
        _git(self.repo, "add", "dotnet/SampleBuilder/Program.cs")
        leak_findings = cp.check_staged(self.repo, private_hashes=self.priv_hashes)
        self.assertTrue(any(f.rule == "private-header" for f in leak_findings))

    def test_commit_range_catches_leak_added_then_deleted(self) -> None:
        leak = self.repo / "src" / "fo4sf" / "gone.py"
        leak.write_text(f'X = "{self.priv_line}"\n', encoding="utf-8")
        _git(self.repo, "add", "src/fo4sf/gone.py")
        _git(self.repo, "commit", "-q", "-m", "add leak")
        leak.unlink()
        _git(self.repo, "add", "-u", "src/fo4sf/gone.py")
        _git(self.repo, "commit", "-q", "-m", "remove leak")

        # Working tree is completely clean, but per-commit scan MUST catch commit 1
        self.assertEqual(cp.check_working(self.repo, private_hashes=self.priv_hashes), [])
        findings = cp.check_commit_range(self.repo, f"{self.base_sha}..HEAD", private_hashes=self.priv_hashes)
        self.assertTrue(any(f.rule == "private-tree-match" for f in findings), findings)

    def test_self_script_does_not_trip_on_itself(self) -> None:
        # Copy check_private.py into temp repo and stage it: must pass cleanly!
        dest = self.repo / "scripts" / "papyrus" / "check_private.py"
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(CHECK_PRIVATE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
        _git(self.repo, "add", "scripts/papyrus/check_private.py")
        findings = cp.check_staged(self.repo, private_hashes=self.priv_hashes)
        self.assertEqual(findings, [])

    def test_papyrus_parser_test_allows_synthetic_snippet_but_blocks_private_copy(self) -> None:
        tests_dir = self.repo / "tests"
        tests_dir.mkdir(exist_ok=True)
        p = tests_dir / "test_papyrus_parser.py"
        p.write_text(
            "import unittest\n"
            "class ParserTests(unittest.TestCase):\n"
            "    def test_parse(self):\n"
            f'        src = "{_TOK_SCRIPTNAME} SynthOne extends Quest\\n{_TOK_FUNCTION} Step()\\n{_TOK_ENDFUNCTION}\\n"\n'
            "        self.assertTrue(src)\n",
            encoding="utf-8",
        )
        _git(self.repo, "add", "tests/test_papyrus_parser.py")
        self.assertEqual(cp.check_staged(self.repo, private_hashes=self.priv_hashes), [])

        # Add a copied private line inside the same parser test -> MUST FAIL
        p.write_text(
            "import unittest\n"
            "class ParserTests(unittest.TestCase):\n"
            "    def test_parse(self):\n"
            f'        src = "{self.priv_line}"\n'
            "        self.assertTrue(src)\n",
            encoding="utf-8",
        )
        _git(self.repo, "add", "tests/test_papyrus_parser.py")
        findings = cp.check_staged(self.repo, private_hashes=self.priv_hashes)
        self.assertTrue(any(f.rule == "private-tree-match" for f in findings))


if __name__ == "__main__":
    unittest.main()
