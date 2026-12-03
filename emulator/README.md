# Emulator

The Manba One V2's main chip running its real firmware (stock V2.21 or any updater built by the
tool), on [Unicorn](https://www.unicorn-engine.org/). No controller needed.

```python
from manba import Manba
e = Manba()                                   # or Manba("my_updater.exe")
e.boot()                                      # reset to the main loop, about 1 s
e.run_ms(300)                                 # the LEDs start after 250 ms, as on the controller
e.send_screen(0x01, bytes([1, 255, 0, 0, 0, 0, 255]))   # the screen picks static red
e.press("a"); e.set_axes(lx=1, lt=0.5); e.run_ms(50)
e.leds                                        # 10 colors, LED 1..10
e.usb_connect("xinput"); e.run_ms(20); e.xinput()   # what a PC would get
e.screen_frames[-1]                           # the last status frame sent to the screen
```

`pip install unicorn` first. Tests: `python -m unittest tests.test_emulator`.

## Release exe

`ManbaOne_V2.21_Emulator_EXPERIMENTAL.exe` (in the release zip, next to the tool) is `live.py`
frozen with PyInstaller. Run it alone for the stock firmware, drop an updater on it, or pick
"When done: Open in the emulator" in the tool's Build dialog. `--check` boots the firmware without
a window and exits 0 if it ran. PyInstaller's launcher has Control Flow Guard on, which stops
Unicorn's generated code; `no_cfg.py` clears that flag in the built exe.

## 3D view

`python emulator\live.py [updater.exe]` (and the emulator .exe) opens the 3D view in the browser
(`webview.py`; it only listens on 127.0.0.1). The page shows a controller model with the live
screen under a glass layer, the 10 LEDs glowing on the light bars ("LED halos" adds a halo to each) and a gold ring on each button
being pressed. Drag to turn it; click the screen to fly in and look at it (turning stops); click
again to fly back. Input: any gamepad the browser sees (all systems, analog triggers too), the
keyboard, or the panel: sticks and triggers, every button (pressed while the mouse is down on it,
or kept pressed with "Latch buttons"), motion (tilt and turn), battery, USB power, the power
switch, "plugged into a PC" with the report the PC gets, loading another updater. The view
starts with the whole model in sight, and the screen fills the view when clicked. Clicking
"Firmware" five times opens dev mode: the camera position to copy (a `"view"` entry in `rig.json`
makes it the start view) and the points editor: every point shows on the model with a label;
click a label (or pick it in the list), then click the model where it goes. Copy points gives the
rig, Save writes `rig.json` when started with `--edit-points`. The page stops the emulator about 5 s after it is closed, or
right away with Quit. `--tk` gives the plain window.

The model (`web/model.glb`, or `manba_model.glb` next to the .exe) is not in the repository; without
it the page shows the screen flat. `web/rig.json` says where its screen, buttons and LEDs are
(`web/make_rig.py` makes it from the model). three.js 0.160 is in `web/vendor` (MIT).

## Event log and console

The emulator keeps a timed log of what the controller does (`monitor.py`): what the PC gets and what
is held back (with the menu open, or by a mod), what the screen sends, the LED mode and color,
rumble strength (the motors' duty, inverted: `0x1ff - 2 x level`), macros starting and ending,
turbo, charging, the firmware switching itself off, a main loop that stops passing (the real
chip's watchdog would reset it) and crashes (an illegal instruction or bad memory access stops the
CPU and is logged; the emulator itself goes on). The 3D view shows it in a console (` or the
panel), `run.py --events` prints it, `--repl` answers with the new events of each step, and
scenarios check it (`event`, `no_event`, `healthy`).

The power switch OFF without USB power goes dark at once, as on the real controller (the switch
cuts the battery). When the firmware switches itself off (idle time, low battery, the menu) the
emulator stops there, as the real one loses power. Restart switches it on. The 3D view's status
line also says OFF, CRASHED, ERROR (something went wrong in the emulator itself or with an input;
it keeps running), NOT RESPONDING (no new frames) or DISCONNECTED (the emulator is gone). Closing
the page stops the emulator; a hidden tab can stay open. The page only answers itself: requests
from other sites' pages are refused.

## Terminal mode and scenarios (automated tests)

`python emulator/run.py tests/scenarios/*.json` runs scenarios without a window and exits 0 if every
check passed. A scenario picks the firmware (stock, an updater, or tool settings built on the spot),
then steps: wait, press, set or ramp sticks and triggers, motion, battery, USB power, the screen's
LED settings or menu keys, record, and checks. The checks cover LED colors and which are lit, the
XInput report, the screen page and status, `changing` / `steady`, and `engine`: every recorded
LED frame equals the LED engine's own math for what the firmware saw at that moment (its clock,
the input report, battery, turbo, macro), times the stock per-LED scaling. So "a rainbow that
follows the triggers" is checked frame by frame while the triggers sweep. Time is the emulator's,
so a scenario gives the same frames on every run. `--repl` takes one step per line (JSON or short
words like `press a for 100`, `ramp lt=0:1 over 500`, `screen led_mode=breathing color=red`) and
answers each with one JSON line, for driving it from another program. Format: `scenario.py`;
examples: `tests/scenarios/`, run by `tests/test_scenarios.py`.

## Live

`python emulator\live.py [updater.exe]` opens a window with the rebuilt screen and the LEDs on the
controller picture, at about real speed. Input comes from the first XInput pad (the Manba itself in
PC mode works, Home included) or the keyboard: arrows D-pad, Z X C V for A B X Y, Q E for LB RB,
Backspace -, Enter +, H Home, F Capture, 1-4 M1-M4 (never sent to a PC in any mode, so always keys),
I J K L left stick, T G triggers. "Plugged into a PC" shows the XInput report the PC would get.

## The screen (`screen.py`)

The screen chip's firmware is not available, so the screen is rebuilt from the controller and the
link protocol: boot logo, the home page (connection, battery, dots, then the logo, "Press [home] 3s
to enter menu"), the menu after holding Home 3 s (Pairing; Mode, Settings; Display, More, Help), and
pages for brightness, LED colors and modes, vibration, stick calibration, a button test and Help.
It reads the main chip's status frames and sends the real commands (LED settings, rumble, menu
open, battery level), so the firmware reacts as it would. Layout, colors and the exact values sent
are approximations [I]; Mode, Button mapping, Joystick, Trigger and Language are not emulated yet.

## What is real

All firmware code, from reset: startup, settings in flash, input reading (the button shift
register, the D-pad pins, the ADC for sticks, triggers and Home), turbo, macros, the LED task and the
modder's LED engine, rumble, the screen link both ways, the XInput report.

## What stands in

| Part | How |
| --- | --- |
| Mask ROM (not in the image) | Python for the routines used: memset, memcpy, printf, the RTOS calls |
| Threads | only the main thread runs; Bluetooth and audio threads do not |
| Flash | a Python copy; the firmware's read, program and erase are replaced |
| Chip ID check at boot | passes, as on a real chip |
| Bluetooth | its state reads "started"; no radio |
| Interrupts | delivered between slices of 20000 instructions: 1 ms timer, ADC, screen receive |
| 5 ms system tick | the ROM's tick goes on into the firmware's 0x16000 (screen link, then the main loop's slower half) [I] |
| Custom Bluetrum instructions | done in Python when they trap (only Bluetooth key mixing uses them) |
| USB | `usb_connect()` sets the state a PC would; no USB traffic |
| Motion sensor | an LSM6DS3 on the bit-banged I2C bus (PA2 / PA4); `set_motion()` feeds it |

## Known differences

Seen in the settings sweep (all settings built and checked one by one):

* Sticks: about 1 in 70 readings is stale or crossed (cause not found yet). Checks use the most
  common reading over a short time.
* Digital trigger bit (LT/RT pressed): past the press point it reads on only about 75% of the
  time. Checks use a majority of reads.
* The screen's "Switching off" before it sends power off (idle time, low battery) is a guess:
  2 s, not timed on the controller.
* The power switch cuts the battery: OFF without USB power goes dark at once, as on the
  controller. The firmware's own forced power-off timer never gets to run there.

## Board model (`board.py`)

From the firmware's own pin reads, checked through the XInput report: A, B, X, Y and M1-M4 on a
shift register (PE3 load, PA1 clock, PE1 data); LB PA2 and RB PA4 (active high); Back PA1, Start
PE3, LS PB0, RS PA3, Capture PE4 (active low); D-pad PF0 (low down, high up) and PF5 (low right,
high left); sticks on ADC channels 7, 2, 0, 1 and triggers on 8, 9; Home on ADC channel 12; the
power switch on PA0; USB power on SFR 0x6c bit 20.

Found with it: the stock firmware scales each LED by a fixed table at `0x17da8`, 20% for LEDs 1-4
and 7-10 and 100% for LEDs 5 and 6, after any animation.
