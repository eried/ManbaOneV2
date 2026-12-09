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

import datetime
import difflib
import html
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
    ("as_recorded", "Pass-through + Record as played + replay as recorded",
     {"macro_passthrough": True, "macro_exact": True, "macro_stretch": 5}),
]
OUT = ROOT / "updater" / "test_kit" / "macro_record_test"
LOG = OUT / "log.txt"                            # what the whole test said and was answered
OFF = 0.08                                       # a level this far from the replay's counts as different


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
        self.file = open(path, "w", encoding="utf-8", newline="\n", buffering=1)    # each line is on disk at once
        self.write({"type": "header", "tool": "pad_logger", "version": 1, "backend": "XInputPad",
                    "device": "macro_record_test", "rate": 1000, "note": note, "layout": "pairs",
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

PADDLES = ("M1", "M2", "M3", "M4")
COARSE = [(d, g) for d in (0.5, 0.35, 0.65, 0.2, 0.8) for g in (0.5, 0.3, 0.7, 0.1)]   # the usual first
BLUE, ORANGE = "#257de0", "#f47230"


def options(deadzone=0.5, trigger=0.5):
    return SimpleNamespace(deadzone=deadzone, trigger=trigger, min_ms=4.0, ignore=[], gap=2.0)


def steps_of(take, opts):
    return pad_logger.trim(pad_logger.segments(take.states, *take.window, opts))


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


def find_run(whole, replay):
    """The steps of the recording that ``replay`` plays (once or several times over), found by
    what is held and in which order. Pauses and lengths do not count, so a replay at another
    speed is found too, and menu presses around the macro fall outside:
    ((first, end) into ``whole``, inputs that agree), or None. Of two parts that fit equally the
    later one wins: a macro recorded again replaces the earlier one."""
    ka = [(n, s.key) for n, s in enumerate(whole) if s.key]
    want = [s.key for s in replay if s.key]
    best = None
    for i in range(len(ka)):
        have = [k for _, k in ka[i:i + len(want) + max(4, len(want) // 2)]]
        blocks = [b for b in difflib.SequenceMatcher(None, have, want, autojunk=False).get_matching_blocks() if b.size]
        if not blocks or blocks[0].a:                # a run starts at an input of the replay
            continue
        same = sum(b.size for b in blocks)
        end_a, end_b = blocks[-1].a + blocks[-1].size, blocks[-1].b + blocks[-1].size
        score = same - 0.5 * (end_a - same) - 0.5 * (end_b - blocks[0].b - same)
        if best is None or (score, i) > best[:2]:
            best = (score, i, i + end_a, same)
    if best is None:
        return None
    _, a0, a1, same = best
    return (ka[a0][0], ka[a1 - 1][0] + 1), same


def split_plays(replay):
    """The plays in ``replay``, told apart by themselves: the main chip plays a macro the same
    every time, so plays are runs of steps with the same inputs and the same lengths. A list of
    (first, end) into ``replay``; [] when nothing repeats (one play, or a macro of one or two
    steps). Presses by hand and the waits between the plays fall outside."""
    alike = lambda x, y: x.key == y.key and abs(x.length - y.length) <= max(0.025, 0.03 * x.length)
    best, cover = [], 0
    for n0 in range(len(replay)):
        if not replay[n0].key or n0 < cover:         # inside a play already found
            continue
        starts, length, m = [n0], None, n0 + 1
        while m < len(replay):
            run = 0
            while replay[m].key and m + run < len(replay) and n0 + run < m and alike(replay[n0 + run], replay[m + run]):
                run += 1
            if run >= 3:
                starts.append(m)
                length = run if length is None else min(length, run)
                m += run
            else:
                m += 1
        if length and len(starts) * length > sum(b - a for a, b in best):
            best = [(s, s + length) for s in starts]
            cover = best[0][1]
    return best


def find_plays(run, replay):
    """Every play of ``run`` (steps of the recording) in ``replay``: a list of (first, end) into
    ``replay``. A play has most of the run's inputs in their order; presses by hand between the
    plays fall outside."""
    macro = [s.key for s in run if s.key]
    kb = [(n, s.key) for n, s in enumerate(replay) if s.key]
    plays, j = [], 0
    while j < len(kb):
        have = [k for _, k in kb[j:j + len(macro) + max(2, len(macro) // 3)]]
        blocks = [b for b in difflib.SequenceMatcher(None, macro, have, autojunk=False).get_matching_blocks() if b.size]
        same = sum(b.size for b in blocks)
        if blocks and blocks[0].b == 0 and same >= max(1, 0.6 * len(macro)):
            end = j + blocks[-1].b + blocks[-1].size
            plays.append((kb[j][0], kb[end - 1][0] + 1))
            j = end
        else:
            j += 1
    return plays


def line_fit(pairs):
    """(k, c) of y = k x + c through (x, y) pairs, by least squares; (1, 0) with too few."""
    if len({x for x, _ in pairs}) < 2:
        return 1.0, 0.0
    mx, my = sum(x for x, _ in pairs) / len(pairs), sum(y for _, y in pairs) / len(pairs)
    k = sum((x - mx) * (y - my) for x, y in pairs) / sum((x - mx) ** 2 for x, _ in pairs)
    return k, my - k * mx


def one_play(a, replay_take, ra, rb):
    """One play ``rb`` against the recorded steps ``ra``: (numbers, lines of detail)."""
    span_a, span_b = ra[-1].end - ra[0].start, rb[-1].end - rb[0].start
    rows = pad_logger.match_steps(ra, rb)
    pairs = [(ra[i], rb[j]) for i, j in rows if i is not None and j is not None]
    only_a = [ra[i] for i, j in rows if j is None and ra[i].key]
    only_b = [rb[j] for i, j in rows if i is None and rb[j].key]
    scale = span_b / span_a if span_a else 1.0
    k, c = line_fit([(sa.length * 1000, sb.length * 1000) for sa, sb in pairs])
    off = sorted(abs(sb.length - sa.length * scale) * 1000 for sa, sb in pairs)
    differ = []
    for sa, sb in pairs:
        la, lb = levels(a.states, sa.start, sa.end), levels(replay_take.states, sb.start, sb.end)
        differ += [(pad_logger.describe(sa.key), name, la[name], lb[name]) for name in held_levels(sa)
                   if abs(la[name] - lb[name]) > OFF]
    out = dict(replayed=sum(1 for s in rb if s.key), same=not only_a and not only_b, only_recording=len(only_a),
               only_replay=len(only_b), scale=scale, k=k, c_ms=c, off_ms=off[len(off) // 2] if off else 0.0,
               worst_ms=off[-1] if off else 0.0, replayed_s=span_b, levels_differ=len(differ))
    said = lambda steps: ", ".join(f"{pad_logger.describe(s.key)} ({s.length * 1000:.0f} ms)" for s in steps[:8])
    lines = []
    if only_a:
        lines.append(f"      Only while recording: {said(only_a)}.")
    if only_b:
        lines.append(f"      Only in the replay: {said(only_b)}.")
    lines.append(f"      Step lengths: replayed = {k:.2f} x recorded {c:+.0f} ms.")
    names = {"LT": "LT", "RT": "RT", "L": "left stick", "R": "right stick"}
    if differ:
        lines.append(f"      Levels: {len(differ)} time(s) the PC got another level than the macro replays:")
        lines += [f"        {step}: {names[name]} {x:.0%} while recording, {y:.0%} replayed" for step, name, x, y in differ[:8]]
        if len(differ) > 8:
            lines.append(f"        and {len(differ) - 8} more.")
    else:
        lines.append("      Levels: sticks and triggers were sent at the level the macro replays.")
    lines.append("         recorded   replayed   ratio   input")
    for i, j in rows:
        sa, sb = (ra[i] if i is not None else None), (rb[j] if j is not None else None)
        lines.append(f"        {f'{sa.length * 1000:7.0f} ms' if sa else '         -'} "
                     f"{f'{sb.length * 1000:7.0f} ms' if sb else '         -'}  "
                     f"{f'{sb.length / sa.length:5.2f}' if sa and sb and sa.length else '     -'}   "
                     f"{pad_logger.describe((sa or sb).key)}")
    return out, lines


def one_macro(a, replay_take):
    """The plays of one macro against its recording: (numbers, lines, picture data or None).
    ``a`` is the take of the recording, ``replay_take`` the take with the plays."""
    replay = steps_of(replay_take, options())
    out = {"recorded": 0, "plays": []}
    if not replay:
        return out, ["    Nothing was replayed: no macro played."], None
    listing = [f"      {s.length * 1000:7.1f} ms  {pad_logger.describe(s.key)}" for s in replay]
    whole_for = lambda opts: pad_logger.segments(a.states, *a.window, opts)
    if not any(s.key for s in whole_for(options(0.2, 0.1))):
        return out, ["    While you recorded, the PC got nothing (stock does that). What was replayed:"] + listing, None
    plays = split_plays(replay)                      # by themselves, when they repeat
    sample = replay[slice(*plays[0])] if plays else replay
    found = [(find_run(whole_for(options(*k)), sample), k) for k in COARSE]
    most = max((f[1] if f else 0) for f, _ in found)
    fits = [k for f, k in found if f and f[1] == most]
    whole = whole_for(options(*fits[0])) if most else []      # COARSE has the usual thresholds first
    ra = whole[slice(*find_run(whole, sample)[0])] if most else []
    plays = (plays or find_plays(ra, replay)) if ra else []
    if not plays:
        return out, ["    Nothing the PC got while you recorded looks like what was replayed. Did this paddle "
                     "play the macro you just recorded? What was replayed:"] + listing, None
    span_a = ra[-1].end - ra[0].start
    out.update(recorded=sum(1 for s in ra if s.key), recorded_s=span_a, from_s=ra[0].start - a.window[0])
    lines = [f"    Recorded: {out['recorded']} inputs in {span_a:.2f} s (from {out['from_s']:.1f} s of this recording)."]
    detail = []
    for n, (b0, b1) in enumerate(plays, 1):
        numbers, text = one_play(a, replay_take, ra, replay[b0:b1])
        out["plays"].append(numbers)
        speed = ("the same speed" if abs(numbers["scale"] - 1) < 0.03 else
                 f"{1 / numbers['scale']:.2f} x faster" if numbers["scale"] < 1 else f"{numbers['scale']:.2f} x slower")
        lines.append(f"    Play {n}: {b1 - b0} steps, {numbers['replayed_s']:.3f} s, {numbers['scale']:.0%} of the recorded "
                     f"time ({speed}). "
                     + ("The same inputs in the same order" if numbers["same"] else
                        f"DIFFERENT inputs ({numbers['only_recording']} only recorded, {numbers['only_replay']} only replayed)")
                     + f"; allowing for the speed a step is off by {numbers['off_ms']:.0f} ms (median), "
                       f"{numbers['worst_ms']:.0f} ms at most.")
        detail = detail or text
    spans = [p["replayed_s"] for p in out["plays"]]
    out["spread_ms"] = (max(spans) - min(spans)) * 1000
    if len(plays) > 1:
        lines.append(f"    The {len(plays)} plays are within {out['spread_ms']:.0f} ms of each other in length.")
    left = sum(1 for n, s in enumerate(replay) if s.key and not any(b0 <= n < b1 for b0, b1 in plays))
    if left:
        lines.append(f"    {left} input(s) between the plays are not in the recording and were left out (pressed by hand?).")
    if len(fits) < len(COARSE):
        sticks, triggers = sorted({d for d, _ in fits}), sorted({g for _, g in fits})
        lines.append("    The PC's view fits the replay best when "
                     + " and ".join(p for p in (
                         len(sticks) < 5 and f"a stick counts as tilted from {sticks[0]:.0%} to {sticks[-1]:.0%}",
                         len(triggers) < 4 and f"a trigger as pressed from {triggers[0]:.0%} to {triggers[-1]:.0%}") if p)
                     + ": about where the screen draws the line.")
    lines += ["    Play 1, step by step:"] + detail
    b0, b1 = plays[0]
    return out, lines, (ra, replay[b0:b1], out["plays"][0]["scale"])


def compare(log):
    """Compare each macro's recording with its plays. A log in pairs has a mark after each
    recording and a mark after its plays; an older log has one recording up to mark 1 and one
    play between each two marks after it. Numbers per paddle, the lines of the report, and the
    pictures."""
    header, _, marks, _ = pad_logger.load_log(log)
    spans = []                                       # (recording, plays) as take specs
    if header.get("layout") == "pairs":
        for n in range(1, len(marks), 2):
            spans.append((f"{log}@{f'm{n - 1}' if n > 1 else ''}:m{n}", f"{log}@m{n}:m{n + 1}"))
    else:
        spans = [(f"{log}@:m1", f"{log}@m{n}:m{n + 1}") for n in range(1, len(marks))]
    results, lines, pictures = {}, [], {}
    for n, (recording, plays) in enumerate(spans):
        paddle = PADDLES[n] if n < len(PADDLES) else f"macro {n + 1}"
        results[paddle], text, picture = one_macro(pad_logger.Take(recording, options()), pad_logger.Take(plays, options()))
        lines += [f"  {paddle}:"] + text
        if picture:
            pictures[paddle] = picture
    return results, lines, pictures


def timeline(ra, rb, scale):
    """An SVG of one macro: per input the recording, the replay, and the replay stretched to the
    recording's length, on the recording's time axis."""
    lanes = []                                       # in the order they are first held
    for s in ra + rb:
        lanes += [label for label in s.key if label not in lanes]
    total = max(ra[-1].end - ra[0].start, rb[-1].end - rb[0].start, 0.001)
    left, width, row, top = 110, 1000, 34, 22
    x = lambda t: left + t / total * (width - left - 16)
    height = top + row * len(lanes) + 30
    tick = next((s for s in (0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 60) if total / s <= 12), 120)
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Each input over time: recorded, '
             f'replayed, and replayed stretched to the recorded length">']
    t = 0.0
    while t <= total + 1e-9:
        parts.append(f'<line class="grid" x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top - 6}" y2="{height - 24}"/>'
                     f'<text class="tick" x="{x(t):.1f}" y="{height - 8}" text-anchor="middle">{t:g} s</text>')
        t += tick
    for n, label in enumerate(lanes):
        y = top + n * row
        parts.append(f'<text x="{left - 8}" y="{y + row / 2 + 2:.1f}" text-anchor="end">{html.escape(label)}</text>')
        for kind, steps, dy, stretch in (("rec", ra, 2, 1.0), ("rep", rb, 12, 1.0), ("fit", rb, 22, 1 / scale)):
            origin = steps[0].start
            for s in steps:
                if label in s.key:
                    a0, a1 = (s.start - origin) * stretch, (s.end - origin) * stretch
                    tip = f"{label}: {s.length * 1000:.0f} ms"
                    parts.append(f'<rect class="{kind}" x="{x(a0):.1f}" y="{y + dy}" width="{max(x(a1) - x(a0), 1.5):.1f}" '
                                 f'height="8" rx="2"><title>{html.escape(tip)}</title></rect>')
    return "".join(parts) + "</svg>"


def page(title, results, lines, pictures):
    """The report of one firmware as an HTML page."""
    body = []
    for paddle in results:
        text = []
        for line in lines[lines.index(f"  {paddle}:") + 1:]:
            if not line.startswith("    "):
                break
            text.append(line[4:])
        body.append(f"<h2>{paddle}</h2>" + (timeline(*pictures[paddle]) if paddle in pictures else "")
                    + f"<pre>{html.escape(chr(10).join(text))}</pre>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Macro recording test: {html.escape(title)}</title>
<style>
:root{{color-scheme:light dark;--bg:#fff;--fg:#1d1d1d;--muted:#666;--rule:#e3e3e3}}
@media (prefers-color-scheme:dark){{:root{{--bg:#191919;--fg:#efefef;--muted:#9c9c9c;--rule:#333}}}}
body{{background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,sans-serif;max-width:1040px;margin:24px auto;padding:0 16px}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 4px}} .muted{{color:var(--muted)}}
.legend span{{display:inline-flex;align-items:center;gap:6px;margin-right:18px}}
.legend i{{width:16px;height:8px;border-radius:2px;display:inline-block}}
svg{{width:100%;height:auto;margin:8px 0}} svg text{{fill:currentColor;font-size:12px}}
.grid{{stroke:var(--rule)}} .tick{{fill:var(--muted)!important}}
rect.rec{{fill:{BLUE}}} rect.rep{{fill:{ORANGE}}} rect.fit{{fill:{ORANGE};fill-opacity:.3;stroke:{ORANGE};stroke-width:1}}
pre{{font:12px/1.45 ui-monospace,Consolas,monospace;overflow-x:auto;border-top:1px solid var(--rule);padding-top:8px}}
</style></head><body>
<h1>Macro recording test: {html.escape(title)}</h1>
<p class="muted">What the PC got while the macro was recorded on the controller, against what the paddle replays.
Times start at the first input of each.</p>
<p class="legend"><span><i style="background:{BLUE}"></i>recorded (what the PC got)</span>
<span><i style="background:{ORANGE}"></i>replayed</span>
<span><i style="background:{ORANGE};opacity:.35;outline:1px solid {ORANGE}"></i>replayed, stretched to the recorded length</span></p>
{"".join(body)}
</body></html>
"""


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


def turbo_rates(states, opts=None):
    """The pulsing inputs in a log: {input: (presses, ms from one press to the next, median)}.
    Only inputs pressed at least ten times at a steady pace count."""
    steps = pad_logger.segments(states, states[0][0], states[-1][0], opts or options())
    starts = {}
    held = set()
    for s in steps:
        for label in set(s.key) - held:
            starts.setdefault(label, []).append(s.start)
        held = set(s.key)
    out = {}
    for label, times in starts.items():
        gaps = sorted(b - a for a, b in zip(times, times[1:]))
        if len(gaps) >= 9:
            mid = gaps[len(gaps) // 2]
            if sum(1 for g in gaps if abs(g - mid) <= 0.15 * mid) >= 0.8 * len(gaps):
                out[label] = (len(times), mid * 1000)
    return out


def turbo_lines(rates):
    """What the turbo pace says about the main chip's clock. In the firmware a turbo cycle lasts
    10 x speed ticks (firmware/MAP.md 1.6) and the stock speed is 8: one press every 80 ms if a
    tick is 1 ms as assumed, every 53.3 ms if a tick is 0.67 ms."""
    lines = []
    for label, (presses, period) in rates.items():
        lines.append(f"  {label}: {presses} presses, one every {period:.1f} ms ({1000 / period:.1f} a second).")
        if abs(period - 80) <= 4:
            lines.append("    At the stock turbo speed that is a tick of 1 ms: the main chip's clock is as assumed, "
                         "so it is the recorded step lengths that are short.")
        elif abs(period - 160 / 3) <= 3:
            lines.append("    At the stock turbo speed that is a tick of 0.67 ms: the main chip's clock runs 1.5 x "
                         "faster than assumed, and so does everything it times.")
        else:
            lines.append(f"    The stock turbo speed gives 80 ms with a tick of 1 ms and 53.3 ms with a tick of 0.67 ms. "
                         f"This is neither, so another speed is set: speed {period / 10:.1f} with a tick of 1 ms, or "
                         f"{period * 0.15:.1f} with 0.67 ms (a speed is a whole number).")
    return lines or ["  No input pulsed steadily. Set turbo on a button in the controller's menu, close the menu "
                     "and hold that button."]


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
