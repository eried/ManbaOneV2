# Decompiling the main firmware with Ghidra

These scripts turn the descrambled main firmware (`xcod.bin`) into a Ghidra
project with the right memory map and the names found so far, and export C
pseudocode for every function.

Do not commit the decompiled output: it is the manufacturer's code.

## Steps

1. Decode the firmware (from the repository root):

   ```powershell
   python tools\firmware_tool.py unpack updater\ManbaOne_V2.21.exe $env:TEMP\manba_v2.21
   ```

2. Import, analyse and export (Ghidra 12 with JDK 21; adjust the paths):

   ```powershell
   $ghidra = "$env:LOCALAPPDATA\ManbaOneV2-tools\ghidra-12.1.4\ghidra_12.1.4_PUBLIC"
   $env:JAVA_HOME = "$env:LOCALAPPDATA\ManbaOneV2-tools\jdk-21\jdk-21.0.13.1+2"
   $g = "$PWD\tools\ghidra"
   & "$ghidra\support\analyzeHeadless.bat" "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis" manba-xcod-v2.21 `
       -import $env:TEMP\manba_v2.21\xcod.bin -loader BinaryLoader -loader-baseAddr 0x10000000 `
       -processor RISCV:LE:32:default -cspec gcc -scriptPath $g `
       -preScript ManbaSetup.java "$g\manba_v2.21_symbols.txt" "$g\manba_v2.21_seeds.txt" `
       -postScript ExportDecompiled.java "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis\manba-xcod-v2.21-decompiled"
   ```

3. Read `xcod_decompiled.c` and `functions.tsv` in the output folder, or open
   the project in Ghidra (**File > Open Project**, `manba-xcod-v2.21.gpr`).

After adding names to `manba_v2.21_symbols.txt`, refresh the existing project
and the export without re-importing (close the project in Ghidra first):

```powershell
& "$ghidra\support\analyzeHeadless.bat" "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis" manba-xcod-v2.21 `
    -process xcod.bin -noanalysis -scriptPath $g -preScript ManbaSetup.java "$g\manba_v2.21_symbols.txt" `
    -postScript ExportDecompiled.java "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis\manba-xcod-v2.21-decompiled"
```

## Memory map

The image is loaded at `0x10000000`. The startup code (`main_startup`,
`0x1001b936`) copies three parts of it to RAM, where they run:

| Block | Address | From flash | Size |
| --- | --- | --- | --- |
| `comm` (interrupts, flash driver, screen link) | `0x14400` | `0x10000200` | `0x3c00` |
| `aram` | `0x50000` | `0x10003e00` | `0x3e00` |
| `dram` | `0x54000` | `0x10007c00` | `0x2400` |
| `flash_init` (reset code) | `0x10000000` | | `0x200` |
| `flash_copies` (load images of the three blocks above, kept as data) | `0x10000200` | | `0x9e00` |
| `flash` (code, constants and strings near the end) | `0x1000a000` | | `0x48000` |
| `sfr` (peripheral registers) | `0x0` | | `0x1000` |
| RAM (variables) | `0x10000`, `0x18000`, `0x56400` | | |
| `rom` (mask ROM, not in the image) | `0x80000` | | |

`manba_v2.21_symbols.txt` holds names and comments (functions, variables,
registers) and is the place to add new findings. `manba_v2.21_seeds.txt` lists
function entry points found by a linear sweep, so that code reached only
through interrupts or pointers is analysed as well. Both are specific to
V2.21.

## Where to start

* `screen_cmd_dispatch` (`0x100148cc`): every command the screen chip sends.
* `screen_build_status` (`0x501f0`): what the main chip tells the screen.
* `input_process` (`0x10016f4e`): buttons, sticks, report, menu flag.
* `fot_parse_header` / `fot_receive`: how updates are checked and written.

The menu, images and macro recording run on the screen board's own processor
(JieLi), so they are not in this code. The main chip stores the macros it
receives (command `08`) and very likely plays them back (`macro_play`).

Small constants such as `0x3e7` sometimes show as `&pmpaddr55` or similar,
because the peripheral registers occupy addresses `0x0-0xfff`; read them as
numbers.

## Code maps for the resource viewer

`firmware_tool.py resources` reads which bytes of `xcod` are code from
`tools/data/codemap_<first 16 hex digits of the XCOD SHA-256>.txt`. Maps for
V2.21 and V1 2.56 are included; for another build, analyse it as above and
run:

```powershell
& "$ghidra\support\analyzeHeadless.bat" "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis" manba-xcod-v2.21 `
    -process xcod.bin -noanalysis -readOnly -scriptPath $g -postScript ExportCodeMap.java $env:TEMP\codemap.txt
```

then save it under that name with a two-line `#` header (see the existing files).

## Manba One V1 (KM008 2.56) for comparison

The V1 main firmware uses the same memory map, so the same script works with
its own symbol and seed files:

```powershell
python tools\firmware_tool.py unpack KM008_V2.56.exe $env:TEMP\manba_v1
Copy-Item $env:TEMP\manba_v1\xcod.bin $env:TEMP\manba_v1\xcod_v1.bin
& "$ghidra\support\analyzeHeadless.bat" "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis" manba-xcod-v1-2.56 `
    -import $env:TEMP\manba_v1\xcod_v1.bin -loader BinaryLoader -loader-baseAddr 0x10000000 `
    -processor RISCV:LE:32:default -cspec gcc -scriptPath $g `
    -preScript ManbaSetup.java "$g\manba_v1_2.56_symbols.txt" "$g\manba_v1_2.56_seeds.txt" `
    -postScript ExportDecompiled.java "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis\manba-xcod-v1-2.56-decompiled"
```

The V1 counterparts of `screen_cmd_dispatch` and `input_process` were found
by comparing instruction sequences with V2.21; see
[firmware/README.md](../../firmware/README.md#manba-one-v1-km008-for-comparison).

## Screen firmware (JieLi pi32v2)

The screen chip runs JieLi's pi32v2 instruction set, which Ghidra does not ship.
[quarkslab/ghidra-jieli](https://github.com/quarkslab/ghidra-jieli) (Apache-2.0)
adds it; it is a plain SLEIGH module. It was installed into the project's Ghidra
copy as `Ghidra\Processors\JieLi` (only the pi32v2 language, compiled with
`support\sleigh.bat`). Some instructions are still unknown to it, so a few
functions decode partially.

```powershell
python tools\firmware_tool.py screen-unpack lcd193.ufw $env:TEMP\g01_lcd   # writes app.bin
& "$ghidra\support\analyzeHeadless.bat" "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis" g01-lcd `
    -import $env:TEMP\g01_lcd\app.bin -loader BinaryLoader -loader-baseAddr 0x1000100 `
    -processor pi32v2:LE:32:default -scriptPath $g `
    -preScript JieliScreenSetup.java "$g\g01_lcd_symbols.txt" "$g\g01_lcd_seeds.txt" `
    -postScript ExportDecompiled.java "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis\g01-lcd-decompiled"
```

`app.bin` runs at `0x1000100` (flash mapped from `0x1000000`; `app.bin` sits
0x100 into the app area). `g01_lcd_symbols.txt` names what is known so far in
the Anbernic RG G01 screen firmware: the frame senders (`send_cmd0d_menu_flag`,
`send_cmd08_macro`), the menu task, `macro_record`, and the drawing path
(`draw_clear`, `draw_image` and its argument block, `render_task`,
`image_table`); see [screen/README.md](../../screen/README.md#how-a-screen-is-drawn-g01-traced-in-the-code).
Pi32v2 indexed loads and stores (`lh r1,[r0 + r1]`) scale the index by the
access size, which the module does not model: Ghidra's reference addresses
for them (for example `0x1538c` instead of `0x154d8`) are wrong. `g01_lcd_seeds.txt` lists call targets
found by a linear sweep.
