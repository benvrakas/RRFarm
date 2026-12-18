"""Back up a printer's SD-card config before changing it.

Saves ``0:/sys`` (config.g, runonce.g, macros it calls, board.txt, ...) plus the
board info and listings of ``0:/firmware`` and ``0:/www`` to
``backups/<printer-name>/<date>-<label>/``. ``backups/`` is not in git.

CLI (from the repo root)::

    .venv\\Scripts\\python -m app.backup p3 pre-3.6.4
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from pathlib import Path

from .printer_client import Printer, PrinterClient


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-") or "printer"


async def backup_printer(printer: Printer, root: Path, label: str = "backup", log=print) -> Path:
    out = root / _slug(printer.name) / f"{time.strftime('%Y-%m-%d')}-{label}"
    out.mkdir(parents=True, exist_ok=True)
    async with PrinterClient(printer, timeout=30.0) as c:
        boards = await c.model("boards", "")
        network = await c.model("network", "")
        (out / "boards.json").write_text(json.dumps(boards, indent=2), encoding="utf-8")
        (out / "network.json").write_text(json.dumps(
            {"name": network.get("name"),
             "interfaces": [{k: i.get(k) for k in ("type", "firmwareVersion", "mac", "actualIP")}
                            for i in network.get("interfaces", [])]}, indent=2), encoding="utf-8")
        for d in ("0:/firmware", "0:/www"):
            listing = await c.filelist(d)
            (out / f"{d[3:]}-listing.json").write_text(json.dumps(listing, indent=2), encoding="utf-8")
        files = await c.walk_files("0:/sys")
        for remote in files:
            data = await c.download(remote)
            local = out / remote[3:]
            local.parent.mkdir(parents=True, exist_ok=True)
            local.write_bytes(data)
        log(f"{printer.name}: {len(files)} files from 0:/sys -> {out}")
    return out


if __name__ == "__main__":
    import sys

    from . import main

    if len(sys.argv) < 2:
        sys.exit("usage: python -m app.backup <printer-id> [label]")
    printer = main.get_printer(sys.argv[1])
    if printer is None:
        sys.exit("unknown printer")
    asyncio.run(backup_printer(printer, main.ROOT_DIR / "backups",
                               sys.argv[2] if len(sys.argv) > 2 else "backup"))
