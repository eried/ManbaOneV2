"""Updaters and a checklist for a test session with a real controller.

    python tools\\test_kit.py            # writes updater\\test_kit\\ (not committed)

Each updater changes one thing, so a wrong result points at one option. Every one is first run in
the emulator: it must boot, keep running, and do what the checklist says it does. Nothing here
talks to a controller: flashing is done by hand, one updater at a time.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "emulator")]

import manba_modder  # noqa: E402

OUT = ROOT / "updater" / "test_kit"
RAINBOW = ["#ff0000", "#ff6000", "#ffff00", "#00ff00", "#00ffff", "#0000ff", "#8000ff", "#ff00a0", "#ffffff",
           "#000000"]
NAMES = ["red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink", "white", "off"]
STOCK = "ManbaOne_V2.21_modded_to_update_already_updated.exe"


def boot(path=None):
    from manba import Manba
    e = Manba(str(path), slice_instr=10000) if path else Manba(slice_instr=10000)
    e.boot()
    e.run_ms(300)
    e.usb_connect("xinput")
    e.run_ms(100)
    return e


def healthy(e):
    return e.crashed is None and not [ev for ev in e.events if ev[1] in ("crash", "stuck")]


def menu_passes_buttons(e):
    """With the screen menu open, does the PC still get A?"""
    e.send_screen(0x0D, b"\xAA")
    e.run_ms(50)
    e.press("a")
    e.run_ms(100)
    got = "a" in e.xinput()["buttons"]
    e.release()
    e.run_ms(50)
    return got


def led_colors(e):
    e.send_screen(0x01, bytes([1, 0, 0, 0, 0, 0, 255]))      # Always on, Multicolor, full brightness
    e.run_ms(400)
    return list(e.leds)


def turbo_rate(e):
    """Presses per second of a held A with turbo on (speed 8, the firmware's default record)."""
    e.send_screen(0x04, bytes([8, 1, 0, 0, 0, 0, 0]))
    e.run_ms(50)
    e.press("a")
    e.run_ms(200)
    presses, was = 0, False
    for _ in range(2000):
        e.run_ms(1)
        now = "a" in e.xinput()["buttons"]
        presses += now and not was
        was = now
    e.release()
    return presses / 2


def paddles_play(e):
    """What the PC gets from each paddle, e.g. {"m1": "b", ...}: four different buttons."""
    got = {}
    for paddle in ("m1", "m2", "m3", "m4"):
        seen = set()
        e.press(paddle)
        for t in range(500):
            if t == 30:
                e.release(paddle)
            e.run_ms(1)
            seen |= e.xinput()["buttons"]
        got[paddle] = "".join(sorted(seen))
    return got


MACROS = {key: [{"hold": [button], "ms": 300}, {"hold": [], "ms": 50}]
          for key, button in zip(("m1", "m2", "m3", "m4"), "abxy")}

TESTS = [
    dict(name="1_passthrough", settings={"macro_passthrough": True},
         check=lambda e: menu_passes_buttons(e), stock=lambda e: not menu_passes_buttons(e),
         do="Cable to the PC. Run `python tools\\pad_logger.py record t1.jsonl --seconds 30`. Hold Home 3 s "
            "for the menu, then press A, B and move a stick.",
         expect="The log shows A, B and the stick while the menu is open. Stock shows nothing.",
         ask=["Did the PC get the buttons while the menu was open?",
              "Does everything else work as before (menu, LEDs, rumble)?"]),
    dict(name="2_led_order",
         settings={"led_even": True, "led_on_multi": True,
                   "anim_on_multi": {"frames": [RAINBOW], "ms": 200, "fade": False, "menu_color": False,
                                     "react": "none"}},
         check=lambda e: led_colors(e) == RAINBOW,
         do="Menu, Display: LED Modes Always on, LED Colors Multicolor. Load this updater in the tool "
            "(Load...) and open the Light Show tab to see the preview.",
         expect="LED 1 to 10: " + ", ".join(NAMES) + ". All at the same brightness.",
         ask=["Is each color where the tool's preview shows it? If not, write the colors you see, left grip "
              "bottom to top, then right grip top to bottom.",
              "Are all nine lit LEDs about equally bright?"]),
    dict(name="3_rumble_soft", settings={"rumble_max": 110}, check=healthy,
         do="Any game or tester with rumble, or the menu: Settings, Vibration (it shakes when you change it).",
         expect="The strongest rumble is clearly weaker than stock.",
         ask=["Weaker than stock at full strength?", "Does a light rumble still start the motors?"]),
    dict(name="4_rumble_strong_start", settings={"rumble_min": 120}, check=healthy,
         do="Same as the test before.",
         expect="Even the lightest rumble is strong. Full strength is as stock.",
         ask=["Is the lightest rumble stronger than stock?"]),
    dict(name="5_turbo_fast", settings={"turbo_factor": 4}, rate=True,
         do="Menu, Settings, Button, A: flick a stick so Turbo Setting is on, then Yes. Close the menu. Run "
            "`python tools\\pad_logger.py record t5.jsonl --seconds 10` and hold A for 5 s.",
         expect="A fires about {ratio:.1f} times as fast as stock (emulator: {rate:.1f} against {stock:.1f} "
                "presses a second at speed 8; the real screen may send another speed).",
         ask=["Presses a second in the log (`python tools\\pad_logger.py bursts t5.jsonl`)?",
              "Does a game still see every press?"]),
    dict(name="6_turbo_slow", settings={"turbo_factor": 30}, rate=True,
         do="As the test before, log to t6.jsonl.",
         expect="A fires about {ratio:.1f} times as fast as stock, so slower (emulator: {rate:.1f} against "
                "{stock:.1f} presses a second).",
         ask=["Presses a second in the log?"]),
    dict(name="7_macros", settings={"macros": MACROS},
         check=lambda e: sorted(paddles_play(e).values()) == ["a", "b", "x", "y"],
         stock=lambda e: not any(paddles_play(e).values()),
         do="Run `python tools\\pad_logger.py record t7.jsonl --seconds 30` and press each paddle once, "
            "2 s apart. Then record a macro on the screen for M1, play it, switch off and on, press again.",
         expect="Built-in macros: M1 presses A, M2 B, M3 X, M4 Y, each for 0.3 s. After the restart M1 "
                "presses A again, not what you recorded.",
         ask=["Which paddle gave A, B, X, Y (looking at the back: top left, bottom left, top right, bottom "
              "right)?",
              "How long is each press in the log (`python tools\\pad_logger.py bursts t7.jsonl`)?",
              "After the restart, did M1 play A again? Did a macro recorded before on another paddle "
              "survive flashing?"]),
]

BEFORE = """## Before flashing anything (stock firmware)

These need no updater. Photos or a short video are the best answer.

1. Menu, Settings, Button, A, Turbo on. Hold A for 5 s while
   `python tools\\pad_logger.py record t0.jsonl --seconds 10` runs. How many presses a second?
   Is there a turbo speed setting anywhere in the menu, and what are its steps?
2. Menu, Settings, Button, M1: record a macro of one press of A. Which paddle plays it (looking at
   the back: top left, bottom left, top right, bottom right)? Same for M2, M3, M4.
3. Photos of: the macro recorder (M1), the pages behind Joystick Curve, Joystick Dead Zone and
   Trigger Dead Zone, and the main menu's Mode, Pairing, Display and More pages.
4. Menu, Settings, Vibration: does the controller shake when the strength changes? Is there a step
   below the first block (off)?
5. In Settings, how do you move from the Config list to the entries on the right, and does a Config
   change at once or after Yes?
"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    stock = boot()
    stock_rate = turbo_rate(stock)
    assert healthy(stock) and stock_rate > 1, "the stock firmware does not run in the emulator"
    lines = ["# Controller test kit", "",
             f"Built by `tools\\test_kit.py` with the tool v{manba_modder.VERSION}. Every updater here ran in the "
             "emulator first.", "",
             "* EXPERIMENTAL. One updater at a time, in this order. Write the answers under each test.",
             f"* If anything is wrong, flash `updater\\{STOCK}` and stop.",
             "* Do not change the Bluetooth name (issue #106).", "", BEFORE]
    for test in TESTS:
        exe, report = manba_modder.build(str(manba_modder.STOCK_UPDATER), test["settings"])
        path = OUT / f"ManbaOne_V2.21_test_{test['name']}.exe"
        path.write_bytes(exe)
        e = boot(path)
        facts = {}
        if test.get("rate"):
            rate = turbo_rate(e)
            facts = {"rate": rate, "stock": stock_rate, "ratio": rate / stock_rate}
            ok = healthy(e) and rate > 0
        else:
            ok = bool(test["check"](e)) and healthy(e)
        if "stock" in test:                                # the check must tell this updater from stock
            ok = ok and bool(test["stock"](boot()))
        if not ok:
            path.unlink()
            raise SystemExit(f"{test['name']}: failed in the emulator, not written")
        print(f"ok  {path.name}  ({'; '.join(report)})")
        lines += [f"## {test['name'].replace('_', ' ', 1).replace('_', ' ')}", "",
                  f"* Flash: `{path.name}` ({'; '.join(report)})", f"* Do: {test['do']}",
                  f"* Expect: {test['expect'].format(**facts)}", ""]
        lines += [f"{k}. {question}\n   Answer:" for k, question in enumerate(test["ask"], 1)] + [""]
    lines += ["## After", "", f"Flash `updater\\{STOCK}` to go back to stock, or keep the last updater.", ""]
    (OUT / "CHECKLIST.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
