# Tools

Python 3, run from the repository root. Nothing here flashes a controller.

## Modder

```powershell
python tools\manba_modder.py                                   # window
python tools\manba_modder.py --settings my.json --out my.exe   # no window
python tools\manba_modder.py --read some_updater.exe           # print its settings
python tools\manba_modder.py --list                            # settings keys
```

* Starts from the stock `ManbaOne_V2.21.exe` (checked by SHA-256).
* Loads settings from a `.json` or from any updater it built.
* Options are in `mods.py`, each a unique byte pattern checked before patching.
* Macros tab, **hidden** (`SHOW_MACROS` in `manba_modder.py`): tested on a controller, the screen
  chip sends its own macro list at start and that overwrites the built-in macros, so they never
  play. While hidden, no macro goes into a build. What it does when shown:
  each macro is a text file in the `macros` folder (not committed), one step per line:
  what is held, then the ms (`A 500`, `wait 100`, `B + LT + left stick up 250`). Drag a macro onto
  M1 to M4 and it is built into the updater. A `.txt` dragged in from Explorer is copied to the
  folder. "Record..." records one from a connected controller:
  it starts at your first press and stops after 5 seconds without inputs, or on Stop.
  The d-pad and the sticks take one of eight directions (`dpad up-right`), sticks at full tilt,
  triggers fully pressed. Loose spellings pass (`leftstick down right`, `100ms`); a wrong line is
  marked in the editor, with a guess of what was meant.
  Save keeps the steps and which file is on each button; a file that is gone is made again on Load.
  A macro has no levels: sticks play at full tilt and triggers fully pressed. "Record as played"
  (Buttons tab) makes the controller send them that way while its menu is open, so with "Macro
  pass-through" the game gets what the macro will replay.
  In a release, `build` (and `macros`, when the tab is shown) holds a file whose name says what
  goes there.

Release folder: the tool and the emulator `.exe`, the files they share and the stock updater
(`release.spec`, run by `.github/workflows/build-modder.yml`). The tool saves its updaters in
`build` next to the `.exe`.

```powershell
python -m PyInstaller tools\release.spec
python emulator\no_cfg.py dist\ManbaOne_V2.21_Tool_and_Emulator_EXPERIMENTAL\ManbaEmulator.exe
```

## Emulator

The real firmware running on the PC, with the screen, LEDs and a pad or keyboard as input.

```powershell
python emulator\live.py [updater.exe]           # 3D view in the browser
python emulator\run.py tests\scenarios\*.json   # scenarios, no window
```

More in [emulator/README.md](../emulator/README.md).

## Firmware

```powershell
python tools\firmware_tool.py --help
python tools\firmware_tool.py unpack updater\ManbaOne_V2.21.exe out          # decode
python tools\firmware_tool.py patch updater\ManbaOne_V2.21.exe new.exe --apply macro-passthrough
python tools\firmware_tool.py resources updater\ManbaOne_V2.21.exe res_out   # HTML viewer
python tools\firmware_tool.py screen-unpack lcd193.ufw lcd_out               # screen images
```

Libraries: `bluetrum.py` (image format), `patches.py` (named patches), `resources.py`,
`light_fx.py` (Light Show effects and themes), `jieli.py` and `screen_images.py` (screen
firmware). `screen_theme.py` recolors or replaces the screen pictures
([screen/README.md](../screen/README.md)).

## Testing a controller

All read only:

* `pad_logger.py`: logs every input and compares a macro's recording with its replay.
  `python tools\pad_logger.py macro take.jsonl#2 --out macros\combo.txt` turns what was logged (the
  replay of a macro, or your own presses) into a macro file for the tool's Macros tab.
* `usb_watch.py`: shows which USB device the controller presents, button by button.
* `macro_timing.py`: measures how long the steps of a built-in macro really last and which paddle
  plays which macro, with four test macros (2 s and 10 s) that tell a fixed extra per step from a
  clock that runs fast or slow. It guides the whole test: says when to enter update mode, opens the test
  updater on Enter, waits until it is closed, finds the controller, asks for M1 to M4, then opens
  the updater that puts a firmware back. `measure` only measures, `back` only puts a firmware
  back, `emulator` does it on the emulator. It writes what it says and is answered to
  `updater\test_kit\macro_timing_log.txt`. On a controller the test macros do not play (see the
  Macros tab above).
* `macro_record_test.py`: for stock, Macro pass-through and pass-through with Record as played, it
  opens the updater on Enter, logs what the PC gets while you record macros on M1 to M4 on the
  controller, then logs each paddle's replay. Each replay is found in the recording by what is
  held and in which order, so menu presses stay out and a replay at another speed is found too.
  It tells the speed, the steps and the stick and trigger levels that differ, and writes a page
  per firmware with each input recorded, replayed, and replayed stretched to the recorded length.
  `report` compares again from the logs in `updater\test_kit\macro_record_test`.
  A fourth firmware adds "Macro replay speed". `turbo` logs a turbo button and says what its
  pace means for the main chip's clock.
* `test_kit.py`: builds one updater per thing to test, runs each in the emulator, and writes them
  with a checklist to `updater\test_kit` (not committed). Flashing is by hand.
* `serial_listen.py`: reads the screen link with a 3.3 V USB-serial adapter
  ([screen/README.md](../screen/README.md)).

## Tests

`python -m unittest discover tests`. CI runs them on every push.

## Decompiling

See [ghidra/README.md](ghidra/README.md).
