# Manba One V2 Modder Tool

Tool to mod and customize my [Manba One V2](https://s.click.aliexpress.com/e/_oEKvolv) game controller.

> [!WARNING]
> **Tested on one controller only.** The macro pass-through updater
> (`updater/ManbaOne_V2.21_macro_passthrough.exe`) was flashed to one Manba One
> V2 on 2026-11-30: it installed and the pass-through works. Its record/replay
> timing has not been measured. Everything else here, including the screen
> tools, is still offline analysis only. Flashing firmware can leave a
> controller unusable. **Use it at your own risk**, and read the
> [risks and how to go back](updater/README.md#before-you-flash-the-pass-through-updater)
> first.

The latest firmware found on the manufacturer's download page is V2.21. See
[firmware research](firmware/README.md) for the image layout, hashes, sources,
and reverse-engineering limitations.

Use `python tools\firmware_tool.py --help` to:

* list everything stored in an updater or firmware image and browse it in a
  local HTML viewer (`resources`, see [firmware/README.md](firmware/README.md#resource-inventory));
* unpack (descramble) the main firmware, apply behaviour patches and rebuild a
  verified image or updater (see [the updater notes](updater/README.md) for the
  macro pass-through updater);
* extract or replace screen images with `screen-unpack` and `screen-replace`
  (see [screen/README.md](screen/README.md)).

To test a controller, `python tools\pad_logger.py` records every input with
timestamps and compares a macro's recording with its replay (see
[Measuring it](updater/README.md#measuring-it-record-and-replay-timing)).

`python tools\manba_modder.py` opens a window to build an updater with your
own settings: macro pass-through, turbo speed, trigger point, rumble, auto
power-off, 1 ms polling, names, and (advanced) a custom LED pattern. It loads
and saves settings, reads them back from any updater it built, and offers to
start the new updater at the end. Only the macro pass-through has been flashed
so far; see
[the modder notes](updater/README.md#modder-build-an-updater-with-your-own-tweaks).

[firmware/MAP.md](firmware/MAP.md) maps what the main firmware does and where
(input, USB modes, LEDs, screen link, tunable values). `python
tools\usb_watch.py` walks through the buttons and shows which USB device the
controller presents for each one.

To read either firmware as C, see [tools/ghidra/README.md](tools/ghidra/README.md).
Nothing here flashes a controller by itself.

The pictures in `samples/screen` are test images made by
`tools\make_sample_images.py`. The screen images the tools extract come from
the Anbernic RG G01's screen firmware, not from the Manba: the Manba's own
pictures live in its screen chip, and no Manba file published so far contains
them.

## Features & Roadmap

- [x] Identify/extract firmware
- [x] Upload firmware
- [x] Decode the main firmware (Bluetrum scrambling, all checksums verified)
- [x] Rebuild a modified main firmware that passes the controller's update checks
- [x] Resource viewer: every byte of the updater and firmware inventoried (`resources`)
- [x] Send keypresses when recording macro (`macro-passthrough`; works on one controller, timing not measured yet)
- [x] Decode and replace screen images (format and tools proven on the sister Anbernic RG G01 screen firmware; see [screen/README.md](screen/README.md))
- [ ] Change permanent image while using (needs a dump of the Manba screen chip)
- [ ] Change boot image (same)
- [ ] Make the actual tool that modifies the firmware :) (main chip: `unpack`/`patch` done)
