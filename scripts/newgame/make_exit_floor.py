"""Build and check FO4SFExitFloor.esm via dotnet/NewGame ExitFloorBuilder (offline only).

FO4SFExitFloor.esm is an add-only plugin mastered solely on Starfield.esm carrying:
  - CELL 0x000800 FO4SF_ExitFloorHoldingCell (interior holding cell; 0 exterior CELL / 0 WRLD records)
  - REFR 0x000801 FO4SF_ExitFloorBoxRef (persistent initially-disabled CollisionMarker 0x000021 with Fallout 4's
    Vault 111 elevator collision platform XPRM half-extents converted / 70: 4.5330 x 4.9519 x 0.1887 m)
  - GLOB 0x000802 FO4SF_ExitFix1OnlyMode (constant: 0 = full Fixes 1-5 bundle, 1 = Fix-1-only single-system port test)
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PROJECT = os.path.join(REPO, "dotnet", "NewGame")
DEFAULT_PLUGIN = "FO4SFExitFloor.esm"
DEFAULT_STARFIELD = r"D:\SteamLibrary\steamapps\common\Starfield\Data\Starfield.esm"


def _run_tool(exe_or_dotnet_cmd):
    print("+ " + " ".join(exe_or_dotnet_cmd))
    r = subprocess.run(exe_or_dotnet_cmd, capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    if r.returncode != 0:
        sys.stderr.write(r.stderr)
        sys.exit(f"exit-floor builder exited {r.returncode}")
    return r


def tool_prefix(tool_exe=None):
    if tool_exe:
        return [os.path.abspath(tool_exe)]
    return ["dotnet", "run", "--project", PROJECT, "--"]


def cmd_stage(a):
    out_dir = os.path.abspath(a.out)
    sf_esm = os.path.abspath(a.starfield)
    fix1_str = "1" if a.fix1_only else "0"
    prefix = tool_prefix(a.tool_exe)
    _run_tool(prefix + ["write-exit-floor", sf_esm, out_dir, "--plugin", a.plugin, "--fix1-only", fix1_str])
    plugin_path = os.path.join(out_dir, a.plugin)
    _run_tool(prefix + ["check-exit-floor", plugin_path, sf_esm, "--plugin", a.plugin, "--fix1-only", fix1_str])
    return 0


def cmd_check(a):
    plugin_path = os.path.abspath(a.plugin_path)
    sf_esm = os.path.abspath(a.starfield)
    cmd = tool_prefix(a.tool_exe) + ["check-exit-floor", plugin_path, sf_esm]
    if a.fix1_only is not None:
        cmd += ["--fix1-only", "1" if int(a.fix1_only) else "0"]
    _run_tool(cmd)
    return 0


def cmd_selftest(a):
    scratch = os.path.abspath(a.scratch)
    _run_tool(tool_prefix(a.tool_exe) + ["exit-floor-selftest", scratch])
    return 0


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    st = sub.add_parser("stage", help="Write and check FO4SFExitFloor.esm into an output folder outside Git and game.")
    st.add_argument("--out", required=True)
    st.add_argument("--starfield", default=DEFAULT_STARFIELD)
    st.add_argument("--plugin", default=DEFAULT_PLUGIN)
    st.add_argument("--fix1-only", action="store_true", help="Set FO4SF_ExitFix1OnlyMode = 1 for 1-system Fix 1 port test.")
    st.add_argument("--tool-exe", default=None, help="Prebuilt NewGame.exe path (avoids writing obj/bin inside worktree).")
    st.set_defaults(func=cmd_stage)

    ck = sub.add_parser("check", help="Check an existing FO4SFExitFloor.esm against Starfield.esm.")
    ck.add_argument("--plugin-path", required=True)
    ck.add_argument("--starfield", default=DEFAULT_STARFIELD)
    ck.add_argument("--fix1-only", type=int, choices=(0, 1), default=None)
    ck.add_argument("--tool-exe", default=None)
    ck.set_defaults(func=cmd_check)

    sf = sub.add_parser("selftest", help="Run synthetic ExitFloorBuilder self-test and mutation checks.")
    sf.add_argument("--scratch", required=True)
    sf.add_argument("--tool-exe", default=None)
    sf.set_defaults(func=cmd_selftest)
    return ap


def main(argv=None):
    ap = build_parser()
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
