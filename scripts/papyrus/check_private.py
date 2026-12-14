"""Privacy and cleanliness gate for the script-prep branch.

Checks staged diffs, working-tree diffs, or every individual commit in a
commit range, plus `git status --porcelain --untracked-files=all --ignored`.

Rules enforced:
1. No privacy header markers in added lines.
2. No Papyrus source code markers in added lines (excluding this script's
   token definitions, regex patterns in papyrus tooling, and invented
   string-literal snippets inside synthetic papyrus parser unit tests).
3. No added line whose normalized form (length >= 25) matches any normalized
   line from any `.psc` file under `--private-tree` (enforced on ALL files,
   including parser tests).
4. No untracked or ignored `.psc`, `.pex`, `.tsv`, `.json`, or binary files
   anywhere in the worktree.
5. No newly added file (tracked, untracked, or added in any scanned commit)
   outside `src/**/*.py`, `scripts/**/*.py`, `tests/**/*.py`,
   `dotnet/**/*.cs`, `dotnet/**/*.csproj`, `docs/papyrus/script-prep-index.md`,
   or `docs/build-round-20261214.md`.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

# Constructed via tuple/join so this script never embeds raw trigger literals.
_PRIV_HDR = "".join(("PRIV", "ATE", ":"))
_TOK_SCRIPTNAME = "".join(("Script", "name"))
_TOK_FUNCTION = "".join(("Func", "tion"))
_TOK_ENDFUNCTION = "".join(("End", "Function"))

_RE_PRIVATE_HEADER = re.compile(r"(?:^|[^A-Za-z0-9_])" + re.escape(_PRIV_HDR))
_RE_SCRIPTNAME = re.compile(r"\b" + re.escape(_TOK_SCRIPTNAME) + r"\b", re.IGNORECASE)
_RE_FUNCTION_CAP = re.compile(r"\b" + re.escape(_TOK_FUNCTION) + r" ")
_RE_FUNCTION_DECL = re.compile(
    r"^\s*(?:[\w:\[\]]+\s+)?" + re.escape(_TOK_FUNCTION) + r"\s+[A-Za-z_]\w*\s*\(",
    re.IGNORECASE,
)
_RE_ENDFUNCTION = re.compile(r"\b" + re.escape(_TOK_ENDFUNCTION) + r"\b", re.IGNORECASE)

FORBIDDEN_UNTRACKED_OR_IGNORED_EXTS = frozenset({".psc", ".pex", ".tsv", ".json"})
BINARY_EXTENSIONS = frozenset(
    {
        ".pex",
        ".pyc",
        ".pyo",
        ".pyd",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".bin",
        ".dat",
        ".esm",
        ".esp",
        ".esl",
        ".ba2",
        ".bsa",
        ".nif",
        ".dds",
        ".mesh",
        ".btd",
        ".btr",
        ".bto",
        ".hkx",
        ".fuz",
        ".wem",
        ".xwm",
        ".swf",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".ico",
        ".zip",
        ".7z",
        ".gz",
        ".tar",
        ".xz",
        ".pkl",
        ".pickle",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".pdf",
        ".dmp",
    }
)
ALLOWED_EXACT_NEW_FILES = frozenset({
    "docs/papyrus/script-prep-index.md",
    "docs/build-round-20261214.md",
})
ALLOWED_NEW_PY_PREFIXES = ("src/", "scripts/", "tests/")
ALLOWED_NEW_DOTNET_EXTS = (".cs", ".csproj")
MIN_PRIVATE_LINE_LEN = 25


@dataclass(frozen=True)
class Finding:
    rule: str
    location: str
    detail: str

    def format(self) -> str:
        return f"[{self.rule}] {self.location}: {self.detail}"


def normalize_line(line: str) -> str:
    """Collapse internal whitespace, strip ends, and lowercase."""
    return " ".join(line.strip().split()).lower()


def _line_hash(normalized: str) -> bytes:
    return hashlib.blake2b(normalized.encode("utf-8", "replace"), digest_size=16).digest()


def _candidate_normalizations(line: str) -> list[str]:
    """Return normalized candidates for raw, comment-stripped, and quote-stripped forms."""
    seen: set[str] = set()
    out: list[str] = []

    def add(raw: str) -> None:
        norm = normalize_line(raw)
        if len(norm) >= MIN_PRIVATE_LINE_LEN and norm not in seen:
            seen.add(norm)
            out.append(norm)

    add(line)
    stripped = line.strip()
    for prefix in ("#", "//", ";", ">"):
        if stripped.startswith(prefix):
            add(stripped[len(prefix):])
    # Extract any quoted string segments (including inside `var = "..."` assignments)
    for m in re.finditer(r'("""|\'\'\'|"|\')(.*?)(\1)', line):
        inner = m.group(2)
        for seg in re.split(r"\\r\\n|\\n", inner):
            add(seg.replace("\\t", " "))
    return out


def build_private_line_hashes(private_trees: Sequence[Path]) -> set[bytes]:
    """Hash every normalized line (length >= 25) across all `.psc` files under private_trees."""
    hashes: set[bytes] = set()
    for tree in private_trees:
        root = Path(tree)
        if not root.exists():
            raise FileNotFoundError(f"private tree not found: {root}")
        if root.is_file():
            files = [root] if root.suffix.lower() == ".psc" else []
        else:
            files = [
                Path(dp) / fn
                for dp, _, fns in os.walk(root)
                for fn in fns
                if fn.lower().endswith(".psc")
            ]
        for p in files:
            with p.open("r", encoding="utf-8", errors="replace") as fh:
                for raw_line in fh:
                    norm = normalize_line(raw_line)
                    if len(norm) >= MIN_PRIVATE_LINE_LEN:
                        hashes.add(_line_hash(norm))
    return hashes


def is_allowed_new_path(rel_path: str) -> bool:
    """Return True iff rel_path (POSIX-style) is allowed as a newly added file."""
    norm = rel_path.replace("\\", "/").lstrip("./")
    if norm in ALLOWED_EXACT_NEW_FILES:
        return True
    if norm.endswith(".py") and any(norm.startswith(p) for p in ALLOWED_NEW_PY_PREFIXES):
        return True
    if norm.startswith("dotnet/") and norm.endswith(ALLOWED_NEW_DOTNET_EXTS):
        return True
    return False


def is_binary_bytes(sample: bytes, rel_path: str = "") -> bool:
    ext = os.path.splitext(rel_path)[1].lower()
    if ext in BINARY_EXTENSIONS:
        return True
    chunk = sample[:8192]
    if not chunk:
        return False
    if b"\x00" in chunk:
        return True
    try:
        chunk.decode("utf-8")
        return False
    except UnicodeDecodeError:
        pass
    # Fall back to checking ratio of non-text control bytes.
    non_text = sum(1 for b in chunk if b < 32 and b not in (9, 10, 12, 13))
    return (non_text / len(chunk)) > 0.30


def is_binary_file(path: Path, rel_path: str) -> bool:
    ext = os.path.splitext(rel_path)[1].lower()
    if ext in BINARY_EXTENSIONS:
        return True
    try:
        with path.open("rb") as fh:
            sample = fh.read(8192)
    except OSError:
        return False
    return is_binary_bytes(sample, rel_path)


def _run_git(repo: Path, args: Sequence[str], *, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip()
        raise RuntimeError(f"git {' '.join(args)} failed ({proc.returncode}): {err}")
    return proc


def resolve_repo_root(repo: Path | None) -> Path:
    start = repo if repo is not None else Path.cwd()
    proc = _run_git(start, ["rev-parse", "--show-toplevel"])
    return Path(proc.stdout.decode("utf-8", "replace").strip())


def _is_papyrus_parser_test_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    if not norm.startswith("tests/") or not norm.endswith(".py"):
        return False
    name = os.path.basename(norm).lower()
    if "check_private" in name:
        return False
    return name.startswith("test_") and ("papyrus" in name or "psc" in name)


def _is_papyrus_tool_path(rel_path: str) -> bool:
    norm = rel_path.replace("\\", "/")
    return norm.endswith(".py") and (
        norm.startswith("src/fo4sf/papyrus/") or norm.startswith("scripts/papyrus/")
    )


def _exempt_marker_lines(rel_path: str, source_text: str | None) -> set[int]:
    """Compute 1-based line numbers exempted from generic Papyrus code-marker matching.

    Never exempts PRIVATE headers or private-tree copied-line matches.
    """
    if not source_text or not rel_path.endswith(".py"):
        return set()
    norm = rel_path.replace("\\", "/")
    is_self = norm == "scripts/papyrus/check_private.py"
    is_parser_test = _is_papyrus_parser_test_path(norm)
    is_tool = _is_papyrus_tool_path(norm)
    if not (is_self or is_parser_test or is_tool):
        return set()
    try:
        tree = ast.parse(source_text)
    except SyntaxError:
        return set()

    exempt: set[int] = set()

    def mark_span(node: ast.AST) -> None:
        start = getattr(node, "lineno", None)
        end = getattr(node, "end_lineno", start)
        if start is not None and end is not None:
            for ln in range(start, end + 1):
                exempt.add(ln)

    if is_self:
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and (
                        tgt.id.startswith("_TOK_")
                        or tgt.id.startswith("_PRIV_")
                        or tgt.id.startswith("_RE_")
                    ):
                        mark_span(node)
        return exempt

    if is_parser_test:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                        mark_span(sub)
            elif isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id.startswith(("SYNTHETIC_", "SAMPLE_", "FAKE_")):
                        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                            mark_span(node.value)
        return exempt

    if is_tool:
        # Allow single-line regex definitions via re.compile(...) in papyrus parser modules.
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if (
                    isinstance(fn, ast.Attribute)
                    and fn.attr == "compile"
                    and isinstance(fn.value, ast.Name)
                    and fn.value.id == "re"
                ):
                    start = getattr(node, "lineno", None)
                    end = getattr(node, "end_lineno", start)
                    if start is not None and end is not None and (end - start) <= 6:
                        mark_span(node)
        return exempt

    return exempt


def _detect_papyrus_marker(line: str) -> str | None:
    if _RE_SCRIPTNAME.search(line):
        return _TOK_SCRIPTNAME
    if _RE_ENDFUNCTION.search(line):
        return _TOK_ENDFUNCTION
    if _RE_FUNCTION_CAP.search(line) or _RE_FUNCTION_DECL.search(line):
        return _TOK_FUNCTION
    return None


def _parse_unified_diff(diff_text: str) -> tuple[list[tuple[str, int, str]], list[str]]:
    """Parse `git diff --unified=0` text.

    Returns:
        added_lines: list of (rel_path, new_line_no, line_text)
        binary_paths: list of rel_paths flagged as binary diffs
    """
    added_lines: list[tuple[str, int, str]] = []
    binary_paths: list[str] = []
    cur_path: str | None = None
    cur_line = 0
    hunk_re = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")
    bin_re = re.compile(r"^Binary files .* and b/(.+) differ$")

    for raw in diff_text.splitlines():
        if raw.startswith("diff --git "):
            cur_path = None
            cur_line = 0
            continue
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            if target == "/dev/null":
                cur_path = None
            elif target.startswith("b/"):
                cur_path = target[2:]
            else:
                cur_path = target
            continue
        m_bin = bin_re.match(raw)
        if m_bin:
            binary_paths.append(m_bin.group(1))
            continue
        if raw == "GIT binary patch" and cur_path:
            binary_paths.append(cur_path)
            continue
        m_hunk = hunk_re.match(raw)
        if m_hunk:
            cur_line = int(m_hunk.group(1))
            continue
        if cur_path is None:
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            added_lines.append((cur_path, cur_line, raw[1:]))
            cur_line += 1
        elif raw.startswith(" "):
            cur_line += 1
    return added_lines, binary_paths


def _scan_added_lines(
    added_lines: Iterable[tuple[str, int, str]],
    *,
    source_loader,
    private_hashes: set[bytes],
    scope_prefix: str,
) -> list[Finding]:
    findings: list[Finding] = []
    exempt_cache: dict[str, set[int]] = {}
    for rel_path, lineno, line in added_lines:
        loc = f"{scope_prefix}{rel_path}:{lineno}"
        if _RE_PRIVATE_HEADER.search(line):
            findings.append(Finding("private-header", loc, f"contains {_PRIV_HDR} header marker"))
        if private_hashes:
            for cand in _candidate_normalizations(line):
                if _line_hash(cand) in private_hashes:
                    findings.append(
                        Finding(
                            "private-tree-match",
                            loc,
                            f"normalized line (len={len(cand)}) matches private .psc corpus",
                        )
                    )
                    break
        marker = _detect_papyrus_marker(line)
        if marker is not None:
            if rel_path not in exempt_cache:
                exempt_cache[rel_path] = _exempt_marker_lines(rel_path, source_loader(rel_path))
            if lineno not in exempt_cache[rel_path]:
                findings.append(
                    Finding(
                        "papyrus-marker",
                        loc,
                        f"disallowed Papyrus code marker ({marker}) in added line",
                    )
                )
    return findings


def _load_working_text(repo: Path, rel_path: str) -> str | None:
    p = repo / rel_path
    if not p.is_file():
        return None
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _load_staged_text(repo: Path, rel_path: str) -> str | None:
    proc = _run_git(repo, ["show", f":{rel_path}"], check=False)
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "replace")


def _load_commit_text(repo: Path, commit: str, rel_path: str) -> str | None:
    proc = _run_git(repo, ["show", f"{commit}:{rel_path}"], check=False)
    if proc.returncode != 0:
        return None
    return proc.stdout.decode("utf-8", "replace")


def parse_porcelain_z(raw: bytes) -> list[tuple[str, str]]:
    """Parse `git status --porcelain=v1 -z --untracked-files=all --ignored`."""
    entries: list[tuple[str, str]] = []
    tokens = raw.split(b"\x00")
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if not tok:
            continue
        text = tok.decode("utf-8", "surrogateescape")
        if len(text) < 4:
            continue
        xy = text[:2]
        path = text[3:].replace("\\", "/")
        entries.append((xy, path))
        if xy[0] in ("R", "C") or xy[1] in ("R", "C"):
            i += 1  # skip source path for rename/copy
    return entries


def check_git_status(repo: Path, *, private_hashes: set[bytes], scan_untracked_contents: bool = False) -> list[Finding]:
    """Enforce status cleanliness rules via `git status --porcelain --untracked-files=all --ignored`."""
    proc = _run_git(repo, ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored"])
    findings: list[Finding] = []
    for xy, rel_path in parse_porcelain_z(proc.stdout):
        full = repo / rel_path
        ext = os.path.splitext(rel_path)[1].lower()
        if xy == "!!":
            if ext in FORBIDDEN_UNTRACKED_OR_IGNORED_EXTS:
                findings.append(
                    Finding("ignored-forbidden-ext", rel_path, f"ignored forbidden file type {ext}")
                )
            elif full.is_file() and is_binary_file(full, rel_path):
                findings.append(Finding("ignored-binary", rel_path, "ignored binary file in worktree"))
            continue
        if xy == "??":
            if ext in FORBIDDEN_UNTRACKED_OR_IGNORED_EXTS:
                findings.append(
                    Finding("untracked-forbidden-ext", rel_path, f"untracked forbidden file type {ext}")
                )
            elif full.is_file() and is_binary_file(full, rel_path):
                findings.append(Finding("untracked-binary", rel_path, "untracked binary file in worktree"))
            if not is_allowed_new_path(rel_path):
                findings.append(
                    Finding(
                        "disallowed-new-file",
                        rel_path,
                        "untracked file outside allowed paths (src/scripts/tests *.py or docs/papyrus/script-prep-index.md)",
                    )
                )
            elif scan_untracked_contents and full.is_file() and not is_binary_file(full, rel_path):
                text = _load_working_text(repo, rel_path) or ""
                lines = [(rel_path, idx, ln) for idx, ln in enumerate(text.splitlines(), 1)]
                findings.extend(
                    _scan_added_lines(
                        lines,
                        source_loader=lambda rp, r=repo: _load_working_text(r, rp),
                        private_hashes=private_hashes,
                        scope_prefix="untracked:",
                    )
                )
            continue
        # Tracked new/copied/renamed file in index
        if xy[0] in ("A", "C", "R"):
            if ext in FORBIDDEN_UNTRACKED_OR_IGNORED_EXTS:
                findings.append(
                    Finding("staged-forbidden-ext", rel_path, f"staged forbidden file type {ext}")
                )
            if not is_allowed_new_path(rel_path):
                findings.append(
                    Finding(
                        "disallowed-new-file",
                        rel_path,
                        "new tracked file outside allowed paths (src/scripts/tests *.py or docs/papyrus/script-prep-index.md)",
                    )
                )
            if full.is_file() and is_binary_file(full, rel_path):
                findings.append(Finding("staged-binary", rel_path, "new tracked binary file"))
    return findings


def check_staged(repo: Path, *, private_hashes: set[bytes]) -> list[Finding]:
    findings = check_git_status(repo, private_hashes=private_hashes, scan_untracked_contents=False)
    proc = _run_git(repo, ["diff", "--cached", "--unified=0", "--no-color"])
    diff_text = proc.stdout.decode("utf-8", "replace")
    added, binaries = _parse_unified_diff(diff_text)
    for bp in binaries:
        findings.append(Finding("staged-binary-diff", bp, "binary file in staged diff"))
    findings.extend(
        _scan_added_lines(
            added,
            source_loader=lambda rp: _load_staged_text(repo, rp),
            private_hashes=private_hashes,
            scope_prefix="staged:",
        )
    )
    return findings


def check_working(repo: Path, *, private_hashes: set[bytes]) -> list[Finding]:
    findings = check_git_status(repo, private_hashes=private_hashes, scan_untracked_contents=True)
    # Check both staged and unstaged diffs against HEAD if HEAD exists.
    head_ok = _run_git(repo, ["rev-parse", "--verify", "HEAD"], check=False).returncode == 0
    if head_ok:
        proc = _run_git(repo, ["diff", "HEAD", "--unified=0", "--no-color"])
    else:
        proc = _run_git(repo, ["diff", "--cached", "--unified=0", "--no-color"])
    diff_text = proc.stdout.decode("utf-8", "replace")
    added, binaries = _parse_unified_diff(diff_text)
    for bp in binaries:
        findings.append(Finding("working-binary-diff", bp, "binary file in working diff"))
    findings.extend(
        _scan_added_lines(
            added,
            source_loader=lambda rp: _load_working_text(repo, rp),
            private_hashes=private_hashes,
            scope_prefix="working:",
        )
    )
    return findings


def check_commit_range(
    repo: Path,
    commit_range: str,
    *,
    private_hashes: set[bytes],
    include_status: bool = True,
) -> list[Finding]:
    """Scan EVERY individual commit in commit_range one by one."""
    findings: list[Finding] = []
    if include_status:
        findings.extend(check_git_status(repo, private_hashes=private_hashes, scan_untracked_contents=False))
    rev_proc = _run_git(repo, ["rev-list", "--reverse", commit_range])
    commits = [c.strip() for c in rev_proc.stdout.decode("utf-8", "replace").splitlines() if c.strip()]
    for sha in commits:
        short = sha[:10]
        # Check newly added/copied/renamed paths in this commit
        ns_proc = _run_git(
            repo,
            ["diff-tree", "--no-commit-id", "--root", "-r", "-m", "--first-parent", "--name-status", "-z", sha],
        )
        toks = ns_proc.stdout.split(b"\x00")
        i = 0
        while i < len(toks):
            st_b = toks[i]
            i += 1
            if not st_b:
                continue
            st = st_b.decode("utf-8", "replace")
            if st.startswith(("R", "C")):
                if i + 1 >= len(toks):
                    break
                _old_p = toks[i].decode("utf-8", "surrogateescape")
                new_p = toks[i + 1].decode("utf-8", "surrogateescape").replace("\\", "/")
                i += 2
                if not is_allowed_new_path(new_p):
                    findings.append(
                        Finding("commit-disallowed-new-file", f"{short}:{new_p}", f"disallowed added/renamed path ({st})")
                    )
            else:
                if i >= len(toks):
                    break
                p = toks[i].decode("utf-8", "surrogateescape").replace("\\", "/")
                i += 1
                if st == "A":
                    ext = os.path.splitext(p)[1].lower()
                    if ext in FORBIDDEN_UNTRACKED_OR_IGNORED_EXTS:
                        findings.append(
                            Finding("commit-forbidden-ext", f"{short}:{p}", f"committed forbidden extension {ext}")
                        )
                    if not is_allowed_new_path(p):
                        findings.append(
                            Finding("commit-disallowed-new-file", f"{short}:{p}", "committed file outside allowed paths")
                        )
        # Scan the commit's full patch (every added line in that individual commit)
        patch_proc = _run_git(
            repo,
            ["diff-tree", "--no-commit-id", "--root", "-p", "-m", "--first-parent", "--unified=0", "--no-color", sha],
        )
        added, binaries = _parse_unified_diff(patch_proc.stdout.decode("utf-8", "replace"))
        for bp in binaries:
            findings.append(Finding("commit-binary-diff", f"{short}:{bp}", "binary file in commit"))
        findings.extend(
            _scan_added_lines(
                added,
                source_loader=lambda rp, c=sha: _load_commit_text(repo, c, rp),
                private_hashes=private_hashes,
                scope_prefix=f"{short}:",
            )
        )
    return findings


def _git_test_cmd(repo: Path, args: Sequence[str]) -> None:
    _run_git(
        repo,
        [
            "-c",
            "user.name=selftest",
            "-c",
            "user.email=selftest@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "-c",
            "core.autocrlf=false",
            *args,
        ],
    )


def run_selftest(tmp_dir: Path | None = None) -> list[tuple[str, bool, str]]:
    """Run synthetic self-tests in an isolated temporary git repository.

    Proves failures on:
      (a) synthetic Papyrus markers in diff;
      (b) synthetic normalized >=25-char line matching synthetic private tree;
      (c) untracked .psc / .tsv / .json AND ignored .pex;
      (d) disallowed new file type (.md outside script-prep-index.md and binary);
      (e) a leak added in commit 1 and deleted in commit 2 (per-commit range scan);
      (f) privacy header marker in diff;
    And proves pass on clean repo + allowed paths + synthetic parser test string.
    """
    base_tmp = str(tmp_dir) if tmp_dir is not None else (
        os.environ.get("TEMP") or os.environ.get("TMP") or tempfile.gettempdir()
    )
    Path(base_tmp).mkdir(parents=True, exist_ok=True)
    results: list[tuple[str, bool, str]] = []

    with tempfile.TemporaryDirectory(prefix="check_private_selftest_", dir=base_tmp) as td:
        root = Path(td)
        priv_tree = root / "synthetic_private_tree"
        priv_tree.mkdir()
        synth_priv_line = "synthetic_alpha_beacon_vector_signal_0042 = compute_orbit(7, 13)"
        (priv_tree / "SyntheticPrivate.psc").write_text(
            f"; synthetic test corpus only\n    {synth_priv_line}\n",
            encoding="utf-8",
        )
        priv_hashes = build_private_line_hashes([priv_tree])

        repo = root / "repo"
        repo.mkdir()
        _git_test_cmd(repo, ["init", "-q"])
        (repo / ".gitignore").write_text("*.pex\n", encoding="utf-8")
        (repo / "src" / "fo4sf").mkdir(parents=True)
        (repo / "src" / "fo4sf" / "base.py").write_text('"""Clean base."""\nVALUE = 1\n', encoding="utf-8")
        _git_test_cmd(repo, ["add", ".gitignore", "src/fo4sf/base.py"])
        _git_test_cmd(repo, ["commit", "-q", "-m", "init"])
        base_sha = _run_git(repo, ["rev-parse", "HEAD"]).stdout.decode().strip()

        # Clean baseline must PASS
        clean_f = check_working(repo, private_hashes=priv_hashes)
        results.append(("clean_baseline_pass", len(clean_f) == 0, f"findings={len(clean_f)}"))

        # (a) Synthetic Papyrus code markers in diff must FAIL
        bad_a = repo / "src" / "fo4sf" / "leak_a.py"
        bad_a.write_text(
            f"# {_TOK_SCRIPTNAME} SynthFoo extends Quest\n"
            f"# {_TOK_FUNCTION} DoThing()\n"
            f"# {_TOK_ENDFUNCTION}\n",
            encoding="utf-8",
        )
        _git_test_cmd(repo, ["add", "src/fo4sf/leak_a.py"])
        fa = check_staged(repo, private_hashes=priv_hashes)
        a_ok = any(f.rule == "papyrus-marker" for f in fa) and len(fa) >= 3
        results.append(("case_a_papyrus_markers_fail", a_ok, f"findings={len(fa)}"))
        _git_test_cmd(repo, ["reset", "-q", "HEAD", "src/fo4sf/leak_a.py"])
        bad_a.unlink()

        # (b) Synthetic normalized >=25-char line matching synthetic private tree must FAIL
        bad_b = repo / "src" / "fo4sf" / "leak_b.py"
        bad_b.write_text(
            f'NOTE = "  {synth_priv_line.upper().replace(" ", "   ")}  "\n',
            encoding="utf-8",
        )
        _git_test_cmd(repo, ["add", "src/fo4sf/leak_b.py"])
        fb = check_staged(repo, private_hashes=priv_hashes)
        b_ok = any(f.rule == "private-tree-match" for f in fb)
        results.append(("case_b_private_tree_hash_fail", b_ok, f"findings={len(fb)}"))
        _git_test_cmd(repo, ["reset", "-q", "HEAD", "src/fo4sf/leak_b.py"])
        bad_b.unlink()

        # (c) Untracked .psc / .tsv / .json AND ignored .pex must ALL FAIL
        untracked_files = [
            (repo / "stray.psc", "a", "untracked-forbidden-ext"),
            (repo / "stray.tsv", "a\tb\n", "untracked-forbidden-ext"),
            (repo / "stray.json", "{}\n", "untracked-forbidden-ext"),
            (repo / "ignored_compiled.pex", b"\xfa\x57\xc0\xde\x00\x00\x00\x00", "ignored-forbidden-ext"),
        ]
        c_ok = True
        c_details: list[str] = []
        for path, payload, expected_rule in untracked_files:
            if isinstance(payload, bytes):
                path.write_bytes(payload)
            else:
                path.write_text(payload, encoding="utf-8")
            fc = check_git_status(repo, private_hashes=priv_hashes)
            hit = any(f.rule == expected_rule and f.location == path.name for f in fc)
            c_ok = c_ok and hit
            c_details.append(f"{path.name}:{'OK' if hit else 'MISS'}")
            path.unlink()
        results.append(("case_c_untracked_and_ignored_fail", c_ok, ", ".join(c_details)))

        # (d) Disallowed new file type (.md outside script-prep-index.md and binary file) must FAIL
        docs_dir = repo / "docs" / "papyrus"
        docs_dir.mkdir(parents=True)
        bad_md = docs_dir / "other.md"
        bad_md.write_text("# Not allowed\n", encoding="utf-8")
        fd_md = check_git_status(repo, private_hashes=priv_hashes)
        md_fail = any(f.rule == "disallowed-new-file" and f.location == "docs/papyrus/other.md" for f in fd_md)
        bad_md.unlink()

        bad_bin = repo / "src" / "fo4sf" / "blob.bin"
        bad_bin.write_bytes(b"\x00\x01\x02\x03binary")
        fd_bin = check_git_status(repo, private_hashes=priv_hashes)
        bin_fail = any(f.rule == "untracked-binary" for f in fd_bin) and any(
            f.rule == "disallowed-new-file" for f in fd_bin
        )
        bad_bin.unlink()

        allowed_md = docs_dir / "script-prep-index.md"
        allowed_md.write_text("# Index\nClean summary.\n", encoding="utf-8")
        fd_ok = check_git_status(repo, private_hashes=priv_hashes)
        allowed_ok = len(fd_ok) == 0
        allowed_md.unlink()
        results.append(
            (
                "case_d_disallowed_file_types_fail",
                md_fail and bin_fail and allowed_ok,
                f"md_fail={md_fail} bin_fail={bin_fail} index_ok={allowed_ok}",
            )
        )

        # (e) Leak added in commit 1 and deleted in commit 2 must FAIL under --commit-range
        leak_e = repo / "src" / "fo4sf" / "transient.py"
        leak_e.write_text(f"# {_PRIV_HDR} synthetic leak\nX = 1\n", encoding="utf-8")
        _git_test_cmd(repo, ["add", "src/fo4sf/transient.py"])
        _git_test_cmd(repo, ["commit", "-q", "-m", "commit 1 adds leak"])
        leak_e.unlink()
        _git_test_cmd(repo, ["add", "-u", "src/fo4sf/transient.py"])
        _git_test_cmd(repo, ["commit", "-q", "-m", "commit 2 removes leak"])
        fe = check_commit_range(repo, f"{base_sha}..HEAD", private_hashes=priv_hashes)
        e_ok = any(f.rule == "private-header" for f in fe)
        results.append(("case_e_commit_range_deleted_leak_fail", e_ok, f"findings={len(fe)}"))

        # (f) Synthetic papyrus parser test passes generic marker check, STILL fails on private-tree copy
        tests_dir = repo / "tests"
        tests_dir.mkdir(exist_ok=True)
        synth_test = tests_dir / "test_papyrus_synth.py"
        synth_test.write_text(
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_synth(self):\n"
            f'        s = "{_TOK_SCRIPTNAME} FakeSynth extends Quest\\n{_TOK_FUNCTION} Go()\\n{_TOK_ENDFUNCTION}\\n"\n'
            "        self.assertTrue(s)\n",
            encoding="utf-8",
        )
        _git_test_cmd(repo, ["add", "tests/test_papyrus_synth.py"])
        ff_clean = check_staged(repo, private_hashes=priv_hashes)
        synth_test.write_text(
            "import unittest\n"
            "class T(unittest.TestCase):\n"
            "    def test_synth(self):\n"
            f'        s = "{synth_priv_line}\\n"\n'
            "        self.assertTrue(s)\n",
            encoding="utf-8",
        )
        _git_test_cmd(repo, ["add", "tests/test_papyrus_synth.py"])
        ff_leak = check_staged(repo, private_hashes=priv_hashes)
        f_ok = len(ff_clean) == 0 and any(f.rule == "private-tree-match" for f in ff_leak)
        results.append(
            (
                "case_f_parser_test_exemption_and_private_catch",
                f_ok,
                f"clean={len(ff_clean)} leak={len(ff_leak)}",
            )
        )
        _git_test_cmd(repo, ["reset", "-q", "HEAD", "tests/test_papyrus_synth.py"])
        synth_test.unlink()

    return results


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Check git diffs, commits, and worktree status for privacy leaks.")
    ap.add_argument("--repo", type=Path, default=None, help="Git repository/worktree root (default: auto-detect).")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="Scan staged diff + git status.")
    mode.add_argument("--working", action="store_true", help="Scan working diff + untracked files + git status.")
    mode.add_argument(
        "--commit-range",
        default=None,
        help="Scan every individual commit in <base>..HEAD plus git status.",
    )
    mode.add_argument("--selftest", action="store_true", help="Run isolated synthetic self-tests.")
    ap.add_argument(
        "--private-tree",
        type=Path,
        action="append",
        default=[],
        help="Directory of private .psc files whose normalized >=25-char lines are forbidden (repeatable).",
    )
    ap.add_argument(
        "--tmp-dir",
        type=Path,
        default=None,
        help="Temporary directory root for --selftest (defaults to TEMP/TMP).",
    )
    ap.add_argument(
        "--skip-status",
        action="store_true",
        help="For --commit-range only: skip working-tree git status check.",
    )
    args = ap.parse_args(argv)

    if args.selftest:
        results = run_selftest(args.tmp_dir)
        all_ok = True
        for name, ok, detail in results:
            status = "PASS" if ok else "FAIL"
            print(f"selftest {status}: {name} ({detail})")
            all_ok = all_ok and ok
        if all_ok:
            print(f"check_private selftest: OK ({len(results)}/{len(results)} checks passed)")
            return 0
        print("check_private selftest: FAILED")
        return 1

    repo = resolve_repo_root(args.repo)
    private_hashes = build_private_line_hashes(args.private_tree) if args.private_tree else set()

    if args.commit_range:
        findings = check_commit_range(
            repo,
            args.commit_range,
            private_hashes=private_hashes,
            include_status=not args.skip_status,
        )
    elif args.staged:
        findings = check_staged(repo, private_hashes=private_hashes)
    else:
        findings = check_working(repo, private_hashes=private_hashes)

    if findings:
        print(f"check_private: FAILED ({len(findings)} finding(s))")
        for f in findings:
            print("  " + f.format())
        return 1
    print("check_private: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
