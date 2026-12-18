"""RRFarm - centralized manager for a farm of RepRapFirmware printers.

Run from the repo root with::

    .venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

Features:
  * Dashboard with live status of every printer
  * Push macros / arbitrary files to many printers at once
  * Push firmware packages (files + the right M997 update commands)
"""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import dwc_proxy
from . import firmware_package as fwp
from . import flasher
from .printer_client import Printer, PrinterClient, PrinterError

BASE_DIR = Path(__file__).resolve().parent       # app/ (templates, static)
ROOT_DIR = BASE_DIR.parent                       # repo root (config, firmware/)
CONFIG_PATH = ROOT_DIR / "config.json"                  # your printers (not in git)
EXAMPLE_CONFIG_PATH = ROOT_DIR / "config.example.json"  # template used until you make one


def _from_root(raw: str) -> Path:
    p = Path(raw)
    return p if p.is_absolute() else (ROOT_DIR / p)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Serve DWC locally per printer; see dwc_proxy.py for why.
    dwc_proxy.start_in_thread(get_printers(), dwc_default_dir(), ROOT_DIR)
    yield


app = FastAPI(title="RRFarm", lifespan=lifespan)
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
(static_dir := BASE_DIR / "static").mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


# --------------------------------------------------------------------------- #
# Config
# --------------------------------------------------------------------------- #
def load_config() -> dict:
    path = CONFIG_PATH if CONFIG_PATH.exists() else EXAMPLE_CONFIG_PATH
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def get_printers() -> list[Printer]:
    cfg = load_config()
    return [Printer(**p) for p in cfg.get("printers", [])]


def get_printer(printer_id: str) -> Printer | None:
    return next((p for p in get_printers() if p.id == printer_id), None)


def firmware_base_dir() -> Path:
    return _from_root(load_config().get("firmware_packages_dir", "firmware"))


def dwc_default_dir() -> Path:
    """Local copy of the printers' 0:/www, used by the DWC proxy."""
    return _from_root(load_config().get("dwc_dir", "firmware/fly-e3-pro-v3/sd/www"))


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "request": request,
            "printers": get_printers(),
            "dwc_ports": dwc_proxy.active_ports,
        },
    )


@app.get("/push", response_class=HTMLResponse)
async def push_page(request: Request):
    return templates.TemplateResponse(
        request,
        "push.html",
        {"request": request, "printers": get_printers()},
    )


@app.get("/firmware", response_class=HTMLResponse)
async def firmware_page(request: Request):
    packages = fwp.list_packages(firmware_base_dir())
    pkg_view = [
        {
            "name": pkg.name,
            "counts": _category_counts(pkg),
        }
        for pkg in packages
    ]
    return templates.TemplateResponse(
        request,
        "firmware.html",
        {"request": request, "printers": get_printers(), "packages": pkg_view},
    )


# --------------------------------------------------------------------------- #
# API: status
# --------------------------------------------------------------------------- #
@app.get("/api/status")
async def api_status():
    printers = get_printers()
    results = await asyncio.gather(
        *(_safe_status(p) for p in printers), return_exceptions=False
    )
    return JSONResponse({p.id: r for p, r in zip(printers, results)})


async def _safe_status(printer: Printer) -> dict:
    try:
        async with PrinterClient(printer) as c:
            data = await c.status()
        data["online"] = True
        data["error"] = None
        return data
    except (PrinterError, Exception) as e:  # noqa: BLE001 - report any failure
        return {"online": False, "error": str(e)}


# --------------------------------------------------------------------------- #
# API: push files (macros / arbitrary uploads)
# --------------------------------------------------------------------------- #
@app.post("/api/push")
async def api_push(
    printer_ids: list[str] = Form(...),
    target_dir: str = Form("0:/macros"),
    files: list[UploadFile] = Form(...),
):
    payloads: list[tuple[str, bytes]] = []
    for f in files:
        content = await f.read()
        remote = _join_remote(target_dir, Path(f.filename).name)
        payloads.append((remote, content))

    printers = [p for p in get_printers() if p.id in printer_ids]
    results = await asyncio.gather(
        *(_push_to_printer(p, payloads) for p in printers)
    )
    return JSONResponse({p.id: r for p, r in zip(printers, results)})


async def _push_to_printer(
    printer: Printer, payloads: list[tuple[str, bytes]]
) -> dict:
    try:
        async with PrinterClient(printer) as c:
            for remote, content in payloads:
                await c.upload(remote, content)
        return {"ok": True, "uploaded": [r for r, _ in payloads], "error": None}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "uploaded": [], "error": str(e)}


# --------------------------------------------------------------------------- #
# API: push firmware package
# --------------------------------------------------------------------------- #
@app.post("/api/firmware")
async def api_firmware(
    printer_ids: list[str] = Form(...),
    package: str = Form(...),
    categories: list[str] = Form(...),
):
    pkg = fwp.scan_package(firmware_base_dir() / package)
    if pkg is None:
        return JSONResponse(
            {"error": f"firmware package '{package}' not found"}, status_code=404
        )

    cats = set(categories) - {"sys"}  # config files are per-printer; never bulk-pushed
    if not pkg.selected(cats):
        return JSONResponse(
            {"error": "no files match the selected categories"}, status_code=400
        )

    # Printers are updated one at a time: a bad package then stops after the
    # first failure instead of taking the whole farm down.
    results: dict[str, dict] = {}
    for p in [p for p in get_printers() if p.id in printer_ids]:
        results[p.id] = await flasher.flash_printer(p, pkg, cats)
        if not results[p.id]["ok"]:
            break
    return JSONResponse(
        {"commands": pkg.update_commands(cats), "results": results}
    )


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _join_remote(target_dir: str, filename: str) -> str:
    return target_dir.rstrip("/") + "/" + filename


def _category_counts(pkg: fwp.FirmwarePackage) -> dict[str, int]:
    counts: dict[str, int] = {}
    for f in pkg.files:
        counts[f.category] = counts.get(f.category, 0) + 1
    return counts
