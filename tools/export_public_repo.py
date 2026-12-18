"""Build the public V-Labs Ender 3 repo from this project's files.

    .venv\\Scripts\\python tools\\export_public_repo.py [OUT_DIR] [--push]

OUT_DIR defaults to %LOCALAPPDATA%\\RRFarm\\V-Labs-Ender-3 (outside Google
Drive, so the .git folder isn't synced). Everything except ``.git`` in OUT_DIR
is replaced on each run. With ``--push`` the result is committed and pushed if
anything changed.

What goes public:  CAD (minus Inventor OldVersions backups), STLs, pictures,
firmware packages (sys/ sanitised), OrcaSlicer presets, docs in tools/public/.
What never does:   the RRFarm app, config.json, backups/, .venv, desktop.ini.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CAD = ROOT / "hardware" / "ender-3" / "cad"
PUBLIC_DOCS = ROOT / "tools" / "public"
DEFAULT_OUT = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "RRFarm" / "V-Labs-Ender-3"

SKIP_NAMES = {"desktop.ini", "Thumbs.db", ".DS_Store"}
SKIP_DIRS = {"OldVersions"}


def copy_tree(src: Path, dst: Path, skip_dirs: set[str] = frozenset()) -> int:
    n = 0
    for p in sorted(src.rglob("*")):
        rel = p.relative_to(src)
        if any(part in SKIP_DIRS or part in skip_dirs for part in rel.parts) or p.name in SKIP_NAMES:
            continue
        target = dst / rel
        if p.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, target)
        n += 1
    return n


def sanitise_sys(sys_dir: Path) -> None:
    """Blank WiFi credentials and local addresses in RRF sys files."""
    cfg = sys_dir / "config.json"
    if cfg.is_file():
        d = json.loads(cfg.read_text(encoding="utf-8"))
        net = d.get("network", {})
        for k in ("ssid", "ssid_password", "password", "mac_address"):
            if k in net:
                net[k] = ""
        for k in ("ip", "gateway"):
            if k in net:
                net[k] = "0.0.0.0"
        cfg.write_text(json.dumps(d), encoding="utf-8")
    dwc = sys_dir / "dwc-settings.json"
    if dwc.is_file():
        d = json.loads(dwc.read_text(encoding="utf-8"))
        if "lastHostname" in d.get("main", {}):
            d["main"]["lastHostname"] = ""
        dwc.write_text(json.dumps(d), encoding="utf-8")
    run = sys_dir / "runonce.g"
    if run.is_file():
        run.write_text(
            re.sub(r'M587 S"[^"]*" P"[^"]*"', 'M587 S"YOUR-SSID" P"YOUR-PASSWORD"',
                   run.read_text(encoding="utf-8")),
            encoding="utf-8",
        )


def leak_check(out: Path) -> list[str]:
    """Refuse to publish if anything that looks private slipped through."""
    bad = []
    patterns = [
        re.compile(rb"192\.168\.\d+\.\d+"),
        re.compile(rb'"ssid(_password)?"\s*:\s*"[^"]+'),
        re.compile(rb'M587 S"(?!YOUR-SSID)'),
        re.compile(rb"benvrakas@|C:\\\\Users\\\\benvr", re.I),
    ]
    text_ext = {".g", ".json", ".txt", ".md", ".csv", ".ini", ".cfg", ".info", ".ipj"}
    for p in out.rglob("*"):
        if ".git" in p.parts or not p.is_file() or p.suffix.lower() not in text_ext:
            continue
        data = p.read_bytes()
        for pat in patterns:
            if pat.search(data):
                bad.append(f"{p.relative_to(out)}: matches {pat.pattern!r}")
    return bad


def build(out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for child in out.iterdir():
        if child.name == ".git":
            continue
        shutil.rmtree(child) if child.is_dir() else child.unlink()

    counts = {}
    # CAD: Inventor project kept intact (relative references), STLs and pics lifted out
    mods = CAD / "Ender 3 Mods"
    counts["cad"] = copy_tree(CAD, out / "cad", skip_dirs={"STL", "Pics"})
    counts["stl"] = copy_tree(mods / "STL", out / "stl")
    counts["images"] = copy_tree(mods / "Pics", out / "images")
    # STLs that live next to their part files
    for stl_dir in mods.rglob("STL"):
        if stl_dir != mods / "STL" and stl_dir.is_dir():
            counts["stl"] += copy_tree(stl_dir, out / "stl" / stl_dir.parent.name)
    # firmware packages
    for pkg in sorted((ROOT / "firmware").iterdir()):
        if pkg.is_dir():
            counts[f"firmware/{pkg.name}"] = copy_tree(pkg, out / "firmware" / pkg.name)
            sanitise_sys(out / "firmware" / pkg.name / "sd" / "sys")
    counts["slicer"] = copy_tree(ROOT / "slicer", out / "slicer")
    # docs (README, LICENSE, .gitattributes, ...)
    counts["docs"] = copy_tree(PUBLIC_DOCS, out)
    for k, v in counts.items():
        print(f"  {k:28s} {v} files")

    problems = leak_check(out)
    if problems:
        print("LEAK CHECK FAILED - not publishing:")
        print("\n".join("  " + p for p in problems))
        sys.exit(1)
    print("  leak check passed")


def git(out: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(out), *args], check=True,
                          capture_output=True, text=True).stdout


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = Path(args[0]) if args else DEFAULT_OUT
    print(f"exporting to {out}")
    build(out)
    if "--push" in sys.argv:
        git(out, "add", "-A")
        if not git(out, "status", "--porcelain").strip():
            print("no changes")
            return
        msg = os.environ.get("EXPORT_MESSAGE", "Update from RRFarm export")
        git(out, "commit", "-q", "-m", msg)
        print(git(out, "push", "-q", "origin", "HEAD") or "pushed")


if __name__ == "__main__":
    main()
