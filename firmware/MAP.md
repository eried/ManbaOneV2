# Manba One V2 main firmware (V2.21 XCOD): functional map

Offline analysis of the decoded program (`python tools\firmware_tool.py unpack
updater\ManbaOne_V2.21.exe <folder>` gives `xcod.bin`, SHA-256 prefix
`65e12da5541eec58`). Made from a capstone linear disassembly over the Ghidra
code map in `tools/data/codemap_65e12da5541eec58.txt`, with `lui`/`addi`/`auipc`
constants and `auipc+jalr` calls resolved; not from decompiled C. Nothing here
has been changed on a controller unless it says so.

Labels used below:
* **[C]** confirmed by reading the instructions;
* **[I]** inferred: the naming or purpose is a guess, or it rests on SDK conventions.

## 0. Address arithmetic

| Run-time range | Block | xcod file offset |
|---|---|---|
| `0x14400-0x18000` | `comm` (RAM copy) | `addr - 0x14200` |
| `0x50000-0x53e00` | `aram` (RAM copy) | `addr - 0x4c200` |
| `0x54000-0x56400` | `dram` (RAM copy) | `addr - 0x4c400` |
| `0x10000000-0x10052000` | flash (XIP) | `addr - 0x10000000` |
| `0x80000-` | mask ROM (`rom_memcpy` 0x84044, `rom_memset` 0x84040, crc 0x84078) | not in image |

Every edit has to go through `firmware_tool.py patch` (re-scramble plus CRCs). Patches should be
located by pattern, as in `tools/patches.py`.

## 1. Subsystems

### 1.1 Boot / init
* `reset_entry` 0x10000000 → `main_startup` 0x1001b936 (copies comm/aram/dram).
* `bsp_init` **0x1001231c** [C] (one caller). In order:
  * PB1/PB2 set as outputs, driven low; these are later the screen UART pins.
  * PF1 set as an output.
  * 0x1001b7b8 loads the system config struct at RAM `0x10c64`. The BT address sits at
    `0x10ca3..a8` [I].
  * IO setup.
  * **`usb_update_check` 0x1004cf14** (below).
  * clock, BT and timer setup (0x1001d916, 0x1001e610, 0x1001d010).
  * PWM init 0x10013094.
  * settings load 0x100146c4.
  * …
  * `screen_uart_init` 0x10012754.
  * It formats the BT address as `XX:XX:XX:XX:XX:XX` into RAM `0x17d88`. That is why the string
    `98:B6:E9:D4:FC:8D` at xcod 0x3b88 is only an initial value, overwritten at boot.
* PF1 output at 0x10012550-0x100126ce [C]:
  * PF1 = 1 if (PA0 is low, or update mode is on) **and** PB5 is high;
  * otherwise PF1 = 0 and `power_flags 0x1134c |= 0x80`.
  * What PF1 drives is unknown [I]: possibly a power latch or a peripheral/screen enable.
    Worth probing for the bridge work.
* System tick [C]: TMR0 (SFR 0x50, period register 0x5c = 999) → ISR **0x15e38**. It increments
  `tick_ms` at `0x11800`, calls ROM 0x8410c every 5 ticks, and calls `tick_1ms_tasks` 0x1487c
  while `0x11824` bit 0 is set. A 1 ms tick is inferred from the SDK's `PR = 1000-1`
  convention [I].
* ADC [C]: the SADC IRQ (0x13) handler **0x147e6** sums 15 samples of 6 channels (channel list in
  RAM 0x17e08) into 0x1160c, then stores `sum<<2` into **`adc_raw[6]` 0x115e8**.

### 1.2 Main loop (cooperative, no RTOS task table found)
`app_loop` **0x54b24** (dram) [C], every pass, in order:
1. Stick ADC smoothing, 0x54b40-0x54bc6: `adc_raw` → `adc_filt` 0x1162c (4 axes). A step
   larger than 0x40 moves 1/5 of the way, with a clamp at 0xff7e and different rules near the
   ends. Tunable.
2. If `tick_ms - last >= 1` (0x15fc0):
   * `input_process` 0x10016f4e;
   * `turbo` 0x1001604a (skipped while a macro plays);
   * 0x100158c6;
   * `macro_play` 0x10015b6e;
   * 0x10014460;
   * hat remap.
   
   Then, if `link_state 0x1101b == 4` (USB configured) [I]:
   * if `0x11298` is set: re-enumerate (0x1000df78);
   * else XInput mode (0x5B): `usb_xinput_report` 0x1000ccac;
   * else: `usb_hid_report` 0x1000ce64.
   
   In BT mode it calls `bt_report` 0x54784 instead.
3. `battery_task` 0x54636, `input_serial_read` 0x10016c76, `screen_take_frame` +
   `screen_cmd_dispatch`, 0x10014558, calibration tasks 0x10018322/0x1001887e,
   **`rumble_update` 0x10014072**, 0x50c4e, 0x10017ac2, 0x1001505c, 0x10016430, 0x100150c8 (power-off
   handling), `idle_timer` 0x5075c, **`led_task` 0x10013cc8**, 0x1001451c.
4. Watchdog kick (`sw 0xa → 0x68`) and yield (tail call to 0x1000fd00).

### 1.3 Input hardware (from `input_process` and helpers) [C for pins, I for names]

| Input | How it is read | Report bit (internal report `0x112c4`) |
|---|---|---|
| A, B, X, Y | 74HC165-style shift register: PA1 = clock, PE3 = load, PE1 = data (0x10016c76) → `0x11629` bits 4-7, active low | r[0] bits 0, 1, 3, 4 |
| M1-M4 back buttons | same shift register, `0x11629` bits 0-3 → `m_buttons 0x112f5` / `0x12319` (0x10016b6e) | r[0xa] bits, screen byte |
| LB / RB | PA2 / PA4, read with pull-down, **active high** (0x10016c1a / 0x10016c48 switch the pulls) | r[0] bit 6 / bit 7 |
| Back(-) / Start(+) | PA1 / PE3 read again as pulled-up inputs after the shift-register clocking | r[1] bit 2 / bit 3 |
| L3 (LS) | PB0, active low | r[1] bit 5 |
| R3 (RS) | PA3, active low | r[1] bit 6 |
| D-pad | PF0 and PF5, each read with pull-up then pull-down (tri-state, 2 directions per pin) → `0x11013` | r[2] low nibble (hat via table 0x1004e54c) |
| Home | `0x1129f` bit 1 (source not traced) | r[2] bit 4, r[0xa] bit 7 |
| Capture (?) | PE4, active low | r[2] bit 5 |
| Trigger stops (?) | PF2 / PF3, active low → `0x113ab` bits 0/1. When set, a nonzero analog trigger is forced to 0xFF (digital trigger) | |
| Charge status | PF4 (charger IC status) | `0x11335` |
| Power / Home key (?) | PA0. Held for 0x7cf (2000) ticks without USB → hard power-off (0x148e4) | |

* Analog: triggers via 0x100155c4(ch 4 / ch 5) → r[8]/r[9]; above **0x10** they also set the
  digital LT/RT bits r[1] bits 0/1 (0x1001716a). Sticks via 0x10015776(ch 0x83, 2, 0, 1) →
  r[4..7].
* Stick pipeline: `adc_filt` → calibration (`stick_calibration` 0x17dc0: min/center/max per
  axis) → `stick_map` **0x1004d142**, called once per stick with packed parameters → `axes16`
  0x11058 (u16, 0x8000 = center) → r[4..7] = high byte.
* `stick_map` parameters come from the cmd 06 record (`0x11285..0x11292`, 7 bytes per stick):
  * deadzone bytes, +1 or +5;
  * a scale word: 0x1d05, 0x8005 or 0x100;
  * a 4-knot curve word: **0x5555AAAA** = linear (knots 0x55/0xAA), or **0x506EA0C8** = preset
    curve. The preset is chosen when bit 3 of record byte 6 is clear (0x10017220 → 0x10017760).
* Center snap [C]: if both deadzone bytes are 0 and the axis is within 0x8000-2..0x8000 (a window 3 wide), it is snapped
  (`c.li a1,3` at 0x10017326 and 0x10017420).
* Order inside `input_process` [C: emulator]: triggers read (0x10017152, 0x1001715e) → r[8], r[9] →
  LT/RT bits r[1] → LT %, RT % for the screen (`0x113ac`, `0x113ad`, 0x100171a4); sticks mapped →
  `axes16` (final at 0x1001743e) → r[4..7] → stick percents for the screen `0x1102c` (0x1001748c);
  last, with the menu open (`0x1233b`) and `0x1103b` clear, 0x10016e3a blanks the report
  (0x100176fa). That call does not touch what the screen is told. The screen frame can be sent
  between these writes: a value corrected at the end of the function reaches the screen raw now
  and then.
* "Record as played" (tool): `jal` at 0x10017162 (`lbu a4,8(s0)`) and 0x1001743e
  (`lhu a5,0x58(s11)`) to code at the end of the last free gap. With the menu open and `0x1103b`
  clear it makes r[8] and RT (a0) 0 or 0xff (from 0x80) and writes `axes16` as a macro plays the
  direction (table below), or centered; a stick counts as tilted past 0x3100 of 0x8000 on an axis.
  Everything after is worked out from these, so the report and the screen agree [C: emulator].
* What a macro writes into `axes16` (x, y) [C: emulator]: up `8000 0000`, up-left `257e 257d`, left
  `0000 8000`, down-left `257e da82`, down `8000 ffff`, down-right `da82 da81`, right `ffff 8000`,
  up-right `da82 257e`. r[4..7] are not changed by a macro; r[8], r[9] become `ff` and r[1] gets the
  LT/RT bits.

### 1.4 USB stack and mode selection [C]
* `usb_get_descriptor` **0x1000d2b8** (setup packet at `0x12558`). Inputs:
  `usb_update_mode 0x11641` and `usb_mode 0x11026` (0x59 Switch Pro, 0x5A HID/DInput, 0x5B
  XInput).
* String table (pointers at RAM 0x154b4 = xcod 0x12b4): 0 lang, 1 "Manba One", 2 "Gamepad",
  3 "Controller", 4 "1187A89", 5 "Nintendo Co., Ltd.", 6 "Pro Controller", 7 "000000000001",
  8 "Update", 9 "USB2.0 Device", 10 "20200820".
  * Update mode uses idx+7.
  * Switch uses idx+4.
  * XInput uses 1→1, 2→3, 3→4.
  * In HID mode, **string 2 is read from settings** (cfg 0x203 = length, 0x204.. = chars; the
    default is copied from "Gamepad" when settings are initialized, 0x100110f2).

**How the mode is chosen at plug-in:**
1. **LS held → update disk** [C]. `usb_update_check` 0x1004cf14 makes PB0 a pulled-up input. If
   it reads low 10 times in a row (`c.li s0,0xb` at 0x1004cf54), it sets `usb_update_mode=1` →
   MSC descriptors 8087:1024 (dev 0xeda0, cfg 0xed80). The screen command handlers also check
   this flag and ignore input while it is set.
2. **Default `usb_mode = 0x59`** (set at 0x1001475a and 0x10017d94).
3. **On GET_DESCRIPTOR(Device)** in Switch mode:
   * **`wLength > 0x3f`** (a PC asks for 64 bytes): if **PA3 (RS) is high** (not pressed) and
     the latch `0x10f32` is 0, it calls 0x1000d29c, which sets `link_state=6` and, if
     `0x11007==0`, sets **`usb_mode=0x5B`**. It returns 0 (no data), so the host retries and gets
     the **XInput** descriptor 045E:028E.
   * **RS held**: it sets the latch `0x10f32` and `0x11018=1`, and the **Switch Pro** descriptor
     057E:2009 is sent.
   * **`wLength ≤ 0x3f`**: the Switch descriptor is sent directly. This is presumably what a
     Switch console asks for, so a Switch gets Pro Controller automatically [I].
   * The threshold is `addi a5,zero,0x3f` at **0x1000d372**.
4. In XInput mode, when `0x11337==3` and the saved mode `0x115fa ∈ {5,7}`, it calls 0x1000cc00
   and sets `link_state=6` instead (a special mode, probably a Switch 2 / receiver mode) [I].
5. **cmd 09** from the screen switches 0x5B ↔ 0x5A at run time. It only applies when connected
   (`link_state==4`) and never to or from 0x59. Setting `0x11298=1` then forces
   re-enumeration.
6. **LB held → nothing enumerates: no firmware code explains it.** LB is PA2, only read as an
   active-high button in the input loop; no boot-time read of PA2 exists. The likely cause is
   a mask-ROM boot strap on PA2 that keeps the chip in a ROM/test mode [I]. Treat it as a
   possible way into the ROM loader, to investigate later (carefully).

**Reports:**
* **XInput** 0x1000ccac → 20-byte buffer `0x11308`: `00 14`, buttons (d-pad via table
  0x1004e574), LT, RT, LX, LY (inverted), RX, RY (inverted).
* **HID/Switch** 0x1000ce64.
* Report descriptors: Switch 203 bytes at 0xe19c; HID 124 bytes at 0xe318 (15 buttons +
  AC Back + hat + 4 axes + accel/brake + LED-page output usages 0x43-0x46).

### 1.5 Bluetooth [C for pointers, I for roles]
* Bluetrum BT stack (BTSTACK_EVENT strings 0x50af0, HCI, SSP crypto 0x1003a404-0x1003b0d2).
* `bt_name_get` 0x10011478. Its one caller (0x1004400c, a step of the stack's start-up) sends
  the name to the Bluetooth chip as the local name; nothing looks at the characters:
  * mode 3 → "Xbox Wireless Controller" (flash 0x4d8f4, pointer returned directly);
  * Switch → "Pro Controller" (0x4d8e4, direct) unless `0x115fa ∈ {2,5,7}`, which returns the
    address string 0x17d88;
  * other modes → name from settings into RAM `0x10c2c` (33 bytes): cfg 0x226 = length, 0x227.. =
    chars; mode 7 uses cfg 0x249 / 0x24a.
* At settings init (0x10011148-0x100111a0), "Manba One BFM" and "Gamepad_Touch" are copied into
  cfg records (`23 20 0d name`, 16 bytes) at cfg 0x224 / 0x247, and the HID product string into
  cfg 0x201 (`22 20 len name`). This runs only while cfg 0x200 is not 0x83.
* **Pairing records**: five in the settings, at cfg 0x510, 0x526, 0x53c, 0x552 and 0x568. Each
  is 6 bytes (RAM `0x11050`) and a 16-byte key (RAM `0x113b8`). The first-start defaults
  (0x10013362-0x1001341a) write all five as zeros [C: emulator]. 0x10013594 loads a record; when
  it is all zeros it makes 16 new random bytes, takes the 6 bytes from `0x17e3c` (byte 5 can be
  changed) and saves that. So after the defaults ran, the controller has the same address but
  new keys, and a phone that was paired before still holds the old ones [I].
* A stock updater leaves the settings alone, so the name records and the pairing records stay [I].
* Issue #106: Bluetooth stopped showing in the iOS and Android modes after a changed name and a
  factory reset; Switch mode kept working and stock did not fix it. The name is only those 13
  copied bytes and mode 3 never reads it. The reporter removed the controller from the phone's
  paired devices and it still does not show, so the cleared pairing records alone do not
  explain it. The cause is not known.
* SDP/HID records: 0x4d934-0x4e2ab (PnP 045E:02FD, 057E:2009, 1949:0402; "ZhiXu Tech.",
  "Microsoft Corporation", "Nintendo", "BTP-KP50A BFM").
* "Nintendo Switch" (0x515cc) is compared by the BT code, probably to detect the host name [I].

### 1.6 Turbo [C]
* `turbo` 0x1001604a.
* `turbo_mask[3]` 0x111ec-0x111ee and `turbo_mask2[3]` 0x11040-0x11042 cover the three report
  button bytes; mask2 also clears the triggers.
* Period setting `turbo_speed 0x111e6` (cmd 04 p0, default 8). Counter `0x1126e` increments in
  `tick_1ms_tasks` (0x148c0) and wraps at `speed*10` (`c.li a2,0xa` at 0x148c6 and
  `c.li a5,0xa` at 0x10016248).
* Buttons are released while `counter > speed*5` (`c.li a4,5` at 0x100161b8): 50 % duty,
  period = 10×speed ticks. The default 80 ticks is about 12.5 Hz if the tick is 1 ms [I].

### 1.7 Macros [C structure, I timing]
* `macro_tables` 0x56870: **4 tables × 0xd5 bytes, one per back button M1-M4** (loop over 4 with
  stride 0xd5 in `macro_play` 0x10015b6e).
* Table byte 0 is the length in bytes: steps = (length - 2) / 5 (0x10015f9c), the steps from
  byte 3 on, 5 bytes each. Bytes 1 and 2 were 0 in every test. Length 7 (one step) is handled
  apart in the first loop of `macro_play` (the step held while the button is); 2 or less means no
  macro. Step decoding is in 0x1004bf40 (buttons through table 0x1004e4d8).
* A step [C: emulator, each bit played and read from the XInput report]:

| Byte | Contents |
|---|---|
| 0 | sticks at full tilt: low nibble left, high nibble right. 0 up, 1 up-left, 2 left, 3 down-left, 4 down, 5 down-right, 6 right, 7 up-right, 8 and above centered. A step that moves nothing is `88` |
| 1 | 01 Down, 02 Up, 04 Right, 08 Left, 10 A, 20 B, 40 X, 80 Y |
| 2 | 01 LB, 02 RB, 04 LT (full), 08 RT (full), 10 LS, 20 RS; 40 and 80 change nothing in the XInput report |
| 3, 4 | duration, low byte first, in units of 5 ms |

* Steps come from the screen with cmd 08, which accepts up to `len 0xd6` → 0xd5 bytes: room for
  42 steps (the G01 screen stops at 40).
* **Kept in flash at 0x7b000**, not in the settings: the four tables, 0xd5 bytes apart. cmd 08
  erases the 4 KB sector and writes all four at once (0x10019324..0x10019390). At start
  (0x100134e0) each table's length byte is read; FF means none, otherwise that many bytes are
  read into `macro_tables`. The first-start defaults (0x10013326) erase the sector [C: emulator;
  the reload was seen with the settings check at 0x100131e2 forced to "set up", as the
  emulator's settings do not survive a restart].
* Nothing reads them back: the status frame carries only "a macro plays", and the main chip
  has no other message to the screen (section 6). The tables are written by the loader, cmd 08,
  the factory reset (0x10014fe6: the four length bytes cleared) and a PC command (0x1004cd9a:
  0x56d70 copied to table byte 1 >> 5, the length from 0x119f6; 0x1004cd64 reads one back).
* **The screen chip keeps its own list and sends it at start** [C: controller, 2026-12-08]. A
  firmware with a built-in macro on all four buttons was flashed on a controller whose screen
  listed a recorded macro on M1 only: M1 played the recorded macro (A, B, X, Y, a pause, X, A,
  B, Y, X) and M2 played nothing. So after the loader the screen sent cmd 08 for a recorded
  button and an empty one. **Built-in macros copied in by the loader do not survive on a real
  controller.** The emulator's screen sends nothing at start, so they play there.
* Built-in macros (the modder): the loader's last instruction, `0x1001353e`
  (`sb zero,-0x23(a5)`: no macro plays), jumps to code at the end of the last free gap. It does
  that store, copies each built-in table over its RAM table and jumps back to `0x10013542`.
  The same copy is called (`jal ra`) where a table has just been written: after cmd 08's copy
  (`0x10014c2c`), after the PC command's (`0x1004cdf4`) and after the factory reset cleared them
  (`0x10014ff8`), each in place of one instruction that the code then runs. So a button with a
  built-in macro always plays it, whatever the screen sends [C: emulator; not flashed].
  Registers a0-a3, t0 and t1 (the loader has restored the rest and uses t1 itself for far calls;
  the handlers saved ra and set a0-a5 again before reading them). The
  tables follow the code downward, in `0x1002c098` first, then the gaps before it; the LED
  data keeps the front of those gaps. Flash `0x7b000` is not touched, so a macro recorded on
  the screen comes back for a button that has none built in [C: emulator].
* `macro_playing` bitmask 0x10fdd (also reported to the screen in buttons byte 3, bit 4).
* Per back button, in `macro_play`: step number `0x11ab4` (bytes), steps in the macro `0x11ad8`
  (bytes), time into the step `0x11aa8` and its length `0x11a98` (16 bits each, units of 5 ms). The
  time counts up in `screen_link_tick` (0x149dc), once per status frame. The length is stored at
  0x10015f90 for the first step and at 0x10015da2 for each next one (the two hooks of "Macro
  replay speed"); a step ends when the time is above the length.
* Pressing the playing button again changes nothing, another back button stops the macro and
  starts its own, a macro goes on after the button is let go, and a held button plays its macro
  over and over [C: emulator]. The flag byte `0x1101f`: `macro_play` XORs the held back buttons
  (`0x112f5`) into it on every pass (0x10015b88), so a held button's bit flips each pass; a macro
  starts when its bit and its button are set and nothing plays (third loop, 0x10015ed2), and when
  the byte and `0x112f5` are not zero every macro that is not exactly the held buttons' is
  stopped (0x10015cca). Bits 4-7 are zero in stock.
* "Macro toggle" (the modder) stores at 0x10015b88 the buttons newly pressed in the low bits and
  the buttons held in the high bits, stops the macro whose button is newly pressed, and at
  0x10015cca hides the high bits [C: emulator; not flashed].
* **A recorded macro replays faster than it was pressed** [C: controller, 2026-12-09, pass-through
  and Record as played, four macros of 5 to 21 s, three plays each]: the same inputs in the same
  order, each play within 3 ms of the others, every step at 0.66 of its recorded length less
  about 14 ms. Replayed steps of 20 and 25 ms are common, so the player's unit is 5 ms as in the
  emulator: the screen stores the steps short. Steps under about 50 ms were sometimes not
  stored at all (stick diagonals of 7 to 48 ms, a 16 ms press).
* Duration: 5 ms per unit plus about 5 ms per step (50 units gave 255 ms, 100 gave 505 ms,
  200 gave 1005 ms; an earlier reading of 4.8 ms per unit was wrong) [C in the emulator, not timed
  on the controller].
* The buttons: `m_buttons 0x112f5` bit k starts table k. 0x10016b6e fills it from the shift
  register `0x11629` (bits 0-3, 0 = held) with pairs swapped: bit 0 → 1, 1 → 0, 2 → 3, 3 → 2.
  Which physical paddle is on which shift register bit is not confirmed [I].

### 1.8 Rumble [C]
* Motors on **PB6/PB7** as PWM outputs (init 0x10013094: PWMCON `0x940`=0, `0x948`=0, period
  `0x94c`=**0x200**).
* Duty registers `0x958` (motor 0) and `0x95c` (motor 1) = **0x1ff - level×2** (inverted: 1 is full
  strength), written at 0x1001434a / 0x1001435c; PWMCON `0x940` bits 10 / 11 turn each motor on
  (seen in the emulator). The screen's test rumble (cmd 02 p4p5) counts down in 5 ms passes.
* `rumble_scale` **0x1001398c**: `out = host_level × 0xd7 × strength / 0xfe01 + 0x28`. So the
  minimum non-zero duty is 40/255 (kick-start) and full scale is 255. Constants at 0x10013998 /
  0x100139c8 (`0xd7`) and 0x100139ae (`0x28`).
* Strengths `0x1132e..0x11331` come from cmd 02 (percent × 255 / 100) and are saved at cfg 0x440.
  The factory reset default is 0x3f, 0x3f, 0, 0 (about 25 %).
* cmd 02 bytes p4..p5 (u16 BE) are a test-rumble duration → `0x10fd8`.

### 1.9 Battery / charging / power [C mechanics, I names]
* `battery_task` 0x54636: VBAT ADC average, VBUS = SFR `0x6c` bit 20, charger status pin PF4.
  A counter of up to 0x78 decides **charge state `0x11335`: 2 = charging, 4 = full**
  (0xc = other). It goes to the screen in status byte 3.
* Long-press power-off: PA0 held for **0x7cf ticks** with no VBUS (0x14908) → kills
  peripherals, writes `0xa000110` to SFR 0x68 and spins (hard off).
* Idle auto-off: `idle_timer` 0x5075c. The counter `0x11068` increments in `screen_link_tick`
  and is cleared by activity (`0x1164e`), cmd 0A and others. Above **0x1D4C0 (120000)** it sets
  `power_flags 0x1134c |= 0x80` (shutdown request). That is 120 s at a 1 ms tick or 600 s at
  5 ms [I]. The same value is stored as a default at cfg 0x43e/0x444 (0x1001321a). Constant at
  0x5077a/0x5077c (`c.lui a4,0x1d ; addi a4,a4,0x4c0`, xcod 0x457a).
* cmd F0 → `power_off_request 0x12337`, consumed by 0x100150c8: it writes cfg 0x43e =
  `00 00 3f 3f` (the settings mark `6c 5d` is gone) and then turns off. If that write reaches
  flash, the next start runs the first-start defaults [C: emulator for the write; when the real
  screen sends F0 is not known].

### 1.10 Settings storage [C]
* `cfg_read(buf, off, len)` 0x1001b4be and `cfg_write(buf, off, len)` 0x1001b516 work on a RAM
  cache (`0x11bb0 + map(off)`, map 0x1001b3ac). A write marks `0x11b84 = 2` when the data
  changed; the "cm" page manager (strings at 0x4e75c-0x4e834: ≤ 8 pages, ≥ 0x2000 bytes) flushes
  it to flash later.
* Known offsets:

| cfg off | len | Contents |
|---|---|---|
| 0x200-0x2xx | | USB HID product string (0x203 length, 0x204.. chars), flags at 0x200/0x201 |
| 0x224, 0x247 | 16 each | BT name records (`23 20 len name`) |
| 0x400 | 2 | saved mode (low 7 bits 1..7 → `0x11274`) |
| 0x43e, 0x444 | 4 | 120000 (idle timeout default) [I] |
| 0x440 | 4 | rumble strengths (cmd 02) |
| 0x44c | 0x19 | LED settings (cmd 01) at RAM `0x1136c` |
| 0x465 | 10 | turbo record (cmd 04); default 0x1004e3d0 = `0d 08 00…` |
| 0x473 | 0x21 | button mapping (cmd 05) at `0x112d4`; default 0x1004e420 = `10 01 02 03 04 05 06 07 08 0d 0e 0f 10 0b 0c 5d 5e` |
| 0x494 | 0xf | stick response (cmd 06) at `0x11284`; default 0x1004e3e0 = `0e 00 00 55 55 aa aa 00 00 00 55 55 aa aa 00` |
| 0x4a3 | 0xf | trigger response (cmd 07) at `0x1135c`; default 0x1004e3f0 = `0e 14 0c 55 55 aa aa 00 14 0c 55 55 aa aa 00` |
| 0x4b2 | 13 | 12 bytes → 0x17db4 if byte 0 == 0x0c |
| 0x4bf / 0x4c0 | 9 / 0x1f | "Update-" record / 0x10c00 block |
| 0x500 | 4 | `0x115f8`: [0] last frame byte 2, [1] LED mode, [2] saved controller mode, [3] mapping flag |
| 0x510, 0x526, 0x53c, 0x552, 0x568 | 22 each | pairing records: 6 bytes (`0x11050`) + 16-byte key (`0x113b8`), see 1.5 |
| 0x558 | 0x10 | |
| 0x7c8 | 0x22 | stick calibration (`5A` + 0x18 bytes → 0x17dc0) and trigger calibration (`5A` at +0x19, 8 bytes → 0x17e34) |

## 2. Screen link protocol (UART1, PB2 = TX, PB1 = RX) [C]
* UART: SFR 0x3c0. Baud register 0x3c8 = `0x01c101c1` (divisor 449, probably 115200) [I]. RX DMA
  ring 0x113e4 (0x200 bytes).

**Main → screen.** Every `screen_link_tick` (0x14958), 21 bytes at `0x112ac`, built by
0x501f0. It is suppressed while `0x10f24` is set.

| Byte | Value |
|---|---|
| 0, 1 | `55 AA` |
| 2 | `level 0x17e56` (echo of cmd 0C) |
| 3 | charge state `0x11335` (2 / 4 / 0x0c; forced to 2 or 4 by 0x12322 > 999 / 0x12320) |
| 4 | `usb_mode` 0x59 / 0x5A / 0x5B |
| 5 | `link_state 0x1101b` (4 = USB configured, 6 = re-enumerating …) |
| 6 | `controller_mode 0x1129a` (1..7) |
| 7 | 1 or 2 (connection type: 2 if `0x111f3==5` or `0x11332` or `0x11337>1`) |
| 8-11 | sticks in percent (LX, 100-LY, RX, 100-RY) from 0x1102c |
| 12-17 | `screen_buttons` 0x113a8: r[0], r[1] with M bits, hat, flags (bit 0/1 trigger stops, bit 2 turbo active, bit 4 macro playing, bit 5 low battery, bits 6-7 mode), LT %, RT % |
| 18 | `0x115f8` |
| 19 | `(stick_cal_state<<4) \| menu_active`, \| 2 if `0x115fc`, \| 0x80 if `0x12346` |
| 20 | sum of bytes 0-19 |

**Screen → main.** `A5 5A xx cmd len payload… sum`, buffer `0x10e10`, dispatcher 0x100148cc.

| cmd | len | Effect |
|---|---|---|
| 01 | 7 | **LED settings**: p0 → mode `0x115f9` (0 off, 1 static, 2 effect); p1-p6 → `0x1136d..72` (R, G, B, ?, ?, brightness). Saved at cfg 0x44c and 0x500 |
| 02 | 6 | rumble strengths p0-p3 (%), p4p5 = test duration; cfg 0x440 |
| 04 | 7 | turbo: p0 speed → 0x111e6, p1-p3 → turbo_mask, p4-p6 → turbo_mask2; cfg 0x465. Mask bits: 0 A, 1 B, 3 X, 4 Y, 6 LB, 7 RB, 8 LT, 9 RT; it goes by the button held, not by what cmd 05 makes it send [C: emulator] |
| 05 | 0x21 | button mapping: `10`, then what each of A, B, X, Y, LB, RB, LT, RT, Down, Up, Right, Left, LS, RS, Back, Start sends (01 A, 02 B, 03 X, 04 Y, 05 LB, 06 RB, 07 LT, 08 RT, 09 or 5d Back, 0a or 5e Start, 0b LS, 0c RS, 0d Down, 0e Up, 0f Right, 10 Left, 11 Home; 12 and 13 send nothing), then 16 bytes: 01 or 11 in any of them changes nothing in the XInput report (buttons, triggers, M1-M4). RAM keeps 0 for an entry equal to its default. A code outside the table stops every button. cfg 0x473; sets `0x115fb=1` [C: emulator] |
| 06 | 14 | stick response, 2 × 7 bytes → 0x11285 (left, right): inner dead zone %, outer dead zone %, curve knots x1 y1 x2 y2 (of 255), flags (bit 3: use the knots; clear: the preset curve). Inner 90 or outer 50 wrap around at full tilt. cfg 0x494 [C: emulator] |
| 07 | 14 | trigger response, 2 × 7 bytes (LT, RT): where it starts %, where it is fully pressed %, `55 55 aa aa`, flags (bit 2: the trigger reads 0). Kept at 0x1135d as 2 × start and 2 × (100 - end): the stock `14 0c` is 10% and 94%. cfg 0x4a3 [C: emulator] |
| 08 | ≤ 0xd6 | macro for M(p0 = 0..3), rest → macro_tables + p0×0xd5; sets `0x10f3b |= 0x10` |
| 09 | 1 | USB mode 0x5A / 0x5B (only when connected, not in Switch mode) |
| 0A | 2 | controller mode p0 ∈ 1..7. p1==AA: mode `0x1129a` and `0x11332=1`. Else, if different from the saved mode: mode change, clears PWMCON bits 0/10 (motors off) |
| 0B | 2 | stick/trigger calibration: p1==AA starts for p0 = 0..2 or 3 (triggers); else ends and reloads cfg 0x7c8 |
| 0C | 1 | `level 0x17e56` (≤ 100), echoed in status byte 2 |
| 0D | 1 | `menu_active` (AA = open) |
| 0E | 5 | `0x12336`, `0x12335`, `0x10f29` (1..5), `0x12334`, `0x17e50`; then 0x1004d6b4(1,0,0) |
| F0 | | `power_off_request`: clears the settings mark at cfg 0x43e, then off (see 1.9) |
| FF | | factory reset: rumble 3f/3f/0/0, turbo cleared (mask2 = 00 58 02), mapping cleared, cmd 06/07 defaults, macros cleared. Nothing of Bluetooth: names and pairing records stay |

All frames end in the common tail 0x10014934, which stores frame byte 2 → `0x115f8` and writes
cfg 0x500.

## 3. LEDs: yes, 10 RGB LEDs (WS2812-type) [C]
* Data line **PE2** driven by an SPI peripheral (SFR `0x980` control, `0x988` baud, `0x994` DMA
  address, `0x990` count); init 0x10018b40, mapped through SFR 0x20.
* `ws2812_send(buf, nbytes)` **0x50e64** encodes each bit pair as one SPI byte from
  {0x88, 0x8E, 0xE8, 0xEE} into `0x10f40` and starts DMA (count = n×4). This is the classic
  WS2812 SPI encoding.
* LED power/enable: **PE0** (set before sending, cleared for "off").
* Frame buffer `0x11388`: 30 bytes = **10 LEDs × GRB**. A per-LED brightness % table at
  `0x17da8` (copied from xcod 0x3ba8; stock 20 on all but LEDs 5 and 6, seen in the emulator)
  scales each LED → output buffer 0x10fe4.
* `led_task` 0x10013cc8:
  * the LED peripheral is initialized after 0x32 passes (0x10013ce0);
  * system state `0x12614 == 3` → all off and LED power off. The state is 1 from boot
    (0x10012510) and 3 when turning off: next to the shutdown request (0x10004592) and when
    VBUS appears while off (0x1000e898). It is the off state, not charging;
  * a status color from `0x17e54` (indices 2/5/7);
  * calibration active (`0x1232a` / `0x111dd`) → all white;
  * host flag C9 → color cycle through the table, step every 0x12c, period 0x833;
  * mode 1 with R=G=B=0 → a fixed 5-color pattern;
  * mode 1 with a color → (R,G,B) × brightness × fade (`0x11649`) / 65025 on all 10 LEDs;
  * mode 2 → effects 0x10013ae6 (color breathing [I]) or 0x10013b88 (rainbow [I]).
* **Color table 0x1004e400** (xcod 0x4e400, 10 × RGB): off, red, orange (FF 10 00), yellow,
  green, cyan, blue (00 01 FF), magenta, pink (FF 23 33), white.
* **Order on the controller** (Order test, v0.3.1, and the trigger reaction of v0.4.0), as the
  player holds it: LEDs 1-5 run up the right grip (bottom to top), 6-10 down the left grip (top
  to bottom). Buffer byte order per LED: G, R, B.
* **Free space** for the modder's LED engine: zero padding between functions that no
  instruction, jump or pointer refers to (full reference scan of V2.21), 4356 bytes:
  `0x10019468` 408 (engine), `0x10010a10` 496, `0x10010c98` 360, `0x1000ff54` 172, and in
  `0x1002b000-0x1002c200`: `0x1002b03c` 452, `0x1002b24c` 436, `0x1002b454` 428,
  `0x1002b724` 220, `0x1002b914` 236, `0x1002ba9c` 356, `0x1002be50` 432, `0x1002c098` 360.
  The functions after these gaps are called directly from flash code, so they run in place.
* **Inputs the engine reads**: internal report `0x112c4` ([0], [1], [2] & 0x1f = any button;
  [4..7] LX LY RX RY high bytes, 0x80 = center; [8] LT, [9] RT, as the XInput report sends
  them), battery percent `0x17e56`, menu color R G B `0x1136d`, brightness `0x11372`,
  `tick_ms` `0x11800`.
* The modder's engine (v0.5.1): first part at `0x1002b03c`, per-LED loop at `0x10019468` with
  the stick and battery reactions after it, stubs at `0x10010c98`, headers at `0x10010a10`, a
  4-byte button mask (report bytes 0, 1, 2, 10) in front of each frame table. v0.4.0 had a
  one-part engine at `0x10019468`, v0.4.1 the two-part one without masks.
* Report byte 10 (`0x112ce`): back buttons M1-M4 in bits 1-4 (set at 0x10017654-0x100176da),
  Home in bit 7. The M bits are only set while `0x1103b` is set (checked at 0x100175d0; set by a
  host command 0xc9 at 0x10001278, cleared at 0x1000a532 and others), so in normal use they stay
  0 [C in the emulator]; the macro player skips while it is set.
* `screen_buttons[3]` (`0x113ab`): bits 0/1 trigger stops (0x1001711e/0x10017134), bit 2 turbo
  active (`turbo()` 0x1001619c), bit 3 set and cleared by the macro code (0x1001415c, 0x100142fa),
  bit 4 macro playing (from `0x10fdd`, 0x1001714e), bit 5 low battery (cleared at 0x10004002).
  Engine v4 (v0.8.0) reacts to bits 2 and 4.
* Engine v5 (v0.9.0): the button reaction moved to `0x1000ff54` (no longer a frame gap). In front
  of each frame table: low, high, 0, 0, then a button mask per grip (left, right). Each grip's raw
  level r becomes `low + (r + (r >> 7)) * (high - low) >> 8`, so a reaction can have a floor, a
  ceiling, or go darker when on. Buttons by side: left LB, Back, LS, D-pad, Capture; right A, B,
  X, Y, RB, Start, RS, Home; M1-M4 both.
* Engine v6 (v0.11.0): reaction 8, macro progress, jumps from part one to code right after the
  stubs (`0x10010cb0`, only when an animation uses it). The macro player (`0x10015b6e`) keeps per
  back button M1-M4: step `0x11ab4 + k`, steps `0x11ad8 + k` (bytes), ms into the step
  `0x11aa8 + 2k` and the step's length `0x11a98 + 2k` (u16) [C: from the code, not seen running].
  For the first macro playing (`0x10fdd` bits 0-3): (step + ms / (length + 1)) × 255 / steps, as
  a fill on both grips.
* Engine v7 (v0.14.0): the button reaction reads M1-M4 from the shift register `0x11629`
  (inverted) instead of report byte 10, which never has them in normal use, so the paddles
  reaction lights. The 4th mask byte is stored for those bits (0-3); the tool translates it.
* Engine v8 (v0.16.0): reactions 9 (charging, fill) and 10 (charging, glow) read the charge state
  `0x11335` (2 charging, 4 full, 0x0c on battery): full 255, charging the battery level (the
  battery reaction's math, shared), on battery 0. In part one (424 of 452 bytes).
* Charger status PF4 is low while the charger IC charges [I: from the firmware's reading; pulled
  high it reads as full], so the charge state follows it with USB power in.
* Menu colors (v0.10.0): the menu sends one of 7 colors (red, orange, yellow, green, cyan, blue,
  purple), the same values as entries 1-7 of the color table `0x1004e400` [I: not captured on the
  wire yet]. With menu colors set, the stubs jump to remap code at `0x10010a30` (after the
  headers) instead of part one. It takes the nearest of the 7 (squared distance under 128²) and
  leaves the color to use in `t1` (R G B << 8); part one or-s the flags into `t1` and the loop
  reads the color from there. Its table: 7 × (menu R G B 0, new R G B 0 or `80000000` = keep).
  The stock color paths read `0x1136d` directly, so Always on and Breathing with a color get
  engine stand-ins (solid, and a 2 × 1000 ms fade) when they are not customized.

## 4. Changeable strings and identities

| Item | xcod offset | Current | Limit / notes |
|---|---|---|---|
| USB string "Manba One" (XInput/HID manufacturer) | 0xe120 (desc 0x14 03) | 9 chars | in place; keep length or shorter and fix bLength; table pointer at 0x12b4 |
| USB "Controller" (XInput product) | 0xe2b8 | 10 | same |
| USB "1187A89" (XInput serial) | 0xe2a8 | 7 | same |
| USB "Gamepad" (HID product default) | 0xe110 | 7 | **only copied into settings at init**; the live name is cfg 0x203 |
| USB "Pro Controller" / "Nintendo Co., Ltd." / "000000000001" | 0xe154 / 0xe174 / 0xe138 | 14 / 18 / 12 | Switch consoles may check these; keep them |
| Update disk strings "Update" / "USB2.0 Device" / "20200820" | 0xe100 / 0xe0e4 / 0xe0d0 | 6 / 13 / 8 | USB manufacturer / product / serial |
| SCSI inquiry vendor / product / rev | 0x5190c "Gamepad" / 0x51914 "Updater" / 0x5191c "1.00" | 8-byte fields | what Windows shows as "Gamepad Updater" |
| VID/PID: Switch / XInput / HID / MSC | 0xe29c / 0xe30c / 0xe3c8 / 0xeda8 (PID +2, bcdDevice +4) | 057E:2009, 045E:028E, 0079:181C, 8087:1024 | changing XInput or Switch IDs breaks the host drivers |
| BT names (flash) | 0x4d8b6 "bt_Gamepad1-" (12), 0x4d8c4 "Manba One BFM" (13 / slot 16), 0x4d8d4 "Gamepad_Touch" (13 / 16), 0x4d8e4 "Pro Controller" (14 / 16), 0x4d8f4 "Xbox Wireless Controller" (24 / 28), 0x4d910 "Gamepad1" (8 / 12), 0x4d91c "KeyBoard", 0x4d928 "ZX_Receiver" | | "Pro Controller" and "Xbox…" pointers are used directly (an edit takes effect); "Manba One BFM" / "Gamepad_Touch" are copied into cfg at init (an edit only shows after settings reset) [I]. NUL-terminated, 4-byte slots |
| SDP strings | 0x4d9ad / 0x4e17b "ZhiXu Tech.", 0x4dc91, 0x4dcba, 0x4df71, 0x4df92, 0x4e15d | | inside SDP records with length prefixes: same-length edits only |
| BT address | FOT header settings / kept bytes; runtime 0x10ca3 | | device-specific and preserved on update; not changeable via the image |

## 5. Tunables (exact locations)

| What | Location (run-time → xcod) | Current | Risk |
|---|---|---|---|
| Digital LT/RT threshold | 0x1001716a → 0x1716a `c1 46` (`c.li a3,0x10`), and the remap pass 0x10015a64/7a/e8/fe (`c.li a4,0x10`), which rebuilds the bits after it | 16/255 | low (change all five) |
| Stick center-snap window | 0x10017326 / 0x10017420 (`c.li a1/a2,3`) | 3 wide | low |
| Stick outer dead zone | 0x10017288 (`c.lui a4,1; addi a4,a4,0x400`), right 0x1001738c + 0x10017392 | 0x1400 of 0x7fff: 100% at ~84% travel | low |
| Default stick curve | 0x10017760 / 0x10017768 (`lui s7,0x506ea; addi s7,s7,0xc8`), used while cmd 06 flag bit 3 is clear | knots 80->110, 160->200; 0x5555aaaa = linear | low |
| D-pad cleanup table | 0x1004e54c (16 bytes, index = down, up, right, left bits), used at 0x10017034 and 0x54c44 | resolves opposites only | low |
| Low-battery power-off | 0x10018024 (`c.li a4,5`): level from the screen (cmd 0C) at or below this, no VBUS, after 0x7d0 passes | 5% | medium |
| Trigger-stop full press | 0x10015642 LT `addi a5,zero,0x120`, 0x100156fe RT `0x230` (ADC units above rest) | 0x120 / 0x230 | medium |
| Turbo press/release boundary | 0x100161b8 (`c.li a4,5`): released while counter <= speed x k | 5 of 10 | low |
| Linear curve word | 0x10017232/36 and 0x1001735e/62 (`lui 0x5555b; addi -0x556`) | 0x5555AAAA | low-medium |
| Preset curve word | 0x10017760/68 (`lui 0x506ea; addi 0xc8`) | 0x506EA0C8 | low-medium |
| Stick ADC smoothing | 0x54b52.. (xcod 0x8752..): 0x80, 0x40, ÷5, -5, ÷2, ±0x7f | | medium (affects latency/jitter) |
| Turbo duty | 0x100161b8 → 0x161b8 `15 47` (`c.li a4,5`) | 50 % | low |
| Turbo period multiplier | 0x148c6 → 0x6c6, 0x10016248 → 0x16248 and 0x10016290 (latched turbo) (`c.li …,0xa`) | ×10 | low (change all three) |
| Rumble gain / floor | 0x10013998, 0x100139c8 (`0xd7`); 0x100139ae (`0x28`) | 215 / 40 | low; keep the sum ≤ 255 |
| Rumble PWM period | 0x100130ec (`li a4,0x200`) | 512 | medium |
| Idle auto-off | 0x5077a/7c → xcod 0x457a | 120000 ticks | low; also cfg default at 0x1001321a |
| Long-press power-off | 0x14908 → 0x708 (`li a4,0x7cf`) | 1999 ticks of the TMR0 interrupt (PR=999: 1 ms? then 2 s, not 10 s; untimed) | low |
| Charge-full debounce | 0x546ec → 0x82ec (`li a3,0x78`) | 120 | low |
| Update-mode debounce | 0x1004cf54 (`c.li s0,0xb`) | 10 samples | **high** (the recovery path) |
| PC/Switch auto-detect threshold | 0x1000d372 (`li a5,0x3f`) | 63 | medium-high (enumeration) |
| USB bInterval | XInput IN 0xe2f9 = 1, OUT 0xe300 = 4; Switch IN 0xe289 = 8, OUT 0xe290 = 8; HID IN 0xe3b5 = 5, OUT 0xe3bc = 10 | | HID 5 → 1 or 2 is the low-risk polling gain; leave XInput/Switch alone |
| LED colors | 0x4e400 (30 bytes) | | very low |
| LED count | 10 (loop constants `c.li …,0xa` and length 0x1e in led_task) | | low |
| Macro size | 0xd5 per button (cmd 08 check `0xd6` at 0x10014c08) | | high: the screen side also limits it to 40 steps |

## 6. Main → screen bulk data / screen power (for a main-chip bridge to the screen)
* The only TX path to the screen is `screen_uart_tx(buf, len)` **0x14b54** (DMA on UART1,
  SFR 0x3d4 address / 0x3d0 count). Its only caller is `screen_link_tick` (0x149d8, fixed 21
  bytes). The function itself accepts any buffer and length, so a patch could send arbitrary
  frames [C].
* RX buffer 0x200 bytes. Frames are A5 5A only, and commands with a length up to about 0xd6 are
  accepted (cmd 08).
* No GPIO dedicated to the screen chip's reset or boot was identified. The candidates are
  **PF1** (output set at boot from PB5/PA0) and the shared PB1/PB2 UART pins (driven low as
  GPIO before the UART is enabled). `0x10f24` suspends both the status TX and the command RX
  [C], meaning unknown, possibly a "screen link off" state.
