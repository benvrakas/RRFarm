# Firmware

One folder per board. Each `sd/` folder mirrors the printer's SD card.

| Package | Board | RepRapFirmware | WiFi module | Duet Web Control |
|---|---|---|---|---|
| [`fly-e3-pro-v3/`](fly-e3-pro-v3) | Fly E3 Pro V3 (STM32F4) | 3.6.4 | 3.1.2 | 3.6.4 |
| [`fly-e3-ultra/`](fly-e3-ultra) | Fly E3 Ultra (STM32H723) | 3.7.0 | 3.1.0 | 3.7.0 |

Binaries come unmodified from TeamGloomy's releases
(<https://github.com/gloomyandy/RepRapFirmware/releases>, tags `v3.6.4` and `v3.7.0`,
`STM32RepRapFirmwareWiFi.zip`). The source code for each release is at the same tag. Each package's
`release.json` records exactly what it contains.

```
sd/
  firmware/firmware_<board>.bin   main-board firmware
  firmware/WiFiModule_esp32.bin   WiFi module firmware
  firmware/*_iap_SBC.bin          IAP loader (only used in SBC mode)
  sys/                            config.g, homing, probe, pause/resume macros, board.txt, runonce.g
  www/                            Duet Web Control
plugins/ObjectCancel-1.3.1.zip    DWC plugin (install from DWC > Settings > Plugins)
```

## Fresh install

1. Follow the TeamGloomy wiring and setup guide for your board (linked in the main README).
2. Edit `sd/sys/runonce.g` and replace `YOUR-SSID` / `YOUR-PASSWORD` with your WiFi details.
   It runs once on first boot to save them to the WiFi module, then deletes itself.
3. Copy everything inside `sd/` to the root of a FAT32 SD card.
4. Copy `firmware/firmware_<board>.bin` to the card root as `firmware.bin`.
   The Fly bootloader flashes it on power-up (about 30 s) and renames it.
5. If the WiFi module has never been flashed with RRF WiFi firmware, send `M997 S1` over USB.
6. Check the IP address from your router (or `M552` over USB) and open it in a browser.

The configs are set up for this build: inductive probe on `zstop` (BLTouch lines are commented out
in `config.g`), filament sensor on `e1stop`, and 250 × 235 × 250 mm travel.
Check `config.g` against your own hardware, especially `M569` directions, the `G31` probe offset and
the `M307` heater tuning.

## Updating an existing printer (3.5.x or later)

1. Back up `0:/sys`.
2. Upload `firmware/firmware_<board>.bin`, `firmware/WiFiModule_esp32.bin` and the `www/` files
   (DWC > Files > System / Web, or upload the official release zip with DWC's *Install Update*).
3. Run `M997 S0 P"firmware_e3pro3_f4.bin"` (or `firmware_e3ultra_h723.bin`) and wait for the reboot.
4. Run `M997 S1` to update the WiFi module. The network drops for 1–2 minutes and saved networks are kept.

Upgrading from 3.5.x needed no `config.g` changes on this build. **Update the WiFi module too:**
with WiFi firmware 2.1.0, Duet Web Control often failed to load (large parallel downloads got cut
off, and `M122` showed `notrdy` errors climbing). WiFi firmware 3.1.2 fixed it.

For the Ultra on 3.7: HTTP is off by default (keep `M586 P0 S1`), a PanelDue on the serial port
is now `M575 P2` (was `P1`), and absolute moves outside the `M208` limits are errors.
