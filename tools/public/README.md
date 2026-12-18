# V-Labs Ender 3

A reworked Ender 3: a reliable, fast and accurate machine running RepRapFirmware on a Fly E3 board over WiFi, with no Raspberry Pi or Klipper needed.

Printables page (photos, makes, comments): <https://www.printables.com/model/591767-v-labs-ender-3>
More videos and pictures: <https://imgur.com/gallery/v-labs-ender-3-tfMTCNd>

![V-Labs Ender 3](images/Ender%203%201.png)

## What's changed from stock

- **Printhead**: direct-drive dual-gear extruder that reuses the stock hotend and hotend fan. Upgraded 5015 part-cooling fan and duct. Inductive probe or BLTouch replaces the Z switch and runs mesh compensation.
- **Bed**: TPU springs and high-friction knobs that don't drift from vibration.
- **Electronics**: Fly E3 Pro V3 (outdated) or Fly E3 Ultra board running RepRapFirmware with WiFi. Faster, quieter, configured from the browser.
- **Cable management**: cable chains on X, Y and Z, plus a board enclosure and cable trays.
- **Filament runout sensor**.

## Repository layout

| Folder | Contents |
|---|---|
| [`stl/`](stl) | Print-ready STLs. `Printhead 2.2/` is current; `OLD/` holds earlier printhead versions |
| [`cad/`](cad) | Autodesk Inventor project. Open `cad/Ender 3.ipj`, then `cad/Ender 3.iam` for the full machine |
| [`cad/Ender 3 Mods/`](cad/Ender%203%20Mods) | Source parts for every mod (printhead, bed, cable chain, electronics, tool probe, purge/wiper, misc) |
| [`cad/Ender-3 Parts/`](cad/Ender-3%20Parts) | Stock Ender-3 reference models (SolidWorks, from Creality's open-source release) |
| [`firmware/`](firmware) | SD-card-ready RepRapFirmware packages for the Fly E3 Pro V3 and Fly E3 Ultra. See [firmware/README.md](firmware/README.md) |
| [`slicer/orcaslicer/`](slicer/orcaslicer) | OrcaSlicer machine, process (0.2 / 0.4, normal and vase) and filament (PLA, PETG, ABS, TPU) presets |
| [`images/`](images) | Renders and photos |

## Bill of materials

**Printhead (minimum)**
- 17× M3 heat-set inserts (4 of them 5 mm long or shorter)
- 7× M3×8, 3× M3×12, 1× M3×16, 2× M3×20, 2× M3×25 socket head cap screws
- Dual-drive extruder
- Improved heat break
- 3D Touch / BLTouch **or** Voron-style TL-Q5MC2-Z inductive probe
- 5015 fan
- Short PTFE tube, 50–55 mm

**Bed**
- 1× M4×25–26 mm flat head cap screw (shorter than usual, for chain clearance)
- Magnetic bed + textured PEI sheet

**Cable chains, board enclosure, filament switch**
- 20×20 cable chain: 49 centre links, 6 end links ([model](https://www.printables.com/model/605511-cable-chain-20x20x20mm))
- 22× M3×8 flat head screws
- 24× M3 heat-set inserts
- 9× M3×8 socket head cap screws
- 7× M3 rotating T-nuts

**Filament runout detector**
- 2× PC4-M6 fittings
- 1× V-155-1C25 switch
- 1× bearing, 5 mm ID × 10 mm OD × 4 mm wide

If the fan shroud softens near the hotend, print it in ABS.

## Firmware

The boards run [TeamGloomy's RepRapFirmware port](https://teamgloomy.github.io) for STM32 boards. Wiring and first-time setup guides:
[Fly E3 Pro V3](https://teamgloomy.github.io/fly_e3_pro_v3_connected_wifi_3_5.html) ·
[Fly E3 Ultra](https://teamgloomy.github.io/fly_e3_ultra_connected_wifi_3_5.html).
Read the official guide first, then use the preconfigured files in [`firmware/`](firmware).

## Licence

The V-Labs designs (CAD, STLs, images, configs, presets) are licensed under
[CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/), the same as on Printables.
Third-party parts keep their own licences; see [LICENSE.md](LICENSE.md).
