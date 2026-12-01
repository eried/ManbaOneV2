# Screen

The screen board has its own chip (JieLi AC696x/BR25). These live there, not
in the main firmware, so they can't be changed yet:

* Background, boot logo, QR code
* Menu words ("Close") and the LED color list
* The "hold HOME 3 s" menu timing

Nobody has a copy of the Manba screen firmware. The official updater only
reaches the main chip.

## Tools (proven on the Anbernic RG G01)

The G01 is from the same maker and its screen update (`lcd193.ufw`, on the
[G01 download page](https://win.anbernic.com/download/688.html)) is public.
Images extracted below are the G01's, not the Manba's. **Never flash a G01
screen firmware to a Manba.**

```powershell
pip install pillow
python tools\firmware_tool.py screen-unpack lcd193.ufw lcd_unpacked      # every image as PNG
python tools\firmware_tool.py screen-replace lcd193.ufw custom.ufw `
    --image 156=samples\screen\boot_logo_320x240.png --preview previews
```

* Both also take a raw flash dump (for a future Manba dump).
* `tools\screen_theme.py lcd.ufw themed.ufw --theme ocean --sheet ocean.png`
  recolors every picture at once (ocean, forest, sunset, candy, christmas,
  halloween, neon, mono, or `--hue DEGREES`) and takes `--images FOLDER` with
  `NUMBER.png` pictures. Greys and text stay; a recolored picture always fits
  its slot. Ready for the Manba dump. Proven on the G01 V1.93 `.ufw` (2026-12-01):
  all eight themes rebuild with every checksum fixed and all 1,051 pictures
  verified (about 426 recolored each); not flashed.
* A new picture must fit the old one's bytes; colors are reduced if not.
* Rebuilding without changes gives a byte-identical file.
* `samples/screen` has test pictures (`tools\make_sample_images.py`).

## Format (G01)

* Images: width, `kind << 14 | height`, then RGB565 (raw, or RLE rows).
* A table before the first image gives each image's offset; 1,051 images.
* Menu text is pictures in five languages, not a font.
* The background is a solid color set in `draw_clear`, not a picture.
  `draw_clear` copies the caller's value (all pass 0, black) to `bg_color`
  (`0x154e2`); `render_task` loads it at `0x01030284` (`lh.z r0,[r10 + r0]`,
  `d8eda800`) and fills each line with it, through the color table at
  `0x1c1b2` when flag 8 of `0x15438` is set. A fixed background would replace
  that load with `movz r0,#COLOR` (`40 e0` + color, little-endian). Not
  The next instruction (`40f04b01`) is the parallel form of `movz` (bit 12; the
  module ignores it): the store after it still saves the loaded color as the
  fill color, which matches the decompiler. `screen_theme.py --background
  RRGGBB` makes that patch (G01 V1.93 only, found by its surrounding bytes):
  EXPERIMENTAL, not run on a screen yet.
* Containers: UFW (JieLi update file) holding flash images, app area ciphered
  with the chip key, CRC16s.
* Names for Ghidra: `tools/ghidra/g01_lcd_symbols.txt`.

## Macros (G01 screen side)

* The screen sends `0D AA` when the menu opens and `0D 00` when it closes;
  V2.21 blanks the controller output while that is set.
* `macro_record` turns the reported buttons into up to 40 steps and sends
  them to the main chip (command `08`).
* Passing presses through only while recording needs the screen firmware.

## Reaching the Manba screen chip

Tried on a Manba One V2, plugging in while holding a button:

| Held | Shows up as |
| --- | --- |
| nothing, Home, Capture, -, +, A, B, X, Y, Up, Down, M1 | Xbox 360 controller `045E:028E` |
| LS | "Gamepad Updater" disk `8087:1024` (main chip update) |
| RS | Switch Pro Controller `057E:2009` |
| LB, RB, Capture together | nothing, LEDs flash |

No JieLi device appeared. `python tools\usb_watch.py` repeats this test.

Board (FCC [2BF5U-MANBAONE](https://fccid.io/2BF5U-MANBAONE) photos):

* USB-C is on the screen board but only the main chip shows up.
* Pads: TX1, RX1, RST, PC6, PC7, V33, VBAT, GND. No separate flash chip.
* LB and RB are on the screen board.

## BETOP KP50 = same platform

From BETOP's PC client (v2.6.1, unpacked, never run):

* KP50 first generation (KP50A, "阿修罗X"): bootloader `8087:1024`, same as
  the Manba. Its update add-on is `manBaGamePadUpdatge.exe`.
* "BFM" is BETOP's name for its own USB mode (`bfmconfig`, `CHG_BFM`), so the
  Manba runs BETOP's firmware platform.
* KP50 second generation (KP50B/C/D/E, same shell, other chips): the client
  updates the screen through the main chip over USB, HID report 2:
  `14 01 00 00 00 03` enter screen update, `14 02 00 00 00 03` screen reset.
  Files `KP50B_screen.bin`, `KP50D1_screen.bin`, `KP50D2_screen.bin`,
  downloaded at run time, not in the installer.
* JieLi bootloader IDs in its list: `4c4a:2342`, `4c4a:3442` (`usb_watch.py`
  flags them).
* No public screen firmware for the KP50A or the Manba was found.

## Dumping the screen chip

* JieLi ROM USB bootloader + [jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool):
  reads BR23 and BR25 flash from RAM, no chip key needed (`tools/jieli.py`
  decodes the dump). Entry: a 16-bit key on D+/D- at power-up
  ([USB key](https://kagaimiq.github.io/jielie/isp/usb/usb-key.html)), or a
  JieLi "forced upgrade" dongle in usbkey mode.
* Needs the screen chip's USB pins, not yet found on the board.
* UART boot exists (PB5) but no tool reads flash over it yet.
* BR25 has no PC6/PC7; BR23 has both, so the chip may be a BR23 (AC695x).
* Never run `write`, `erase` or `burnchipkey` (burns fuses for good).

Checked and ruled out (2026-12-01):

* G01 entry (fully off, hold Capture, plug in): normal Xbox 360 controller, no
  JieLi device.
* A screen update through the main chip, like the KP50: the main firmware has
  none. Its only TX to the screen is the 21-byte status frame
  (`screen_link_tick`), the screen's commands to it are settings only (01-FF),
  and it holds no update, UFW, LCD or JieLi strings or code.
* Manba publishes only `ManbaOne_V2.21.exe` (Google Drive folder and support
  page): no screen firmware, no PC app.

### What the G01 shows (2026-12-01)

* G01 main firmware V1.41 (`ZXD2271`, same "ZhiXu" platform, 34% of the code
  identical to the Manba's): `usb_update_check` is the same code, and its
  screen command handler knows a subset of the Manba's commands (no 04, 0C).
  The main chip never hands USB to the screen chip.
* G01 screen firmware V1.93: the screen chip has its own USB stack and a "PC
  mode" (USB disk, task 0x0B, `app_pc_task`). It starts when key event 0xA9
  (`KEY_CHANGE_MODE`) is held for more than 4 s (`enter_pc_mode`), or when its
  USB sees a PC for more than 4 s (`app_common_device_event_handler`). Both
  wait 4 s after start, and both happen while running, not at plug-in.
* So the Manba test so far (buttons held while plugging in) may have missed it.
  Next test, read only: controller on and connected by cable,
  `python tools\usb_watch.py --watch`, then hold one button at a time for 8 s
  (Capture, Home, M1-M4, then Capture + Home) and watch for a JieLi device
  (`4C4A:...`) or a new USB disk.

### Listening to the screen link (read only)

1. Controller on its own battery, cable unplugged.
2. Adapter set to 3.3 V. Adapter GND to the screen board's GND pad, adapter RX
   to TX1. Leave the adapter's TX and VCC unconnected.
3. `python tools\serial_listen.py --list`, then
   `python tools\serial_listen.py COM5` (your port), and turn the controller on.
4. Expect `55 AA` status frames (main to screen) or `A5 5A` commands (screen to
   main), decoded on screen, plus any boot text. Then move RX to RX1 and repeat.
5. No frames or text at 115200: try `--baud 1000000` and `--baud 2000000` (JieLi
   debug logs often use those). Share the `serial_*.log` files in an issue.

### With the controller opened

1. Photos of both sides of the main and screen boards, sharp enough to read every chip marking.
2. The screen chip's marking (AC69xx / BR23 / BR25) decides its USB pins:
   USBDP/USBDM are fixed pins, so they can be followed to a pad or a via.
3. Only then: jl-uboot-tool `read` (never write/erase), and `tools/jieli.py`
   on the dump.

Why the main chip cannot dump the screen on its own: the JieLi ROM has a UART
bootloader, entered with the key 0x68AF on the screen chip's PB5 at power-up,
then a loader is uploaded at 9600 baud
([kagaimiq](https://kagaimiq.github.io/jielie/isp/uart/uart-key.html)). No
read command is documented after that, it needs the screen chip power-cycled
while the key is sent (the main chip's PF1 is the shared power latch, not a
screen switch), and the link may not even use the screen chip's PB5. The USB
route below has a working read tool.

What is left needs the hardware, best first:

1. Listen: RX of a 3.3 V USB-serial adapter on TX1, then RX1, at 115200
   while the controller boots. Shows the `55 AA` / `A5 5A` frames and maybe a
   boot log. Read only.
2. Find USBDP/USBDM of the screen chip (chip markings and board photos), then
   jl-uboot-tool `read` only. This is the way to a dump, and a dump is the way
   to new pictures and themes (`tools/screen_images.py` already rebuilds G01
   images).
3. A used KP50A to practise on first: likely the same screen board.

Do not use the G01 "LCD Firmware Flashing Tool" on a Manba: it erases the
whole flash by default and has no backup.
