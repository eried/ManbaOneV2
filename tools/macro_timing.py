"""Measure how long the steps of a built-in macro really last, and which paddle plays which macro.

    python tools\\macro_timing.py build       # writes updater\\test_kit\\ManbaOne_V2.21_macro_timing_test.exe
    python tools\\macro_timing.py             # after flashing it: press M1 to M4 when asked
    python tools\\macro_timing.py emulator    # the same measurement on the emulator

The test updater is stock except for four macros. Each presses A and B in turn, 2 seconds as
written, with a different number of steps:

    M1  40 steps of 50 ms      M2  20 steps of 100 ms      M3  10 steps of 200 ms      M4  4 steps of 500 ms

If the controller adds a fixed time to every step, the macros with more steps come out longer.
The number of steps also tells which macro a paddle played. Nothing here flashes anything: the
updater is run by hand.
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "emulator")]

import manba_modder  # noqa: E402
import mods  # noqa: E402

TESTS = {"m1": (40, 50), "m2": (20, 100), "m3": (10, 200), "m4": (4, 500)}       # steps, ms each
OUT = ROOT / "updater" / "test_kit"
UPDATER = OUT / "ManbaOne_V2.21_macro_timing_test.exe"
RESULT = OUT / "macro_timing_result.json"
QUIET = 0.8                      # seconds with nothing held: the macro is over


def test_macros():
    return {key: [{"hold": ["a" if n % 2 == 0 else "b"], "ms": ms} for n in range(steps)]
            for key, (steps, ms) in TESTS.items()}


def build():
    exe, _ = manba_modder.build(manba_modder.STOCK_UPDATER, {"macros": test_macros()})
    OUT.mkdir(parents=True, exist_ok=True)
    UPDATER.write_bytes(exe)
    assert manba_modder.changed(manba_modder.read_updater(UPDATER)) == {"macros": test_macros()}
    return UPDATER


def listen(held, clock, wait, limit=20.0):
    """Wait for A or B, then follow the macro: (times a step started, time it ended), in seconds.
    ``held()`` gives the buttons held now, ``clock()`` the time, ``wait()`` lets a little time pass.
    None when nothing came within ``limit`` seconds."""
    start = clock()
    starts, state, idle = [], None, None
    while True:
        wait()
        now, down = clock(), held()
        new = "A" if down == {"A"} else "B" if down == {"B"} else None if down else ""
        if new is None:                              # both at once for a moment: the next reading tells
            continue
        if not starts:
            if new:
                starts, state = [now], new
            elif now - start > limit:
                return None
            continue
        if new == "":
            idle = idle if idle is not None else now
            if now - idle >= QUIET:
                return starts, idle
            continue
        if new != state or idle is not None:         # the other button, or the same one after a pause
            starts.append(now)
            state = new
        idle = None


def measure(starts, end):
    """What was played: the test macro with that many steps (else the nearest step length), the
    measured ms per step and the ms it is longer than written."""
    steps, per = len(starts), (end - starts[0]) * 1000 / len(starts)
    key = next((k for k, (n, _) in TESTS.items() if n == steps), None)
    sure = key is not None
    if key is None:
        key = min(TESTS, key=lambda k: abs(TESTS[k][1] - per))
    return {"macro": key, "sure": sure, "steps": steps, "written_ms": TESTS[key][1], "measured_ms": round(per, 2),
            "extra_ms": round(per - TESTS[key][1], 2), "total_ms": round((end - starts[0]) * 1000, 1)}


def report(results):
    """The table and what it means, as lines of text."""
    lines = ["", "Paddle  played     steps  written  measured  longer per step  total (2000 written)"]
    for paddle, r in results.items():
        lines.append(f"{paddle.upper():<7} tool's {r['macro'].upper():<4} {r['steps']:>5}  {r['written_ms']:>5} ms"
                     f"  {r['measured_ms']:>6.1f} ms  {r['extra_ms']:>+8.1f} ms     {r['total_ms']:>7.0f} ms"
                     + ("" if r["sure"] else "   (steps were missed: guessed from the step length)"))
    good = [r for r in results.values() if r["sure"]]
    if good:
        extra = sorted(r["extra_ms"] for r in good)
        mid = extra[len(extra) // 2]
        many, few = [r for r in good if r["steps"] >= 20], [r for r in good if r["steps"] <= 10]
        lines.append("")
        if all(abs(e) < 1.5 for e in extra):
            lines.append("Result: the steps last as long as written. No correction is needed.")
        elif max(extra) - min(extra) < 2.0:
            lines.append(f"Result: every step lasts about {mid:+.1f} ms longer than written, whatever its length.")
        else:
            lines.append("Result: the extra time changes with the step length: "
                         + ", ".join(f"{r['written_ms']} ms steps {r['extra_ms']:+.1f} ms" for r in good) + ".")
        if many and few:
            lines.append("(The macros with many short steps are the precise ones: an error of a few ms at the "
                         "start and end is shared by all the steps.)")
    swapped = {p: r["macro"] for p, r in results.items() if r["sure"] and r["macro"] != p}
    if swapped:
        lines.append("Paddles: " + ", ".join(f"{p.upper()} played the tool's {m.upper()}" for p, m in swapped.items()) + ".")
    elif good:
        lines.append("Paddles: each one played the macro the tool put on it.")
    return lines


def on_controller():
    import pad_logger
    pads = [i for backend, i, _ in pad_logger.find_pads() if backend == "xinput"]
    if not pads:
        raise SystemExit("No controller found. Connect it by USB cable in Xbox (XInput) mode and start again.")
    pad = pad_logger.XInputPad(pads[0])

    def held():
        state = pad.read()
        return {b for b in (state or {}).get("b", ()) if b in ("A", "B")}
    print("Macro timing test. The test updater has four macros that press A and B in turn, 2 seconds as\n"
          "written: M1 40 steps of 50 ms, M2 20 of 100 ms, M3 10 of 200 ms, M4 4 of 500 ms.\n")
    print(f"1. Flash {UPDATER.relative_to(ROOT)} (made by: python tools\\macro_timing.py build).\n"
          "2. Connect the controller by USB cable. Keep its menu closed and your hands off the other buttons.\n"
          "3. When asked, press a paddle once and let go. Each macro takes about 2 seconds.\n"
          "   Press Ctrl+C to stop early.\n")
    results = {}
    try:
        for paddle in TESTS:
            print(f"Press {paddle.upper()} now...", end="", flush=True)
            got = listen(held, time.perf_counter, lambda: time.sleep(0.0005), limit=60.0)
            if got is None:
                print(" nothing came in a minute, skipped.")
                continue
            results[paddle] = r = measure(*got)
            print(f" got {r['steps']} steps, {r['measured_ms']:.1f} ms each.")
    except KeyboardInterrupt:
        print()
    return results


def on_emulator():
    from manba import Manba
    xcod, _ = mods.apply(__import__("core").load_xcod(), dict(mods.stock_settings(), macros=test_macros()))
    e = Manba(xcod=xcod)
    e.boot()
    e.run_ms(300)
    e.usb_connect("xinput")
    e.run_ms(300)
    results = {}
    for paddle in TESTS:
        e.run_ms(300)
        e.press(paddle)
        ms = [0]

        def wait():
            e.run_ms(1)
            ms[0] += 1
            if ms[0] == 30:
                e.release(paddle)
        got = listen(lambda: {b.upper() for b in e.xinput()["buttons"] if b in ("a", "b")},
                     lambda: e.now() / 1000 if callable(getattr(e, "now", None)) else ms[0] / 1000, wait, limit=1.0)
        e.release(paddle)
        if got:
            results[paddle] = measure(*got)
    return results


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "build":
        print(f"Wrote {build().relative_to(ROOT)}: stock, plus the four test macros. Flash it by hand, then run\n"
              "    python tools\\macro_timing.py")
        return
    if what not in ("", "emulator"):
        raise SystemExit(__doc__)
    results = on_emulator() if what == "emulator" else on_controller()
    if not results:
        raise SystemExit("Nothing was measured.")
    print("\n".join(report(results)))
    if what == "":
        OUT.mkdir(parents=True, exist_ok=True)
        RESULT.write_text(json.dumps(results, indent=1))
        print(f"\nSaved to {RESULT.relative_to(ROOT)}.")


if __name__ == "__main__":
    main()
