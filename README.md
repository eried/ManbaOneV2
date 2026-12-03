# Manba One V2 Mod

<img width="700" alt="Manba One V2 mod tool" src="https://github.com/user-attachments/assets/e03d0607-eeea-4e11-ab5c-7bdd3ff75b63" />

Tool to mod and customize my [Manba One V2](https://s.click.aliexpress.com/e/_oEKvolv) game controller.

> [!WARNING]
> **EXPERIMENTAL.** Modded firmware can mess your controller. Use at your own risk

## Download

From [Releases](https://github.com/eried/ManbaOneV2/releases/latest):

* `ManbaOne_V2.21_Modder_EXPERIMENTAL.exe`: build your own updater with:
  * Light Show: lots and lots of LED effects and themes, an animation per LED mode and color,
    lights that react to triggers, sticks, buttons, battery, charging, turbo and macros;
  * menu colors: what each color of the controller menu shows on the LEDs;
  * all LEDs at the same brightness (stock dims most of them);
  * buttons, sticks, rumble, power, polling and names.
* `ManbaOne_V2.21_Tool_and_Emulator_EXPERIMENTAL.zip`: the tool plus an emulator that runs the
  real firmware on your PC. Try your updater there first, nothing is sent to the controller.

Ready-made updaters:

* [Back to stock](https://github.com/eried/ManbaOneV2/raw/main/updater/ManbaOne_V2.21_modded_to_update_already_updated.exe):
  the original firmware, installs even if you already have V2.21.
* [Macro pass-through](https://github.com/eried/ManbaOneV2/raw/main/updater/ManbaOne_V2.21_macro_passthrough.exe):
  buttons still reach the PC/console while the menu is open, so macros play while you record them.
* [Original](https://github.com/eried/ManbaOneV2/raw/main/updater/ManbaOne_V2.21.exe): the official updater.

## Flash

1. Turn off and unplug the controller
2. Hold the left stick down (LS) and plug it in ("Gamepad Updater" disk)
3. Run the updater and follow the instructions

More: [updater](updater/README.md), [tools](tools/README.md), [emulator](emulator/README.md).

## Features & Roadmap

- [x] Identify/extract firmware
- [x] Upload firmware
- [x] Decode and rebuild the main firmware
- [x] Send keypresses when recording macro
- [x] Modder tool with tunable settings
- [x] Custom LED animations and themes (Light Show)
- [x] Emulator of the main chip running the real firmware
- [x] Screen themes: recolor and replace pictures (proven on the G01 screen firmware)
- [ ] Change permanent image while using (needs the screen chip, see [screen/README.md](screen/README.md))
- [ ] Change boot image (same)
