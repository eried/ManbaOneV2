"""Record a macro on the controller while the PC logs what it gets, replay it, and compare the two,
for one firmware after the other.

    python tools\\macro_record_test.py             # the whole test, step by step
    python tools\\macro_record_test.py build       # only write the updaters to updater\\test_kit
    python tools\\macro_record_test.py report      # compare again from the logs of the last run

The firmwares:

    1  Stock                                    nothing reaches the PC while the menu is open
    2  Macro pass-through                       the PC gets what you press while you record
    3  Macro pass-through + Record as played    the PC gets it as the macro will replay it

For each one the test opens the updater when you press Enter, waits until it is closed and finds
the controller again. Then you record a macro on the controller's screen, press Enter, press the
paddle, press Enter. It says whether the replay has the same steps in the same order as what the PC
got while you recorded, how the step lengths differ, and whether sticks and triggers were sent at
the level the macro replays. The last step puts a firmware back. You click through the updaters
yourself. Logs and reports go to updater\\test_kit\\macro_record_test (pad_logger.py reads the logs).
"""

import contextlib
import datetime
import io
import json
import math
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "emulator")]

import macro_timing as guide  # noqa: E402
import manba_modder  # noqa: E402
import pad_logger  # noqa: E402

FIRMWARES = [
    ("stock", "Stock", {}),
    ("passthrough", "Macro pass-through", {"macro_passthrough": True}),
    ("as_played", "Macro pass-through + Record as played", {"macro_passthrough": True, "macro_exact": True}),
]
OUT = ROOT / "updater" / "test_kit" / "macro_record_test"
LOG = OUT / "log.txt"                            # what the whole test said and was answered
OFF = 0.08                                       # a level this far from the replay's counts as different
GRID = [round(0.05 * n, 2) for n in range(1, 19)]   # thresholds tried: 5% to 90%


def updater(key):
    return OUT.parent / f"ManbaOne_V2.21_record_test_{key}.exe"


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    for key, _, settings in FIRMWARES:
        exe, _ = manba_modder.build(manba_modder.STOCK_UPDATER, settings)
        updater(key).write_bytes(exe)
        assert manba_modder.changed(manba_modder.read_updater(updater(key))) == settings
    return [updater(key) for key, _, _ in FIRMWARES]


# ----------------------------------------------------------------------------- logging

class Recorder:
    """Logs every change the controller sends, in pad_logger's format. ``mark()`` notes a moment."""

    def __init__(self, path, note="", on_step=None, on_state=None, stick_step=0.01):
        self.lock, self.marks, self.last, self.key = threading.Lock(), 0, None, None
        self.on_step, self.stick_step, self.t, self.done, self.thread = on_step, stick_step, 0.0, False, None
        self.on_state = on_state
        self.opts = options()
        self.file = open(path, "w", encoding="utf-8", newline="\n")
        self.write({"type": "header", "tool": "pad_logger", "version": 1, "backend": "XInputPad",
                    "device": "macro_record_test", "rate": 1000, "note": note,
                    "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds")})

    def write(self, rec):
        with self.lock:
            self.file.write(json.dumps(rec, separators=(",", ":")) + "\n")

    def feed(self, t, state):
        """What the controller says at ``t`` seconds: written when it differs from the last."""
        self.t = t
        state = state or {"lost": True}
        last = self.last
        if (last is None or state.get("lost") != last.get("lost") or state.get("b") != last.get("b")
                or any(abs(state.get(a, 0) - last.get(a, 0)) >= self.stick_step for a in pad_logger.AXES)):
            self.write({"t": round(t, 6), **state})
            self.last = state
            key = pad_logger.step_key(state, self.opts)
            if key != self.key and self.on_step and (key or self.key is not None):
                self.on_step(t, key)
            self.key = key
        if self.on_state:
            self.on_state(t, state)

    def start(self, pad):
        def run():
            begin = time.perf_counter()
            while not self.done:
                self.feed(time.perf_counter() - begin, pad.read())
                time.sleep(0.0005)
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def mark(self):
        self.marks += 1
        self.write({"type": "mark", "t": round(self.t, 6), "n": self.marks})
        return self.marks

    def stop(self):
        self.done = True
        if self.thread:
            self.thread.join()
        self.write({"type": "end", "t": round(self.t, 6), "marks": self.marks})
        self.file.close()


# ----------------------------------------------------------------------------- comparing

def options(deadzone=0.5, trigger=0.5):
    return SimpleNamespace(deadzone=deadzone, trigger=trigger, min_ms=4.0, ignore=[], gap=2.0)


def steps_of(take, opts):
    return pad_logger.trim(pad_logger.segments(take.states, *take.window, opts))


COARSE = [(d, g) for d in (0.2, 0.35, 0.5, 0.65, 0.8) for g in (0.1, 0.3, 0.5, 0.7)]
TICK = 0.005                                     # the replay is compared every 5 ms


def keys_at(steps, times):
    """What is held at each of ``times`` (rising), from steps that follow each other."""
    out, i = [], 0
    for t in times:
        while i < len(steps) and steps[i].end <= t:
            i += 1
        out.append(steps[i].key if i < len(steps) and steps[i].start <= t else ())
    return out


def agree(got, want):
    """How much of the time that either side holds something both hold the same, 0..1. Pauses do
    not count: silence fits silence anywhere."""
    held = sum(1 for x, y in zip(got, want) if x or y)
    return sum(1 for x, y in zip(got, want) if x and x == y) / held if held else 0.0


def fit(whole, replay):
    """Where the replay fits what the PC got while recording: (shift, share). ``whole``: every
    step of the recording take, pauses included. ``shift`` seconds added to a time of the replay
    give the time in the recording; ``share`` is ``agree`` over the replay's time."""
    if not replay or not whole:
        return 0.0, 0.0
    b0, span = replay[0].start, replay[-1].end - replay[0].start
    times = [b0 + n * TICK for n in range(max(1, int(span / TICK)))]
    want = keys_at(replay, times)

    def share(shift):
        return agree(keys_at(whole, [x + shift for x in times]), want)
    starts = [s.start - b0 for s in whole if s.key == replay[0].key] or [s.start - b0 for s in whole if s.key]
    if not starts:
        return 0.0, 0.0
    best = max(starts, key=share)
    best = max((best + n * TICK for n in range(-12, 13)), key=share)      # and 60 ms to either side
    return best, share(best)


def levels(states, t0, t1):
    """How far the triggers were pressed and the sticks tilted between t0 and t1, 0..1, averaged
    over the time."""
    total = dict.fromkeys(("LT", "RT", "L", "R"), 0.0)
    now, at = {}, t0
    for t, rec in list(states) + [(t1, None)]:
        if t > t0 and at < t1:
            span = min(t, t1) - at
            total["LT"] += now.get("lt", 0) * span
            total["RT"] += now.get("rt", 0) * span
            total["L"] += min(1.0, math.hypot(now.get("lx", 0), now.get("ly", 0))) * span
            total["R"] += min(1.0, math.hypot(now.get("rx", 0), now.get("ry", 0))) * span
            at = min(t, t1)
        if rec is not None and not rec.get("lost"):
            now = rec
    return {k: v / (t1 - t0) if t1 > t0 else 0.0 for k, v in total.items()}


def held_levels(step):
    """The triggers and sticks a step holds: the names ``levels`` uses."""
    return [k for k in ("LT", "RT") if k in step.key] + [s for s in "LR" if any(x.startswith(s + ":") for x in step.key)]


def spread(values):
    """A threshold range as text, or None when every value tried fits (the take does not tell)."""
    if len(values) == len(GRID):
        return None
    lo, hi = min(values), max(values)
    return f"about {lo:.0%}" if lo == hi else f"between {lo:.0%} and {hi:.0%}"


def compare(log):
    """Compare what the PC got while recording (the log up to mark 1) with the replay (mark 1 to
    mark 2), lined up by time: the replay is slid along the recording to where both hold the same
    for the longest. A dict of numbers, and the lines of the report."""
    a, b = pad_logger.Take(f"{log}@:m1", options()), pad_logger.Take(f"{log}@m1:m2", options())
    b.steps = steps_of(b, options())
    every = lambda opts: pad_logger.segments(a.states, *a.window, opts)
    out = {"recorded": 0, "replayed": len(b.steps), "fits": 0.0}
    lines = [f"  The replay has {len(b.steps)} steps, {b.steps[-1].end - b.steps[0].start:.2f} s."
             if b.steps else "  The replay sent nothing: no macro played."]
    if not any(s.key for s in every(options(0.2, 0.1))):
        lines.insert(0, "  While you recorded, the PC got nothing." + ("" if not b.steps else
                        " (Stock does that: nothing is sent while the menu is open.)"))
    if not b.steps or not any(s.key for s in every(options(0.2, 0.1))):
        if b.steps:
            lines += ["", "  The replay:"] + [f"    {s.start - b.origin:8.3f} s  {s.length * 1000:7.1f} ms  "
                                             f"{pad_logger.describe(s.key)}" for s in b.steps]
        return out, lines
    # where the replay fits, for a few thresholds; then every threshold at that place
    shift, share, pick = max((fit(every(options(*k)), b.steps) + (k,) for k in COARSE), key=lambda r: r[1])
    b0, b1 = b.steps[0].start, b.steps[-1].end
    times = [b0 + n * TICK for n in range(max(1, int((b1 - b0) / TICK)))]
    want = keys_at(b.steps, times)
    shares = {(d, g): agree(keys_at(every(options(d, g)), [x + shift for x in times]), want)
              for d in GRID for g in GRID}
    share = max(shares.values())
    fits = [k for k, v in shares.items() if v >= share - 0.005]
    pick = min(fits, key=lambda k: abs(k[0] - 0.5) + abs(k[1] - 0.5))
    opts = options(*pick)
    a.steps = pad_logger.trim([s for s in steps_of(a, opts) if s.end > b0 + shift - 0.03 and s.start < b1 + shift + 0.03])
    first, last = (a.steps[0].start, a.steps[-1].end) if a.steps else (b0 + shift, b1 + shift)
    out.update(recorded=len(a.steps), fits=share, from_s=first - a.window[0])
    lines.insert(0, f"  Lined up by time: the replay fits what the PC got from {out['from_s']:.1f} s to "
                    f"{last - a.window[0]:.1f} s of the recording. Of the time something is held there, "
                    f"both hold the same {share:.0%}.")
    if share < 0.7:
        lines.insert(1, "  That is a poor fit: no part of what the PC got while you recorded looks like this "
                        "replay. Did the paddle play the macro you just recorded?")
    if not a.steps:
        return out, lines
    summary, table, notes = pad_logger.analyze(a, b)
    out.update(same=summary["same_order"], matched=summary["matched"], only_recording=summary["missing_in_b"],
               only_replay=summary["extra_in_b"], speed=summary["speed"],
               longer_ms=summary["duration_error_ms"]["mean"] if summary["duration_error_ms"] else 0.0,
               worst_ms=summary["duration_error_ms"]["max"] if summary["duration_error_ms"] else 0.0)
    lines.append("  Steps: the same steps in the same order." if out["same"] else
                 f"  Steps: DIFFERENT. {out['matched']} match, {out['only_recording']} only while recording, "
                 f"{out['only_replay']} only in the replay.")
    lines.append(f"  Timing: a replayed step is {out['longer_ms']:+.1f} ms longer on average (the most: "
                 f"{out['worst_ms']:.1f} ms).")
    # the level each held trigger and stick was sent at, against the replay's
    differ = []
    for i, j in pad_logger.match_steps(a.steps, b.steps):
        if i is None or j is None:
            continue
        sa, sb = a.steps[i], b.steps[j]
        la, lb = levels(a.states, sa.start, sa.end), levels(b.states, sb.start, sb.end)
        for name in held_levels(sa):
            if abs(la[name] - lb[name]) > OFF:
                differ.append((i + 1, name, la[name], lb[name]))
    out["levels_differ"] = len({n for n, *_ in differ})
    names = {"LT": "LT", "RT": "RT", "L": "left stick", "R": "right stick"}
    if differ:
        lines.append(f"  Levels: {out['levels_differ']} step(s) were sent at another level than the macro replays:")
        lines += [f"    step {n}: {names[name]} {x:.0%} while recording, {y:.0%} replayed" for n, name, x, y in differ[:12]]
        if len(differ) > 12:
            lines.append(f"    and {len(differ) - 12} more.")
    else:
        lines.append("  Levels: sticks and triggers were sent at the level the macro replays.")
    stick, trigger = spread({d for d, _ in fits}), spread({g for _, g in fits})
    if stick or trigger:
        lines.append("  The screen counts " + " and ".join(
            p for p in (stick and f"a stick as tilted from {stick}", trigger and f"a trigger as pressed from {trigger}") if p)
            + " (the values at which the PC's view matches the replay best).")
    text = io.StringIO()
    with contextlib.redirect_stdout(text):
        pad_logger.print_report(summary, table, notes)
    lines += ["", "  A = what the PC got while you recorded (that part), B = the replay:"]
    lines += ["  " + line for line in text.getvalue().splitlines()]
    page = pad_logger.html_report(a, b, summary, table, notes, opts.trigger)
    Path(log).with_suffix(".html").write_text(page, encoding="utf-8")
    lines.append(f"  A timeline of both is in {Path(log).with_suffix('.html').name}.")
    return out, lines


def overview(results):
    """The firmwares side by side, as lines of text."""
    lines = ["", f"{'Firmware':<40}{'PC while recording':<22}{'replay':<11}{'same steps':<12}"
                 f"{'step length':<13}levels differ"]
    for key, title, _ in FIRMWARES:
        r = results.get(key)
        if r is None:
            continue
        got = f"{r['recorded']} steps, fits {r['fits']:.0%}" if r["recorded"] else "nothing"
        lines.append(f"{title:<40}{got:<22}{str(r['replayed']) + ' steps':<11}"
                     + (f"{'yes' if r['same'] else 'NO':<12}{format(r['longer_ms'], '+.1f') + ' ms':<13}"
                        f"{str(r['levels_differ']) + ' step(s)' if r['levels_differ'] else 'no'}"
                        if "same" in r else "-           -            -"))
    return lines


# ----------------------------------------------------------------------------- the guided test

def now_line(state):
    """What the PC gets right now, on one line: buttons, triggers and sticks in percent."""
    if not state or state.get("lost"):
        return "    PC gets: (the controller is not connected)"
    bar = lambda v: ("#" * round(v * 5)).ljust(5, ".")
    held = " ".join(state.get("b", ())) or "-"
    lt, rt = state.get("lt", 0), state.get("rt", 0)
    return (f"    PC gets: {held[:22]:<22} LT {bar(lt)} {lt:4.0%}  RT {bar(rt)} {rt:4.0%}"
            f"  L {state.get('lx', 0):+5.0%} {state.get('ly', 0):+5.0%}"
            f"  R {state.get('rx', 0):+5.0%} {state.get('ry', 0):+5.0%}")


def one(key, title, pad, ask, say, live=None):
    """Record and replay on the firmware that is on the controller now: the numbers of ``compare``.
    ``live``: also keep one line on the console with what the PC gets right now."""
    log = OUT / f"{key}.jsonl"
    live = sys.stdout.isatty() if live is None else live
    shown, drawn, width = [0], [0.0], 100

    def wipe():
        if live:
            print("\r" + " " * width + "\r", end="", flush=True)

    def tell(text):
        wipe()
        say(text)

    def on_step(t, step):
        if shown[0] < 400:                           # each change, so there is a list of what reached the PC
            shown[0] += 1
            tell(f"      {t:8.3f}  {pad_logger.describe(step)}")

    def on_state(t, state):
        if live and t - drawn[0] >= 0.05:
            drawn[0] = t
            print("\r" + now_line(state)[:width].ljust(width), end="", flush=True)
    rec = Recorder(log, note=title, on_step=on_step, on_state=on_state)
    rec.start(pad)
    try:
        tell("  Record a macro on the controller:\n"
             "    1. Open the controller's menu and start recording a macro on a back paddle.\n"
             "    2. Press buttons, the d-pad, tilt both sticks (halfway and fully), press both\n"
             "       triggers (halfway and fully). Ten to twenty presses, some of them together.\n"
             "    3. End the recording, save it and close the menu.\n"
             "  Below: every change the PC gets, and on the last line what it gets right now.\n"
             "  Press Enter here when the macro is saved and the menu is closed.")
        ask("")
        rec.mark()
        tell("  Now press that paddle once and wait until the macro has finished.\n"
             "  Press Enter here when it has finished.")
        ask("")
        rec.mark()
    finally:
        rec.stop()
        wipe()
    result, lines = compare(log)
    say("\n".join([f"\n  Result for {title}:"] + lines))
    page = log.with_suffix(".html")
    if live and result.get("recorded") and page.is_file():       # both takes on one timeline, in the browser
        import os
        os.startfile(page)
    return result


def guided(ask=input, say=print, start=manba_modder.start_updater, wait=manba_modder.wait_for, ids=None,
           find=guide.find_xinput):
    if ids is None:
        import usb_watch
        ids = usb_watch.present_ids
    say("Macro recording test\n\n"
        "For each firmware: flash it, record a macro on the controller while this PC logs what it\n"
        "gets, replay it with the paddle, compare. The last step puts a firmware back. You click\n"
        "through the updaters yourself.\n")
    for n, (_, title, _) in enumerate(FIRMWARES, 1):
        say(f"  {n}  {title}")
    while True:
        answer = ask("Which ones, in which order? (Enter = all three, or for example: 2 3) ").split()
        if all(a in ("1", "2", "3") for a in answer):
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


def report(say=print):
    results = {}
    for key, title, _ in FIRMWARES:
        if (OUT / f"{key}.jsonl").is_file():
            results[key], lines = compare(OUT / f"{key}.jsonl")
            say("\n".join([f"\nResult for {title}:"] + lines))
    say("\n".join(overview(results)) if results else "No logs yet: run the test first.")
    return results


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "build":
        for path in build():
            print(f"Wrote {path.relative_to(ROOT)}")
    elif what == "report":
        report()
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
