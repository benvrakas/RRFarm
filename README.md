# RRFarm

Tools and files for a small farm of RepRapFirmware Ender 3s (Fly E3 boards, WiFi, standalone mode).

## Layout

| Folder | What's in it |
|---|---|
| `app/` | RRFarm web app: dashboard, file push, firmware push, and the local DWC proxy |
| `config.json` | Your printer list (name, IP, password, local DWC port) and folder settings. Not in git: copy `config.example.json` to `config.json` and edit it. Until you do, the app uses the example. |
| `secrets/` | Not in git. `runonce.g` with your real WiFi `M587` line; the flasher stages it before a WiFi module update |
| `firmware/<board>/sd/` | Mirror of a printer's SD card for that board (`firmware.bin`, `firmware/`, `sys/`, `www/`, …) |
| `firmware/<board>/plugins/` | DWC plugin zips (installed through DWC, not pushed by RRFarm) |
| `hardware/ender-3/cad/` | Inventor project, mods, STLs (local only; published in [V-Labs-Ender-3](https://github.com/benvrakas/V-Labs-Ender-3)) |
| `slicer/orcaslicer/` | OrcaSlicer presets (local only; published in [V-Labs-Ender-3](https://github.com/benvrakas/V-Labs-Ender-3)) |

## Running the app

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Dashboard: <http://localhost:8000>

- **Dashboard**: live status of every printer in `config.json`.
- **Push**: upload macros or other files to several printers at once.
- **Firmware**: update printers from a `firmware/<board>` package (see below).

## Firmware updates

`firmware/<board>/release.json` records what each package contains and where it came from
(TeamGloomy's STM32 port: <https://github.com/gloomyandy/RepRapFirmware/releases>).
To refresh a package, download `STM32RepRapFirmwareWiFi.zip` from the release and replace
`sd/firmware/` (the board's `firmware_<board>.bin`, `WiFiModule_esp32.bin`, the IAP file)
and `sd/www/` (the DWC files, minus `*.map.gz`). Leave `sd/sys/` alone. Its `config.json` and `dwc-settings.json` hold WiFi details and
local IPs, so they are kept out of git; sanitised copies are in the V-Labs-Ender-3 repo.

Update one printer from the command line (or use the Firmware page):

```
.venv\Scripts\python -m app.flasher p2 fly-e3-pro-v3 main www wifi
```

What it does: checks the printer is idle and that the package matches the board
(`firmware_e3pro3_f4.bin` vs the board's `firmwareFileName`), uploads with CRC checks and
retries, removes stale DWC files, runs `M997 S0 P"firmware_<board>.bin"` and waits for the
reboot, then `M997 S1` for the WiFi module, and confirms the new versions. It never pushes
`sys/` (config.g etc. are per-printer); back those up first:

```
.venv\Scripts\python -m app.backup p3 pre-3.6.4
```

If `secrets/runonce.g` exists, the flasher copies it to `0:/sys/runonce.g` just before
`M997 S1`. Should the reflashed WiFi module forget its networks (likely when going from
WiFi 1.x to 2.x or later), power-cycle the printer: runonce.g re-adds the network and the
printer rejoins. If the printer comes back by itself, the flasher deletes the file again.

## Public repo (github.com/benvrakas/V-Labs-Ender-3)

The CAD, STLs, firmware packages and slicer presets are published from this folder by
`tools/export_public_repo.py`. Its README, LICENSE and `.gitattributes` live in `tools/public/`.

```
.venv\Scripts\python tools\export_public_repo.py --push
```

The script rebuilds the repo in `%LOCALAPPDATA%\RRFarm\V-Labs-Ender-3` (outside Google Drive),
skips Inventor `OldVersions` backups, blanks WiFi credentials and local IPs in `sys/`, and
refuses to publish if its leak check finds anything private. The RRFarm app, `config.json`
and `backups/` are never exported.

## DWC proxy ("Open DWC" links)

Before the 2026-11-21 update, WiFi module firmware 2.1.0 dropped or 503'd parallel downloads,
so Duet Web Control often wouldn't load from the printer. WiFi firmware 3.1.2 fixed that,
so the direct printer IPs work again. The proxy is kept as a fallback: RRFarm serves the DWC
files from `firmware/fly-e3-pro-v3/sd/www` and forwards only the `rr_*` API calls, one local
port per printer (`dwc_port` in `config.json`):

- VLE3 MAD 1 → <http://localhost:8101>
- VLE3 MAD 2 → <http://localhost:8102>

Keep the local `www` the same DWC version as the printers (currently 3.6.4).

## Licence

RRFarm's own code is MIT licensed (see `LICENSE`). The files under `firmware/` are
third-party: RepRapFirmware and Duet Web Control are GPL-3.0
(<https://github.com/gloomyandy/RepRapFirmware>, <https://github.com/Duet3D/DuetWebControl>).
