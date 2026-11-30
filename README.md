# Manba One V2 Modder Tool

<img src="docs/manba_one_v2.webp" alt="Manba One V2 controller with its screen showing Reconnecting" width="360" align="right" />

Tools to mod and customize my [Manba One V2](https://s.click.aliexpress.com/e/_oEKvolv)
game controller: patched firmware updaters, and a window to build your own.

> [!WARNING]
> **EXPERIMENTAL.** Flashing firmware can leave a controller unusable. Use
> everything here at your own risk. Only the macro pass-through has been
> flashed so far (one controller, 2026-11-30). Please report what happens,
> good or bad, in [Issues](https://github.com/eried/ManbaOneV2/issues): which
> settings you used and what the controller did.

## Download

From [Releases](https://github.com/eried/ManbaOneV2/releases/latest):

| File | What it is |
| --- | --- |
| `ManbaOne_V2.21_macro_passthrough.exe` | Firmware V2.21 with macro pass-through: buttons and sticks keep reaching the PC/console while the screen menu is open, so a macro plays in the game while you record it. Flashed and working on one controller. |
| `ManbaOne_V2.21_Modder_EXPERIMENTAL.exe` | **Experimental.** A window that builds your own updater: macro pass-through, turbo speed, trigger press point, rumble strength, auto power-off, forced power-off hold, 1 ms polling, USB/Bluetooth names and (advanced) a custom 10-LED pattern. Load and save settings, or load them back from any updater it built. At the end it offers to start the new updater. |
| `ManbaOne_V2.21_modded_to_update_already_updated.exe` | Back to stock V2.21. |

## Flash

1. Turn the controller off and unplug it.
2. Hold the left stick down (LS) and plug in the USB cable. The PC shows a
   "Gamepad Updater" disk.
3. Run the updater and follow its steps.

To go back, do the same with
`ManbaOne_V2.21_modded_to_update_already_updated.exe`. More detail and the
risks: [updater/README.md](updater/README.md).

## What can't be changed (yet)

The screen pictures (background, boot logo, QR code), the menu words and LED
colour list, and the "hold HOME 3 s" menu timing live in the separate screen
chip, not in the main firmware. Nobody has a copy of the Manba screen
firmware yet; see [screen/README.md](screen/README.md).

## For developers

Python 3, from the repository root:

* `python tools\manba_modder.py`: the modder (same as the release `.exe`;
  `--help` for the command line).
* `python tools\firmware_tool.py --help`: list, unpack, patch and rebuild the
  firmware and updater; browse every resource; extract or replace screen images.
* `python tools\pad_logger.py`: record controller input and compare a macro's
  recording with its replay.
* `python tools\usb_watch.py`: shows which USB device the controller presents
  for each held button.

Research: [firmware/README.md](firmware/README.md) (image format, sources),
[firmware/MAP.md](firmware/MAP.md) (what the main firmware does and where),
[screen/README.md](screen/README.md), [tools/ghidra/README.md](tools/ghidra/README.md).
The pictures in `samples/screen` are test images; the screen images the tools
extract come from the sister Anbernic RG G01, not from the Manba.

## Roadmap

- [x] Identify, extract and decode the main firmware (Bluetrum, all checksums verified)
- [x] Rebuild a modified firmware that passes the controller's update checks
- [x] Send keypresses while recording a macro (`macro-passthrough`)
- [x] Modder window with tunable settings
- [x] Decode and replace screen images (proven on the sister Anbernic RG G01)
- [ ] Change the background and boot image (needs a dump of the Manba screen chip)
