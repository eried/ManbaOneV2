# Ghidra

Scripts to decompile the main firmware (`xcod.bin`) with the right memory map
and names. Don't commit the output: it is the manufacturer's code.

## Main firmware (V2.21)

```powershell
python tools\firmware_tool.py unpack updater\ManbaOne_V2.21.exe $env:TEMP\manba_v2.21

$ghidra = "$env:LOCALAPPDATA\ManbaOneV2-tools\ghidra-12.1.4\ghidra_12.1.4_PUBLIC"
$env:JAVA_HOME = "$env:LOCALAPPDATA\ManbaOneV2-tools\jdk-21\jdk-21.0.13.1+2"
$g = "$PWD\tools\ghidra"
& "$ghidra\support\analyzeHeadless.bat" "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis" manba-xcod-v2.21 `
    -import $env:TEMP\manba_v2.21\xcod.bin -loader BinaryLoader -loader-baseAddr 0x10000000 `
    -processor RISCV:LE:32:default -cspec gcc -scriptPath $g `
    -preScript ManbaSetup.java "$g\manba_v2.21_symbols.txt" "$g\manba_v2.21_seeds.txt" `
    -postScript ExportDecompiled.java "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis\manba-xcod-v2.21-decompiled"
```

Output: `xcod_decompiled.c` and `functions.tsv`. After editing the symbols,
refresh without re-importing:

```powershell
& "$ghidra\support\analyzeHeadless.bat" "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis" manba-xcod-v2.21 `
    -process xcod.bin -noanalysis -scriptPath $g -preScript ManbaSetup.java "$g\manba_v2.21_symbols.txt" `
    -postScript ExportDecompiled.java "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis\manba-xcod-v2.21-decompiled"
```

* `manba_v2.21_symbols.txt`: names and comments, add findings here.
* `manba_v2.21_seeds.txt`: extra function entry points.
* Start with `screen_cmd_dispatch` (`0x100148cc`), `screen_build_status`
  (`0x501f0`), `input_process` (`0x10016f4e`), `fot_receive`.
* Small constants may show as register names (`&pmpaddr55`); read them as numbers.

| Block | Runs at | From flash | Size |
| --- | --- | --- | --- |
| `comm` | `0x14400` | `0x10000200` | `0x3c00` |
| `aram` | `0x50000` | `0x10003e00` | `0x3e00` |
| `dram` | `0x54000` | `0x10007c00` | `0x2400` |
| `flash` | `0x1000a000` | | `0x48000` |

## Code maps

`firmware_tool.py resources` reads `tools/data/codemap_<first 16 hex of the XCOD SHA-256>.txt`.
Make one for another build:

```powershell
& "$ghidra\support\analyzeHeadless.bat" "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis" manba-xcod-v2.21 `
    -process xcod.bin -noanalysis -readOnly -scriptPath $g -postScript ExportCodeMap.java $env:TEMP\codemap.txt
```

## Manba One V1 (2.56)

Same steps with `manba_v1_2.56_symbols.txt` and `manba_v1_2.56_seeds.txt`
(import a copy named `xcod_v1.bin`, project `manba-xcod-v1-2.56`).

## Screen firmware (G01, JieLi pi32v2)

Needs [quarkslab/ghidra-jieli](https://github.com/quarkslab/ghidra-jieli)
installed as `Ghidra\Processors\JieLi`.

```powershell
python tools\firmware_tool.py screen-unpack lcd193.ufw $env:TEMP\g01_lcd
& "$ghidra\support\analyzeHeadless.bat" "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis" g01-lcd `
    -import $env:TEMP\g01_lcd\app.bin -loader BinaryLoader -loader-baseAddr 0x1000100 `
    -processor pi32v2:LE:32:default -scriptPath $g `
    -preScript JieliScreenSetup.java "$g\g01_lcd_symbols.txt" "$g\g01_lcd_seeds.txt" `
    -postScript ExportDecompiled.java "$env:LOCALAPPDATA\ManbaOneV2-tools\analysis\g01-lcd-decompiled"
```

Indexed loads (`lh r1,[r0 + r1]`) scale the index, which the module doesn't
model, so Ghidra's addresses for them are wrong.
