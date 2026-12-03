# Tools

Python 3, run from the repository root. Nothing here flashes a controller by
itself.

## Modder

```powershell
python tools\manba_modder.py                                   # window
python tools\manba_modder.py --settings my.json --out my.exe   # no window
python tools\manba_modder.py --read some_updater.exe           # print its settings
python tools\manba_modder.py --list                            # settings keys
```

* Starts from the stock `ManbaOne_V2.21.exe` (checked by SHA-256).
* Loads settings from `.json` or from any updater it built.
* Options are in `mods.py`: each is a unique byte pattern, checked first.

Release `.exe` (stock updater built in; the emulator exe is built the same way in
`.github/workflows/build-modder.yml`, then `emulator\no_cfg.py` clears Control Flow Guard so
Unicorn's JIT can run):

```powershell
python -m PyInstaller --onefile --windowed --name ManbaOne_V2.21_Modder_EXPERIMENTAL `
    --paths tools --hidden-import bluetrum --hidden-import patches --hidden-import usb_watch --hidden-import light_fx `
    --hidden-import jieli `
    --exclude-module numpy `
    --icon tools\data\manba_modder.ico --add-data "tools\data\manba_modder.ico;." `
    --add-data "tools\data\manba_leds.png;." --add-data "tools\data\manba_front.png;." --add-data "updater\ManbaOne_V2.21.exe;." tools\manba_modder.py
```

## Emulator

The controller's real firmware running on the PC, with its screen, LEDs and a pad or the keyboard
as input. Nothing is sent to a controller.

```powershell
python emulator\live.py [updater.exe]           # 3D view in the browser
python emulator\run.py tests\scenarios\*.json   # scenarios, no window
```

Details, what is real and what stands in: [emulator/README.md](../emulator/README.md).

## Firmware

```powershell
python tools\firmware_tool.py --help
python tools\firmware_tool.py unpack updater\ManbaOne_V2.21.exe out          # decode
python tools\firmware_tool.py patch updater\ManbaOne_V2.21.exe new.exe --apply macro-passthrough
python tools\firmware_tool.py resources updater\ManbaOne_V2.21.exe res_out   # HTML viewer
python tools\firmware_tool.py screen-unpack lcd193.ufw lcd_out               # screen images
```

`bluetrum.py` (image format), `patches.py` (named patches), `resources.py`,
`jieli.py` and `screen_images.py` (screen firmware) are the libraries behind it.

## Testing a controller

* `pad_logger.py`: logs every input with timestamps and compares a macro's
  recording with its replay (`list`, `record`, `bursts`, `compare`).
* `usb_watch.py`: goes button by button and shows which USB device the
  controller presents (read only).
* `serial_listen.py`: reads the screen link with a 3.3 V USB-serial adapter and
  decodes its frames (read only, see [screen/README.md](../screen/README.md)).
* `light_fx.py`: the Light Show effects and themes.
* `screen_theme.py`: recolors or replaces every screen picture of a screen
  firmware or dump (themes for the screen, see [screen/README.md](../screen/README.md)).

## Tests

`python -m unittest discover tests`: patch sites, round trips, every theme, the LED
engine in a small RV32IM interpreter, screen themes. CI runs them on every push.

## Decompiling

See [ghidra/README.md](ghidra/README.md).
