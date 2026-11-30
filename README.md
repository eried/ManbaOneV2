# Manba One V2 Modder Tool

<img src="docs/manba_one_v2.webp" alt="Manba One V2 controller" width="360" align="right" />

Tool to mod and customize my [Manba One V2](https://s.click.aliexpress.com/e/_oEKvolv) game controller.

> [!WARNING]
> **EXPERIMENTAL.** Flashing can leave the controller unusable. Use at your
> own risk. Only the macro pass-through has been flashed so far (one
> controller). Please report your results, good or bad, in
> [Issues](https://github.com/eried/ManbaOneV2/issues).

## Download

From [Releases](https://github.com/eried/ManbaOneV2/releases/latest):

* `ManbaOne_V2.21_macro_passthrough.exe`: V2.21 where buttons still reach the
  PC/console while the menu is open, so macros play while you record them.
* `ManbaOne_V2.21_Modder_EXPERIMENTAL.exe`: turbo speed, trigger point,
  rumble, auto power-off, polling, names, LEDs.
* `ManbaOne_V2.21_modded_to_update_already_updated.exe`: back to stock.

## Flash

1. Turn off and unplug the controller
2. Hold the left stick down (LS) and plug it in ("Gamepad Updater" disk)
3. Run the updater and follow the instructions

More in [updater/README.md](updater/README.md). Tools and source:
[tools/README.md](tools/README.md).

## Features & Roadmap

- [x] Identify/extract firmware
- [x] Upload firmware
- [x] Decode and rebuild the main firmware
- [x] Send keypresses when recording macro
- [x] Modder tool with tunable settings
- [ ] Change permanent image while using (needs the screen chip, see [screen/README.md](screen/README.md))
- [ ] Change boot image (same)
