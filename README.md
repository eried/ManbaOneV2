# Manba One V2 Mod

<img width="700" alt="Manba One V2 mod tool" src="https://github.com/user-attachments/assets/e03d0607-eeea-4e11-ab5c-7bdd3ff75b63" />

Tool to mod and customize my [Manba One V2](https://s.click.aliexpress.com/e/_oEKvolv) game controller.

> [!WARNING]
> **EXPERIMENTAL.** Modded firmware can mess your controller. Use at your own risk

## Download

From [Releases](https://github.com/eried/ManbaOneV2/releases/latest):

* `ManbaOne_V2.21_Modder_EXPERIMENTAL.exe`: builds your own updater:
  * Light Show: an animation per LED mode and color, lots and lots of effects and themes,
    lights that react to triggers, sticks, buttons (a different one per grip, or
    each grip its side), the battery, charging, turbo, macro or how far a macro is, with their own brightness levels;
  * menu colors: pick what each color of the controller menu shows as on the LEDs;
  * all LEDs at the same brightness (stock dims all but the two by the shoulders);
  * buttons, sticks, rumble, power, polling and names;
* `ManbaOne_V2.21_Tool_and_Emulator_EXPERIMENTAL.zip`: the tool above plus an emulator that runs
  the controller's real firmware on the PC, with its screen, LEDs and your pad or keyboard as input.
  Try an updater there first: "When done: Open in the emulator". Nothing is sent to the controller.
  More in [emulator/README.md](emulator/README.md).

### Ready-made updaters

In the [updater](updater) folder, download them directly:

* [Back to stock](https://github.com/eried/ManbaOneV2/raw/main/updater/ManbaOne_V2.21_modded_to_update_already_updated.exe)
  (`ManbaOne_V2.21_modded_to_update_already_updated.exe`): the original firmware, and it installs
  even when the controller already has V2.21. Use it to undo any mod.
* [Macro pass-through](https://github.com/eried/ManbaOneV2/raw/main/updater/ManbaOne_V2.21_macro_passthrough.exe)
  (`ManbaOne_V2.21_macro_passthrough.exe`): V2.21 where buttons still reach the PC/console while
  the menu is open, so macros play while you record them.
* [Original](https://github.com/eried/ManbaOneV2/raw/main/updater/ManbaOne_V2.21.exe) (`ManbaOne_V2.21.exe`): the vendor's updater, unchanged.

## Flash

1. Turn off and unplug the controller
2. Hold the left stick down (LS) and plug it in ("Gamepad Updater" disk)
3. Run the updater and follow the instructions

More in [updater/README.md](updater/README.md). Tools and source:
[tools/README.md](tools/README.md). Emulator: [emulator/README.md](emulator/README.md).

## Features & Roadmap

- [x] Identify/extract firmware
- [x] Upload firmware
- [x] Decode and rebuild the main firmware
- [x] Send keypresses when recording macro
- [x] Modder tool with tunable settings
- [x] Custom LED animations and themes (Light Show)
- [x] Emulator of the main chip running the real firmware ([emulator/README.md](emulator/README.md))
- [x] Screen themes: recolor and replace pictures (proven on the G01 screen firmware)
- [ ] Change permanent image while using (needs the screen chip, see [screen/README.md](screen/README.md))
- [ ] Change boot image (same)
