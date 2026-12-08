# Firmware

`manba_one_V2.21_firmware.bin` is the image inside `ManbaOne_V2.21.exe`
(offset `0x1712f0`). V2.21 is the latest from
[Manba's page](https://www.manba.cc/pages/manba-one-connection-of-switch2)
and their [Google Drive folder](https://drive.google.com/drive/folders/1xQXh8jabB7FnKUf2rDNfSlkkE3Q-S1qu)
(checked 2026-11-27). No other V2 build was found anywhere.

| File | SHA-256 |
| --- | --- |
| `ManbaOne_V2.21.exe` | `8ee648c9d5edbc34632089fef045205fa88e7ad1cae28e077c879b54e1f59f84` |
| FOT image (first 422,912 bytes) | `a2f6a5a8c71b861921c652abe8c5376c7cc229a85514cfe1ee01d43c71fae714` |

The rest of the `.bin` is zero padding.

[MAP.md](MAP.md) maps what the firmware does and where.

## Layout

| Range | Contents |
| --- | --- |
| `0x00000` | FOT header: chip `EPIC`, hardware ID, version 221, CRCs |
| `0x00200` | `XCOD`: RISC-V code, scrambled |
| `0x52800` | `XRES`: unused voice prompts and EQ presets |
| `0x66200` | copy of the header |
| `0x66400` | flash header: boot code, region table, Bluetooth names |

## Decoding

* Main chip `ZC32RF1M`, a Bluetrum RISC-V part ([bluetrum-tools](https://github.com/kagaimiq/bluetrum-tools)).
* Each 512-byte block is XORed with an LFSR seeded by the section key and
  the block CRC. `XCOD` key `0xC4816401`, `XRES` key `0`.
* `python tools\firmware_tool.py unpack updater\ManbaOne_V2.21.exe out`
  writes `xcod.bin` (runs at `0x10000000`), `xres.bin` and `boot.bin`.

## Not signed

* The updater, the image and the boot code only use CRC16s and a fixed key.
* The SHA-256 and P-192 code in the firmware is for Bluetooth pairing.
* So any rebuilt image is accepted, and so is a broken one. If the main
  firmware stops booting, the update mode is gone too and only the Bluetrum
  ROM UART bootloader is left (needs wires).

## Update checks

* `FOT` magic, header CRC16, chip `EPIC`, product key.
* Header CRCs equal to the installed ones: refused as already installed.
  The modded updater flips one byte (`0x1ae8`) so the PC side allows it.
* `firmware_tool.py patch` recomputes every CRC; rebuilding unchanged gives
  the same bytes.
* Seen on a controller (2026-12-09), cause unknown: three writes in a row failed with "Upgrade
  error[1], please try again!" and the controller kept coming up in update mode. The next write
  worked and it started normally. The failed ones were stock over stock and the one that worked
  was another firmware, but stock over stock has worked many times before, so that is not the
  cause. Update mode stays available after such a failure: write again.

## Contents

* No screen pictures (they are in the screen chip).
* Bluetooth names: `Manba One BFM`, `Pro Controller`, `Xbox Wireless Controller`, ...
* USB devices: Xbox 360 `045e:028e`, Switch Pro `057e:2009`, HID `0079:181c`,
  update disk `8087:1024`.
* `BTP-KP50A BFM`: the BETOP KP50 shares this platform.
* Browse everything: `python tools\firmware_tool.py resources updater\ManbaOne_V2.21.exe out`.

## Screen link

* Main to screen: 21-byte `55 AA` frame with state and buttons.
* Screen to main: `A5 5A ...` commands (settings, rumble, mapping, macros,
  `0D` menu flag, power off, reset).
* `0D AA` makes V2.21 blank its output while the menu is open; the
  pass-through patch removes that.

## Manba One V1 (KM008)

* [`KM008_V2.56.exe`](https://cdn.shopify.com/s/files/1/0624/1465/1626/files/KM008_V2.56.exe?v=1716797534)
  uses the same updater, hardware ID and key.
* No `0D` command, so it never blanked output while in the menu.
* Do not flash it on a V2.

## Related

* Anbernic RG G01: same code key, separate screen firmware (see [screen/README.md](../screen/README.md)).
* Fantech WGP15 updaters ([V1.4](https://fantechworld.com.au/pages/download-console),
  [V1.5](https://fantechworld.com/pages/download-console)): same updater, other
  hardware ID. Never flash them on a Manba.
* Earlier work: [LopeKinz/Manba-One-V2-Firmware-tools](https://github.com/LopeKinz/Manba-One-V2-Firmware-tools).
