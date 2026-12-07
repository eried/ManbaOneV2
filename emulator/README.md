# Emulator

The Manba One V2's main chip running its real firmware (stock V2.21 or any updater from the tool)
on [Unicorn](https://www.unicorn-engine.org/). No controller needed.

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

`ManbaEmulator.exe` (in the release zip, next to the tool) is `live.py` built with
PyInstaller (`tools\release.spec`). Run it for the stock firmware, drop an updater on it, or pick
"When done: Open in the emulator" in the tool. `--check` boots without a window and exits 0 if it
ran. `no_cfg.py` turns off Control Flow Guard in the built exe, otherwise Unicorn's generated code
can't run.

<img width="900" alt="image" src="https://github.com/user-attachments/assets/e24d25b5-12d7-425d-aab1-a5c7926d924c" />

## 3D view

`python emulator\live.py [updater.exe]` (or the .exe) opens the 3D view in the browser, only on
127.0.0.1 (`webview.py`):

* The controller model with the live screen, the LEDs on the light bars ("LED halos" adds a halo)
  and a gold ring on each pressed button.
* Drag to turn it. Click the screen to fly in, click again to go back.
* Input: any gamepad the browser sees, the keyboard, or the panel (sticks, triggers, buttons,
  "Latch buttons", motion, battery, USB power, the power switch, "plugged into a PC" with the
  report the PC gets, another updater).
* Click "Firmware" five times for dev mode: the camera position (a `"view"` in `rig.json` makes it
  the start view) and the points editor (click a label, then where it goes on the model). Save
  writes `rig.json` when started with `--edit-points`.
* The LEDs update after every 10 ms of controller time. The view is only drawn again when something
  in it changes.
* "Low CPU" runs a quarter of the firmware instructions per millisecond: about half the CPU.
  Buttons reach the PC up to 3 ms later and a light effect can be a step off; turbo speed, stick
  readings and the LED rate stay the same.
* Closing the page or Quit stops the emulator. `--tk` gives the plain window.

The model (`web/model.glb`; in a release `_internal\web\model.glb`) is not in the repository; without
it the screen shows flat. `web/rig.json` says where the screen, buttons and LEDs are
(`web/make_rig.py` makes it). three.js 0.160 is in `web/vendor` (MIT).

The status line says OFF, CRASHED, ERROR (a problem in the emulator or an input; it keeps running),
NOT RESPONDING (no new frames) or DISCONNECTED (the emulator is gone). The page refuses requests
from other sites.

## Event log

`monitor.py` keeps a timed log: what the PC gets and what is held back (menu open, or a mod), what
the screen sends, LED mode and color, rumble, macros, turbo, charging, power off, a stuck main loop
(the real watchdog would reset it) and crashes (the emulator itself goes on). See it in the 3D
view's console (` key), with `run.py --events`, or check it in scenarios (`event`, `no_event`,
`healthy`).

Power: the switch OFF without USB power goes dark at once, as on the controller. When the firmware
turns itself off (idle, low battery, the menu) the emulator stops there. Restart turns it on.

## Scenarios (automated tests)

`python emulator/run.py tests/scenarios/*.json` runs scenarios without a window and exits 0 if all
checks pass.

* A scenario picks the firmware (stock, an updater, or tool settings built on the spot), then
  steps: wait, press, sticks and triggers (set or ramp), motion, battery, USB power, the screen's
  LED settings or menu keys, record, and checks.
* Checks: LED colors and which are lit, the XInput report, the screen page and status,
  `changing` / `steady`, and `engine`: every recorded LED frame must equal the LED engine's own
  math for what the firmware saw at that moment. So "a rainbow that follows the triggers" is
  checked frame by frame.
* Time is the emulator's, so every run gives the same frames.
* `--repl` takes one step per line (JSON or `press a for 100`, `ramp lt=0:1 over 500`,
  `screen led_mode=breathing color=red`) and answers with one JSON line, to drive it from another
  program.

Format: `scenario.py`. Examples: `tests/scenarios/`, run by `tests/test_scenarios.py`.

## Plain window

`python emulator\live.py --tk [updater.exe]`: the rebuilt screen and the LEDs on the controller
picture, at real speed. Input from the first XInput pad (the Manba in PC mode works, Home
included) or the keyboard: arrows D-pad, Z X C V for A B X Y, Q E for LB RB, Backspace -, Enter +,
H Home, F Capture, 1-4 M1-M4, I J K L left stick, T G triggers.

## The screen (`screen.py`)

Nobody has the screen chip's firmware, so the screen is rebuilt from the controller and the link
protocol: boot logo, home page, the menu after holding Home 3 s, and pages for brightness, LED
colors and modes, vibration, stick calibration, button test and Help. It reads the main chip's
status frames and sends the real commands (LED settings, rumble, menu open, battery), so the
firmware reacts as it would. Layout, colors and exact values are approximations.

Settings follows photos of the real screen ([screen/PAGES.md](../screen/PAGES.md)): Config1 to 3
and Switch on the left, each with its own Button, Joystick, Trigger and Vibration.

* Button: eight single buttons and M1 to M4. A single button opens Button Mapping: tap the button
  it should send, flick a stick for Turbo, + keeps it.
* Joystick: Curve and Dead Zone. Trigger: Dead Zone and Stroke (50% to 100%).
* Picking Switch asks first, then goes back to the home page. The mode change itself is not sent:
  the firmware then waits on Bluetooth.
* They send the firmware's own commands, each byte checked against the running firmware.
* Guesses: the pages behind Curve and the Dead Zone tabs, the limits, the two extra curves, and
  when a Config is sent (here: when it is picked). The macro recorder behind M1 to M4 and the main
  menu's Mode page are not rebuilt. Language shows English only.

## What is real

All firmware code, from reset: startup, settings in flash, inputs (button shift register, D-pad,
ADC for sticks, triggers and Home), turbo, macros, the LED task and the modder's LED engine,
rumble, the screen link both ways, the XInput report.

## What stands in

| Part | How |
| --- | --- |
| Mask ROM (not in the image) | Python for the routines used: memset, memcpy, printf, the RTOS calls |
| Threads | only the main thread runs; Bluetooth and audio threads do not |
| Flash | a Python copy; the firmware's read, program and erase are replaced |
| Chip ID check at boot | passes, as on a real chip |
| Bluetooth | its state reads "started"; no radio |
| Interrupts | between slices of 20000 instructions: 1 ms timer, screen receive, the ADC's next sample. The ADC answers the main loop at once, as the chip does before the loop comes around again |
| 5 ms system tick | the ROM's tick goes on into the firmware's 0x16000 (screen link, then the main loop's slower half) |
| Custom Bluetrum instructions | done in Python when they trap (only Bluetooth key mixing uses them) |
| USB | `usb_connect()` sets the state a PC would; no USB traffic |
| Motion sensor | an LSM6DS3 on the bit-banged I2C bus (PA2 / PA4); `set_motion()` feeds it |

## Known differences

Seen in the settings sweep:

* The screen's "Switching off" time before power off (idle, low battery) is a guess: 2 s.
* The firmware's forced power-off wait never runs: the power switch cuts the battery first.

## Board model (`board.py`)

From the firmware's own pin reads, checked through the XInput report: A, B, X, Y and M1-M4 on a
shift register (PE3 load, PA1 clock, PE1 data); LB PA2 and RB PA4 (active high); Back PA1, Start
PE3, LS PB0, RS PA3, Capture PE4 (active low); D-pad PF0 (low down, high up) and PF5 (low right,
high left); sticks on ADC channels 7, 2, 0, 1 and triggers on 8, 9; Home on ADC channel 12; the
power switch on PA0; USB power on SFR 0x6c bit 20.

Found with it: the stock firmware scales each LED by a fixed table at `0x17da8`, 20% for LEDs 1-4
and 7-10 and 100% for LEDs 5 and 6, after any animation.
