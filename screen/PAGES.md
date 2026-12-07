# The real screen's Settings pages

Written down from photos of a Manba One V2 (2026-12-07), as the reference for the rebuilt screen in
the emulator (`emulator/screen.py`). The photos are not in the repository.

Look: black background, dark blue rounded panels, white bold text, the picked entry in a yellow
pill, notes in light blue with a yellow heading. Header: logo, page title, then the keys as light
blue circles (`X Reset`, `- Back`, `+ Yes`) and a yellow-green line below.

## Settings

Header: Settings, Reset, Back, Yes.

```
( o ) Config1        [ Button ]
(   ) Config2          Joystick
(   ) Config3          Trigger
(   ) Switch           Vibration
```

* Left panel: Config1, Config2, Config3, Switch, each with a round mark; the one in use is filled
  yellow.
* Right: Button, Joystick, Trigger, Vibration.
* Picking Switch opens a page titled Mode: a yellow `!` and "Switching modes will return to the
  homepage. Continue?" (Back, Yes).

## Button

Header: Button, Reset, Back, Yes.

```
[Single Button]      [Multi-button]
  A      LB               M1
  B      LT               M2
  X      RB               M3
  Y      RT               M4
```

* A single button opens **Button Mapping** (Back, Yes):
  * `A = A` in big letters. Tap another button and it becomes `A = B`.
  * "Notice: Single Button Mapping"
  * "Turbo Setting" with an on/off switch.
  * "Notice: Joysticks control ON/OFF": a stick flips the switch.
* M1 to M4 open the macro recorder (not photographed yet).

## Joystick

Header: Joystick, Back, Yes. Two tabs:

* **Curve:** a small graph for "Left Joystick" and one for "Right Joystick" (a straight diagonal),
  then "Joystick Curve: Dynamic relationship between joystick input and output".
* **Dead Zone:** a picture of a stick with its center lit, then "Joystick Dead Zone: Tiny movements
  of the joystick within the centre area will not trigger any response".

## Trigger

Header: Trigger, Back, Yes. Two tabs:

* **Dead Zone:** "Trigger Dead Zone: A certain range where the trigger won't make a response when
  pressed".
* **Stroke:** "Trigger Stroke: Distance of travel required to fully trigger".

Behind Stroke (header: Stroke, Back, Yes): the tabs "Left Trigger" and "Right Trigger",
"Trigger Stroke:100%", a yellow bar with 50% at its left end and 100% at its right, and a picture
of a trigger on the right.

## Vibration

Header: Vibration, Back, Yes. A controller with shake marks, "Vibration Strength", and five blocks
between Min and Max (three lit in the photo).

## Not seen yet

* The pages behind Curve and the two Dead Zone tabs, and their limits.
* The macro recorder behind M1 to M4.
* The main menu's Mode page, Pairing, Display, More, Language.
* How the cursor moves between the two columns of Settings and between a page's tabs and its bar.
* What the screen sends for each value. The emulator sends the firmware's own commands
  (`firmware/MAP.md`, screen to main: 02, 04, 05, 06, 07).
