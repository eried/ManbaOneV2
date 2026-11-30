# Screen

The screen board has its own chip (JieLi AC696x/BR25). These live there, not
in the main firmware, so they can't be changed yet:

* Background, boot logo, QR code
* Menu words ("Close") and the LED colour list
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
* A new picture must fit the old one's bytes; colours are reduced if not.
* Rebuilding without changes gives a byte-identical file.
* `samples/screen` has test pictures (`tools\make_sample_images.py`).

## Format (G01)

* Images: width, `kind << 14 | height`, then RGB565 (raw, or RLE rows).
* A table before the first image gives each image's offset; 1,051 images.
* Menu text is pictures in five languages, not a font.
* The background is a solid colour set in `draw_clear`, not a picture.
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

Ideas, best first:

1. The pads with a USB-serial adapter ([JieLi UART notes](https://kagaimiq.github.io/jielie/isp/uart/uart-key.html)).
2. A patched main firmware sending frames to the screen (`screen_uart_tx`, `0x14b54`).
3. The BETOP KP50 (same platform) takes wallpapers over Bluetooth from an app.

Do not use the G01 "LCD Firmware Flashing Tool" on a Manba: it erases the
whole flash by default and has no backup.
