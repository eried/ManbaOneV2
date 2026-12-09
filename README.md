# Manba One V2 Mod

[![License](https://img.shields.io/github/license/eried/ManbaOneV2)](LICENSE)
[![Downloads](https://img.shields.io/github/downloads/eried/ManbaOneV2/total)](https://github.com/eried/ManbaOneV2/releases)
[![Release](https://img.shields.io/github/v/release/eried/ManbaOneV2)](https://github.com/eried/ManbaOneV2/releases/latest)
[![Donate](https://img.shields.io/badge/donate-PayPal-blue?logo=paypal "Helps me buy more controllers and experiment more")](https://paypal.me/erwinriedr "Helps me buy more controllers and experiment more")

<img width="700" alt="Manba One V2 mod tool" src="https://github.com/user-attachments/assets/afac7654-2a89-43d6-b07c-899aca49aa5b" />

Tool to mod and customize my [Manba One V2](https://s.click.aliexpress.com/e/_oEKvolv) game controller.

> [!WARNING]
> **EXPERIMENTAL.** Modded firmware can mess your controller. Use at your own risk

## Download

From Releases, get `*_Tool_and_Emulator_*.zip` and unzip all of it:

* The tool (`ManbaModder.exe`): build your own updater with:
  * Light Show: lots of LED effects and themes, lights that react to triggers, sticks, buttons, etc;
  * Several parameters to tune -> buttons, sticks, rumble, power, polling and names.
* The emulator (`ManbaEmulator.exe`): try your updater on the PC first.

Other:

* [Back to stock](https://github.com/eried/ManbaOneV2/raw/main/updater/ManbaOne_V2.21_modded_to_update_already_updated.exe):
  the original firmware patched to allow re-installs.
* [Macro pass-through](https://github.com/eried/ManbaOneV2/raw/main/updater/ManbaOne_V2.21_macro_passthrough.exe):
  buttons still reach the PC/console when you record macros.
* [Original](https://github.com/eried/ManbaOneV2/raw/main/updater/ManbaOne_V2.21.exe): the official updater.

## How to flash

1. Turn off and unplug your ManbaOne V2
2. Hold left stick down (LS) while turning on and plug via usb
3. Run the updater

More: [updater](updater/README.md), [tools](tools/README.md), [emulator](emulator/README.md).

## Features & Roadmap

- [x] Identify/extract firmware
- [x] Upload firmware
- [x] Decode and rebuild the main firmware
- [x] Send keypresses when recording macro
- [x] Modder tool with tunable settings
- [x] Custom LED animations and themes (Light Show)
- [ ] Macros replay as recorded, a second press stops a macro (not flashed yet)
- [ ] Macros made on the PC (the screen overwrites them at start; a fix is not flashed yet: hidden in the tool)
- [x] Emulator of the main chip running the real firmware
- [x] Screen themes: recolor and replace pictures (proven on the G01 screen firmware)
- [ ] Change permanent image while using (needs the screen chip, see [screen/README.md](screen/README.md))
- [ ] Change boot image (same)
