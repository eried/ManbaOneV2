
## Usage

1. Disconnect and turn off the controller
2. Open one of the FW Updaters
3. Hold the left stick down (LS) and turn the controller on
4. Connect the controller
5. Follow the instructions

## FW Updaters

`ManbaOne_V2.21.exe`: The original updater tool.  
`ManbaOne_V2.21_modded_to_update_already_updated.exe`: A modified version that allows re-installing the firmware even if it's already up to date. Use it to go back to stock.  
`ManbaOne_V2.21_macro_passthrough.exe`: V2.21 where buttons and sticks still reach the PC/console while the screen menu is open, so a macro plays while you record it.

<img width="803" height="413" alt="image" src="https://github.com/user-attachments/assets/7760e142-e57b-4088-9711-f1551cd5c72f" />

> [!CAUTION]
> The pass-through was flashed on one controller (2026-11-30) and works.
> Use at your own risk, and report your results in
> [Issues](https://github.com/eried/ManbaOneV2/issues).

## Macro pass-through

* Changes one instruction: the call that blanks the report while the menu is
  open (`xcod 0x176fa`, `jal report_clear` becomes `nop`).
* Menu navigation also reaches the PC/console, for the whole menu.
* Back buttons with a macro may fire while in the menu.
* The original Manba One (V1) never blanked the report; this brings that back.
* Rebuild it: `python tools\firmware_tool.py patch updater\ManbaOne_V2.21.exe out.exe --apply macro-passthrough`
  (SHA-256 `9c19f2679f1273b1cb416eed27b50fe7a1ffebec8235f9ef256303351c5e0e21`).

## Modder

`ManbaOne_V2.21_Modder_EXPERIMENTAL.exe` in the release, or
`python tools\manba_modder.py`.

| Option | Stock | Where (V2.21) |
| --- | --- | --- |
| Macro pass-through | off | `0x100176fa` |
| Turbo speed | 10 | `0x148c6`, `0x10016248`, `0x100161b8`, `0x10016290` |
| Turbo press time | 50% of the cycle | `0x100161b8` |
| Trigger press point | 16 of 255 | `0x1001716a`, `0x10015a64`, `0x10015a7a`, `0x10015ae8`, `0x10015afe` |
| Rumble weakest / strongest | 40 / 255 | `0x10013998`, `0x100139c8`, `0x100139ae` |
| Sticks: full at | 84% of the travel | `0x10017288`, `0x1001738c`, `0x10017392` |
| Sticks: response | boosted | `0x10017760`, `0x10017768` |
| D-pad diagonals | allowed | table `0x1004e54c` |
| Turn off at battery level | 5% | `0x10018024` |
| Turn off when idle | 10 min | `0x5077a`, never: `0x5078e` |
| 1 ms polling, DInput | 5 ms | `xcod 0xe3b5` |
| Names (9, 10, 7, 13 chars) | Manba One, Controller, Gamepad, Manba One BFM | USB strings, Bluetooth name |
| Advanced: Switch 1 ms polling | 8 ms | Switch endpoint |
| Advanced: trigger stop press point | 1x | `0x10015642`, `0x100156fe` |
| LEDs: flowing rainbow, slower | 1x | `0x10013b8e` |
| Light Show: lots of themes and effects, and an animation per LED mode and color (up to 48 frames each, fade, menu color, react to triggers, sticks, any or one button per grip, buttons by side, battery, turbo, macro or macro progress, with brightness levels), and menu colors (what each menu color shows as) | off | jumps at `0x10013f5a`, `0x10013fe2`, `0x10014066`, `0x1001406c`; engine at `0x1002b03c`, `0x10019468` and `0x1000ff54`; frames in the free gaps (firmware/MAP.md) |

* DInput and Bluetooth names show after a factory reset.
* Switch and iOS names are fixed: consoles check them.
* Hidden until tested: forced power-off time (its tick may be 1 ms, not 5 ms) and stick center snap.
* Flashed so far: the pass-through and the v0.3.1 LED animation (Order test).

## Version check

The modded updater differs from the original by one byte (`0x1ae8`, `75` to
`74`), so it installs the same version again. Make it yourself:

```powershell
python tools\firmware_tool.py make-reinstaller updater\ManbaOne_V2.21.exe ManbaOne_V2.21_reinstaller.exe
```
