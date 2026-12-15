"""Measure how long getting into the power armor takes in one of our Starfield runs, against Fallout 4's run.

Reads PRIVATE files by path argument only (our power armor user log, optionally the mission user log, a folder of
capture frames named HHMMSS_mmm.jpg, and the Fallout 4 backlog card that holds Fallout 4's own times). Writes one
Markdown table to --out. Nothing it reads or writes belongs in Git: give --out a folder outside the repository.

Pure stdlib. Frames are not decoded: a black frame is found by its file size (a black JPEG is a fraction of the
size of a lit one), which is enough to time a fade to black and back.

Example (paths are the caller's):
  python -I -B scripts/powerarmor/measure_pa_entry.py --pa-log FO4SFPAPort.2.log --mission-log fo4sf_mission.2.log
      --frames capture/clip-225231 --frame-hours-ahead 7 --fo4-card backlog-concord-powerarmor-weapons.md
      --psc scripts/powerarmor/port/FO4SF_PAPortQuest.psc --out D:/.../MEASURE.md
"""

from __future__ import annotations

import argparse
import re
import statistics
import sys
from pathlib import Path

LINE = re.compile(r"^\[(\d\d):(\d\d):(\d\d)\]\s+\S+\s+rt=([\d.]+)\s+(.*?)(?:\s+end=true)?\s*$")
FRAME = re.compile(r"^(\d\d)(\d\d)(\d\d)_(\d{3})\.jpe?g$", re.I)

# Fallout 4's numbers already written in the repository's own script comments (13 Dec run). The finer ones
# (sit, pieces on, dials) are read from the private card when --fo4-card is given.
FO4_DEFAULT = {"press1_free": 3.4, "press2_sit": 7.1, "press2_free": 8.3}


def read_log(path: Path):
    """[(wall_seconds_of_day, rt, text)] for every stamped line."""
    out = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = LINE.match(raw)
        if m:
            h, mi, s, rt, text = m.groups()
            out.append((int(h) * 3600 + int(mi) * 60 + int(s), float(rt), text))
    return out


def wall_offset(lines):
    """wall = rt + offset. A stamp is the whole second, so stamp - rt is at most the offset and within 1 s of it;
    the largest value over the lines is the best estimate (error under the gap to the next second boundary)."""
    return max(w - rt for w, rt, _ in lines)


def read_frames(folder: Path, hours_ahead: float):
    """[(wall_seconds_of_day in the log's clock, size, name)] sorted."""
    out = []
    for f in sorted(folder.iterdir()):
        m = FRAME.match(f.name)
        if m:
            h, mi, s, ms = (int(x) for x in m.groups())
            out.append((h * 3600 + mi * 60 + s + ms / 1000.0 - hours_ahead * 3600.0, f.stat().st_size, f.name))
    return out


def black_span(frames, t_from, t_to):
    """First and last black frame in [t_from, t_to] and the first lit frame after them."""
    if not frames:
        return None
    lit = statistics.median(size for _, size, _ in frames)
    window = [f for f in frames if t_from <= f[0] <= t_to]
    black = [f for f in window if f[1] < 0.35 * lit]
    if not black:
        return None
    after = [f for f in frames if f[0] > black[-1][0] and f[1] >= 0.8 * lit]
    before = [f for f in frames if f[0] < black[0][0]]
    return {"last_lit_before": before[-1] if before else None, "first_black": black[0], "last_black": black[-1],
            "first_lit_after": after[0] if after else None}


def read_fo4_card(path: Path):
    """Fallout 4's own times for the two presses from card 01 of the 13 Dec backlog (private)."""
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^### \S*-01:.*?(?=^### )", text, re.S | re.M)
    if not m:
        return {}
    card = " ".join(m.group(0).split())
    def num(pattern):
        g = re.search(pattern, card)
        return float(g.group(1)) if g else None
    p1, p2 = num(r"Press 1 at rt ([\d.]+)"), num(r"Press 2 at rt ([\d.]+)")
    up1 = num(r"Sit on the armor [\d.]+, up ([\d.]+)")
    sit2, on2, up2 = num(r"Sit ([\d.]+), pieces on by"), num(r"pieces on by ([\d.]+)"), num(r"pieces on by [\d.]+, up ([\d.]+)")
    dials, free2 = num(r"Dials on at ([\d.]+)"), num(r"Controls all on ([\d.]+)")
    lock1 = num(r"Controls at ([\d.]+): move")
    out = {}
    if p1 and p2:
        for key, a, b in (("press1_lock_seen", p1, lock1), ("press1_free", p1, up1), ("gap", up1, p2),
                          ("press2_sit", p2, sit2), ("press2_pieces_on", p2, on2), ("press2_up", p2, up2),
                          ("press2_dials", p2, dials), ("press2_free", p2, free2)):
            if a is not None and b is not None:
                out[key] = round(b - a, 2)
        out["press2_objective"] = 0.0 if re.search(r"at the press, not at the end", card) else None
    return out


def psc_line(psc_text: str, needle: str) -> str:
    for i, ln in enumerate(psc_text.splitlines(), 1):
        if needle in ln:
            return f"psc:{i}"
    return "psc:(not in this build)"


def entries(lines):
    """Split the log into entries: each starts at a 'press2 entering' line; a press 1 just before belongs to it."""
    out = []
    for i, (_, rt, text) in enumerate(lines):
        if not text.startswith("press2 entering"):
            continue
        e = {"press2": rt}
        back = lines[max(0, i - 8):i]
        for _, brt, btext in back:
            if btext.startswith("frame_use") and "why=press" in btext:
                e["press1_first_line"] = brt
            elif btext.startswith("press1 core_in"):
                e["press1"] = brt
            elif btext.startswith("press_end phase=1"):
                e["press1_end"] = brt
        if "press1" not in e:
            e.pop("press1_first_line", None)
        for _, frt, ftext in lines[i + 1:]:
            if ftext.startswith("press2 entering"):
                break
            for key, start in (("work_start", "press2 work_start"), ("press2_end", "press_end phase=2"),
                               ("step40", "step stage=40"), ("before_read", "state stage=40 when=before"),
                               ("no_fall", "no_fall want=true"), ("hud", "hud_handoff state=active"),
                               ("hint", "hint shown=fall_damage"), ("now_read", "state stage=40 when=now"),
                               ("entered", "press2 entered=")):
                if key not in e and ftext.startswith(start):
                    e[key] = frt
            if "entered" in e:
                break
        out.append(e)
    return out


def fmt(v):
    return "n/a" if v is None else f"{v:.2f}"


def diff(ours, fo4):
    return "n/a" if ours is None or fo4 is None else f"{ours - fo4:+.2f}"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pa-log", required=True, type=Path)
    ap.add_argument("--mission-log", type=Path)
    ap.add_argument("--frames", type=Path)
    ap.add_argument("--frame-hours-ahead", type=float, default=0.0,
                    help="hours the frame names run ahead of the log's clock (UTC names, local log: 7 for UTC-7)")
    ap.add_argument("--fo4-card", type=Path)
    ap.add_argument("--psc", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)

    if Path(__file__).resolve().parents[2] in a.out.resolve().parents:
        print("REFUSED: --out is inside the repository; the table holds private run data", file=sys.stderr)
        return 2
    lines = read_log(a.pa_log)
    if not lines:
        print("REFUSED: no stamped lines in the power armor log", file=sys.stderr)
        return 2
    off = wall_offset(lines)
    mission = read_log(a.mission_log) if a.mission_log else []
    frames = read_frames(a.frames, a.frame_hours_ahead) if a.frames else []
    fo4 = dict(FO4_DEFAULT)
    if a.fo4_card:
        fo4.update({k: v for k, v in read_fo4_card(a.fo4_card).items() if v is not None})
    psc = a.psc.read_text(encoding="utf-8", errors="replace")
    where = {
        "p1timer": psc_line(psc, "TIMER_PRESS1)"), "p2timer": psc_line(psc, "TIMER_PRESS2)"),
        "release": psc_line(psc, 'ReleasePress("press2_done")'), "step40": psc_line(psc, "call=FadeEquipEnter"),
        "before": psc_line(psc, 'Reading("before", 40)'), "wait": psc_line(psc, "Utility.Wait(0.35)"),
        "equip": psc_line(psc, "EquipAllPaPieces(p, true)"), "hud": psc_line(psc, 'HudHandOffEnter(p, "addonly_enter")'),
        "fadein": psc_line(psc, "Game.FadeOutGame(false, true, 0.0, 0.35, false)"),
        "notify": psc_line(psc, 'NotifyMission("OnPowerArmorEntering")'),
        "settle": psc_line(psc, "StartTimer(SETTLE_S, TIMER_SETTLE + 40)"),
    }

    md = ["# Power armor entry: ours against Fallout 4 (PRIVATE, not for Git)", "",
          f"- our log: `{a.pa_log}`", f"- mission log: `{a.mission_log}`", f"- frames: `{a.frames}`",
          f"- Fallout 4 card: `{a.fo4_card}`", f"- script read for line numbers: `{a.psc}`",
          f"- clock: wall = rt + {off:.3f} s (from the log's own second stamps; error under 0.1 s when the log",
          "  has a line close to a second boundary). Frames are about 0.5 s apart: a frame time is +-0.5 s.",
          "- 'press' in our log is the script's first line of the press. The key press itself is earlier by the",
          "  engine's own delivery of the event, which no log of ours shows.", ""]
    found = entries(lines)
    if not found:
        md.append("No `press2 entering` line in this log: nothing to measure.")
    for n, e in enumerate(found, 1):
        p2 = e["press2"]
        rows = []

        def row(step, ours, fo4_key, cause):
            f = fo4.get(fo4_key) if fo4_key else None
            rows.append(f"| {step} | {fmt(ours)} | {fmt(f)} | {diff(ours, f)} | {cause} |")

        md += [f"## Entry {n} (press 2 at rt {p2:.3f}, wall {sec_to_clock(p2 + off)})", "",
               "| step | ours s | Fallout 4 s | difference | script line that sets ours |", "|---|---|---|---|---|"]
        if "press1" in e:
            p1 = e.get("press1_first_line", e["press1"])
            row("press 1: first script line to timer started (our own calls before the timer)", e["press1"] - p1, None,
                f"{where['p1timer']}: the timer is started after the handler's own calls")
            if "press1_end" in e:
                row("press 1 to free", e["press1_end"] - p1, "press1_free",
                    f"{where['p1timer']}: lock timer + the calls before it")
                row("free gap between the presses (the owner's own pause)", p2 - e["press1_end"], "gap", "owner")
        if mission:
            st = next((rt for _, rt, t in mission if rt >= p2 - 1.0 and "stage 60" in t and "entered_power_armor" in t), None)
            if st is not None and st < p2 + 30:
                row("press 2 to 'Enter the Power Armor' ticked (mission stage 60)", st - p2, "press2_objective", where["notify"])
        if "work_start" in e:
            row("press 2 to our suit-on work started (early timer)", e["work_start"] - p2, None, "TIMER_PRESS2_WORK")
        if "step40" in e:
            row("press 2 to entry step started", e["step40"] - p2, None, where["step40"])
        if "press2_end" in e:
            row("press 2 to controls free", e["press2_end"] - p2, "press2_free", f"{where['p2timer']} / {where['release']}")
        if "before_read" in e and "step40" in e:
            row("  of which: the 'before' reading (diagnostic line)", e["before_read"] - e["step40"], None, where["before"])
        if "no_fall" in e and "before_read" in e:
            row("  of which: fade wait + pieces + race (to the fall perk line)", e["no_fall"] - e["before_read"], None,
                f"{where['wait']}, {where['equip']}")
        if "hud" in e:
            row("press 2 to pieces on (fall perk line)", e.get("no_fall", e["hud"]) - p2, "press2_pieces_on", where["equip"])
            row("press 2 to dials handed over (hud_handoff)", e["hud"] - p2, "press2_dials", where["hud"])
        if "entered" in e:
            row("press 2 to 'entered' line (entry function returned)", e["entered"] - p2, "press2_free", where["fadein"])
        span = black_span(frames, p2 + off, e.get("entered", p2 + 15) + off + 2.0) if frames else None
        if span:
            fb, lb, fl, ll = span["first_black"], span["last_black"], span["first_lit_after"], span["last_lit_before"]
            row(f"frames: last lit frame before black ({ll[2] if ll else 'n/a'})", (ll[0] - off - p2) if ll else None, None, where["step40"])
            row(f"frames: first black frame ({fb[2]})", fb[0] - off - p2, None, where["wait"])
            row(f"frames: last black frame ({lb[2]})", lb[0] - off - p2, None, where["fadein"])
            if fl:
                row(f"frames: suit seen, first lit frame after black ({fl[2]})", fl[0] - off - p2, "press2_pieces_on", where["fadein"])
                if ll:
                    row("frames: screen dark for (between lit frames)", fl[0] - ll[0], None, "ours only: Fallout 4 has no black screen here")
        md += rows + [""]
        if "step40" in e and "hud" in e:
            md.append(f"Own suit-on work this entry (entry step started to dials): {e['hud'] - e['step40']:.2f} s. "
                      f"Standing still before it: {e['step40'] - p2:.2f} s.")
            md.append("")
    md += ["## Reading the table", "",
           "- Fallout 4 fills its 7.1 s with the climb-in animation and puts the pieces on at the end of it.",
           "- A positive difference on 'pieces on', 'dials' or 'suit seen' is time ours adds on top of Fallout 4's.",
           f"- The settle timer ({where['settle']}) only writes a later log line; it holds nothing up.",
           "- The 1 s check (POLL_S) does not free a press; it is only the 20 s backstop.", ""]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))
    return 0


def sec_to_clock(s: float) -> str:
    s %= 86400.0
    return f"{int(s // 3600):02d}:{int(s % 3600 // 60):02d}:{s % 60:06.3f}"


if __name__ == "__main__":
    raise SystemExit(main())
