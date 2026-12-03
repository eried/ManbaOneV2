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

Release `.exe` with the stock updater built in (the emulator exe is built the same way in
`.github/workflows/build-modder.yml`):

```powershell
python -m PyInstaller --onefile --windowed --name ManbaOne_V2.21_Modder_EXPERIMENTAL `
    --paths tools --hidden-import bluetrum --hidden-import patches --hidden-import usb_watch --hidden-import light_fx `
    --hidden-import jieli `
    --exclude-module numpy `
    --icon tools\data\manba_modder.ico --add-data "tools\data\manba_modder.ico;." `
    --add-data "tools\data\manba_leds.png;." --add-data "tools\data\manba_front.png;." --add-data "updater\ManbaOne_V2.21.exe;." tools\manba_modder.py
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
* `usb_watch.py`: shows which USB device the controller presents, button by button.
* `serial_listen.py`: reads the screen link with a 3.3 V USB-serial adapter
  ([screen/README.md](../screen/README.md)).

## Tests

`python -m unittest discover tests`. CI runs them on every push.

## Decompiling

See [ghidra/README.md](ghidra/README.md).
