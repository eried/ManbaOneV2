"""Record a macro on the controller while the PC logs what it gets, replay it, and compare the two,
for one firmware after the other.

    python tools\\macro_record_test.py             # the whole test, step by step
    python tools\\macro_record_test.py build       # only write the updaters to updater\\test_kit
    python tools\\macro_record_test.py report      # compare again from the logs of the last run
    python tools\\macro_record_test.py turbo       # how fast a turbo button pulses: the main chip's clock

The firmwares:

    1  Stock                                    nothing reaches the PC while the menu is open
    2  Macro pass-through                       the PC gets what you press while you record
    3  Macro pass-through + Record as played    the PC gets it as the macro will replay it
    4  The same + Macro replay speed            every step replays 1.5 x as long + 25 ms: as recorded

For each one the test opens the updater when you press Enter, waits until it is closed and finds
the controller again. Then, one paddle at a time: you record a macro on the controller's screen,
press Enter, play it a few times, press Enter. Each play is found in the recording by what is held
and in which order, so it says whether the steps are the same, how fast the replay runs against
the recording, how the step lengths differ, how much the plays differ from each other and
whether sticks and triggers were sent at the level the macro replays. A page per firmware shows
each input recorded, replayed, and replayed stretched to the recorded length. The last step puts a firmware back. You click through the updaters yourself.
Logs and pages go to updater\\test_kit\\macro_record_test (pad_logger.py reads the logs).
"""

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "emulator")]

import macro_timing as guide  # noqa: E402
import manba_modder  # noqa: E402
import pad_logger  # noqa: E402
from macro_compare import (PADDLES, Recorder, compare, now_line, page, turbo_lines,  # noqa: E402,F401
                           turbo_rates)

FIRMWARES = [
    ("stock", "Stock", {}),
    ("passthrough", "Macro pass-through", {"macro_passthrough": True}),
    ("as_played", "Macro pass-through + Record as played", {"macro_passthrough": True, "macro_exact": True}),
    ("as_recorded", "Pass-through + Record as played + replay as recorded",
     {"macro_passthrough": True, "macro_exact": True, "macro_stretch": 5}),
]
OUT = ROOT / "updater" / "test_kit" / "macro_record_test"
LOG = OUT / "log.txt"                            # what the whole test said and was answered


def updater(key):
    return OUT.parent / f"ManbaOne_V2.21_record_test_{key}.exe"


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    for key, _, settings in FIRMWARES:
        exe, _ = manba_modder.build(manba_modder.STOCK_UPDATER, settings)
        updater(key).write_bytes(exe)
        assert manba_modder.changed(manba_modder.read_updater(updater(key))) == settings
    return [updater(key) for key, _, _ in FIRMWARES]


def overview(results):
    """The firmwares and their macros side by side, as lines of text."""
    lines = ["", f"{'Firmware':<40}{'':<5}{'recorded':<12}{'plays':<7}{'same inputs':<13}{'speed':<20}"
                 f"{'plays within':<14}levels differ"]
    for key, title, _ in FIRMWARES:
        for n, (paddle, r) in enumerate((results.get(key) or {}).items()):
            plays = r["plays"]
            line = f"{title if not n else '':<40}{paddle:<5}{(str(r['recorded']) + ' inputs') if r['recorded'] else 'nothing':<12}"
            if plays:
                speeds = [p["scale"] for p in plays]
                differ = max(p["levels_differ"] for p in plays)
                line += (f"{len(plays):<7}{'yes' if all(p['same'] for p in plays) else 'NO':<13}"
                         f"{format(sum(speeds) / len(speeds), '.0%') + ' of the time':<20}"
                         f"{format(r['spread_ms'], '.0f') + ' ms':<14}{str(differ) + ' time(s)' if differ else 'no'}")
            lines.append(line.rstrip())
    return lines


# ----------------------------------------------------------------------------- the guided test


SCRIPT = {"M1": "slow buttons: A, B, X, Y, each held 1 second, 1 second apart",
          "M2": "long holds: A held 3 seconds, wait 2 seconds, B held 3 seconds",
          "M3": "sticks: left stick right 1 s, up 1 s, halfway left 1 s; right stick down 1 s",
          "M4": "triggers: LT fully 1 s, RT fully 1 s, LT halfway 1 s, RT halfway 1 s, both 1 s"}
PLAYS = 3                                        # how many times a macro is asked to be played


def one(key, title, pad, ask, say, live=None):
    """On the firmware that is on the controller now: record a macro, play it several times, then
    the next paddle. The numbers of ``compare``. ``live``: also keep one line on the console with
    what the PC gets right now."""
    log = OUT / f"{key}_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"      # a new log each run: none is written over
    live = sys.stdout.isatty() if live is None else live
    shown, drawn, width = [0], [0.0], 100

    def wipe():
        if live:
            print("\r" + " " * width + "\r", end="", flush=True)

    def tell(text):
        wipe()
        say(text)

    def on_step(t, step):
        if shown[0] < 1500:                          # each change, so there is a list of what reached the PC
            shown[0] += 1
            tell(f"      {t:8.3f}  {pad_logger.describe(step)}")

    def on_state(t, state):
        if live and t - drawn[0] >= 0.05:
            drawn[0] = t
            print("\r" + now_line(state)[:width].ljust(width), end="", flush=True)
    rec = Recorder(log, note=title, on_step=on_step, on_state=on_state)
    rec.start(pad)
    try:
        tell("  One macro at a time: record it on the controller, then play it. Below you see every\n"
             "  change the PC gets, and on the last line what it gets right now.")
        for paddle in PADDLES:
            tell(f"\n  {paddle}: record a macro on {paddle} (menu, record, save, close the menu).\n"
                 f"  Easy to read: {SCRIPT[paddle]}. Count the seconds in your head; any macro works.\n"
                 f"  Press Enter here when it is saved and the menu is closed. (No more macros: type n, then Enter.)")
            if ask("").strip().lower() == "n":
                break
            rec.mark()
            tell(f"  Now press {paddle} {PLAYS} times. Each time wait until the macro has finished.\n"
                 f"  Press Enter here after the last one.")
            ask("")
            rec.mark()
    finally:
        rec.stop()
        wipe()
    return show(log, title, say, live)


def latest(key):
    """The newest log of a firmware, or None."""
    logs = sorted(OUT.glob(f"{key}_*.jsonl")) or sorted(OUT.glob(f"{key}.jsonl"))
    return logs[-1] if logs else None


def show(log, title, say, open_page=False):
    """Compare one log, say it and write its page."""
    results, lines, pictures = compare(log)
    say("\n".join([f"\n  Result for {title}:"] + lines))
    out = log.with_suffix(".html")
    out.write_text(page(title, results, lines, pictures), encoding="utf-8")
    say(f"  The pictures are in {out.name}.")
    if open_page and pictures:               # in the browser
        import os
        os.startfile(out)
    return results


def guided(ask=input, say=print, start=manba_modder.start_updater, wait=manba_modder.wait_for, ids=None,
           find=guide.find_xinput):
    if ids is None:
        import usb_watch
        ids = usb_watch.present_ids
    say("Macro recording test\n\n"
        "For each firmware: flash it, record macros on the controller while this PC logs what it\n"
        "gets, replay them with the paddles, compare. The last step puts a firmware back. You click\n"
        "through the updaters yourself.\n")
    for n, (_, title, _) in enumerate(FIRMWARES, 1):
        say(f"  {n}  {title}")
    while True:
        answer = ask("Which ones, in which order? (Enter = all of them, or for example: 3 4) ").split()
        if all(a.isdigit() and 1 <= int(a) <= len(FIRMWARES) for a in answer):
            break
    chosen = [FIRMWARES[int(a) - 1] for a in answer] or FIRMWARES
    build()
    watch = guide.Watch(ids, say)
    results = {}
    try:
        for n, (key, title, _) in enumerate(chosen, 1):
            say(f"\nFirmware {n} of {len(chosen)}: {title}")
            if ask("  Press Enter to flash it, or type s if it is on the controller already: ").strip().lower() != "s":
                guide.flash(updater(key), watch, ask, say, start, wait)
            say("  Leave the controller plugged in and keep its menu closed.\n  Looking for the controller...")
            pad = guide.wait_for_pad(find, say)
            watch.quiet = True
            results[key] = one(key, title, pad, ask, say)
            watch.quiet = False
            (OUT / "results.json").write_text(json.dumps(results, indent=1))
        say("\n".join(overview(results)))
        say(f"\nLogs and reports are in {OUT.relative_to(ROOT) if OUT.is_relative_to(ROOT) else OUT}.\n\nLast step: put a firmware back")
        guide.put_back(watch, ask, say, start, wait)
    except KeyboardInterrupt:
        say("\nStopped. A test firmware may be on the controller: flash your own updater or Back to stock "
            "(python tools\\macro_timing.py back).")
    finally:
        watch.stop = True
    return results


def turbo(ask=input, say=print, find=guide.find_xinput):
    """Log while a turbo button is held and say how fast it pulses."""
    pad = find()
    if pad is None:
        raise SystemExit("No controller found. Connect it by USB cable in Xbox (XInput) mode and start again.")
    OUT.mkdir(parents=True, exist_ok=True)
    log = OUT / f"turbo_{time.strftime('%Y%m%d_%H%M%S')}.jsonl"
    rec = Recorder(log, note="turbo")
    rec.start(pad)
    try:
        say("Turbo check\n\n"
            "  1. On the controller set turbo on a button (the stock speed if you can), and close the menu.\n"
            "  2. Hold that button for five seconds.\n"
            "  Press Enter here when done.")
        ask("")
    finally:
        rec.stop()
    _, states, _, _ = pad_logger.load_log(log)
    say("\n".join(turbo_lines(turbo_rates(states) if len(states) > 1 else {})))


def report(say=print):
    results = {key: show(latest(key), title, say) for key, title, _ in FIRMWARES if latest(key)}
    say("\n".join(overview(results)) if results else "No logs yet: run the test first.")
    return results


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "build":
        for path in build():
            print(f"Wrote {path.relative_to(ROOT)}")
    elif what == "report":
        report()
    elif what == "turbo":
        turbo()
    elif what == "":
        OUT.mkdir(parents=True, exist_ok=True)
        say, ask, note = guide.logged(LOG)
        try:
            guided(ask=ask, say=say)
            note("[the test is over]")
        except BaseException as error:               # also in the log: a window that closes takes it away
            import traceback
            note(f"[stopped: {error!r}]\n{traceback.format_exc()}")
            raise
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
