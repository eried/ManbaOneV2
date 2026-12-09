"""Measure how long the steps of a built-in macro really last, and which paddle plays which macro.

    python tools\\macro_timing.py             # the whole test, step by step
    python tools\\macro_timing.py build       # only write updater\\test_kit\\ManbaOne_V2.21_macro_timing_test.exe
    python tools\\macro_timing.py measure     # only measure (the test firmware is on the controller)
    python tools\\macro_timing.py back        # only put a firmware back
    python tools\\macro_timing.py emulator    # the same measurement on the emulator

The test firmware is stock except for four macros and "Macro toggle". Each macro presses A and B in turn:

    M1  40 steps of 50 ms (2 s)        M2  40 steps of 250 ms (10 s)
    M3  10 steps of 1000 ms (10 s)     M4  4 steps of 2500 ms (10 s)

A fixed time added to every step makes the macros with more steps longer (M2, M3 and M4 are
all 10 s as written). A clock that runs fast or slow changes all of them by the same share (M1
and M2 have the same steps, of different length). The steps and their length also tell which
macro a paddle played. That the macros play at all shows they survive the list of macros the
controller's screen sends at every start. Last, a long macro is started and its button pressed
again: with "Macro toggle" it stops.

The whole test tells you when to put the controller in update mode, opens the updater when you
press Enter, waits until you have closed it, finds the controller again, asks for M1 to M4 and
then opens the updater that puts a firmware back. It watches USB to say what mode the controller
is in. You click through the updater yourself.
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "emulator")]

import manba_modder  # noqa: E402
import mods  # noqa: E402

TESTS = {"m1": (40, 50), "m2": (40, 250), "m3": (10, 1000), "m4": (4, 2500)}     # steps, ms each
OUT = ROOT / "updater" / "test_kit"
UPDATER = OUT / "ManbaOne_V2.21_macro_timing_test.exe"
RESULT = OUT / "macro_timing_result.json"
LOG = OUT / "macro_timing_log.txt"                   # what the whole test said and was answered
QUIET = 0.8                      # seconds with nothing held: the macro is over


def test_macros():
    return {key: [{"hold": ["a" if n % 2 == 0 else "b"], "ms": ms} for n in range(steps)]
            for key, (steps, ms) in TESTS.items()}


SETTINGS = {"macro_toggle": True}                # on top of the four macros


def build():
    settings = dict(SETTINGS, macros=test_macros())
    exe, _ = manba_modder.build(manba_modder.STOCK_UPDATER, settings)
    OUT.mkdir(parents=True, exist_ok=True)
    UPDATER.write_bytes(exe)
    assert manba_modder.changed(manba_modder.read_updater(UPDATER)) == settings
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
    """What was played: the test macro with that many steps and the nearest step length (else the
    nearest step length alone), the measured ms per step and the ms it is longer than written."""
    steps, per = len(starts), (end - starts[0]) * 1000 / len(starts)
    same = [k for k, (n, _) in TESTS.items() if n == steps]
    key = min(same or TESTS, key=lambda k: abs(TESTS[k][1] - per))
    return {"macro": key, "sure": bool(same), "steps": steps, "written_ms": TESTS[key][1],
            "measured_ms": round(per, 2), "extra_ms": round(per - TESTS[key][1], 2),
            "total_ms": round((end - starts[0]) * 1000, 1), "total_written_ms": TESTS[key][0] * TESTS[key][1]}


def fit(results):
    """(extra ms per step, clock factor) that explain the measured step lengths best:
    measured = written x factor + extra. The start and the end of a macro are each read a few ms
    off, so a macro counts by its number of steps. None with fewer than two step lengths."""
    points = [(r["written_ms"], r["measured_ms"], r["steps"] ** 2) for r in results.values() if r["sure"]]
    if len({x for x, _, _ in points}) < 2:
        return None
    w = sum(k for _, _, k in points)
    mx, my = sum(x * k for x, _, k in points) / w, sum(y * k for _, y, k in points) / w
    factor = (sum(k * (x - mx) * (y - my) for x, y, k in points) / sum(k * (x - mx) ** 2 for x, _, k in points))
    return my - factor * mx, factor


def report(results):
    """The table and what it means, as lines of text."""
    toggle = results.get("toggle")
    results = {k: v for k, v in results.items() if k != "toggle"}
    lines = ["", "Paddle  played     steps  written  measured  longer per step  whole macro"]
    for paddle, r in results.items():
        lines.append(f"{paddle.upper():<7} tool's {r['macro'].upper():<4} {r['steps']:>5}  {r['written_ms']:>5} ms"
                     f"  {r['measured_ms']:>6.1f} ms  {r['extra_ms']:>+8.1f} ms     "
                     f"{r['total_ms'] / 1000:.3f} s of {r['total_written_ms'] / 1000:g} s"
                     + ("" if r["sure"] else "   (steps were missed: guessed from the step length)"))
    found = fit(results)
    lines.append("")
    if found is None:
        lines.append("Result: too few macros were measured to tell an extra per step from a clock that runs fast or slow.")
    else:
        extra, factor = found
        off = (factor - 1) * 100
        if abs(extra) < 1.5 and abs(off) < 0.3:
            lines.append("Result: the steps last as long as written. No correction is needed.")
        if abs(extra) >= 1.5:
            lines.append(f"Result: every step lasts about {extra:+.1f} ms longer than written, whatever its length.")
        if abs(off) >= 0.3:
            lines.append(f"{'Result' if abs(extra) < 1.5 else 'Also'}: the controller's clock runs {abs(off):.1f}% "
                         f"{'slow' if off > 0 else 'fast'} against this PC: 10 s as written take "
                         f"{10 * factor:.2f} s, apart from the extra per step.")
        lines.append("(Fitted over all macros: measured = written x clock + extra. The macros with many steps "
                     "weigh most: a few ms of error at the start and end are shared by all their steps.)")
    good = [r for r in results.values() if r["sure"]]
    swapped = {p: r["macro"] for p, r in results.items() if r["sure"] and r["macro"] != p}
    if swapped:
        lines.append("Paddles: " + ", ".join(f"{p.upper()} played the tool's {m.upper()}" for p, m in swapped.items()) + ".")
    elif good:
        lines.append("Paddles: each one played the macro the tool put on it.")
    if toggle:
        lines.append(f"Toggle: the second press stopped the macro after {toggle['played_ms'] / 1000:.1f} s."
                     if toggle["stopped"] else
                     f"Toggle: the macro played to its end ({toggle['played_ms'] / 1000:.1f} s): the second press "
                     "did not stop it.")
    return lines


UPDATE_MODE, NORMAL_MODE = "VID_8087&PID_1024", "VID_045E&PID_028E"
BACK_TO_STOCK = ROOT / "updater" / manba_modder.RECOVERY


class Watch:
    """Looks for the controller on USB in the background: .mode is "update", "normal" or None, and
    each change is said once."""

    def __init__(self, ids, say):
        import threading
        self.ids, self.say, self.mode, self.quiet, self.stop = ids, say, None, True, False
        self.look()                                  # what is there now, without saying it
        self.quiet = False
        threading.Thread(target=self.run, daemon=True).start()

    def look(self):
        try:
            found = " ".join(self.ids()).upper()
        except OSError:
            return
        mode = "update" if UPDATE_MODE in found else "normal" if NORMAL_MODE in found else None
        if mode != self.mode:
            self.mode = mode
            if not self.quiet:
                self.say({"update": "  -> The controller is in update mode.",
                          "normal": "  -> The controller is connected in normal mode.",
                          None: "  -> No controller on USB."}[mode])

    def run(self):
        while not self.stop:
            time.sleep(0.5)
            self.look()


def flash(path, watch, ask, say, start, wait):
    """Guide one flash: update mode, Enter, the updater opens, wait until it is closed."""
    if watch.mode == "update":
        say("  -> The controller is in update mode.")
    else:
        say("  1. Turn the controller off and unplug it.\n"
            "  2. Click the left stick in (LS) and keep it in while you plug in the USB cable.\n"
            "     If it comes up in normal mode it was not fully off, or LS was let go too early: try again.")
    while True:
        ask(f"  Press Enter to open {Path(path).name} (Ctrl+C stops)... ")
        if watch.mode != "update" and ask("  No controller in update mode is seen. Open the updater anyway? "
                                          "(y/N) ").strip().lower() != "y":
            continue
        try:
            handle = start(path)
            break
        except OSError as error:                     # the permission prompt of Windows answered No
            say(f"  The updater did not open: {error.strerror or error}\n"
                "  Windows asks whether it may run: answer Yes.")
    say("  The updater is open. Click through it, and close it when it is done.\n"
        "  Waiting for the updater to close...")
    wait(handle)
    say("  The updater is closed.")
    return True


def wait_for_pad(find, say, patience=8.0, clock=time.monotonic, wait=time.sleep):
    """The first XInput controller, waiting until there is one. What to do is said only when it
    has not come back by itself after ``patience`` seconds."""
    start, told = clock(), False
    while True:
        pad = find()
        if pad is not None:
            say(f"  -> Found it: {pad.name}.")
            return pad
        if not told and clock() - start >= patience:
            say("  It has not come back. Unplug it, turn it on as usual and plug in the USB cable (Xbox mode).")
            told = True
        wait(0.5)


def find_xinput():
    import pad_logger
    pads = [i for backend, i, _ in pad_logger.find_pads() if backend == "xinput"]
    return pad_logger.XInputPad(pads[0]) if pads else None


def press_paddles(pad, say):
    """Ask for M1 to M4 and measure what each plays."""
    def held():
        state = pad.read()
        return {b for b in (state or {}).get("b", ()) if b in ("A", "B")}
    results = {}
    for paddle in TESTS:
        say(f"  Press {paddle.upper()} once and let go, then wait: it plays for up to 11 seconds...")
        got = listen(held, time.perf_counter, lambda: time.sleep(0.0005), limit=120.0)
        if got is None:
            say("     nothing came in two minutes, skipped.")
            continue
        results[paddle] = r = measure(*got)
        say(f"     got {r['steps']} steps, {r['measured_ms']:.1f} ms each.")
    long = next((p for p, r in results.items() if r["sure"] and r["total_written_ms"] >= 10000), None)
    if long:                                         # "Macro toggle": a second press stops the macro
        say(f"  Toggle: press {long.upper()} once, and press it again after about two seconds...")
        got = listen(held, time.perf_counter, lambda: time.sleep(0.0005), limit=120.0)
        if got is not None:
            results["toggle"] = toggle = toggled(got, results[long])
            say(f"     it played {toggle['played_ms'] / 1000:.1f} s of {toggle['whole_ms'] / 1000:.1f} s.")
    return results


def toggled(got, whole):
    """What a play that should have been stopped by a second press tells: how long it lasted
    against the whole macro (``whole``: that macro's measurement), and whether it stopped."""
    starts, end = got
    played = (end - starts[0]) * 1000
    return {"played_ms": round(played, 1), "whole_ms": whole["total_ms"], "stopped": played < 0.8 * whole["total_ms"]}


def put_back(watch, ask, say, start, wait):
    """Ask which updater puts a firmware back and guide that flash."""
    say(f"  Type the path of your own updater, or press Enter alone for Back to stock\n"
        f"  ({BACK_TO_STOCK.relative_to(ROOT)}), or type n to leave the test firmware on.")
    while True:
        answer = ask("  Updater: ").strip().strip('"')
        if answer.lower() == "n":
            return
        path = Path(answer) if answer else BACK_TO_STOCK
        if path.is_file() and path.suffix.lower() == ".exe":
            flash(path, watch, ask, say, start, wait)
            say("  Done. The controller restarts by itself.")
            return
        say(f"  {path} is not an updater .exe.")


def back(ask=input, say=print, start=manba_modder.start_updater, wait=manba_modder.wait_for, ids=None):
    """Only the last step: put a firmware back on a controller that has the test firmware."""
    if ids is None:
        import usb_watch
        ids = usb_watch.present_ids
    say("Macro timing test: put a firmware back")
    watch = Watch(ids, say)
    try:
        put_back(watch, ask, say, start, wait)
    except KeyboardInterrupt:
        say("\nStopped.")
    finally:
        watch.stop = True


def guided(ask=input, say=print, start=manba_modder.start_updater, wait=manba_modder.wait_for, ids=None,
           find=find_xinput):
    """The whole test, step by step: flash the test updater, measure, and put a firmware back."""
    if ids is None:
        import usb_watch
        ids = usb_watch.present_ids
    say("Macro timing test\n\n"
        "It flashes a test firmware: stock, plus four macros that press A and B in turn (M1 40 steps of\n"
        "50 ms, M2 40 of 250 ms, M3 10 of 1000 ms, M4 4 of 2500 ms: 2 s, then 10 s each). What is on the controller\n"
        "now is replaced; the last step puts a firmware back. You click through the updater yourself.\n")
    build()
    watch = Watch(ids, say)
    results = {}
    try:
        say("Step 1 of 4: flash the test firmware")
        flash(UPDATER, watch, ask, say, start, wait)
        say("\nStep 2 of 4: the controller restarts\n"
            "  It restarts by itself after the update. Leave it plugged in and keep its menu closed.\n"
            "  Looking for the controller...")
        pad = wait_for_pad(find, say)
        watch.quiet = True
        say("\nStep 3 of 4: play the four macros (hands off the other buttons)")
        results = press_paddles(pad, say)
        if results:
            say("\n".join(report(results)))
            OUT.mkdir(parents=True, exist_ok=True)
            RESULT.write_text(json.dumps(results, indent=1))
            say(f"\nSaved to {RESULT.relative_to(ROOT)}.")
        else:
            say("  Nothing was measured.")
        watch.quiet = False
        say("\nStep 4 of 4: put a firmware back")
        put_back(watch, ask, say, start, wait)
    except KeyboardInterrupt:
        say("\nStopped." + ("" if results else " The test firmware may be on the controller: flash your own "
                                                  "updater or Back to stock to undo it."))
    finally:
        watch.stop = True
    return results


def on_controller(say=print):
    """Only the measurement, for a controller that already has the test firmware."""
    pad = find_xinput()
    if pad is None:
        raise SystemExit("No controller found. Connect it by USB cable in Xbox (XInput) mode and start again.")
    say("Macro timing test: the controller must have the test firmware (python tools\\macro_timing.py build).\n"
          "Keep its menu closed and your hands off the other buttons. Ctrl+C stops.\n")
    try:
        return press_paddles(pad, say)
    except KeyboardInterrupt:
        return {}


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


def logged(path, say=print, ask=input):
    """``say`` and ``ask`` that also write each line, question and answer to a file with the time,
    so the test can be followed from somewhere else."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")

    def note(text):
        with open(path, "a", encoding="utf-8") as log:
            log.write("".join(f"{time.strftime('%H:%M:%S')} {line}\n" for line in str(text).split("\n")))

    def say_too(text):
        say(text)
        note(text)

    def ask_too(prompt):
        note(f"{prompt}[waiting for an answer]")
        answer = ask(prompt)
        note(f"  [answered: {answer!r}]")
        return answer
    return say_too, ask_too, note


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "build":
        print(f"Wrote {build().relative_to(ROOT)}: stock, plus the four test macros.")
        return
    if what in ("", "back"):
        say, ask, note = logged(LOG)
        try:
            (back if what else guided)(ask=ask, say=say)
            note("[the test is over]")
        except BaseException as error:               # also in the log: a window that closes takes it away
            import traceback
            note(f"[stopped: {error!r}]\n{traceback.format_exc()}")
            raise
        return
    if what not in ("measure", "emulator"):
        raise SystemExit(__doc__)
    say = logged(LOG)[0] if what == "measure" else print
    results = on_emulator() if what == "emulator" else on_controller(say)
    if not results:
        say("Nothing was measured.")
        raise SystemExit(1)
    say("\n".join(report(results)))
    if what == "measure":
        OUT.mkdir(parents=True, exist_ok=True)
        RESULT.write_text(json.dumps(results, indent=1))
        say(f"\nSaved to {RESULT.relative_to(ROOT)}.")


if __name__ == "__main__":
    main()
