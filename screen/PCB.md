# What the board photos show

The screen chip (U1 on `KM008_Screen_V2.1`) is a 40-pin QFN with no readable marking and no flash
chip next to it, so its firmware and pictures can only be read through the chip itself.
The easiest place to listen to the link is a labelled `RX1` test point on the battery side of the
main board, with `GND` and `VCC_33` test points on the same side.

Written from the teardown photos of a Reddit review of the Manba One V2 (2024-11-23). They are of
the reviewer's unit, not ours: check the board names and date codes before trusting a position.
The photos are not in the repository.

Each item is marked **[read]** (read from the photo), **[likely]** or **[guess]**.

## The photos

| Photo | Shows | Printed on the board |
| --- | --- | --- |
| P1 | Main board, front (sticks, D-pad, ABXY) | `KM008_Main_V2.0`, date code `2425` |
| P2 | Main board, back (battery side) | test point names |
| P3 | Screen board, USB-C side | `TYPE-C`, `J1`, `BZ1`, pad names |
| P4 | Screen board, chip side | `KM008_Screen_V2.1`, date code `2423` |

All are 3880 x 2608 and taken from straight above. Small chip markings are below what they
resolve. The LCD, the rear paddle board and the dongle are not photographed.

How the boards sit, from the review text and the connectors: with the back shell off you see the
main board's battery side. The screen board is under the main board, toward the front, at the top
edge. **[likely]** Its USB-C side faces the main board, because that side holds the cable to it.

## 1. Parts

### Screen board, chip side (P4)

| Part | What it is | How sure |
| --- | --- | --- |
| U1 | Screen chip. QFN, 10 pads on each side, body about 5 mm, pad pitch about 0.4 mm. No marking can be read: blank, or too fine for the photo | package **[read]**, sizes scaled from the 0.5 mm connector pitch |
| Y1 | Crystal for U1, four pads, with C17 and C18. Two lines of text, not legible. The first could be `24.000` | part **[read]**, value **[guess]** |
| L2, C13 to C15 | An inductor and capacitors right next to U1, toward the board edge. A power inductor for a converter inside U1, or radio matching. No antenna is visible on this board | **[guess]** |
| J2 | Flat-cable connector with a flip lock, 24 contacts at 0.5 mm, for the LCD flex | count **[read]**, give or take one |
| L1, C21 to C23 | Parts at the low end of J2. Backlight and LCD supply | **[guess]** |
| U2 | Three-pin regulator-style part. The 3.3 V regulator behind the `V33` pad | **[guess]** |
| Q2, Q3, Q4 | Three-pin transistors below J2. Power or backlight switches | **[guess]** |
| Q5, R29 to R31, R37, R42, C29, C30, D9 | Empty footprints in the lower left | **[read]** |

### Screen board, USB-C side (P3)

| Part | What it is | How sure |
| --- | --- | --- |
| USB-C socket | Marked `TYPE-C`. R35, R36 and R2 next to it, `VIN5V` printed beside R2 | **[read]** |
| Two side switches | Left and right of the board: LB and RB | **[read]** |
| J1 | Flat-cable connector with a flip lock, 24 contacts at 0.5 mm, to the main board | count **[read]** |
| Tinned square with a grid of holes | The ground pad of U1, seen from behind. It sits exactly behind U1 | **[likely]** |
| Three-pin wire connector, marked `+` | Lower left, fitted. The battery lead has three wires, so maybe the battery | **[guess]** |
| Q1 | Three-pin transistor between the `VBAT` pad and BZ1 | **[read]**, role unknown |
| BZ1 | Round footprint with two holes for a buzzer, empty | **[read]** |
| D1 to D7 | Small diodes. D3 and D4 at the four-hole header, D5 and D6 beside `TX1` and `RX1`, D7 at the socket | **[read]**, roles **[guess]** |

There is no 8-pin flash chip on either side of the screen board. Both sides are fully visible.
**[read]**

### Main board, front (P1)

| Part | What it is | How sure |
| --- | --- | --- |
| Main chip | QFN turned 45 degrees, about 12 pads on each side, right of the flat-cable connector. Marking not legible. Known from the firmware as ZC32RF1M | package **[read]**, 48 pins **[likely]** |
| Crystal | Next to the main chip. The text looks like `26.000` | **[likely]** |
| Antenna | Zigzag trace in the top right corner, with a small matching part between it and the chip. The only antenna in the photos | **[read]** |
| Flat-cable connector | Top center, same size as J1, about 24 contacts. Goes to J1 | **[read]**, count give or take one |
| 16-pin chip | Lower right. Marking not legible. A 74HC165 shift register for the buttons: the back has test points `165_PL` and `165_CLK` | **[likely]** |
| Small square chip, pads on four sides | Center, between the D-pad and the right stick. The motion sensor | **[guess]** |
| Five-pin part with 0-ohm links | Center, below the connector. A regulator | **[guess]** |
| Stick modules | Five pins each, printed `G 3 Y X U`. The review names them K-Silver JH16 hall sticks | pins **[read]** |
| Buttons | Black switches with green stems for ABXY, dome switches for the D-pad, small switches along the bottom edge | **[read]** |
| LEDs | Side-firing parts along both edges with `DI`, `DO`, `V`, `G` printed. Fits the addressable LEDs in `firmware/MAP.md` | **[read]** |
| Two empty switch footprints | Top edge, left and right of the board name. Bumpers moved to the screen board | **[read]** |

### Main board, back (P2)

| Part | What it is | How sure |
| --- | --- | --- |
| Battery | Glued over the center. Three wires (red, yellow, black) to a small plug, unplugged in the photo | **[read]** |
| `B+` / `B-` connector | Lower right | **[read]** |
| Motor connectors | Marked `M+` `M-`, with test points `MR+` `MR-` and `ML+` `ML-` | **[read]** |
| 8-pin chip at the `CHG` test point | With a large low-value resistor beside it. The charger | **[likely]** |
| Three-pin parts at `R2` and at `L2` / `L3` | Trigger hall sensors | **[likely]** |
| Two square beige parts at `POWCHK` and `L2CHK` | Slide switches (trigger stop, power) | **[guess]** |
| White flat cable | From a connector in the lower left to the rear paddle board (review text) | **[read]** |

Motor drivers were not identified. No flash chip is visible near the main chip, but the battery
hides the middle of this side.

## 2. The screen module

* The screen has its own board, `KM008_Screen_V2.1`. It also carries the USB-C socket and both
  bumpers. **[read]**
* The chip that runs it is U1. The photos do not show its name.
* The package does not fit the current guess. The public JieLi lists for BR23 (AC695x) and BR25
  (AC696x) have 48-pin LQFP, 32-pin QFN 4 x 4 mm and smaller packages, no 40-pin QFN. So U1 is a
  part not on those lists or from another family. A parts shop lists a JieLi AC7018M8 as a 40-pin
  QFN 5 x 5 mm, only checked as far as the listing title. **[guess]**
* The LCD itself is not in any photo. Its flex plugs into J2 on the chip side. The LCD's own
  driver chip is normally on the glass, not on these boards. **[guess]**
* From J2, nine traces run side by side to the top left corner of U1. That is more than SPI
  needs, so the panel is likely driven over an 8-bit parallel bus. **[likely]**
* Between the boards: one flat cable, 24 contacts at 0.5 mm, from J1 (USB-C side of the screen
  board) to the connector at the top center of the main board's front. It must carry USB from the
  socket, power, both bumpers and the UART. Which contact is which cannot be read. **[likely]**
* No separate flash near U1. Its firmware, pictures and the macro list are inside the chip.
  **[read]** for the missing flash chip, **[likely]** for the rest.

## 3. Pads, headers and labels

Positions are as seen in the photo, USB-C socket at the top.

### Screen board, USB-C side (P3)

| Label | Where | Note |
| --- | --- | --- |
| `GND` | Top right corner, at the mounting hole | Round pad with a hole **[read]** |
| `VIN5V` | Left of the socket, beside R2. A round pad sits just above the text | **[read]**, the pad is its own **[likely]** |
| `PC7`, `PC6` | Center, just right of the tinned square, above J1 | Short traces to holes toward U1 **[read]** |
| `RST` | Below the tinned square, above R25 and R21 | **[read]** |
| `TX1` | Left end of J1 | Half hidden by a stray fiber in the photo **[read]** |
| `RX1` | Just below `TX1`, beside D6 | Same **[read]** |
| `V33` | Below `RX1` | **[read]** |
| `VBAT` | Below the middle of J1, beside R13 and Q1 | **[read]** |
| no label | Two round pads near the left bumper switch, one in the lower right corner | **[read]** |

Empty headers on this board:

* **Four holes in a row, marked `+`, between the socket and the right bumper switch.** D3 and D4
  sit on the two middle holes, and R6 and R5 lead away from them. **[read]** On the chip side
  the traces from the two middle holes run to J2 and go under it. **[read]** A plus, two
  protected signal lines and probably ground looks like a USB port: +5 V, D-, D+, GND.
  **[guess]** Two traces come out from under the top end of J2 and reach R4 and R3, right beside
  U1 and Y1. If those are the same two lines, this header is the screen chip's own USB port.
  **[guess]** The photos cannot settle it.
* **Three holes in a row, marked `+`, on the tab at the bottom.** Purpose unknown. **[read]**
* **BZ1**, the buzzer footprint. **[read]**

### Main board, back (P2)

Round test points with printed names: **`RX1`**, `GND`, `VCC_33`, `RGB`, `POWCHK`, `165_PL`,
`165_CLK` (half under the flat cable), `CHG`, `A`, `B`, `X`, `Y`, `R2`, `R3`, `L2`, `L3`, `LX`,
`L2CHK`, `LEFT`, `RIGHT`, `DOWN`, `HOME`, `CAP`, `SELECT`, `MR+`, `MR-`, `ML+`, `ML-`. **[read]**

* `RX1` is just left of the battery, near its top left corner, right behind the main chip.
* `GND` is below the battery on the left, beside `165_PL`. `VCC_33` is near the bottom edge,
  center.
* No `TX1` is visible on the main board. It may be under the battery.

The main board's front (P1) has no printed pad names.

Nothing in the photos is marked SWD, BOOT, D+, D-, DP or DM.

## 4. What it means in practice

Listening only. Nothing here writes to a chip.

* **Screen to main, the line with the `A5 5A` commands and the macro list sent at start:** the
  `RX1` test point on the main board's battery side, with the `GND` test point as reference.
  Both can be reached with only the back shell off, and the boards stay connected. **[likely]**
  That `RX1` is the main chip's receive line (PB1) follows from its name on the main board; the
  first frame header seen confirms it (`A5 5A` or `55 AA`).
* **Main to screen, the `55 AA` status frames:** the `TX1` pad on the screen board, at the left
  end of J1. That side likely faces the main board, so the main board has to be lifted with the
  flat cable still plugged in.
* The pads are named the same on both boards, so `RX1` on the screen board is likely the same
  wire as `RX1` on the main board, not the screen chip's own receive pin. **[likely]**
* Levels: 3.3 V logic (`VCC_33`, `V33`). D5 and D6 beside `TX1` and `RX1` may be in series with
  the lines, so a probe on a pad may sit on either side of a diode. **[guess]**
* Rails to check with a meter: `V33`, `VBAT`, `VIN5V` on the screen board, `VCC_33` on the main
  board.
* **Reading the screen chip with a clip: not possible.** There is no flash chip to clip onto.
* What the board offers for reaching U1 directly: `RST`, `PC6` and `PC7` beside it, `TX1` and
  `RX1`, and perhaps the four-hole header. Which of these reach the chip's USB or boot pins is
  not known from the photos. U1's marking is needed first.

## 5. What the photos do not show

| Open point | Photo that would settle it |
| --- | --- |
| U1's marking | Screen board, chip side, straight down on U1, lamp low from the side so engraving shows. U1 and Y1 should fill the frame (about 2 cm across) |
| Y1's frequency | Same photo |
| Board versions of our unit | Both boards whole, sharp enough to read `KM008_..._V..` and the four-digit date codes |
| What is reachable in place | One photo right after the back shell comes off, before anything is unplugged. It should show `RX1`, `GND` and the battery |
| Which side of the screen board faces up | Screen board still in the shell, main board lifted |
| Where the four-hole header leads | Close-ups of both sides around the header: R5, R6, D3, D4 on the USB-C side, and on the chip side from the holes to R3 and R4, with the LCD flex out of J2 |
| Which J1 contacts are UART and USB | Close-up of the left end of J1 with `TX1`, `RX1`, D5, D6, R7, R8, R38, free of dust, and the same spot on the chip side (R14 to R16, R22, R39 to R41) |
| Where `PC6`, `PC7`, `RST` meet U1 | Close-up of all four sides of U1 on the chip side, sharp enough to count pads |
| LCD type and interface | The back of the LCD and the printing on its flex |
| `TX1` or a flash chip under the battery | Main board battery side from a low angle along the battery edges. Do not pry the battery off |
| Main chip marking | Main board front, straight down on the tilted chip, lamp low from the side |
| Where the battery plugs in | The three-wire plug seated, before it is pulled |
| The rear paddle board | Both sides, with the flat cable |

Also unknown from these photos: which resistor positions are fitted (too small to tell), and
whether U1 has a radio in use.

## 6. Sources

Opened:

* The review text and its picture list, through two public Reddit archives (Arctic Shift and
  PullPush): [Manba One V2 full review](https://www.reddit.com/r/Controller/comments/1gxwc5y/manba_one_v2_full_review/).
  Its comments were read the same way and say nothing about the chips.
* The four teardown photos at full size from `i.redd.it` (ids `2f1hlwomhm2e1`, `kz222yymhm2e1`,
  `zl6xbw9nhm2e1`, `hm7xbbmnhm2e1`).
* The original article, [envytech.pl](https://www.envytech.pl/manba-one-test-recenzja/): the
  same four photos, smaller, and no chip names in the text.
* The document list of the FCC filing [2BF5U-MANBAONE](https://fccid.io/2BF5U-MANBAONE).
* JieLi chip lists: [BR23](https://kagaimiq.github.io/jielie/chips/br23),
  [BR25](https://kagaimiq.github.io/jielie/chips/br25).

Not opened:

* `www.reddit.com` with `.json` and `api.reddit.com`: refused (403). `old.reddit.com`: served a
  welcome page, not the post.
* The FCC internal photos, on fccid.io, fcc.report, device.report and apps.fcc.gov: refused (403).
  So the pad names in [README.md](README.md) from those photos were not checked against the FCC
  pictures, only against this review. They match.
* The article's full-size originals on its own server: refused (403).
* No other teardown that names the chips was found. A video teardown of the second-generation
  BETOP KP50 exists and was not watched.
