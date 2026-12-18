"""Local Duet Web Control host + rr_* API proxy, one port per printer.

Why: the STM32 + ESP32 WiFi boards (Fly E3 Pro v3 etc.) drop or 503 large
transfers when the browser fetches DWC's ~2 MB of JS/CSS in parallel, so the
web interface often fails to load even though the API works fine.

This serves the DWC files from a local copy of the printer's ``www`` folder and
forwards only the ``rr_*`` API requests to the printer.  DWC connects to
``location.host`` by default, so opening ``http://<this-pc>:<dwc_port>/`` gives
a normal DWC session for that printer -- no CORS or printer config changes.

Run standalone with ``python -m app.dwc_proxy``, or let ``main.py`` start it in a
background thread alongside the dashboard.
"""

from __future__ import annotations

import logging
import mimetypes
import socket
import threading
from pathlib import Path

import httpx
import uvicorn
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

from .printer_client import Printer

log = logging.getLogger("rrfarm.dwc")

DEFAULT_PORT_BASE = 8100

# Headers that must not be forwarded across a proxy hop.
_HOP = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailer", "trailers", "transfer-encoding", "upgrade", "host",
}

mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("font/ttf", ".ttf")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")


class _Target:
    """One printer behind one local port."""

    def __init__(self, printer: Printer, www: Path):
        self.printer = printer
        self.www = www.resolve()
        # Keep concurrency to the printer low: the ESP32 link is the weak spot.
        # Two connections lets DWC keep polling while an upload is running.
        self.client = httpx.AsyncClient(
            base_url=printer.base_url,
            timeout=httpx.Timeout(connect=5.0, read=120.0, write=None, pool=60.0),
            limits=httpx.Limits(max_connections=2, max_keepalive_connections=0),
        )


def _resolve_port(printer: Printer, index: int) -> int:
    return printer.dwc_port or (DEFAULT_PORT_BASE + index + 1)


def _resolve_www(printer: Printer, default_www: Path, base_dir: Path) -> Path:
    if printer.dwc_dir:
        p = Path(printer.dwc_dir)
        return p if p.is_absolute() else base_dir / p
    return default_www


class DwcProxyApp:
    """ASGI app that picks the printer from the local port the request hit."""

    def __init__(self, targets: dict[int, _Target]):
        self.targets = targets

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        port = (scope.get("server") or (None, None))[1]
        target = self.targets.get(port)
        request = Request(scope, receive)
        if target is None:
            response: Response = JSONResponse({"error": f"no printer on port {port}"}, 404)
        elif request.url.path.startswith("/rr_"):
            response = await _proxy(target, request)
        else:
            response = _static(target, request.url.path) or await _proxy(target, request)
        await response(scope, receive, send)


def _static(target: _Target, path: str) -> Response | None:
    """Serve a DWC file from the local www copy, preferring the .gz variant
    (RRF stores most of DWC gzipped). Unknown extension-less paths are DWC
    client-side routes and get index.html. Returns None to fall back to the
    printer (e.g. a file this local copy doesn't have)."""
    rel = path.lstrip("/") or "index.html"
    candidate = (target.www / rel).resolve()
    if target.www not in candidate.parents and candidate != target.www:
        return Response("Forbidden", 403)

    def send(file: Path, logical: str, gz: bool) -> Response:
        is_index = logical.endswith("index.html")
        headers = {
            "Cache-Control": "no-cache" if is_index else "public, max-age=604800",
        }
        if gz:
            headers["Content-Encoding"] = "gzip"
        media = mimetypes.guess_type(logical)[0] or "application/octet-stream"
        return FileResponse(file, media_type=media, headers=headers)

    gz = candidate.with_name(candidate.name + ".gz")
    if gz.is_file():
        return send(gz, rel, True)
    if candidate.is_file():
        return send(candidate, rel, False)
    if "." not in rel.rsplit("/", 1)[-1]:
        index = target.www / "index.html.gz"
        if index.is_file():
            return send(index, "index.html", True)
    return None


async def _proxy(target: _Target, request: Request) -> Response:
    url = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    headers = {k: v for k, v in request.headers.items() if k.lower() not in _HOP}
    has_body = request.method in ("POST", "PUT", "PATCH")
    req = target.client.build_request(
        request.method,
        url,
        headers=headers,
        # Streamed; httpx keeps the browser's Content-Length (RRF needs it
        # for rr_upload) instead of switching to chunked encoding.
        content=request.stream() if has_body else None,
    )
    try:
        upstream = await target.client.send(req, stream=True)
    except httpx.HTTPError as e:
        log.warning("%s %s -> %s failed: %s", request.method, url, target.printer.host, e)
        return JSONResponse(
            {"error": f"printer {target.printer.host} unreachable: {e}"}, 502
        )
    out_headers = {
        k: v for k, v in upstream.headers.items() if k.lower() not in _HOP
    }
    return StreamingResponse(
        upstream.aiter_raw(),
        status_code=upstream.status_code,
        headers=out_headers,
        background=BackgroundTask(upstream.aclose),
    )


# --------------------------------------------------------------------------- #
# Server lifecycle
# --------------------------------------------------------------------------- #
# printer id -> local port, for links on the dashboard
active_ports: dict[str, int] = {}


def _bind(port: int, host: str) -> socket.socket | None:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, port))
    except OSError as e:
        log.warning("DWC proxy: cannot bind port %s (%s); skipping", port, e)
        sock.close()
        return None
    sock.listen(64)
    sock.set_inheritable(True)
    return sock


def build_server(
    printers: list[Printer], default_www: Path, base_dir: Path, host: str = "0.0.0.0"
) -> tuple[uvicorn.Server, list[socket.socket]]:
    targets: dict[int, _Target] = {}
    sockets: list[socket.socket] = []
    active_ports.clear()
    for i, p in enumerate(printers):
        port = _resolve_port(p, i)
        www = _resolve_www(p, default_www, base_dir)
        if not (www / "index.html.gz").is_file() and not (www / "index.html").is_file():
            log.warning("DWC proxy: no DWC files in %s for %s; skipping", www, p.name)
            continue
        sock = _bind(port, host)
        if sock is None:
            continue
        targets[port] = _Target(p, www)
        sockets.append(sock)
        active_ports[p.id] = port
        log.warning("DWC proxy: %s (%s) -> http://localhost:%s/", p.name, p.host, port)
    config = uvicorn.Config(DwcProxyApp(targets), lifespan="off", log_level="warning")
    return uvicorn.Server(config), sockets


def start_in_thread(printers: list[Printer], default_www: Path, base_dir: Path) -> None:
    """Start the proxy on a daemon thread (no signal handlers off the main
    thread, so it doesn't interfere with the dashboard's uvicorn)."""
    server, sockets = build_server(printers, default_www, base_dir)
    if not sockets:
        return
    threading.Thread(
        target=server.run, kwargs={"sockets": sockets}, name="dwc-proxy", daemon=True
    ).start()


if __name__ == "__main__":
    from . import main  # reuse config loading

    logging.basicConfig(level=logging.INFO)
    server, sockets = build_server(
        main.get_printers(), main.dwc_default_dir(), main.ROOT_DIR
    )
    if sockets:
        server.run(sockets=sockets)
