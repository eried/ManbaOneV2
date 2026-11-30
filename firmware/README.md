# Firmware research

> [!WARNING]
> **Mostly offline analysis.** These findings come from decompiling and
> checking the firmware files. The only one confirmed on hardware so far: a
> rebuilt image with the pass-through patch passes the controller's update
> checks and works (one controller, 2026-11-30).

## Availability

As checked on 2026-11-27, the [manufacturer's upgrade page](https://www.manba.cc/pages/manba-one-connection-of-switch2)
and its linked [download folder](https://drive.google.com/drive/folders/1xQXh8jabB7FnKUf2rDNfSlkkE3Q-S1qu)
offer V2.21 for the **V2** controller. No newer public release was found in
this search; this does not establish that none exists. The folder lists a
V2.21 updater, but its bytes were not independently downloaded and compared
with the updater in this repository.

A wider search on the same date found no other build:
* every archived capture of Manba's support and update pages;
* the Wayback index of `manba.cc` and of Manba's Shopify file store;
* about 250 guessed file names on that store;
* GitHub, Reddit and Chinese sources.

That rules out an older V2, any V1 other than 2.56, and any screen-board
firmware. A user on the
[LopeKinz repository](https://github.com/LopeKinz/Manba-One-V2-Firmware-tools/issues/3)
reports that Manba support called V2.21 the latest V2 firmware, with no
rollback package.

## Local image

`manba_one_V2.21_firmware.bin` is 489,472 bytes (`0x77800`), SHA-256
`5262c4c78a4a74bb742f7b0ebf45d1f2f5c2544e7a9a6102f18e33410ce57cab`.
It occurs byte-for-byte in the repository's original updater at **file offset**
`0x1712f0`. The previously noted `0x5732f0` is its virtual address when the
updater is loaded at its preferred image base of `0x400000`. The updater's SHA-256 is
`8ee648c9d5edbc34632089fef045205fa88e7ad1cae28e077c879b54e1f59f84`.

The FOT header declares a 422,912-byte (`0x67400`) image, including the
8-byte header. Its SHA-256 is
`a2f6a5a8c71b861921c652abe8c5376c7cc229a85514cfe1ee01d43c71fae714`,
matching the independently published [V2.21 image hash](https://github.com/LopeKinz/Manba-One-V2-Firmware-tools/blob/main/firmware/SHA256SUMS.txt).
The remaining 66,560 bytes (`0x10400`) of the repository file are all zero.
The existing file is retained unchanged; do not assume the padding belongs to
the update image.

Offsets below are relative to the beginning of the FOT image; end offsets are
exclusive.

| Range | Contents |
| --- | --- |
| `0x00000-0x00200` | FOT header: `INFO` (chip `EPIC`, device key, hardware ID, version 221, CRCs), `DEV`, `KEY`, `DATA` tags; CRC16 of `0x00-0xFE` at `0xFE` |
| `0x00200-0x52800` | `XCOD` section: 0x600-byte header with per-block CRC list, then 0x52000 bytes of scrambled RISC-V code |
| `0x52800-0x66200` | `XRES` section (voice prompts, EQ presets) plus 0x600 bytes of padding |
| `0x66200-0x66400` | Byte-identical copy of the first 512 bytes |
| `0x66400-0x67400` | Flash header written to the start of flash: boot header, region table, kept-bytes record, Bluetooth names, boot code |

### Decoding

Nothing is encrypted in a cryptographic sense. The main chip (marked
`ZC32RF1M`) is a Bluetrum RISC-V part that reports the code name `EPIC`, and
the image uses Bluetrum's documented scrambling (see
[kagaimiq/bluetrum-tools](https://github.com/kagaimiq/bluetrum-tools)):

* Every 512-byte block is XORed with an LFSR keystream (table polynomial
  `0xA3000000`) seeded with `section_key ^ block_crc`, where `block_crc` is
  stored in the section header and equals CRC-16/CCITT of the plain block with
  initial value `block_index + 1`.
* `XRES` uses key `0`; `XCOD` uses the product code key `0xC4816401` (shared
  with the Anbernic RG G01 image). Because the LFSR is linear, the tool also
  recovers an unknown key from the data and accepts it only if every block CRC
  verifies.
* The flash header is scrambled with `LVMG`/`XAPP` keys; its region table holds
  the CRC16 of the plain `XCOD` code and of `XRES` plus its zero padding.

`python tools\firmware_tool.py unpack updater\ManbaOne_V2.21.exe <new-folder>`
writes `xcod.bin` (code, loaded at `0x10000000`), `xres.bin`, the resource
files, `boot.bin` and `info.json`, and reports every checksum.

### What the controller checks during an update

From the device-side parser in `XCOD` (V2.21, function `0x1001c23a`):

| Field | Check |
| --- | --- |
| `0x00` | `FOT\0` magic, otherwise error 3 |
| `0xFE` | CRC16 (init `0xFFFF`) of bytes `0x00-0xFD`, otherwise error 3 |
| `INFO+0x00` | `EPIC`, otherwise error 4 |
| `INFO+0x10` (`0x6C`) | must equal a fixed value the device holds (product key), otherwise error 2; it does not depend on the image content |
| `INFO+0x28`, `+0x2A` (`0x84`, `0x86`) | CRC16 of the two 512-byte halves of the flash header area, with the kept bytes (Bluetooth address) zeroed. The device compares them with its *current* flash header: if both match, the same firmware is already installed and it refuses with error 1 |
| `INFO+0x2C` (`0x88`) | CRC16 of `0x200` up to the header copy (both sections) |
| `INFO+0x2E` (`0x8A`) | CRC16 of the flash header area |

The update data is written to flash; the header copy is parsed again, and
the new flash header is written last into the other of two header slots.
`firmware_tool.py patch` recomputes all of these, the block CRC lists, the
region CRCs and the region table key. Rebuilding an unmodified image produces
a byte-identical file.

### Is the firmware signed?

No. Every layer was checked:

| Layer | What protects it | Signature? |
| --- | --- | --- |
| Updater `.exe` | none; no Authenticode certificate (PE certificate table empty), no Windows crypto imports (`Crypt*`, `BCrypt*`, `WinVerifyTrust`) | no |
| Updater checks | 16-byte hardware ID and version compared with the device's answer to command `F1` | no |
| FOT image | CRC16s listed above, a fixed product key (`INFO+0x10`) and LFSR scrambling whose keys are known or recoverable from the data | no |
| Device update code (`fot_receive` `0x1001c82e` and the 33 functions it reaches) | the same CRC16s and key; no call path to any hash or crypto routine | no |
| Boot code (3,072 bytes, written by the update itself) | CRC16 of the boot code and region table; identical in V1 and V2.21, no crypto constants | no |

The firmware does contain SHA-256 constants (`xcod` `0x5142c`, `0x5144c`) and
the P-192 field prime (`0x51414`). They are used only by a separate group of
functions (`0x1003a404`-`0x1003b0d2`, `0x10049382`, `0x10049426`): the
elliptic-curve and SHA-256 math of Bluetooth Secure Simple Pairing, not the
update path.

What this means for a modified build: anyone can produce one, and the
controller has no way to tell it from an official image. `firmware_tool.py
patch` already does this, verifying every check before it writes the file.
The mask ROM was not read, but a patched build keeps its boot header and boot
code byte-identical to stock, so whatever the ROM checks there still passes.
The flip side is that nothing stops a broken image either. The update
handler is part of the firmware itself (it runs from flash at `0x1001c82e`),
so an image that crashes early could leave only the chip's ROM download mode
for recovery. Keep changes small and verified.

### Resource inventory

`python tools\firmware_tool.py resources <updater.exe or FOT> <new folder>`
writes `index.html` (an offline viewer: byte maps, a filterable list of every
item, previews, decoded descriptors, hex), `inventory.json` and the extracted
files. Every byte of five layers is assigned to an item:

* `updater`: the Windows program;
* `fot`: the update image as stored;
* `xcod`: the descrambled program;
* `xres`: the descrambled resource section;
* `boot`: the boot code.

Each item lists its offset in every layer (the `.exe`, the FOT where it is
scrambled, the plain section) and its run-time address. Code ranges come from
`tools/data/codemap_<hash>.txt`, exported from Ghidra for V2.21 and V1 2.56.

What the two published builds contain (V2.21 offsets; V1 has the same set at
nearby offsets unless noted):

| Kind | Items | Where |
| --- | --- | --- |
| Pictures for the controller screen | **none** | not in either firmware or updater (they live in the screen chip) |
| Pictures in the updater program | 26: app icon at 8 sizes, 16 MFC cursors, 2 toolbar bitmaps | `.rsrc`, `0x1f42e0`-`0x1f8214`; Windows tool only |
| Voice prompts | 31 files named `*.mp3` (plus 12 empty entries): poweron, ring, update, `en_*` | `xres` `0x640`-`0x12b00`. Masked MPEG-2 Layer III (see below); the viewer writes 30 of them as playable `xres_<name>_decoded.mp3`. **Not used**: no code reads the resource area (`0x11000000`) or any resource name, in V2.21 or V1. Leftovers from Bluetrum's speaker SDK; identical in both builds, decoded audio included |
| EQ presets | 6 (`eq_classic` ... `eq_rock`, 288 bytes, `EQ` header) | `xres` `0x12b00`-`0x131c0`, not used either |
| Bluetooth names | `bt_Gamepad1-`, `Manba One BFM`, `Gamepad_Touch`, `Pro Controller`, `Xbox Wireless Controller`, `Gamepad1`, `KeyBoard`, `ZX_Receiver` | `xcod` `0x4d8b6`; V1 lacks `Manba One BFM` and `ZX_Receiver` |
| Bluetooth service records | HID "GamePad" (touch-screen digitizer), PnP `045e:02fd` + HID "Xbox Bluetooth Gamepad" (Microsoft), PnP `057e:2009` + HID "Wireless Gamepad" (Nintendo), PnP `1949:0402`, HID "BTP-KP50A BFM" (keyboard + consumer + gamepad) | `xcod` `0x4d934`-`0x4e2ab`, each with its HID report descriptor |
| USB devices | Switch Pro Controller `057e:2009`, Xbox 360 `045e:028e` (XInput), HID gamepad `0079:181c`, update mode `8087:1024` (mass storage) | `xcod` `0xe0d0`-`0xedb2`, with configuration descriptors, 2 USB HID report descriptors (203 and 124 bytes) and strings ("Manba One", "Pro Controller", "Nintendo Co., Ltd.", "Update", ...) |
| Bluetooth address | settings in the FOT header (`0x100`): address `98:B6:E9:1A:78:60`, range `98:B6:E9:00:00:00`-`FF:FF:FF` (Nintendo prefix); the device keeps its own address on update | plus the string `98:B6:E9:D4:FC:8D` at `xcod` `0x3b88` |
| SDK settings | Bluetrum configuration block with the SDK's default names `BT-BOX`, `BT-Photo`, `LE-Remoter` | FOT flash header area `0x66500` |
| Tables | crypto constants (above), 27 pointer tables (jump tables and callbacks) | `xcod` |
| Code | 89% of `xcod`; 5% unidentified data (constants and code Ghidra did not decode); 3.4% padding | |

`BTP-KP50A` is the Bluetooth name of the BEITONG KP50 controller, so this
firmware platform is shared with it.

The voice prompts are MPEG-2 Layer III streams: 16 kHz mono at 16 kbit/s
(72-byte frames), or 22.05 kHz at 24 kbit/s for `poweron` and `max_vol`. From
byte 64 of each clip, the frames are XORed with a repeating 32-bit key. The
key changes at the first frame that starts on or after every 512 bytes
(counted from byte 64). Each key follows from the frame header, which is the
same in every frame; the first one comes from the run of identical words at
the end of the clip. The first 64 bytes use a key of their own and are left
out, which only shortens the silent lead-in. `ring.mp3` (24 kHz, 64 kbit/s,
two channels) does not follow this scheme and stays undecoded.
`decode_prompt()` in `tools/resources.py` implements it. All 30 decoded clips
play in a browser and show speech-like loudness and zero-crossing patterns.

Nothing in these files can change the pictures on the controller's screen.
The resources that would change something visible to a console or PC are the
names, the USB and Bluetooth descriptors and the address settings. Behaviour
patches come next, after the viewer.

### Functional map

[MAP.md](MAP.md) maps the V2.21 program: boot, main loop, input pins, how the
USB mode is chosen at plug-in, Bluetooth, turbo, macros, rumble, power,
settings storage, the full screen-link protocol, the 10 RGB LEDs (WS2812 type,
driven by the main chip), names and IDs that can be changed, and tunable
values with their addresses.

### Main chip and screen chip

The screen board has its own processor (a JieLi AC696x, per the
[G01 comparison](https://github.com/LopeKinz/Manba-One-V2-Firmware-tools/issues/2)),
which draws the menu, stores the images and records macros. The official
updater only reaches the main chip. The two chips talk over a UART:

* main to screen, every tick: 21 bytes `55 AA ...` with state, mode, stick
  bytes and the 6-byte button state, then a sum checksum (built at `0x501f0`);
* screen to main: `A5 5A xx cmd len payload sum` (dispatcher `0x100148cc`).
  Seen commands: `01` settings, `02` rumble, `05`-`07` mapping and
  calibration tables, `08` macro data per config, `09`/`0A` modes, `0B` stick
  calibration, `0C` level, `0D` menu flag, `0E` misc, `F0` power off,
  `FF` factory reset.

Command `0D AA` sets the flag at RAM `0x1233b`. While it is set, the input
routine calls `0x10016e3a` at the end of each pass, which clears the outgoing
report (buttons released, sticks centred). That is why nothing reaches the
console or PC while the menu is open, including during macro recording; the
screen still records from the button bytes it receives.

### Manba One V1 (KM008) for comparison

Manba published `KM008_V2.56.exe` for the first Manba One
([download](https://cdn.shopify.com/s/files/1/0624/1465/1626/files/KM008_V2.56.exe?v=1716797534),
2,245,632 bytes, SHA-256
`54979ba858a2968439b4ae03df6bc805063070d1a3f623952e54c1d3df46617b`, May 2024).
It is the same updater program and its image has the same hardware ID as the
V2 (`a1ca51da724cb6103658c05d7d4e2055`), version 256, and the same code key;
`firmware_tool.py unpack` decodes it with every check passing.

Its screen command dispatcher (`0x1001719c`) handles commands 01, 02, 04, 05,
06, 08, 09, 0A and FF only: there is no `0D` menu flag and no report-clearing
routine, so on the V1 button presses reach the console or PC while the menu is
open, including while recording a macro. The `macro-passthrough` patch is
gives V2.21 that behaviour back (works on one controller, see
[the updater notes](../updater/README.md#before-you-flash-the-pass-through-updater)). Do not flash the V1 image on a V2: it lacks V2
features such as stick calibration (command `0B`).

Both versions were decompiled with the same memory map (V1 copies `aram` and
`dram` from the same flash addresses) and matched function by function:

| | V1 2.56 | V2.21 |
| --- | --- | --- |
| Screen command dispatcher | `0x1001719c`, command byte at RAM `0x10e1b` | `0x100148cc`, command byte at `0x10e13` |
| Command `0D` (menu open/closed) | not handled | sets `menu_active` (`0x1233b`) to 1 for `AA`, 0 otherwise |
| Input loop | `0x10016996`: reads buttons and sticks, builds the report, compares it with the last one, sends it | `0x10016f4e`: the same, then `if (menu_active && !host_flag_c9) { report_clear(); return; }` (the call is at `0x100176fa`) |
| Report clearing | none: no function in V1 centres the sticks | `report_clear` (`0x10016e3a`): buttons released, sticks centred, M1-M4 cleared; the only such function |
| Status frame to the screen | `0x1001513c` | `0x501f0`; also echoes `menu_active` in byte `0x13` |

So the V1 never had a "pass-through while recording" feature: the screen chip
records from the button bytes in the status frame, and the main chip sends the
same buttons to the console because nothing stops it. V2.21 added the `0D`
flag and the clearing. The patch removes only the `report_clear` call; the
early `return` stays, so the turbo handling that follows is still skipped
while the menu is open, as before.

`host_flag_c9` (`0x1103b`) is set when the host sends the vendor report
`DF 21 37 C9`; it also changes the report layout. The blanking applies only
while it is clear. Which device sends it (probably Manba's receiver or app)
is not known.

The Manba's own screen firmware decides when recording starts and ends
(`macro_record` in the G01 build), but it only reports "menu open" to the
main chip. Passing presses through *only* while recording therefore needs a
change in the screen firmware: send `0D 00` when recording starts and `0D AA`
when it ends.

## Updater analysis

Standalone Ghidra analysis of the original updater identified the update
handler at `0x004024d0`. It reads device information with `F1`, compares the
16-byte hardware ID and version with embedded metadata, then copies 512-byte
chunks from `0x005732f0` into the buffer passed to `deviceUsb_Request` with
opcode `F0`. The handler checks `F2` after the first block and again after the
loop, rather than after every block. This observation is from static analysis,
not a hardware test.

The updater extracts `DeviceUsb.dll` from its resources. The embedded DLL
starts at file offset `0x1f20e0`, is 8,704 bytes, and has SHA-256
`fad660bc7e006c58f37db9d75b72bf30c089ef62fc4e72673cbfd424d247b5e5`.
Its `deviceUsb_Request` function at `0x10001340` passes the supplied buffer to
Windows `IOCTL_SCSI_PASS_THROUGH_DIRECT` (`0x4d014`); no payload
transformation was identified in that function. This does not establish how
the controller decodes or validates the payload.

The modded updater differs by one byte at file offset `0x1ae8`, changing a
conditional branch from `0x75` to `0x74` (virtual address `0x004026e8`).
It reverses the equal-version condition; it does not add firmware editing.

To reproduce the local size, embedded offset, and image hash from the
repository root without writing files:

```powershell
python -c "from pathlib import Path; import hashlib,struct; b=Path('firmware/manba_one_V2.21_firmware.bin').read_bytes(); e=Path('updater/ManbaOne_V2.21.exe').read_bytes(); n=struct.unpack_from('<I',b,4)[0]+8; print('stored:',len(b),'image:',n,'updater offset:',hex(e.find(b))); print('image SHA-256:',hashlib.sha256(b[:n]).hexdigest()); print('zero padding:',all(x == 0 for x in b[n:]))"
```

To extract the declared image from the updater into a new file:

```powershell
python tools\firmware_tool.py extract updater\ManbaOne_V2.21.exe manba_v2.21_extracted.bin
```

The extractor validates the observed FOT header and directory copy, rejects
ambiguous matches, and refuses to overwrite an existing output. It writes the
declared image without the extra zero padding; use `unpack` to decode it.

## Analysis setup and next steps

[Reverse Engineer Anything (REA)](https://github.com/app-creative/REA-Reverse-Engineer-Anything)
was tried against the original updater using `rea-agents` 4.0.1. On this
Windows host it rejected the x86 PE target for its Windows Ghidra provider;
Ghidra and the required JDK were also not configured, and Hopper integration
was unavailable on Windows. No REA decompilation was obtained. REA's
[installation documentation](https://github.com/app-creative/REA-Reverse-Engineer-Anything/blob/main/docs/installation.md)
describes supported hosts and provider prerequisites.

For this investigation, portable Ghidra 12.1.4 and Temurin JDK 21 were
installed under `%LOCALAPPDATA%\ManbaOneV2-tools`. Their official archive
SHA-256 hashes were checked before extraction. A persistent Ghidra project at
`%LOCALAPPDATA%\ManbaOneV2-tools\analysis\manba-analysis.gpr` contains the
analyzed updater and DLL. To open it, run:

```powershell
$env:JAVA_HOME = "$env:LOCALAPPDATA\ManbaOneV2-tools\jdk-21\jdk-21.0.13.1+2"
& "$env:LOCALAPPDATA\ManbaOneV2-tools\ghidra-12.1.4\ghidra_12.1.4_PUBLIC\ghidraRun.bat"
```

In Ghidra, open the project via **File > Open Project**, then open
`ManbaOne_V2.21.exe` or `DeviceUsb.dll`. The project and installed tools are
local to the machine used for this investigation, not part of the repository.

Display and boot images live on the screen processor, not in this image.
Changing them needs a way to read and write that chip (for example a JieLi
USB update mode like the G01's, or its board pads).

If a modified main image stops the controller from booting, the L3 update mode
(part of the application) is gone too; the remaining recovery path is the
Bluetrum ROM UART bootloader, which needs hardware access. Flash modified
images at your own risk.

### Display processor lead

An [independent researcher](https://github.com/LopeKinz/Manba-One-V2-Firmware-tools/issues/2)
reports that the Manba V2 screen-board `U1` may be a JieLi AC696x and that a
related Anbernic RG G01 has a separate screen firmware. Anbernic's
[official G01 page](https://win.anbernic.com/download/688.html) does list
separate controller and LCD updates. These are leads, not proof of the Manba
chip identity, pinout, update path, or firmware compatibility.

Before attempting image changes, identify the markings and board revision on
the actual Manba screen board and obtain a verified backup and recovery path.
The G01 firmware and its flashing procedure must not be used on the Manba
without establishing compatibility. No corresponding Manba LCD update was
found in this search. Macro behaviour may reside elsewhere and requires its
own analysis.

### Related firmware comparison

Fantech publishes two WGP15 updaters, labelled
[V1.4](https://fantechworld.com.au/pages/download-console) and
[V1.5](https://fantechworld.com/pages/download-console). Both contain FOT
images with hardware ID `a1ca51da724cb6103658c05d7d4e2020`, while the Manba
image uses `a1ca51da724cb6103658c05d7d4e2055`. Their FOT version fields are
142 and 156 respectively; the download labels are not exact version fields.

| Image | SHA-256 |
| --- | --- |
| WGP15, labelled V1.4 | `6d77416a841bba21166e294c07df634bc1b27cce7dae6e627c3af8d409e17a1b` |
| WGP15, labelled V1.5 | `e206c2521b8308ffd1242efcbcbfa4bfbc80282b362385fd0e973e800f1ee19e` |

Over the common range `0x210-0x52800`, the WGP15 payloads have 3.904%
identical bytes; Manba versus the WGP15 V1.4 payload has 0.399%. Scrambled
data differs whenever a block or the code key changes, so this says little
about how related the code is. The WGP15 files are
research samples only: never flash them to the Manba.
