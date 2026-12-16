"""Generic offline verifier for Markdown ride-out fact sheets against raw-reads JSON.

Validates Markdown tables in ``--fact-sheet`` against ``--raw-reads`` JSON:
  - No empty cells in any parsed fact-sheet table row.
  - Zero ``ASSUMED`` tokens in any evidence column or fact-sheet table row.
  - Every row has a valid evidence tag composed strictly of ``READ``, ``MEASURED``, or ``UNKNOWN``.
  - Every non-``UNKNOWN`` row cites one or more Source IDs that exist in ``--raw-reads["sources"]``
    with matching ``kind`` (``READ`` and/or ``MEASURED``).
  - Every ``UNKNOWN`` row cites one or more ``DQ-<n>`` IDs backed by a ``DQ-<n>`` heading in the
    fact sheet.
  - The side-by-side comparison table exists and contains required ``MEASURED`` rows.

Also provides ``--selftest`` running synthetic PASS and planted-fault FAIL checks.
100% generic and data-driven; stdlib only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ALLOWED_TAGS = frozenset({"READ", "MEASURED", "UNKNOWN"})
ASSUMED_RE = re.compile(r"\bASSUMED\b", re.IGNORECASE)
SEP_ROW_RE = re.compile(r"^\s*\|[\s:|-]+\|\s*$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
DQ_HEADING_RE = re.compile(r"^#{2,6}\s+(DQ-\d+)\b")
DQ_TOKEN_RE = re.compile(r"^DQ-\d+$")
SIDE_BY_SIDE_RE = re.compile(r"side[- ]by[- ]side|comparison", re.IGNORECASE)
EMPTY_SENTINELS = frozenset({"", "-", "--", "n/a", "tbd", "none"})


@dataclass
class TableRow:
    line_no: int
    cells: list[str]


@dataclass
class MarkdownTable:
    section_heading: str
    header_line_no: int
    headers: list[str]
    rows: list[TableRow]
    is_side_by_side: bool


@dataclass
class CheckResult:
    ok: bool
    findings: list[str]
    table_count: int
    total_rows: int
    read_only_rows: int
    measured_only_rows: int
    read_measured_rows: int
    unknown_rows: int
    assumed_rows: int
    defined_dqs: list[str]
    referenced_dqs: list[str]


def _split_md_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [c.strip() for c in stripped.split("|")]


def parse_fact_sheet(md_text: str) -> tuple[list[MarkdownTable], set[str]]:
    """Parse all Markdown pipe tables and all defined DQ-<n> section headings."""
    lines = md_text.splitlines()
    tables: list[MarkdownTable] = []
    defined_dqs: set[str] = set()
    cur_section = ""
    in_fence = False

    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            in_fence = not in_fence
            i += 1
            continue
        if in_fence:
            i += 1
            continue

        m_dq = DQ_HEADING_RE.match(line.strip())
        if m_dq:
            defined_dqs.add(m_dq.group(1))
        m_hd = HEADING_RE.match(line.strip())
        if m_hd:
            if len(m_hd.group(1)) <= 2:
                cur_section = m_hd.group(2).strip()
            i += 1
            continue

        if (
            line.lstrip().startswith("|")
            and i + 1 < len(lines)
            and SEP_ROW_RE.match(lines[i + 1])
        ):
            headers = _split_md_row(line)
            hdr_line_no = i + 1
            rows: list[TableRow] = []
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                rows.append(TableRow(line_no=j + 1, cells=_split_md_row(lines[j])))
                j += 1
            is_sbs = bool(SIDE_BY_SIDE_RE.search(cur_section)) or any(
                SIDE_BY_SIDE_RE.search(h) or "measured" in h.lower() for h in headers
            )
            tables.append(
                MarkdownTable(
                    section_heading=cur_section,
                    header_line_no=hdr_line_no,
                    headers=headers,
                    rows=rows,
                    is_side_by_side=is_sbs,
                )
            )
            i = j
            continue
        i += 1

    return tables, defined_dqs


def _find_col(headers: list[str], needles: tuple[str, ...]) -> int | None:
    for idx, h in enumerate(headers):
        low = h.lower()
        if any(n in low for n in needles):
            return idx
    return None


def _parse_tags(raw: str) -> list[str]:
    tokens = [t.strip().strip("`").upper() for t in re.split(r"[/,|+&\s]+", raw.strip()) if t.strip()]
    return tokens


def _parse_source_ids(raw: str) -> list[str]:
    cleaned = raw.strip()
    if cleaned.lower() in EMPTY_SENTINELS:
        return []
    tokens = [t.strip().strip("`") for t in re.split(r"[,;\s]+", cleaned) if t.strip()]
    return [t for t in tokens if t.lower() not in EMPTY_SENTINELS]


def verify_fact_sheet(md_text: str, raw_reads: dict[str, Any]) -> CheckResult:
    """Validate fact-sheet Markdown tables against raw-reads JSON data."""
    findings: list[str] = []
    sources = raw_reads.get("sources")
    if not isinstance(sources, dict) or not sources:
        findings.append("raw-reads: missing or empty top-level 'sources' mapping")
        return CheckResult(
            ok=False,
            findings=findings,
            table_count=0,
            total_rows=0,
            read_only_rows=0,
            measured_only_rows=0,
            read_measured_rows=0,
            unknown_rows=0,
            assumed_rows=0,
            defined_dqs=[],
            referenced_dqs=[],
        )

    for sid, entry in sources.items():
        if not isinstance(entry, dict) or entry.get("kind") not in ("READ", "MEASURED"):
            findings.append(f"raw-reads: source {sid!r} lacks valid kind ('READ' or 'MEASURED')")

    tables, defined_dqs = parse_fact_sheet(md_text)
    if not tables:
        findings.append("fact-sheet: no Markdown tables found")
        return CheckResult(
            ok=False,
            findings=findings,
            table_count=0,
            total_rows=0,
            read_only_rows=0,
            measured_only_rows=0,
            read_measured_rows=0,
            unknown_rows=0,
            assumed_rows=0,
            defined_dqs=sorted(defined_dqs),
            referenced_dqs=[],
        )

    total_rows = 0
    read_only = 0
    measured_only = 0
    read_measured = 0
    unknown_rows = 0
    assumed_rows = 0
    referenced_dqs: set[str] = set()
    sbs_tables_found = 0
    sbs_measured_rows = 0

    for t_idx, tbl in enumerate(tables, 1):
        ev_col = _find_col(tbl.headers, ("evidence",))
        src_col = _find_col(tbl.headers, ("source",))
        if ev_col is None:
            findings.append(f"L{tbl.header_line_no}: table {t_idx} lacks an Evidence column")
        if src_col is None:
            findings.append(f"L{tbl.header_line_no}: table {t_idx} lacks a Source ID column")
        if not tbl.rows:
            findings.append(f"L{tbl.header_line_no}: table {t_idx} has zero data rows")
            continue

        if tbl.is_side_by_side:
            sbs_tables_found += 1

        for row in tbl.rows:
            total_rows += 1
            if len(row.cells) != len(tbl.headers):
                findings.append(
                    f"L{row.line_no}: column count mismatch ({len(row.cells)} vs {len(tbl.headers)} header columns)"
                )

            # Empty cell check
            for c_idx, cell in enumerate(row.cells):
                if cell.strip() == "":
                    col_name = tbl.headers[c_idx] if c_idx < len(tbl.headers) else f"col[{c_idx}]"
                    findings.append(f"L{row.line_no}: empty cell in column {col_name!r}")

            # Zero ASSUMED anywhere in a table row
            row_joined = " | ".join(row.cells)
            if ASSUMED_RE.search(row_joined):
                assumed_rows += 1
                findings.append(f"L{row.line_no}: forbidden ASSUMED token in fact-sheet row")

            if ev_col is None or src_col is None:
                continue
            if ev_col >= len(row.cells) or src_col >= len(row.cells):
                continue

            ev_raw = row.cells[ev_col]
            src_raw = row.cells[src_col]
            tags = _parse_tags(ev_raw)
            tag_set = set(tags)

            if not tags or not tag_set.issubset(ALLOWED_TAGS):
                findings.append(
                    f"L{row.line_no}: invalid evidence tag {ev_raw!r} (allowed: READ, MEASURED, UNKNOWN)"
                )
                continue

            if "UNKNOWN" in tag_set and len(tag_set) > 1:
                findings.append(f"L{row.line_no}: UNKNOWN cannot be combined with other tags ({ev_raw!r})")
                continue

            src_ids = _parse_source_ids(src_raw)
            if not src_ids:
                findings.append(f"L{row.line_no}: row has no Source ID")
                continue

            if tag_set == {"UNKNOWN"}:
                unknown_rows += 1
                dq_ids = [s for s in src_ids if DQ_TOKEN_RE.match(s)]
                other_ids = [s for s in src_ids if not DQ_TOKEN_RE.match(s)]
                if not dq_ids:
                    findings.append(f"L{row.line_no}: UNKNOWN row lacks a DQ-<n> identifier in Source ID ({src_raw!r})")
                for dq in dq_ids:
                    referenced_dqs.add(dq)
                    if dq not in defined_dqs:
                        findings.append(f"L{row.line_no}: UNKNOWN row cites undefined decomp question {dq!r}")
                for sid in other_ids:
                    if sid not in sources:
                        findings.append(f"L{row.line_no}: UNKNOWN row cites nonexistent source ID {sid!r}")
            else:
                if tag_set == {"READ"}:
                    read_only += 1
                elif tag_set == {"MEASURED"}:
                    measured_only += 1
                elif tag_set == {"READ", "MEASURED"}:
                    read_measured += 1

                if tbl.is_side_by_side and "MEASURED" in tag_set:
                    sbs_measured_rows += 1

                found_kinds: set[str] = set()
                for sid in src_ids:
                    if sid not in sources:
                        findings.append(f"L{row.line_no}: cites nonexistent source ID {sid!r}")
                    else:
                        found_kinds.add(str(sources[sid].get("kind", "")))
                if "READ" in tag_set and "READ" not in found_kinds:
                    findings.append(f"L{row.line_no}: tagged READ but cites no READ source in raw-reads ({src_ids})")
                if "MEASURED" in tag_set and "MEASURED" not in found_kinds:
                    findings.append(
                        f"L{row.line_no}: tagged MEASURED but cites no MEASURED source in raw-reads ({src_ids})"
                    )

    if sbs_tables_found == 0:
        findings.append("fact-sheet: missing side-by-side comparison table")
    elif sbs_measured_rows == 0:
        findings.append("fact-sheet: side-by-side comparison table has zero MEASURED rows")

    return CheckResult(
        ok=len(findings) == 0,
        findings=findings,
        table_count=len(tables),
        total_rows=total_rows,
        read_only_rows=read_only,
        measured_only_rows=measured_only,
        read_measured_rows=read_measured,
        unknown_rows=unknown_rows,
        assumed_rows=assumed_rows,
        defined_dqs=sorted(defined_dqs),
        referenced_dqs=sorted(referenced_dqs),
    )


def check_files(fact_sheet_path: Path, raw_reads_path: Path) -> CheckResult:
    if not fact_sheet_path.is_file():
        return CheckResult(False, [f"missing fact-sheet file: {fact_sheet_path}"], 0, 0, 0, 0, 0, 0, 0, [], [])
    if not raw_reads_path.is_file():
        return CheckResult(False, [f"missing raw-reads file: {raw_reads_path}"], 0, 0, 0, 0, 0, 0, 0, [], [])
    md_text = fact_sheet_path.read_text(encoding="utf-8-sig")
    raw_reads = json.loads(raw_reads_path.read_text(encoding="utf-8-sig"))
    return verify_fact_sheet(md_text, raw_reads)


def format_report(res: CheckResult, label: str = "") -> list[str]:
    lines: list[str] = []
    if label:
        lines.append(f"TARGET: {label}")
    for f in res.findings:
        lines.append(f"FAIL: {f}")
    lines.append(
        "COUNTS: "
        f"tables={res.table_count} total_rows={res.total_rows} "
        f"read_only={res.read_only_rows} measured_only={res.measured_only_rows} "
        f"read_measured={res.read_measured_rows} unknown={res.unknown_rows} "
        f"assumed={res.assumed_rows} "
        f"defined_dqs={len(res.defined_dqs)} referenced_dqs={len(res.referenced_dqs)}"
    )
    lines.append("RESULT: " + ("PASS" if res.ok else "FAIL"))
    return lines


def _synthetic_raw_reads() -> dict[str, Any]:
    return {
        "sources": {
            "SYN-READ-001": {"kind": "READ", "summary": "Synthetic binary record read"},
            "SYN-READ-002": {"kind": "READ", "summary": "Synthetic clip curve read"},
            "SYN-MEAS-001": {"kind": "MEASURED", "summary": "Synthetic game run measurement"},
        }
    }


def _synthetic_pass_sheet() -> str:
    return "\n".join(
        [
            "# Synthetic Lift Fact Sheet",
            "",
            "## Section 1 - Second-by-Second Timeline",
            "",
            "| Step | Time (s) | Visual | Driver | Load? | Z Change | Evidence Tag | Source ID |",
            "|---|---|---|---|---|---|---|---|",
            "| 1 | 0.00 | Platform starts | SynthClipA | No | 0.00 m | READ | SYN-READ-001 |",
            "| 2 | 2.00 | Platform rises | SynthClipB | No | +5.00 m | READ | SYN-READ-002 |",
            "| 3 | 5.00 | Native handoff | Engine binary | Yes | Unknown | UNKNOWN | DQ-1 |",
            "",
            "## Section 2 - Side-by-Side Comparison",
            "",
            "| Phase | Reference Spec | Measured Run | Delta | Evidence Tag | Source ID |",
            "|---|---|---|---|---|---|",
            "| Climb | 5.00 s | 6.20 s | +1.20 s | READ / MEASURED | SYN-READ-002, SYN-MEAS-001 |",
            "| Settle | 0.00 m | 0.00 m | 0.00 m | MEASURED | SYN-MEAS-001 |",
            "",
            "## Section 3 - Engine-Decided Unknowns",
            "",
            "### DQ-1 - Native handoff behavior",
            "- Synthetic decomp question.",
            "",
        ]
    )


def run_selftest() -> tuple[bool, list[str]]:
    """Run 1 PASS baseline plus 3 planted-fault FAIL cases using synthetic files."""
    lines: list[str] = []
    all_ok = True
    raw_reads = _synthetic_raw_reads()
    good_md = _synthetic_pass_sheet()

    with tempfile.TemporaryDirectory(prefix="v111_facts_selftest_") as td:
        root = Path(td)
        raw_path = root / "raw.json"
        raw_path.write_text(json.dumps(raw_reads, indent=2) + "\n", encoding="utf-8", newline="\n")

        cases: list[tuple[str, str, bool, str]] = [
            ("synthetic_pass_sheet", good_md, True, ""),
            (
                "planted_fault_1_no_source_id",
                good_md.replace("| READ | SYN-READ-001 |", "| READ | - |"),
                False,
                "row has no Source ID",
            ),
            (
                "planted_fault_2_assumed_tag",
                good_md.replace("| READ | SYN-READ-002 |", "| ASSUMED | SYN-READ-002 |"),
                False,
                "forbidden ASSUMED token",
            ),
            (
                "planted_fault_3_nonexistent_source_id",
                good_md.replace("| READ | SYN-READ-002 |", "| READ | SYN-READ-999 |"),
                False,
                "nonexistent source ID",
            ),
        ]

        for name, md_body, expect_ok, expect_substr in cases:
            md_path = root / f"{name}.md"
            md_path.write_text(md_body, encoding="utf-8", newline="\n")
            res = check_files(md_path, raw_path)
            matched_sub = (not expect_substr) or any(expect_substr in f for f in res.findings)
            passed = (res.ok == expect_ok) and matched_sub
            all_ok &= passed
            verdict = "PASS" if passed else "FAIL"
            exp_label = "PASS" if expect_ok else "FAIL"
            got_label = "PASS" if res.ok else "FAIL"
            detail = res.findings[0] if res.findings else f"rows={res.total_rows} assumed={res.assumed_rows}"
            lines.append(f"SELFTEST [{name}]: expected={exp_label} got={got_label} -> {verdict} ({detail})")

    lines.append("SELFTEST OVERALL: " + ("PASS" if all_ok else "FAIL"))
    return all_ok, lines


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    ap = argparse.ArgumentParser(description="Verify Vault 111 ride-out Markdown fact sheet against raw-reads JSON.")
    ap.add_argument("--fact-sheet", type=Path, help="Path to Markdown fact sheet")
    ap.add_argument("--raw-reads", type=Path, help="Path to raw-reads JSON file")
    ap.add_argument("--selftest", action="store_true", help="Run synthetic PASS + 3 planted-fault FAIL checks")
    ap.add_argument("--out", type=Path, help="Optional UTF-8 output report path")
    args = ap.parse_args(argv)

    if args.selftest:
        ok, rep = run_selftest()
    else:
        if not args.fact_sheet or not args.raw_reads:
            ap.error("provide --fact-sheet and --raw-reads, or use --selftest")
        res = check_files(args.fact_sheet, args.raw_reads)
        ok = res.ok
        rep = format_report(res, label=args.fact_sheet.name)

    text = "\n".join(rep) + "\n"
    print(text, end="")
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8", newline="\n")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
