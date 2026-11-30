# Screen firmware and images

> [!WARNING]
> **Untested, and not Manba pictures.** Everything on this page was worked
> out offline on the **Anbernic RG G01's** screen firmware. The images these
> tools extract are the G01's, not the Manba's, and nothing here has been
> flashed to any device. Never write a G01 screen firmware to a Manba.

The screen board has its own processor, a JieLi AC696x (BR25). It draws the
menu, stores every picture and records macros. The official Manba updater only
reaches the main chip, so changing pictures needs the screen chip's firmware.

Manba has not published that firmware. The Anbernic RG G01 is built by the
same manufacturer (ZhiXu: its update is `ZXD2271`, and the Manba main firmware
names "ZhiXu Tech."), with a 320x240 screen, and Anbernic publishes its screen
update (`lcd193.ufw` on the [G01 download page](https://win.anbernic.com/download/688.html)).
Everything below was worked out and tested on that file. Whether the Manba's
screen firmware uses exactly the same layout is not confirmed until a Manba
screen dump is available.

## Image format

Images are stored back to back in `app.bin`:

| Field | Meaning |
| --- | --- |
| u16 LE | width |
| u16 LE | `kind << 14 \| height`; kind 3 = run-length encoded, kind 1 = raw |
| (RLE) u16 LE x height | length of each row in 16-bit words |
| (RLE) rows | word `00 00` + colour (big-endian RGB565) + count (u16 LE) is a run; any other word is one big-endian RGB565 pixel |
| (raw) pixels | width x height big-endian RGB565 |

A u32 table right before the first image gives each image's offset (in 16-bit
words from the table start); the firmware selects images by number through it.
The G01 firmware holds 1,051 images: the whole menu in five languages, icons,
controller pictures, the ANBERNIC logo (image 272, 136x12) and five 320x240
factory test screens (156-160).

## Containers

* **UFW** (JieLi update file): ENC-ciphered header and entry list, CRC16 per
  payload. The G01 file carries four flash images (`flash.bin`,
  `flash2-4.bin`, one per flash chip layout) with the same `app.bin`. Its last
  40 bytes (`tail.bin`) look like a signature; they are not a plain hash and
  are kept unchanged.
* **Flash image**: JLFS entries; the app area is ciphered with the chip key
  from `isd_config.ini`. `app.bin` has its own CRC16 and the app area entry
  has a CRC16 over its directory plus `app.bin`.

Rebuilding without changes reproduces the original `.ufw` and every flash
image byte for byte.

## Tools

Needs Python 3 and Pillow (`pip install pillow`).

```powershell
# Every image as PNG, plus images.json (number, size, offset, bytes available)
python tools\firmware_tool.py screen-unpack lcd193.ufw lcd_unpacked

# Replace images by number; pictures are fitted to the original size
python tools\firmware_tool.py screen-replace lcd193.ufw lcd193_custom.ufw `
    --image 156=samples\screen\boot_logo_320x240.png `
    --image 272=samples\screen\small_logo_128x16.png --preview previews
```

Both commands also take a raw flash image (for example a dump of the Manba's
screen chip) and then write a raw flash image.

Images keep their address, so a new picture has to fit in the bytes the old
one used (`bytes` in `images.json`). Flat colours and large areas compress
well; photos do not. If a picture does not fit, the tool reduces its colours
step by step (fewer bits, then 64 down to 2 colours) and says so. `--preview`
writes the pictures decoded back from the rebuilt firmware.

`python tools\make_sample_images.py samples\screen` regenerates the sample
pictures in `samples/screen`: a boot screen, a test pattern, a background and
a small logo, all original. On the G01 the boot screen and background fit a
full-screen slot in full colour; the test pattern keeps full colour only in
the larger slot 160 (13,466 bytes) and drops to 4 colours in slot 156.

## How a screen is drawn (G01, traced in the code)

All graphics, including the logo and the charging and idle screens, are inside
the screen chip's `app.bin`. Every one goes through the image table above:
the table address (`0x0103f874`, file offset `0x3f774` in `app.bin`) is used
by exactly four places in the code, all part of the drawing path below.

1. A page starts with `draw_clear` (`0x0102c2c4`). It does not draw a
   picture: it sets the background **colour** (the value in `draw_args.id`;
   all 24 calls pass 0, black) and asks for a redraw.
2. Each element is queued with `draw_image` (`0x0102c360`): the caller fills
   `draw_args` (RAM `0x154d8`: image number, x at +2, y at +0x14, mode at
   +0x10, alpha at +0x16; mode is 0 and alpha 0xff in every call whose values
   could be resolved) and calls it. Positions are constants in the
   instructions.
3. `render_task` (`0x01030234`) then builds the screen line by line. It fills
   a 320-pixel line buffer (`0x1cc70`) with the background colour, decodes the
   row of each queued image over it (the RLE row-length table makes every row
   directly addressable), and sends the line to the LCD.

A byte scan finds 318 calls to `draw_image` (Ghidra decodes 313; the other 5
are in a button-layout routine with undecoded instructions), 24 to
`draw_clear` and 2 to `send_cmd0d_menu_flag`, all in the menu, test and
mapping routines. There is no separate boot-splash routine: after power-on the
G01 shows its idle page.

| Screen | Drawn by | Elements (image number at x,y) |
| --- | --- | --- |
| Every menu page | `menu_task` (`0x010314cc`) | black, logo 272 at (92,10), divider 273 at (10,32) |
| Idle page ("Connected / press Home key 3s to enter menu") | `menu_task`, page 0 | the above plus controller picture 284 or 287 (80x98) at (120,53), status text at (58,167), divider 273 at (10,212), "Menu" at (219,219) |
| Charging (switched off, on USB) | `menu_task`, first branch | black, battery 77-87 (115x66, by charge level) at (103,87), "Charging"/"Charging Complete" at y=160 |
| Factory test | `app_idle_task` (`0x01036556`) | full-screen 156-160 at (0,0) |

The menu text is pre-rendered pictures in five languages (`language`, RAM
`0x114e0`, picks the image number), not a font.

`draw_image` also has a 1-bit-per-pixel mode and a byte-sized header (mode
bits 2 and 0/3), but the G01 does not use them: all 1,051 table entries are
RGB565 (994 RLE, 57 raw) and no resolved call passes a non-zero mode. A search of
`app.bin`, the decrypted flash image, both Manba main firmwares and both
updaters found no BMP, JPEG, PNG or GIF data and no compressed blobs. Rendering
every non-image region of `app.bin` as 1-bit bitmaps (16-128 pixels wide)
showed only code and tables.

What this means for changing pictures:

* Logo, idle picture, battery and so on: replace the image in place with
  `screen-replace`; it keeps its number, size and position.
* Background: on the G01 it is a solid colour, not a picture. The colour comes
  from the 4 bytes at `app.bin` offset `0x2c1ce` (`lh.s r1,[r0+r1]`, which
  reads `draw_args.id`). Replacing them with `movz r1,#value` (`41 e0` + 16-bit
  value, low byte first) would give every page that colour. Pictures are
  stored big-endian, so the value is probably the RGB565 colour with its two
  bytes swapped. This has not been built into the tool or tested.
* A picture behind every page would need a code change: `draw_clear` would
  have to queue a full-screen image first (for example one of the factory test
  slots 156-160, 10-13 KB each). Text pictures have black backgrounds, so they
  would show as black boxes on top of it.
* The Manba's own screen firmware is expected to follow the same structure.
  Its boot and idle pictures would then be entries in its own image table,
  replaceable in place.

`tools/ghidra/g01_lcd_symbols.txt` names all of the above.

## Menu and macro recording (screen side)

Decompiled from the G01 screen firmware (see `tools/ghidra/README.md`):

* `menu_task` (`0x010314cc`) runs the menu. When the menu opens it sends
  command `0D AA` to the main chip and when it closes `0D 00`. The main chip
  (V2.21) blanks its reports while that flag is set, for the whole menu,
  including the recording page.
* `macro_record` (`0x01012d82`) runs while `macro_recording` is set. It turns
  the button state the main chip reports (21-byte `55 AA` frames) into steps:
  two button bytes, a stick direction (8 directions) and a 16-bit duration,
  up to 40 steps. When you finish with +, it prints the
  `set_config_N_mM_macro_*_table` debug tables and sends the macro to the main
  chip with command `08` (`send_cmd08_macro`, `0x01012be0`), which stores and
  plays it.
* So the screen knows exactly when recording runs, but it only ever tells the
  main chip "menu open". A screen-side fix (send `0D 00` when recording starts
  and `0D AA` when it ends) would pass presses through only while recording;
  it needs the Manba's own screen firmware. The main-chip patch
  (`macro-passthrough`) passes presses through for the whole menu; it works
  on one controller (2026-11-30).

The original Manba One (V1, main firmware 2.56, same main board) never had
command `0D`, so it never blanked anything: that is the behaviour the patch
brings back.

## Reaching the screen chip over USB

In the G01 screen firmware, PC mode (the USB disk, "BR25 UDISK", that JieLi's
update tool talks to) starts by itself: when the screen chip's own USB port
sees a PC as host for more than 4 seconds (`app_common_device_event_handler`,
`0x0101f17e`, switching to task `0x0B`), or after a 4-second "change mode"
key event (`0xA9`). No secret is involved; what matters is whether the USB-C
port is wired to the screen chip at that moment. On the G01 that is the
"switch off, hold CAP, plug in, release on the Charging screen" procedure.

For the Manba, the same firmware platform suggests trying: controller off,
plug USB into a PC, wait on the charging screen for at least 5 seconds (also
while holding each button in turn), and watch Device Manager for a new disk
or a JieLi/BR25 device. Read-only use of that mode is enough to dump the
screen firmware.

First try on a Manba One V2 (V2.21, 2026-11-30), watching Windows' device
list:

| How it was plugged in | What appeared |
| --- | --- |
| Off, plugged in, 5 s or more on the charging screen | Xbox 360 controller `045E:028E` (XInput) only |
| Holding Home, Capture, -, +, A, B, X, Y, Up, Down or M1 | the same, `045E:028E` |
| Holding LS | USB disk "Gamepad Updater" `8087:1024`, serial `20200820` (main-chip update mode) |
| Holding RS | Nintendo Switch Pro Controller `057E:2009` (HID only) |
| Holding LB | nothing at all |

No BR25 UDISK or other JieLi device showed up, so on the Manba the USB-C
port seems to reach only the main chip. Left, Right, RB, LT, RT and M2-M4
were not tried yet. To repeat this, `python tools\usb_watch.py` walks
through the buttons one by one and prints every device that appears or
disappears (read-only: it only reads Windows' device list).

The G01 package's "LCD Firmware Flashing Tool" (`固件升级程序.exe`, JieLi's
generic upgrade tool, inspected without running it) confirms the device name.
Its `data/config.ini` lists `br25udisk,br23udisk` under `[PCMode]` as the
devices it switches from PC mode to upgrade mode. The tool only writes:

* it accepts `.fw`/`.ufw` files and has no read or backup function;
* "erase entire flash" (`[EraseAll]`) is ticked by default;
* the product ID check (`[PidMatch]`) is off.

**Do not point it at a Manba.** It would erase the Manba's screen firmware,
of which no copy exists, and the only file it could write is the G01's.
Dumping needs a reader for JieLi's USB loader protocol or an SPI flash
programmer on the screen board's flash chip.

## The Manba screen board (from public photos)

The FCC filing of the Manba One V1 (FCC ID
[2BF5U-MANBAONE](https://fccid.io/2BF5U-MANBAONE), model KM008) has internal
photos of a board marked **Controller-Screen-V2** (date code 2410):

* The **USB-C port is on the screen board.** Only main-chip devices ever
  enumerated on a V2 (see the table above), so its data lines most likely go
  through the ribbon connector J1 to the main chip.
* U1, a QFN with its own crystal (Y1), sits next to the LCD connector J2. Its
  marking is not readable in the photos. No separate 8-pin SPI flash is
  visible, so the flash is probably inside U1 and a SOIC clip has nothing to
  hold on to.
* Labelled test pads: **TX1, RX1, RST, PC6, PC7, V33, VBAT, GND**, plus
  VIN5V. That looks like a factory programming header for U1 (UART, reset,
  power and two GPIOs). [LopeKinz issue #3](https://github.com/LopeKinz/Manba-One-V2-Firmware-tools/issues/3)
  reports the same pads on a V2 board (`KM008_Screen_V2.1`).
* **LB and RB are on the screen board.** In the main firmware they are pins
  PA2 (LB) and PA4 (RB) of the main chip (see [firmware/MAP.md](../firmware/MAP.md)).

On the G01, Anbernic's procedure for its screen firmware is: power switch
**off**, hold the CAP button, plug in the USB cable and **release** the
button when "Charging" appears; the screen chip then shows up on the PC. The
Manba tests above held each button for 10 s without releasing on "Charging",
and RB was not tried, so this procedure has not been repeated exactly on the
Manba yet.

Ways to reach the Manba screen chip, best first:

1. The G01 procedure with LB, RB or Capture (no tools, read-only watching
   with `tools\usb_watch.py --watch`).
2. A main-chip bridge: the main firmware sends to the screen through one
   generic routine (`screen_uart_tx`, `0x14b54`), so a patched main firmware
   could send any frame. It only helps if the screen firmware has a command
   that reads its flash, which cannot be checked without that firmware.
3. The test pads (TX1/RX1/RST) with a USB-serial adapter. JieLi's UART
   download protocol is only partly public ([kagaimiq's notes](https://kagaimiq.github.io/jielie/isp/uart/uart-key.html)).
   The USB route ([jl-uboot-tool](https://github.com/kagaimiq/jl-uboot-tool),
   which lists AC696N/BR25 as working and can `read`/`dump`) needs the chip's
   own USB pins.
4. The BETOP KP50: the main firmware still carries its Bluetooth name
   (`BTP-KP50A BFM`), and the KP50 accepts custom wallpapers from an app. Its
   updates may show how pictures reach a screen chip on this platform.

## Status

* Tested offline only. Nothing has been flashed.
* Do not flash a G01 screen firmware into a Manba: it is a different product's
  menu.
* Still needed for the Manba: a way to read and write its screen chip (a JieLi
  USB update mode like the G01's, or the board's pads), then a dump to find
  its boot picture and background.
