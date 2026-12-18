"""Scan a RepRapFirmware release package and map each file to its SD-card
destination.

A package is one folder per board under ``firmware/``, with an ``sd/`` folder
that mirrors the printer's SD card::

    firmware/fly-e3-pro-v3/
        release.json                       (versions + source, informational)
        sd/
            firmware/firmware_e3pro3_f4.bin    -> 0:/firmware/  main board (M997 S0 P"...")
            firmware/WiFiModule_esp32.bin      -> 0:/firmware/  wifi module (M997 S1)
            firmware/stm32f4_iap_SBC.bin       -> 0:/firmware/  IAP loader (no M997)
            sys/*                              -> 0:/sys/       NEVER pushed automatically
            www/**                             -> 0:/www/       DWC web interface
        plugins/                           (DWC plugin zips, not uploaded)

Main-board images use TeamGloomy's per-board names (``firmware_<board>.bin``)
which must match ``boards[0].firmwareFileName`` reported by the printer; the
updater refuses to flash a mismatched image.  A legacy root ``firmware.bin`` is
still recognised but can't be board-checked.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

WIFI_NAMES = {"WiFiModule_esp32.bin", "WiFiModule_esp8266.bin", "WiFiModule_esp32eth.bin",
              "WiFiModule_esp32c5.bin", "DuetWiFiServer.bin"}


@dataclass
class PackageFile:
    local_path: Path
    remote_path: str       # destination on the SD card, e.g. 0:/firmware/firmware_e3pro3_f4.bin
    category: str          # "main" | "wifi" | "iap" | "sys" | "www"


@dataclass
class FirmwarePackage:
    name: str
    root: Path             # the SD-card mirror (``sd/``) inside the package
    files: list[PackageFile] = field(default_factory=list)
    release: dict = field(default_factory=dict)

    def selected(self, categories: set[str]) -> list[PackageFile]:
        return [f for f in self.files if f.category in categories]

    @property
    def main_file(self) -> PackageFile | None:
        return next((f for f in self.files if f.category == "main"), None)

    @property
    def wifi_file(self) -> PackageFile | None:
        return next((f for f in self.files if f.category == "wifi"), None)

    def main_command(self) -> str | None:
        m = self.main_file
        if m is None:
            return None
        return f'M997 S0 P"{Path(m.remote_path).name}"'

    def wifi_command(self) -> str | None:
        w = self.wifi_file
        if w is None:
            return None
        name = Path(w.remote_path).name
        # RRF picks the module's default file name itself; only pass P for others.
        return "M997 S1" if name.startswith("WiFiModule_") else f'M997 S1 P"{name}"'

    def update_commands(self, categories: set[str]) -> list[str]:
        """M997 commands for the selected categories, in TeamGloomy's order:
        main board first (it reboots), then the WiFi module."""
        cmds: list[str] = []
        if "main" in categories and self.main_command():
            cmds.append(self.main_command())
        if "wifi" in categories and self.wifi_command():
            cmds.append(self.wifi_command())
        return cmds


def _classify(rel: Path) -> tuple[str, str] | None:
    """Map a path relative to the SD root to (remote_path, category).
    Return None to skip the file."""
    parts = rel.parts
    name = rel.name
    if not parts:
        return None
    if parts[0] == "www":
        if name.endswith(".map.gz") or name.endswith(".map"):
            return None  # source maps: ~60% of DWC's size, never needed on the printer
        return ("0:/" + "/".join(parts), "www")
    if parts[0] == "sys":
        return ("0:/" + "/".join(parts), "sys")
    if not name.endswith(".bin"):
        return None
    if name in WIFI_NAMES:
        return (f"0:/firmware/{name}", "wifi")
    if "iap" in name.lower():
        return (f"0:/firmware/{name}", "iap")
    if name.startswith("firmware") and (rel == Path("firmware.bin") or parts[0] == "firmware"):
        return (f"0:/firmware/{name}", "main")
    return None


def scan_package(package_dir: Path) -> FirmwarePackage | None:
    """Find the SD-card mirror inside ``package_dir`` and enumerate its files."""
    package_dir = Path(package_dir)
    if not package_dir.is_dir():
        return None

    root = _find_firmware_root(package_dir)
    if root is None:
        return None

    release = {}
    rel_file = package_dir / "release.json"
    if rel_file.is_file():
        try:
            release = json.loads(rel_file.read_text(encoding="utf-8"))
        except ValueError:
            release = {}

    pkg = FirmwarePackage(name=package_dir.name, root=root, release=release)
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name == "desktop.ini":
            continue
        mapped = _classify(path.relative_to(root))
        if mapped is None:
            continue
        remote, category = mapped
        pkg.files.append(PackageFile(local_path=path, remote_path=remote, category=category))
    return pkg if pkg.files else None


def _find_firmware_root(start: Path) -> Path | None:
    """Locate the SD-card mirror inside a package folder.

    Matches names exactly (not via glob, which is case-insensitive on
    Windows and would mistake the ``firmware/`` subfolder for the root)."""
    if start.name in ("sd", "Firmware"):
        return start
    for name in ("sd", "Firmware"):
        if (start / name).is_dir():
            return start / name
    if (start / "firmware.bin").is_file() or (start / "sys").is_dir():
        return start
    # vendor zip layout: pkg/<anything>/Firmware
    for sub in sorted(start.rglob("*")):
        if sub.is_dir() and sub.name == "Firmware":
            return sub
    return None


def list_packages(base_dir: Path) -> list[FirmwarePackage]:
    """Discover firmware packages directly under ``base_dir``."""
    base_dir = Path(base_dir)
    packages: list[FirmwarePackage] = []
    if not base_dir.is_dir():
        return packages
    for child in sorted(base_dir.iterdir()):
        if not child.is_dir():
            continue
        pkg = scan_package(child)
        if pkg:
            packages.append(pkg)
    return packages
