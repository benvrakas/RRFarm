"""Async client for RepRapFirmware standalone boards (rr_* HTTP API).

Targets RRF 3.x running in standalone/WiFi mode (e.g. Fly E3 Pro v3),
which exposes the classic rr_connect / rr_upload / rr_gcode / rr_model
endpoints over HTTP rather than the DSF REST API.
"""

from __future__ import annotations

import asyncio
import time
import zlib
from dataclasses import dataclass

import httpx


@dataclass
class Printer:
    id: str
    name: str
    host: str
    password: str = "reprap"
    dwc_port: int | None = None   # local port for the DWC proxy (default 8100+n)
    dwc_dir: str | None = None    # per-printer DWC www copy (default: config dwc_dir)

    @property
    def base_url(self) -> str:
        host = self.host
        if not host.startswith(("http://", "https://")):
            host = "http://" + host
        return host.rstrip("/")


class PrinterError(Exception):
    """Raised when a printer rejects a request or is unreachable."""


class PrinterClient:
    """One short-lived session against a single printer.

    Use as an async context manager so the rr_connect / rr_disconnect
    handshake is always balanced::

        async with PrinterClient(printer) as c:
            await c.upload("0:/macros/foo.g", data)
    """

    def __init__(self, printer: Printer, timeout: float = 15.0):
        self.printer = printer
        self._client = httpx.AsyncClient(
            base_url=printer.base_url,
            timeout=timeout,
            follow_redirects=True,
        )
        self._connected = False

    async def __aenter__(self) -> "PrinterClient":
        await self.connect()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def connect(self) -> None:
        try:
            resp = await self._client.get(
                "/rr_connect",
                params={"password": self.printer.password, "time": _now()},
            )
        except httpx.HTTPError as e:
            raise PrinterError(f"cannot reach {self.printer.host}: {e}") from e

        if resp.status_code != 200:
            raise PrinterError(
                f"{self.printer.host} returned HTTP {resp.status_code} on connect"
            )
        err = resp.json().get("err", 0)
        if err == 1:
            raise PrinterError(f"{self.printer.host}: wrong password")
        if err == 2:
            raise PrinterError(f"{self.printer.host}: no free sessions available")
        self._connected = True

    async def close(self) -> None:
        if self._connected:
            try:
                await self._client.get("/rr_disconnect")
            except httpx.HTTPError:
                pass
            self._connected = False
        await self._client.aclose()

    async def model(self, key: str = "", flags: str = "f") -> dict:
        """Fetch (part of) the object model via rr_model."""
        resp = await self._client.get(
            "/rr_model", params={"key": key, "flags": flags}
        )
        resp.raise_for_status()
        return resp.json().get("result", {})

    async def status(self) -> dict:
        """Return a normalized status summary used by the dashboard."""
        state = await self.model("state", "f")
        job = await self.model("job", "f")
        heat = await self.model("heat", "f")
        network = await self.model("network.name", "")
        boards = await self.model("boards", "")

        bed = _first_heater_temp(heat, "bed")
        tool = _first_heater_temp(heat, "tool")

        progress = None
        fp = (job or {}).get("file", {})
        file_size = fp.get("size")
        printed = (job or {}).get("filePosition")
        if file_size and printed is not None and file_size > 0:
            progress = round(100 * printed / file_size, 1)

        return {
            "status": (state or {}).get("status"),
            "job": fp.get("fileName"),
            "progress": progress,
            "bed_temp": bed,
            "tool_temp": tool,
            "name": network or (state or {}).get("machineMode"),
            "firmware": (boards or [{}])[0].get("firmwareVersion"),
        }

    async def upload(self, remote_path: str, data: bytes, retries: int = 3) -> None:
        """Upload raw bytes to a path on the SD card (rr_upload).

        Sends a CRC32 so the firmware rejects a corrupted transfer (the ESP32
        link on these boards does drop data), and retries failed attempts."""
        crc = f"{zlib.crc32(data) & 0xFFFFFFFF:08x}"
        # ~100 KB/s over these WiFi modules; allow plenty of time for big files.
        timeout = httpx.Timeout(connect=10.0, read=max(60.0, len(data) / 20_000), write=None, pool=30.0)
        last: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                resp = await self._client.post(
                    "/rr_upload",
                    params={"name": remote_path, "time": _now(), "crc32": crc},
                    content=data,
                    headers={"Content-Type": "application/octet-stream"},
                    timeout=timeout,
                )
                resp.raise_for_status()
                err = resp.json().get("err", 0)
                if err == 0:
                    return
                last = PrinterError(f"upload of {remote_path} failed (err={err})")
            except (httpx.HTTPError, ValueError) as e:
                last = PrinterError(f"{type(e).__name__}: {e}")
            await asyncio.sleep(2 * attempt)
        raise PrinterError(f"upload of {remote_path} failed after {retries} attempts: {last}")

    async def _get(self, path: str, params: dict, retries: int = 4) -> httpx.Response:
        """GET with retries: the WiFi link on these boards drops requests."""
        last: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                resp = await self._client.get(path, params=params)
                resp.raise_for_status()
                return resp
            except httpx.HTTPError as e:
                last = e
                await asyncio.sleep(2 * attempt)
        raise PrinterError(f"GET {path} failed after {retries} attempts: {type(last).__name__}: {last}")

    async def filelist(self, directory: str) -> list[dict]:
        """All entries in a directory (follows rr_filelist paging)."""
        out: list[dict] = []
        first = 0
        while True:
            resp = await self._get("/rr_filelist", {"dir": directory, "first": first})
            data = resp.json()
            if "files" not in data:
                return out
            out.extend(data["files"])
            first = data.get("next", 0)
            if not first:
                return out

    async def walk_files(self, directory: str) -> list[str]:
        """Recursive list of file paths under ``directory``."""
        paths: list[str] = []
        for entry in await self.filelist(directory):
            full = directory.rstrip("/") + "/" + entry["name"]
            if entry["type"] == "d":
                paths.extend(await self.walk_files(full))
            else:
                paths.append(full)
        return paths

    async def download(self, remote_path: str) -> bytes:
        """Download a file from the SD card (rr_download), with retries."""
        resp = await self._get("/rr_download", {"name": remote_path})
        return resp.content

    async def exists(self, remote_path: str) -> bool:
        """True if ``remote_path`` is a file on the SD card."""
        directory, _, name = remote_path.rpartition("/")
        return any(e["name"].lower() == name.lower() and e["type"] == "f"
                   for e in await self.filelist(directory))

    async def delete(self, remote_path: str) -> None:
        resp = await self._get("/rr_delete", {"name": remote_path})
        if resp.json().get("err", 0) != 0:
            raise PrinterError(f"delete of {remote_path} failed")

    async def gcode(self, command: str) -> str:
        """Queue a G-code command and return the immediate reply text."""
        resp = await self._client.get("/rr_gcode", params={"gcode": command})
        resp.raise_for_status()
        reply = await self._client.get("/rr_reply")
        return reply.text


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def _first_heater_temp(heat: dict, kind: str):
    """Pull a representative current temperature out of the heat model."""
    if not heat:
        return None
    sensors = heat.get("heaters", [])
    if kind == "bed":
        beds = heat.get("bedHeaters", [])
        idx = next((i for i in beds if i >= 0), None)
        if idx is not None and idx < len(sensors):
            return _round_temp(sensors[idx].get("current"))
        return None
    # tool: first non-bed heater
    bed_idxs = set(i for i in heat.get("bedHeaters", []) if i >= 0)
    for i, h in enumerate(sensors):
        if i not in bed_idxs:
            return _round_temp(h.get("current"))
    return None


def _round_temp(v):
    return round(v, 1) if isinstance(v, (int, float)) else v
