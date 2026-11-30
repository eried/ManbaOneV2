
## Usage

1. Disconnect and turn off the controller
2. Open one of the FW Updaters
3. Hold the left stick down (LS) and turn the controller on
4. Connect the controller
5. Follow the instructions

## FW Updaters

`ManbaOne_V2.21.exe` – The original updater tool.  
`ManbaOne_V2.21_modded_to_update_already_updated.exe` – A modified version
that allows re-installing the same version. It reverses the version comparison,
so it reports a *different* version as already up to date instead:

<img width="803" height="413" alt="image" src="https://github.com/user-attachments/assets/7760e142-e57b-4088-9711-f1551cd5c72f" />

> [!CAUTION]
> **`ManbaOne_V2.21_macro_passthrough.exe` has been flashed to one controller
> only** (2026-11-30): it installed and the pass-through works. Like any
> firmware update it could still leave a controller unusable. Read
> [Before you flash](#before-you-flash-the-pass-through-updater) first and use
> it at your own risk.

`ManbaOne_V2.21_macro_passthrough.exe` (tested on one controller; rebuild it
yourself with the command below) – V2.21 with one change: buttons and sticks keep reaching
the console/PC while the screen menu is open, so they are also sent while a
macro is being recorded. Buttons used to navigate the menu are sent too, as on
the original Manba One (V1), whose firmware never had the menu blanking. It
includes the same version-check change as the reinstaller, so it installs on a
controller that already runs V2.21.

## Before you flash the pass-through updater

> [!NOTE]
> **First hardware test (2026-11-30, one Manba One V2 on stock V2.21):** the
> updater installed the patch and the pass-through works. In update mode the
> controller shows up on the PC as a USB disk "Gamepad Updater" (`8087:1024`);
> normally it is an Xbox 360 controller (`045E:028E`), and plugged in with RS
> held, a Switch Pro Controller (`057E:2009`). Record/replay timing
> (`pad_logger.py compare`) has not been measured yet. The rest of this
> section comes from reading the firmware. If you try it, please open an
> issue with what happened, good or bad.

What was checked offline:

* After patching, the tool decodes its own output again: every checksum the
  controller and its boot code check passes.
* The decoded program differs from stock V2.21 in **4 bytes only**: one
  instruction at `xcod` `0x176fa` (`ef f0 0f f4` `jal report_clear` becomes
  `13 00 00 00` `nop`). The resources and the boot code are byte-identical to
  stock.
* The `.exe` differs from the stock updater in 590 bytes: the version-check
  byte, the re-scrambled 512-byte code block that holds the change, and the
  checksums that cover it (table below).
* Rebuilding from the stock updater gives the same file, SHA-256
  `9c19f2679f1273b1cb416eed27b50fe7a1ffebec8235f9ef256303351c5e0e21`.

Why it was expected not to break the controller (it did not, on the one
controller tried):

* The changed instruction only runs while the screen menu is open. Start-up,
  USB, Bluetooth, the update mode and the boot code are the same as stock.
* The firmware is not signed (see
  [firmware/README.md](../firmware/README.md#is-the-firmware-signed)), so the
  controller accepts the image exactly like an official one.

What can still go wrong:

* The same as any update: unplugging, a flat battery or a bad cable while it
  writes. The update mode is part of the main firmware, so a half-written
  image could leave only the chip's ROM download mode, and this repository
  has no tool for that.
* Something the code reading missed, for example the screen chip (whose
  Manba firmware is not available) reacting badly to reports while its menu
  is open.

Side effects expected from the code (not each checked on hardware yet):

* Buttons you press to move through the menu also reach the console or PC.
* It passes input through for the whole menu, not only the recording page.
* While the menu is open, the M1-M4 back-button bits are no longer cleared, so
  a back button that already has a macro might play it while you are in the
  menu or recording.

How to flash it:

1. Charge the controller. Use a good data cable plugged straight into the PC
   (no hub).
2. Follow the [Usage](#usage) steps with
   `ManbaOne_V2.21_macro_passthrough.exe`. Do not unplug or close the updater
   until it reports that it is done.
3. Check that presses are sent while recording a macro (a gamepad tester, or
   `tools\pad_logger.py` below), that the menu still works, and whether the
   back buttons fire old macros.

To go back, run `ManbaOne_V2.21_modded_to_update_already_updated.exe`, which
installs the stock V2.21 image (details below).

### Measuring it: record and replay timing

`tools\pad_logger.py` logs every input change with a timestamp (about 1 ms
resolution) and compares two takes step by step. It only reads the
controller; it never writes to it. It uses XInput, or the Windows joystick API
for HID controllers. Standard library only.

```powershell
python tools\pad_logger.py list                                    # is the controller seen?
python tools\pad_logger.py record test.jsonl --note "passthrough"  # Ctrl+C to stop
python tools\pad_logger.py bursts test.jsonl                       # numbered runs of activity
python tools\pad_logger.py compare test.jsonl#2 test.jsonl#4 --html report.html
```

While `record` runs:

1. open the menu and start recording a macro;
2. wait 3 s, play a short sequence, wait 3 s;
3. finish the recording;
4. wait 3 s, then trigger the macro.

The 3-second pauses split the log into bursts (`--gap`, default 2 s). With
the patch, menu navigation shows up as bursts of its own; on stock V2.21
nothing at all should be logged while the menu is open.

`compare` reports:

* whether the replay has the same steps in the same order;
* its speed against the original (from a straight-line fit over the step
  start times);
* how far each step start and step length differs, in ms.

A step is what a macro step can hold: buttons, an 8-way direction per stick,
and triggers past 50%. Steps shorter than 4 ms are ignored (`--min-ms`), and
`--ignore INPUT` leaves out an input such as the button that starts the
macro. `--html` adds a timeline and `--json` the raw numbers. A take can also
be a time window (`test.jsonl@12.5:30`) or the span between marks (press M
while recording; `test.jsonl@m1:m2`).

## Modder: build an updater with your own tweaks

```powershell
python tools\manba_modder.py                                   # window
python tools\manba_modder.py --settings my.json --out my.exe   # no window
python tools\manba_modder.py --read some_updater.exe           # print its settings
python tools\manba_modder.py --list                            # settings keys
```

The release has it as `ManbaOne_V2.21_Modder_EXPERIMENTAL.exe` (no Python
needed; the stock updater is built in). Report results in
[Issues](https://github.com/eried/ManbaOneV2/issues).

Pick the settings in the window and **Build updater** writes a new updater
`.exe`, then offers to start it. It also shows whether the controller is in update mode
(the `8087:1024` disk). The updater flashes as usual and you click through it
([Usage](#usage)). Go back with
`ManbaOne_V2.21_modded_to_update_already_updated.exe`.

* It starts only from the stock `ManbaOne_V2.21.exe` (checked by SHA-256) and
  never overwrites the original updaters. That file is in this folder; it is
  also on [Manba's download page](https://www.manba.cc/pages/manba-one-connection-of-switch2)
  and in their [Google Drive folder](https://drive.google.com/drive/folders/1xQXh8jabB7FnKUf2rDNfSlkkE3Q-S1qu)
  (see [firmware/README.md](../firmware/README.md#availability)).
* **Load** reads a `.json` settings file, or any updater `.exe`. The values
  are read back from its firmware, so a built updater is its own settings
  file. **Save** writes the current settings as `.json`. Changed settings show in blue.
* Each patch site is a unique byte pattern around the changed bytes. The
  same pattern changes stock firmware and reads a modded one back; every site
  must hold its stock bytes before anything is changed.
* A build with only the macro pass-through is byte-identical to
  `ManbaOne_V2.21_macro_passthrough.exe`, the one flashed on 2026-11-30. The
  other options were checked offline (disassembled, rebuilt image decoded
  again with every checksum passing), not on a controller yet.

Options shown by default:

| Option | What it changes (V2.21 address) | Stock |
| --- | --- | --- |
| Macro pass-through | the report-clearing call at `0x100176fa` becomes a NOP (see below) | off |
| 1 ms polling, DInput mode | HID IN endpoint `bInterval` (`xcod 0xe3b5`); XInput is already 1 ms | 5 ms |
| Rumble start / strongest | `out = start + gain x level x strength / 65025` (`0x10013998`, `0x100139ae`); start + gain is kept at 255 or less, as more would wrap around | 40 / 255 |
| Turbo speed | period factor at `0x148c6` and `0x10016248`, press time at `0x100161b8` (half the period) | 10 |
| Digital trigger press point | `0x1001716a`, out of 255 | 16 |
| Auto power-off | idle limit at `0x5077a` (5 ms ticks); "never" clears the sleep request at `0x5078e` | 10 min |
| Forced power-off hold | `0x14908` | 10 s |
| Names | USB strings "Manba One" (9), "Controller" (10), "Gamepad" (7), Bluetooth "Manba One BFM" (13); padded with spaces, lengths never change. "Gamepad" and the Bluetooth name are copied into the settings only when they are created, so they need a factory reset | |

The Switch ("Pro Controller", "Nintendo Co., Ltd.") and iOS ("Xbox Wireless
Controller") names stay locked because consoles check them, and so do the
update-mode disk's names.

Advanced options (shown with "Show advanced options"):

* 1 ms polling in wired Switch Pro mode (a Switch expects 8 ms);
* stick centre snap window (`0x1001731c`, `0x10017416`); its purpose is
  inferred and the window is a few counts out of 65536;
* custom 10-LED pattern: the stock multicolour block at `0x10013f5a` is
  replaced by a copy loop that scales 30 bytes of your colours by the menu
  brightness. It shows for the menu colour that sends black, or (option
  "every colour") for every colour in "Always on" by turning the three
  colour checks at `0x10013f4c` into NOPs.

## Build the macro pass-through updater

```powershell
python tools\firmware_tool.py patch updater\ManbaOne_V2.21.exe updater\ManbaOne_V2.21_macro_passthrough.exe --apply macro-passthrough
```

The tool decodes the embedded image, replaces one call (`0x100176fa`, the
routine that blanks the report while the menu flag is set) with a NOP,
re-scrambles the changed block and recomputes every checksum the controller
and its boot code check. It then decodes the result again and stops if
anything fails. `python tools\firmware_tool.py patch --list` lists the patches.

### Where the behaviour lives (V2.21)

The screen chip sends `A5 5A .. 0D 01 AA` when its menu opens and `.. 0D 01 00`
when it closes. The main chip stores that in `menu_active` (RAM `0x1233b`):

```
screen_cmd_dispatch, command 0x0D (xcod 0x14e8e, FOT 0x1568e, scrambled)
10014e8e  3547      c.li  a4, 0xd
10014e90  6390e702  bne   a5, a4, ...        ; not command 0x0D
10014e94  83465400  lbu   a3, 5(s0)          ; payload byte
10014e98  1307a00a  li    a4, 0xaa
10014e9e  6396e600  bne   a3, a4, ...
10014ea2  0547      c.li  a4, 1
10014ea4  a38de732  sb    a4, 0x33b(a5)      ; menu_active = 1
10014eaa  a38d0732  sb    zero, 0x33b(a5)    ; (other path) menu_active = 0
```

At the end of every input pass the report built from the buttons and sticks
is blanked while the flag is set:

```
input_process tail       xcod     FOT (scrambled)  .exe
100176f0  c967      c.lui  a5, 0x12          0x176f0  0x17ef0  0x1891e0
100176f2  83c7b733  lbu    a5, 0x33b(a5)     0x176f2  0x17ef2  0x1891e2   ; menu_active
100176f6  d5cb      c.beqz a5, ...           0x176f6  0x17ef6  0x1891e6   ; menu closed: keep report
100176f8  cdea      c.bnez a3, ...           0x176f8  0x17ef8  0x1891e8   ; host_flag_c9 set: keep report
100176fa  eff00ff4  jal    0x10016e3a        0x176fa  0x17efa  0x1891ea   ; report_clear()
100176fe  9640      c.lwsp ra, 0x44(sp)      ; return
```

The patch replaces the 4 bytes `ef f0 0f f4` at `xcod` `0x176fa` with
`13 00 00 00` (`nop`). The FOT stores that byte scrambled, so it is not a
one-byte edit in the `.exe`. The tool rebuilds the whole chain, and the
patched updater differs from the stock one in exactly these places:

| `.exe` offset | FOT offset | What |
| --- | --- | --- |
| `0x1ae8` | | version check (`75` -> `74`), so the same version installs again |
| `0x171374`-`0x17137b` | `0x84`-`0x8b` | `INFO+0x28..0x2E` CRCs |
| `0x1713ee` | `0xfe` | header CRC |
| `0x171676` | `0x386` | CRC of XCOD block 187 in the block list |
| `0x1890f0`-`0x1892ef` | `0x17e00`-`0x17fff` | XCOD block 187 (code `0x17600`-`0x177ff`), re-scrambled |
| `0x1d7574`-`0x1d757b`, `0x1d75ee` | `0x66284`-`0x6628b`, `0x662fe` | the same CRCs in the header copy |
| `0x1d7730`-`0x1d7771` | `0x66440`-`0x66481` | region table (new XCOD CRC16) re-encrypted, and its CRC |

An alternative is to make the `0x0D` handler ignore `AA` (store 0 at
`0x10014ea4`). It is not used, because the main chip also echoes
`menu_active` back to the screen in byte `0x13` of its status frame, and the
screen firmware may react to that echo.

To go back, run `ManbaOne_V2.21_modded_to_update_already_updated.exe`: its
stock image differs from the patched one, so the controller accepts it. On a
controller that already has stock V2.21, the controller itself answers "no
update needed" (the header CRCs match, per its update code), so reinstalling
identical firmware is not possible.

## Reproduce the modified updater

With Python 3, from the repository root:

```powershell
python tools\firmware_tool.py make-reinstaller updater\ManbaOne_V2.21.exe ManbaOne_V2.21_reinstaller.exe
```

The tool searches executable PE32 sections for the known version-check
instruction pattern and its reference to the up-to-date message. It requires
exactly one match and a recognizable FOT image. In V2.21 it changes file
offset `0x1ae8` from `75` (JNE) to `74` (JE), reproducing the bundled mod.

Other versions with the same pattern can be patched, but produce a warning:
they have not been verified, and a pattern match does not prove safe
behaviour. Versions with a different pattern are rejected. The tool refuses
to overwrite an existing output and does not change or decode the firmware.

The detection was also checked offline against Fantech's WGP15 updaters
[labelled V1.4](https://fantechworld.com.au/pages/download-console) and
[V1.5](https://fantechworld.com/pages/download-console): their executable code
sections match the Manba updater and the tool changes the same single byte.
They target a different controller and were not run or flashed.
