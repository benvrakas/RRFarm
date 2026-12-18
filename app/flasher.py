"""Firmware updates for one printer: upload, flash, wait, verify.

Order follows TeamGloomy's procedure for the STM32 port:
  1. sanity checks (printer idle, package built for this board)
  2. upload the selected files (CRC-checked, retried)
  3. www: remove stale DWC files that the new index no longer references
  4. main board: ``M997 S0 P"firmware_<board>.bin"`` -> wait for reboot -> verify version
  5. WiFi module: ``M997 S1`` -> wait for the network to return -> verify version.
     If a ``runonce.g`` is given (the CLI uses ``secrets/runonce.g``), it is put in
     ``0:/sys/`` first: if the reflashed module forgets its stored networks (seen
     going from WiFi 1.x to 2.x+), a power cycle runs it and the printer rejoins.
     When the printer comes back by itself the file is removed again.

The ``sys`` category is never flashed from here: config.g etc. are per-printer.

CLI (from the repo root)::

    .venv\\Scripts\\python -m app.flasher p2 fly-e3-pro-v3 main www wifi
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Callable

import httpx

from . import firmware_package as fwp
from .printer_client import Printer, PrinterClient, PrinterError

RUNONCE = "0:/sys/runonce.g"
BUSY_STATES = {"processing", "paused", "pausing", "resuming", "simulating", "busy", "updating"}


async def _model(printer: Printer, key: str):
    async with PrinterClient(printer, timeout=10.0) as c:
        # flags "" = full values; "f" (frequent-only) omits network and board file names
        return await c.model(key, "")


async def _wait_offline(printer: Printer, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            async with httpx.AsyncClient(timeout=3.0) as c:
                await c.get(printer.base_url + "/rr_model", params={"key": "state.status"})
        except httpx.HTTPError:
            return True
        await asyncio.sleep(1.0)
    return False


async def _wait_online(printer: Printer, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            await _model(printer, "state.status")
            return True
        except Exception:  # noqa: BLE001 - keep polling until the deadline
            await asyncio.sleep(3.0)
    return False


async def _send_gcode(printer: Printer, command: str) -> None:
    """Fire a command that will take the printer/network down; don't expect a reply."""
    try:
        async with httpx.AsyncClient(base_url=printer.base_url, timeout=10.0) as c:
            await c.get("/rr_connect", params={"password": printer.password})
            await c.get("/rr_gcode", params={"gcode": command})
    except httpx.HTTPError:
        pass  # connection dropping right after the command is expected


async def flash_printer(
    printer: Printer,
    pkg: fwp.FirmwarePackage,
    categories: set[str],
    log: Callable[[str], None] = print,
    wifi_runonce: bytes | None = None,
) -> dict:
    categories = set(categories) - {"sys"}
    result: dict = {"ok": False, "uploaded": [], "deleted": [], "commands": [], "error": None}
    try:
        # 1. sanity checks -------------------------------------------------
        board = (await _model(printer, "boards"))[0]
        status = await _model(printer, "state.status")
        net = await _model(printer, "network")
        before = {
            "main": board.get("firmwareVersion"),
            "wifi": (net.get("interfaces") or [{}])[0].get("firmwareVersion"),
        }
        result["before"] = before
        log(f"{printer.name}: board {board.get('shortName')} RRF {before['main']} WiFi {before['wifi']}, status {status}")
        if status in BUSY_STATES:
            raise PrinterError(f"printer is {status}; not updating")

        main_f, wifi_f = pkg.main_file, pkg.wifi_file
        if "main" in categories:
            if main_f is None:
                raise PrinterError("package has no main-board firmware")
            expected = board.get("firmwareFileName")
            name = Path(main_f.remote_path).name
            if expected and name != expected:
                raise PrinterError(f"package firmware {name} does not match board ({expected})")
        if "wifi" in categories:
            if wifi_f is None:
                raise PrinterError("package has no WiFi firmware")
            expected = board.get("wifiFirmwareFileName")
            name = Path(wifi_f.remote_path).name
            if expected and name != expected:
                raise PrinterError(f"package WiFi firmware {name} does not match board ({expected})")

        # 2. uploads ---------------------------------------------------------
        files = pkg.selected(categories | ({"iap"} if "main" in categories else set()))
        # index.html last, so the web UI never points at files not yet uploaded
        files.sort(key=lambda f: f.remote_path.endswith("index.html.gz"))
        async with PrinterClient(printer) as c:
            for i, f in enumerate(files, 1):
                data = f.local_path.read_bytes()
                log(f"  upload {i}/{len(files)} {f.remote_path} ({len(data) // 1024} KB)")
                await c.upload(f.remote_path, data)
                result["uploaded"].append(f.remote_path)

            # 3. stale DWC files ---------------------------------------------
            if "www" in categories:
                keep = {f.remote_path.lower() for f in files if f.category == "www"}
                for path in await c.walk_files("0:/www"):
                    if path.lower() not in keep:
                        log(f"  delete stale {path}")
                        await c.delete(path)
                        result["deleted"].append(path)

        # 4. main board -----------------------------------------------------
        if "main" in categories:
            cmd = pkg.main_command()
            log(f"  {cmd}  (printer will reboot)")
            await _send_gcode(printer, cmd)
            result["commands"].append(cmd)
            await _wait_offline(printer, 60)
            if not await _wait_online(printer, 300):
                raise PrinterError("printer did not come back within 5 min after main-board update")
            version = (await _model(printer, "boards"))[0].get("firmwareVersion")
            log(f"  main board now RRF {version}")
            result["main_version"] = version
            if version == before["main"] and pkg.release.get("rrf") not in (None, version):
                raise PrinterError(f"main firmware still {version} after M997")

        # 5. WiFi module ----------------------------------------------------
        if "wifi" in categories:
            staged = False
            if wifi_runonce:
                async with PrinterClient(printer) as c:
                    if await c.exists(RUNONCE):
                        log(f"  {RUNONCE} already on the printer; leaving it, not staging ours")
                    else:
                        await c.upload(RUNONCE, wifi_runonce)
                        staged = True
                        log(f"  staged {RUNONCE} (rejoins WiFi on next power-up if the module forgets it)")
            cmd = pkg.wifi_command()
            log(f"  {cmd}  (network drops while the module is reflashed)")
            await _send_gcode(printer, cmd)
            result["commands"].append(cmd)
            await _wait_offline(printer, 60)
            if not await _wait_online(printer, 420):
                raise PrinterError(
                    "printer not back on the network 7 min after WiFi update; "
                    + ("power-cycle it so the staged runonce.g re-adds the network"
                       if staged else "check its screen/USB (M552, M587)")
                )
            if staged:
                async with PrinterClient(printer) as c:
                    if await c.exists(RUNONCE):
                        await c.delete(RUNONCE)
                        log(f"  removed staged {RUNONCE} (not needed)")
            net = await _model(printer, "network")
            version = (net.get("interfaces") or [{}])[0].get("firmwareVersion")
            log(f"  WiFi module now {version}")
            result["wifi_version"] = version

        result["ok"] = True
    except Exception as e:  # noqa: BLE001 - report any failure
        result["error"] = f"{type(e).__name__}: {e}"
        log(f"  FAILED: {result['error']}")
    return result


if __name__ == "__main__":
    import sys

    from . import main

    if len(sys.argv) < 4:
        sys.exit("usage: python -m app.flasher <printer-id> <package> <category> [category...]")
    printer = main.get_printer(sys.argv[1])
    pkg = fwp.scan_package(main.firmware_base_dir() / sys.argv[2])
    if printer is None or pkg is None:
        sys.exit("unknown printer or package")
    runonce = main.ROOT_DIR / "secrets" / "runonce.g"
    wifi_runonce = runonce.read_bytes() if runonce.exists() else None
    res = asyncio.run(flash_printer(printer, pkg, set(sys.argv[3:]), wifi_runonce=wifi_runonce))
    print(res)
    sys.exit(0 if res["ok"] else 1)
