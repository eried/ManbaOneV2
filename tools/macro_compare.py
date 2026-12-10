"""Log what a controller sends and compare a macro's recording with its plays.

What the PC gets while a macro is recorded on the controller (with Macro pass-through) against
what the back button then replays: each play is found in the recording by what is held and in
which order, so menu presses stay out and a replay at another speed is found too. Used by
macro_record_test.py and by the tool's "Macro timing test" window. Needs only pad_logger.

A log is pad_logger's, in pairs: a mark after each recording and a mark after its plays.

The tool's window works in sets instead: each set is one capture (presses by hand, what was
pressed while a macro was recorded, or a replay) noted in the log as a "set" line, and
``compare_sets`` lines every set up against the baseline set, step by step: how long each input
and each pause lasts in every set, when each input starts, the speed.
"""

import datetime
import difflib
import html
import json
import math
import threading
import time
from types import SimpleNamespace

import pad_logger

OFF = 0.08                                       # a level this far from the replay's counts as different
class Recorder:
    """Logs every change the controller sends, in pad_logger's format. ``mark()`` notes a moment."""

    def __init__(self, path, note="", on_step=None, on_state=None, stick_step=0.01, layout="pairs"):
        self.lock, self.marks, self.last, self.key = threading.Lock(), 0, None, None
        self.on_step, self.stick_step, self.t, self.done, self.thread = on_step, stick_step, 0.0, False, None
        self.on_state = on_state
        self.opts = options()
        # sets: an input is a change at loose thresholds, so a stick at rest that trembles is none
        self.loose_opts, self.loose, self.moved, self.armed, self.open = options(0.2, 0.1), None, 0.0, False, None
        self.file = open(path, "w", encoding="utf-8", newline="\n", buffering=1)    # each line is on disk at once
        self.write({"type": "header", "tool": "pad_logger", "version": 1, "backend": "XInputPad",
                    "device": "macro_record_test", "rate": 1000, "note": note, "layout": layout,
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
            loose = pad_logger.step_key(state, self.loose_opts)
            if loose != self.loose:
                if self.loose is not None:
                    self.moved = t
                    if self.armed:                   # the set starts with this input
                        self.armed, self.open = False, round(t, 6)
                self.loose = loose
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

    def arm(self, on=True):
        """The next input starts a set (``open`` is then its start)."""
        self.armed = on

    def close_set(self, name):
        """End the set being recorded: {"name", "from", "to"}, also noted in the log."""
        rec = {"type": "set", "name": name, "from": self.open, "to": round(self.t, 6)}
        self.open = None
        self.write(rec)
        return rec

    def note(self, kind, start):
        """Note about the set that starts at ``start``: "drop" (leave it out) or "reference" (it is
        the baseline the others are compared with)."""
        self.write({"type": kind, "from": start})

    def stop(self):
        self.done = True
        if self.thread:
            self.thread.join()
        self.write({"type": "end", "t": round(self.t, 6), "marks": self.marks})
        self.file.close()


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


def play_numbers(a, replay_take, ra, rb):
    """One play ``rb`` against the recorded steps ``ra``: the numbers, the matched rows (indexes
    into each, None where a step has no partner), the steps only in one, and the levels that
    differ as (input, which, level recorded, level replayed)."""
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
    return out, rows, only_a, only_b, differ


LEVEL_NAMES = {"LT": "LT", "RT": "RT", "L": "left stick", "R": "right stick"}


def one_play(a, replay_take, ra, rb):
    """One play ``rb`` against the recorded steps ``ra``: (numbers, lines of detail)."""
    out, rows, only_a, only_b, differ = play_numbers(a, replay_take, ra, rb)
    k, c = out["k"], out["c_ms"]
    names = LEVEL_NAMES
    said = lambda steps: ", ".join(f"{pad_logger.describe(s.key)} ({s.length * 1000:.0f} ms)" for s in steps[:8])
    lines = []
    if only_a:
        lines.append(f"      Only while recording: {said(only_a)}.")
    if only_b:
        lines.append(f"      Only in the replay: {said(only_b)}.")
    lines.append(f"      Step lengths: replayed = {k:.2f} x recorded {c:+.0f} ms.")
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


def locate(a, replay):
    """Where take ``a`` holds what the steps ``replay`` play: (those steps of ``a``, the plays as
    (first, end) into ``replay``, the stick and trigger thresholds at which ``a`` fits best).
    No steps and no plays when nothing fits."""
    whole_for = lambda opts: pad_logger.segments(a.states, *a.window, opts)
    plays = split_plays(replay)                      # by themselves, when they repeat
    sample = replay[slice(*plays[0])] if plays else replay
    found = [(find_run(whole_for(options(*k)), sample), k) for k in COARSE]
    most = max((f[1] if f else 0) for f, _ in found)
    fits = [k for f, k in found if f and f[1] == most]
    whole = whole_for(options(*fits[0])) if most else []      # COARSE has the usual thresholds first
    ra = whole[slice(*find_run(whole, sample)[0])] if most else []
    plays = (plays or find_plays(ra, replay)) if ra else []
    return ra, plays, fits


def one_macro(a, replay_take):
    """The plays of one macro against its recording: (numbers, lines, picture data or None).
    ``a`` is the take of the recording, ``replay_take`` the take with the plays."""
    replay = steps_of(replay_take, options())
    out = {"recorded": 0, "plays": []}
    if not replay:
        return out, ["    Nothing was replayed: no macro played."], None
    listing = [f"      {s.length * 1000:7.1f} ms  {pad_logger.describe(s.key)}" for s in replay]
    if not any(s.key for s in pad_logger.segments(a.states, *a.window, options(0.2, 0.1))):
        return out, ["    While you recorded, the PC got nothing (stock does that). What was replayed:"] + listing, None
    ra, plays, fits = locate(a, replay)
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


STYLE = f""":root{{color-scheme:light dark;--bg:#fff;--fg:#1d1d1d;--muted:#666;--rule:#e3e3e3}}
@media (prefers-color-scheme:dark){{:root{{--bg:#191919;--fg:#efefef;--muted:#9c9c9c;--rule:#333}}}}
body{{background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,sans-serif;max-width:1040px;margin:24px auto;padding:0 16px}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 4px}} .muted{{color:var(--muted)}}
.legend span{{display:inline-flex;align-items:center;gap:6px;margin-right:18px}}
.legend i{{width:16px;height:8px;border-radius:2px;display:inline-block}}
svg{{width:100%;height:auto;margin:8px 0}} svg text{{fill:currentColor;font-size:12px}}
.grid{{stroke:var(--rule)}} .tick{{fill:var(--muted)!important}} .zero{{stroke:var(--muted)}}
svg text.sub{{fill:var(--muted);font-size:9px}}
rect.rec{{fill:{BLUE}}} rect.rep{{fill:{ORANGE}}} rect.fit{{fill:{ORANGE};fill-opacity:.3;stroke:{ORANGE};stroke-width:1}}
polyline.delay{{fill:none;stroke:{ORANGE};stroke-width:2}} circle.delay{{fill:{ORANGE};stroke:var(--bg);stroke-width:2}}
pre{{font:12px/1.45 ui-monospace,Consolas,monospace;overflow-x:auto;border-top:1px solid var(--rule);padding-top:8px}}
.scroll{{overflow-x:auto}} table{{border-collapse:collapse;margin:8px 0;font-variant-numeric:tabular-nums}}
th,td{{padding:3px 22px 3px 0;text-align:right;border-bottom:1px solid var(--rule);white-space:nowrap}}
th:nth-child(-n+2),td:nth-child(-n+2),th:last-child,td:last-child{{text-align:left}}
table.steps th:last-child,table.steps td:last-child{{text-align:right}}
th{{font-weight:600}} th small,td small{{color:var(--muted);font-weight:400;margin-left:4px}}
td small{{display:inline-block;min-width:3.2em;text-align:right}}
tr.pause td{{color:var(--muted)}} tr.sum td{{font-weight:600;border-bottom:0}} td.miss{{color:#c62828;font-weight:600}}
@media (prefers-color-scheme:dark){{td.miss{{color:#ff8a80}}}}
"""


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
{STYLE}</style></head><body>
<h1>Macro recording test: {html.escape(title)}</h1>
<p class="muted">What the PC got while the macro was recorded on the controller, against what the paddle replays.
Times start at the first input of each.</p>
<p class="legend"><span><i style="background:{BLUE}"></i>recorded (what the PC got)</span>
<span><i style="background:{ORANGE}"></i>replayed</span>
<span><i style="background:{ORANGE};opacity:.35;outline:1px solid {ORANGE}"></i>replayed, stretched to the recorded length</span></p>
{"".join(body)}
</body></html>
"""


# ----------------------------------------------------------------------------- sets

def load_sets(log):
    """The sets noted in a log, without the dropped ones, and which one is the reference (the
    first unless another was chosen): ([{"name", "from", "to"}], index)."""
    sets, ref = [], None
    with open(log, encoding="utf-8") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            kind = rec.get("type") if isinstance(rec, dict) else None
            if kind == "set":
                sets.append(rec)
            elif kind == "drop":
                sets = [s for s in sets if s["from"] != rec["from"]]
            elif kind == "reference":
                ref = rec["from"]
    return sets, next((n for n, s in enumerate(sets) if s["from"] == ref), 0)


def same_macro(ref, other):
    """The steps of two sets that are the same macro: (the reference's, the other's, how many
    plays the other set holds), or None. Either set may hold more than the macro (menu presses
    while it is recorded on the controller, presses by hand): the macro is found in it by what is
    held and in which order, so both ways round are tried and the better fit wins."""
    sa, sb = steps_of(ref, options()), steps_of(other, options())
    if not sa or not sb:
        return None
    tries = []
    ra, plays, _ = locate(ref, sb)                   # the other set inside the reference
    if plays:
        tries.append((ra, sb[slice(*plays[0])], len(plays)))
    rb, plays, _ = locate(other, sa)                 # the reference inside the other set
    if plays:
        tries.append((sa[slice(*plays[0])], rb, 1))
    misses = lambda t: sum(1 for i, j in pad_logger.match_steps(t[0], t[1])
                           if (i is None and t[1][j].key) or (j is None and t[0][i].key))
    return min(tries, key=misses) if tries else None


def one_set(ref, other, ra, rb, ref_name):
    """The steps ``rb`` of a set against the reference's ``ra``, lined up at the first step both
    have: (numbers, lines, points of the delay chart as (reference time, delay in ms, input))."""
    out, rows, only_a, only_b, differ = play_numbers(ref, other, ra, rb)
    both = [(ra[i], rb[j]) for i, j in rows if i is not None and j is not None]
    oa, ob = (both[0][0].start, both[0][1].start) if both else (ra[0].start, rb[0].start)
    points = [(sa.start - oa, ((sb.start - ob) - (sa.start - oa)) * 1000, plain(sa.key)) for sa, sb in both]
    worst = max((d for _, d, _ in points), key=abs, default=0.0)
    span_a, scale = ra[-1].end - ra[0].start, out["scale"]
    out.update(reference_s=span_a, delay_ms=worst, delay_end_ms=points[-1][1] if points else 0.0,
               origin=ob - (oa - ra[0].start))       # where the reference's first step falls in this set
    speed = ("the same speed" if abs(scale - 1) < 0.03 else
             f"{1 / scale:.2f} x faster" if scale < 1 else f"{scale:.2f} x slower")
    said = lambda steps: ", ".join(f"{plain(s.key)} ({s.length * 1000:.0f} ms)" for s in steps[:8])
    lines = [("The same inputs in the same order" if out["same"] else
              f"DIFFERENT inputs: {len(only_a)} only in {ref_name}, {len(only_b)} only in this set")
             + f" ({out['replayed']} inputs here)."]
    if only_a:
        lines.append(f"  Only in {ref_name}: {said(only_a)}.")
    if only_b:
        lines.append(f"  Only in this set: {said(only_b)}.")
    lines.append(f"Length: {out['replayed_s']:.3f} s against {span_a:.3f} s, {scale:.0%} of {ref_name} ({speed}).")
    lines.append(f"Delay: a step starts up to {abs(worst):.0f} ms {'later' if worst > 0 else 'earlier'} than in {ref_name}"
                 f" ({out['delay_end_ms']:+.0f} ms at the last one).")
    lines.append(f"  Allowing for the speed, a step's length is off by {out['off_ms']:.0f} ms (median), "
                 f"{out['worst_ms']:.0f} ms at most.")
    lines.append(f"Step lengths: this set = {out['k']:.2f} x {ref_name} {out['c_ms']:+.0f} ms.")
    if differ:
        lines.append(f"Levels: {len(differ)} time(s) a stick or trigger was at another level than in {ref_name}:")
        lines += [f"  {step}: {LEVEL_NAMES[name]} {x:.0%} in {ref_name}, {y:.0%} here" for step, name, x, y in differ[:8]]
        if len(differ) > 8:
            lines.append(f"  and {len(differ) - 8} more.")
    return out, lines, points


def lined_up(master, others):
    """Every set's steps against the baseline's ``master`` steps, row by row:
    [{"key", "step": the baseline's step or None, "cells": {set number: its step}}], pauses too.
    ``others``: (set number, steps). A step the baseline lacks gets a row of its own after the
    baseline step before it; sets that have the same extra step share the row."""
    cells, extra = [{} for _ in master], {}
    for n, steps in others:
        at = -1
        for i, j in pad_logger.match_steps(master, steps):
            if i is not None:
                at = i
                if j is not None:
                    cells[i][n] = steps[j]
            else:
                rows = extra.setdefault(at, [])
                row = next((r for r in rows if r["key"] == steps[j].key and n not in r["cells"]), None)
                if row is None:
                    rows.append(row := {"key": steps[j].key, "step": None, "cells": {}})
                row["cells"][n] = steps[j]
    rows = list(extra.get(-1, []))
    for i, step in enumerate(master):
        rows += [{"key": step.key, "step": step, "cells": cells[i]}] + extra.get(i, [])
    return rows


WAYS = {"U": "up", "D": "down", "L": "left", "R": "right"}


def plain(key):
    """What a step holds, in words: ("B", "L:UR") is "B + left stick up-right"."""
    stick = lambda label: (f"{'left' if label[0] == 'L' else 'right'} stick " + "-".join(WAYS.get(c, c) for c in label[2:])
                           if label[1:2] == ":" else label)
    return " + ".join(stick(label) for label in key) if key else "(nothing)"


def _table_rows(table):
    """The rows of the lined-up table with what to call them: (number of the input or '', its
    name or 'pause', the baseline's step or None, {set number: step})."""
    out, count = [], 0
    for row in table["rows"]:
        count += bool(row["key"] and row["step"])    # the baseline's inputs are numbered
        out.append(("" if not row["key"] else str(count) if row["step"] else "+", plain(row["key"]) if row["key"] else "pause",
                    row["step"], row["cells"]))
    return out


def table_lines(table):
    """The lined-up table as text: how long every input and pause lasts in each set, and when each
    input starts, both with the difference from the baseline in brackets."""
    ref, origin = table["ref"], dict(table["sets"])
    others, rows = list(origin), _table_rows(table)
    head = (f"    {'#':>2}  {'input':<26}{f'set {ref}':>8}" + "".join(f"{f'set {n}':>9}{'':8}" for n in others)).rstrip()
    cell = lambda value, note="": f"{value:>9} {note:<7}"
    out = ["", f"  How long each input and each pause lasts, in ms (in brackets: against set {ref}):", head]
    for number, label, step, cells in rows:
        line = f"    {number:>2}  {label[:25]:<26}{f'{step.length * 1000:.0f}' if step else '-':>8}"
        for n in others:
            s = cells.get(n)
            line += (cell("-" if step is None or step.key else "none") if s is None else
                     cell(f"{s.length * 1000:.0f}", f"({(s.length - step.length) * 1000:+.0f})" if step else "(extra)"))
        out.append(line.rstrip())
    out.append((f"    {'':>2}  {'the whole of it':<26}{table['span'] * 1000:>8.0f}"
                + "".join(cell(f"{table['spans'][n] * 1000:.0f}", f"({table['spans'][n] / table['span']:.0%})")
                          for n in others)).rstrip())
    out += ["", f"  When each input starts, in ms after the first (in brackets: later + or earlier - than in set {ref}):", head]
    for number, label, step, cells in rows:
        if not number:
            continue
        at = (step.start - table["origin"]) * 1000 if step else None
        line = f"    {number:>2}  {label[:25]:<26}{f'{at:.0f}' if step else '-':>8}"
        for n in others:
            s = cells.get(n)
            here = (s.start - origin[n]) * 1000 if s else None
            line += cell("-") if s is None else cell(f"{here:.0f}", f"({here - at:+.0f})" if step else "(extra)")
        out.append(line.rstrip())
    return out + [""]


def table_html(table, starts=False):
    """The lined-up table as an HTML table: the lengths of every input and pause, or (``starts``)
    when each input starts."""
    ref, origin = table["ref"], dict(table["sets"])
    others = list(origin)
    small = lambda text: f" <small>{html.escape(text)}</small>"
    out = ['<div class="scroll"><table class="steps"><tr><th>#</th><th>Input</th>', f"<th>Set {ref}<small> baseline</small></th>",
           "".join(f"<th>Set {n}</th>" for n in others), "</tr>"]
    for number, label, step, cells in _table_rows(table):
        if starts and not number:
            continue
        at = (step.start - table["origin"]) * 1000 if step else None
        base = "-" if step is None else f"{at:.0f}" if starts else f"{step.length * 1000:.0f}"
        out.append(f'<tr{"" if number else " class=pause"}><td>{number}</td><td>{html.escape(label)}</td><td>{base}</td>')
        for n in others:
            s = cells.get(n)
            if s is None:
                out.append("<td></td>" if step is None else '<td class="miss">missing</td>' if step.key else "<td>none</td>")
            elif starts:
                here = (s.start - origin[n]) * 1000
                out.append(f"<td>{here:.0f}{small(f'{here - at:+.0f}' if step else 'extra')}</td>")
            else:
                out.append(f"<td>{s.length * 1000:.0f}"
                           f"{small(f'{(s.length - step.length) * 1000:+.0f}' if step else 'extra')}</td>")
        out.append("</tr>")
    if not starts:
        span, spans = table["span"], table["spans"]
        out.append(f'<tr class="sum"><td></td><td>The whole of it</td><td>{span * 1000:.0f}</td>'
                   + "".join(f"<td>{spans[n] * 1000:.0f}{small(format(spans[n] / span, '.0%'))}</td>" for n in others)
                   + "</tr>")
    return "".join(out) + "</table></div>"


def compare_sets(log):
    """Line every set of a log up against its baseline set: (report, lines). The report has the
    baseline's title ("reference") and numbers ("baseline"), per other set {"n", "title",
    "numbers" (None when nothing fits), "lines", "points"}, the rows of the picture with every
    set on one time axis ("tracks") and the steps of all sets lined up ("table")."""
    _, states, _, _ = pad_logger.load_log(log)
    sets, ref_n = load_sets(log)
    take = lambda s: SimpleNamespace(states=states, window=(s["from"], s["to"]))
    title = lambda n: f"Set {n + 1}" + (f" ({sets[n]['name']})" if sets[n].get("name") else "")
    report = {"reference": None, "baseline": None, "sets": [], "tracks": [], "spread_ms": None, "table": None}
    if len(sets) < 2:
        return report, ["  Record a baseline and one more set: there is nothing to compare yet."]
    ref, ref_name = take(sets[ref_n]), f"set {ref_n + 1}"
    report["reference"] = title(ref_n)
    if not steps_of(ref, options()):
        return report, [f"  {title(ref_n)} is the baseline and the PC got nothing in it. Without Macro pass-through "
                        "nothing is sent while the controller's menu is open: use another set as the baseline."]
    found = {n: same_macro(ref, take(s)) for n, s in enumerate(sets) if n != ref_n}
    # the baseline's part that the sets play: the one most sets agree on, the longest of those
    runs = [f[0] for f in found.values() if f]
    span = lambda run: (round(run[0].start, 3), round(run[-1].end, 3))
    master = max(runs, key=lambda run: (sum(span(r) == span(run) for r in runs), len(run)), default=None)
    fitted = []
    for n, s in enumerate(sets):
        if n == ref_n:
            continue
        other = take(s)
        entry = {"n": n + 1, "title": title(n), "numbers": None, "lines": [], "points": []}
        steps = steps_of(other, options())
        if not steps:
            entry["lines"] = ["The PC got nothing in this set."]
        elif found[n] is None:
            entry["lines"] = ([f"Nothing in this set looks like {ref_name}. What it holds:"]
                              + [f"  {x.length * 1000:7.1f} ms  {pad_logger.describe(x.key)}" for x in steps])
        else:
            _, rb, plays = found[n]
            entry["numbers"], entry["lines"], entry["points"] = one_set(ref, other, master, rb, ref_name)
            if plays > 1:
                entry["lines"].insert(0, f"This set holds {plays} plays and the first is compared: record one play in a set.")
            fitted.append((n + 1, rb, entry["numbers"]["origin"]))
        report["sets"].append(entry)
    lines = []
    if master:
        length = master[-1].end - master[0].start
        report["baseline"] = {"n": ref_n + 1, "inputs": sum(1 for s in master if s.key), "seconds": length}
        report["tracks"] = [(ref_n + 1, master, 0.0, True)] + [(n, rb, rb[0].start - at, False) for n, rb, at in fitted]
        report["table"] = {"ref": ref_n + 1, "origin": master[0].start, "span": length,
                           "sets": [(n, at) for n, _, at in fitted],
                           "spans": {n: rb[-1].end - rb[0].start for n, rb, _ in fitted},
                           "rows": lined_up(master, [(n, rb) for n, rb, _ in fitted])}
        lines.append(f"  {title(ref_n)} is the baseline: {report['baseline']['inputs']} inputs in {length:.2f} s.")
    else:
        lines.append(f"  {title(ref_n)} is the baseline. No other set holds the same inputs.")
    spans = [e["numbers"]["replayed_s"] for e in report["sets"] if e["numbers"]]
    if len(spans) > 1:
        report["spread_ms"] = (max(spans) - min(spans)) * 1000
        lines.append(f"  The {len(spans)} other sets are within {report['spread_ms']:.0f} ms of each other in length.")
    report["head"] = [x[2:] for x in lines]
    if report["table"]:
        lines += table_lines(report["table"])
    for entry in report["sets"]:
        lines += [f"  {entry['title']} against {ref_name}:"] + ["    " + x for x in entry["lines"]]
    return report, lines


def _time_axis(total, start=0.0):
    """The step between the time ticks of an axis from ``start`` to ``total`` seconds."""
    return next((s for s in (0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 60) if (total - start) / s <= 12), 120)


def tracks(rows):
    """An SVG of the sets on one time axis: per input a row of bars for each set, in real time, so
    a set that plays faster ends earlier. ``rows``: (set number, steps, when its first step
    starts against the reference's, is it the reference)."""
    lanes = []                                       # in the order they are first held
    for _, steps, _, _ in rows:
        for s in steps:
            lanes += [label for label in s.key if label not in lanes]
    start = min(0.0, min(at for _, _, at, _ in rows))
    total = max(max(at + steps[-1].end - steps[0].start for _, steps, at, _ in rows), start + 0.001)
    left, width, sub, top = 150, 1000, 11, 22
    lane = sub * len(rows) + 9
    x = lambda t: left + (t - start) / (total - start) * (width - left - 16)
    height = top + lane * len(lanes) + 30
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Each input over time, one row per set">']
    tick, t = _time_axis(total, start), 0.0
    while t <= total + 1e-9:
        parts.append(f'<line class="grid" x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top - 6}" y2="{height - 24}"/>'
                     f'<text class="tick" x="{x(t):.1f}" y="{height - 8}" text-anchor="middle">{t:g} s</text>')
        t += tick
    for n, label in enumerate(lanes):
        y = top + n * lane
        parts.append(f'<text x="{left - 26}" y="{y + (lane - 9) / 2 + 4:.1f}" text-anchor="end">{html.escape(plain((label,)))}</text>')
        for k, (number, steps, at, is_ref) in enumerate(rows):
            parts.append(f'<text class="sub" x="{left - 8}" y="{y + k * sub + 8}" text-anchor="end">{number}</text>')
            for s in steps:
                if label in s.key:
                    a0, a1 = at + s.start - steps[0].start, at + s.end - steps[0].start
                    tip = f"Set {number}, {plain((label,))}: {s.length * 1000:.0f} ms from {a0:.3f} s"
                    parts.append(f'<rect class="{"rec" if is_ref else "rep"}" x="{x(a0):.1f}" y="{y + k * sub}" '
                                 f'width="{max(x(a1) - x(a0), 1.5):.1f}" height="8" rx="2"><title>{html.escape(tip)}</title></rect>')
    return "".join(parts) + "</svg>"


def delay_chart(points):
    """An SVG of one set: how much later (above the line) or earlier (below) each of its steps
    starts than in the reference, over the reference's time. '' with fewer than two points."""
    if len(points) < 2:
        return ""
    left, width, height, top, bottom = 110, 1000, 170, 14, 30
    total = max(max(t for t, _, _ in points), 0.001)
    lo, hi = min(0.0, min(d for _, d, _ in points)), max(0.0, max(d for _, d, _ in points))
    if hi - lo < 10:
        lo, hi = lo - 5, hi + 5
    step = next((s for s in (2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000) if (hi - lo) / s <= 5), 20000)
    lo, hi = math.floor(lo / step) * step, math.ceil(hi / step) * step
    x = lambda t: left + t / total * (width - left - 16)
    y = lambda d: top + (hi - d) / (hi - lo) * (height - top - bottom)
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="The delay of each step against the reference">']
    for v in range(lo, hi + 1, step):
        parts.append(f'<line class="{"grid" if v else "zero"}" x1="{left}" x2="{width - 16}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>'
                     f'<text class="tick" x="{left - 8}" y="{y(v) + 4:.1f}" text-anchor="end">{v:+d} ms</text>')
    tick, t = _time_axis(total), 0.0
    while t <= total + 1e-9:
        parts.append(f'<text class="tick" x="{x(t):.1f}" y="{height - 8}" text-anchor="middle">{t:g} s</text>')
        t += tick
    parts.append('<polyline class="delay" points="' + " ".join(f"{x(t):.1f},{y(d):.1f}" for t, d, _ in points) + '"/>')
    for t, d, label in points:
        tip = f"{label}: {d:+.0f} ms, at {t:.3f} s of the reference"
        parts.append(f'<circle class="delay" cx="{x(t):.1f}" cy="{y(d):.1f}" r="4"><title>{html.escape(tip)}</title></circle>')
    return "".join(parts) + "</svg>"


def summary_html(report):
    """One row per set: its inputs, its length and how it compares with the baseline."""
    base = report["baseline"]
    out = ['<div class="scroll"><table><tr><th>Set</th><th>Inputs</th><th>Length</th><th>Of the baseline</th>'
           "<th>Largest delay</th><th>Step lengths</th><th>Against the baseline</th></tr>"]
    if base:
        out.append(f"<tr><td>{html.escape(report['reference'])}</td><td>{base['inputs']}</td>"
                   f"<td>{base['seconds']:.3f} s</td><td></td><td></td><td></td><td>the baseline</td></tr>")
    for entry in report["sets"]:
        x = entry["numbers"]
        if x is None:
            out.append(f'<tr><td>{html.escape(entry["title"])}</td><td></td><td></td><td></td><td></td><td></td>'
                       '<td class="miss">nothing alike</td></tr>')
            continue
        differ = x["only_recording"] + x["only_replay"]
        out.append(f"<tr><td>{html.escape(entry['title'])}</td><td>{x['replayed']}</td><td>{x['replayed_s']:.3f} s</td>"
                   f"<td>{x['scale']:.0%}</td><td>{x['delay_ms']:+.0f} ms</td><td>{x['k']:.2f} x {x['c_ms']:+.0f} ms</td>"
                   + ("<td>the same inputs</td>" if x["same"] else f'<td class="miss">{differ} {"input differs" if differ == 1 else "inputs differ"}</td>') + "</tr>")
    return "".join(out) + "</table></div>"


def sets_page(title, report, lines):
    """The comparison of the sets as an HTML page."""
    body = []
    if report.get("head"):
        body.append("".join(f"<p>{html.escape(x)}</p>" for x in report["head"]) + summary_html(report))
    else:
        body.append(f"<pre>{html.escape(chr(10).join(x[2:] for x in lines))}</pre>")
    if report["table"]:
        body.append("<h2>How long each input and each pause lasts</h2>"
                    '<p class="muted">In ms, every set lined up with the baseline step by step. The small number is the '
                    "difference from the baseline.</p>" + table_html(report["table"])
                    + "<h2>When each input starts</h2>"
                    '<p class="muted">In ms after the first input. The small number is how much later (+) or earlier (-) '
                    "than in the baseline.</p>" + table_html(report["table"], starts=True))
    if report["tracks"]:
        body.append("<h2>Every set on one time axis</h2>"
                    '<p class="muted">Real time, lined up at the first input. The small number is the set.</p>'
                    '<p class="legend"><span><i style="background:' + BLUE + '"></i>the baseline</span>'
                    '<span><i style="background:' + ORANGE + '"></i>the other sets</span></p>'
                    + tracks(report["tracks"]))
    for entry in report["sets"]:
        chart = delay_chart(entry["points"])
        body.append(f"<h2>{html.escape(entry['title'])} against the baseline</h2>"
                    + ('<p class="muted">How much later (up) or earlier (down) each step starts than in the baseline. '
                       "A straight slope is another speed; a jump is one step that differs.</p>" + chart if chart else "")
                    + f"<pre>{html.escape(chr(10).join(entry['lines']))}</pre>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title>
<style>
{STYLE}</style></head><body>
<h1>{html.escape(title)}</h1>
{"".join(body)}
</body></html>
"""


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
