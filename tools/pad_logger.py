#!/usr/bin/env python3
"""Record controller input with timestamps, and compare two takes step by step.

Made to test the macro pass-through patch: log what you press while the
controller records a macro, then log the macro's replay, and compare the two
(order of steps, start times, durations). Recording needs Windows (XInput, or
the classic joystick API for HID/DirectInput controllers); the other commands
run anywhere. Standard library only; it never writes to the controller.

  python tools/pad_logger.py list
  python tools/pad_logger.py record take.jsonl --seconds 120
  python tools/pad_logger.py bursts take.jsonl
  python tools/pad_logger.py compare take.jsonl#1 take.jsonl#2 --html report.html
  python tools/pad_logger.py macro take.jsonl#2 --out macros/combo.txt

A take is a log file, optionally narrowed to one part of it:
  take.jsonl#2         the 2nd burst of activity (bursts are split by --gap idle seconds)
  take.jsonl@12.5:30   from 12.5 s to 30 s (either side may be left empty)
  take.jsonl@m1:m2     between marks 1 and 2 (press M while recording to add a mark)
"""

import argparse
import bisect
import datetime
import difflib
import html
import json
import math
import re
import statistics
import sys
import time
from pathlib import Path

AXES = ("lx", "ly", "rx", "ry", "lt", "rt")
ORDER = ["A", "B", "X", "Y", "LB", "RB", "LT", "RT", "Back", "Start", "Guide", "LS", "RS",
         "Up", "Down", "Left", "Right"]
DIRECTIONS = ["R", "UR", "U", "UL", "L", "DL", "D", "DR"]


# --------------------------------------------------------------------------- input backends

def _windows():
    if sys.platform != "win32":
        raise SystemExit("Recording needs Windows (XInput or the Windows joystick API).")
    import ctypes
    from ctypes import wintypes
    return ctypes, wintypes


class XInputPad:
    BUTTONS = ((0x0001, "Up"), (0x0002, "Down"), (0x0004, "Left"), (0x0008, "Right"),
               (0x0010, "Start"), (0x0020, "Back"), (0x0040, "LS"), (0x0080, "RS"),
               (0x0100, "LB"), (0x0200, "RB"), (0x0400, "Guide"),
               (0x1000, "A"), (0x2000, "B"), (0x4000, "X"), (0x8000, "Y"))

    def __init__(self, index):
        ctypes, wintypes = _windows()

        class State(ctypes.Structure):
            _fields_ = [("packet", wintypes.DWORD), ("buttons", wintypes.WORD),
                        ("lt", ctypes.c_ubyte), ("rt", ctypes.c_ubyte),
                        ("lx", ctypes.c_short), ("ly", ctypes.c_short),
                        ("rx", ctypes.c_short), ("ry", ctypes.c_short),
                        ("spare", wintypes.DWORD)]  # room for XInputGetStateEx's larger struct

        for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
            try:
                dll = ctypes.WinDLL(name)
                break
            except OSError:
                continue
        else:
            raise SystemExit("XInput is not available on this PC.")
        try:
            get = dll[100]  # XInputGetStateEx (by ordinal): the same, plus the Guide button
        except (AttributeError, OSError):
            get = dll.XInputGetState
        get.argtypes = [wintypes.DWORD, ctypes.POINTER(State)]
        get.restype = wintypes.DWORD
        self._ctypes, self._get, self._state = ctypes, get, State()
        self.index = index
        self.name = f"XInput controller {index}"

    def connected(self):
        return self._get(self.index, self._ctypes.byref(self._state)) == 0

    def read(self):
        if not self.connected():
            return None
        s = self._state
        axis = lambda v: round(max(-1.0, v / 32767), 3)
        return {"b": [n for bit, n in self.BUTTONS if s.buttons & bit],
                "lx": axis(s.lx), "ly": axis(s.ly), "rx": axis(s.rx), "ry": axis(s.ry),
                "lt": round(s.lt / 255, 3), "rt": round(s.rt / 255, 3)}


class JoystickPad:
    """Windows multimedia joystick API: sees HID and DirectInput game controllers."""

    def __init__(self, index, axes="lx=x,ly=-y,rx=z,ry=-r"):
        ctypes, wintypes = _windows()
        UINT, WORD, WCHAR, DWORD = wintypes.UINT, wintypes.WORD, wintypes.WCHAR, wintypes.DWORD

        class Info(ctypes.Structure):
            _fields_ = [(n, DWORD) for n in ("size", "flags", "x", "y", "z", "r", "u", "v",
                                             "buttons", "button_number", "pov", "res1", "res2")]

        class Caps(ctypes.Structure):
            _fields_ = ([("mid", WORD), ("pid", WORD), ("name", WCHAR * 32)]
                        + [(n, UINT) for n in ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax",
                                               "num_buttons", "period_min", "period_max",
                                               "rmin", "rmax", "umin", "umax", "vmin", "vmax",
                                               "caps", "max_axes", "num_axes", "max_buttons")]
                        + [("regkey", WCHAR * 32), ("oem", WCHAR * 260)])

        self._ctypes = ctypes
        self._winmm = ctypes.WinDLL("winmm")
        self._winmm.joyGetPosEx.argtypes = [UINT, ctypes.POINTER(Info)]
        self._winmm.joyGetPosEx.restype = UINT
        self._winmm.joyGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(Caps), UINT]
        self._winmm.joyGetDevCapsW.restype = UINT
        self._info = Info(size=ctypes.sizeof(Info), flags=0x2FF)  # JOY_RETURNALL | JOY_RETURNPOVCTS
        self.index = index
        caps = Caps()
        if self._winmm.joyGetDevCapsW(index, ctypes.byref(caps), ctypes.sizeof(Caps)) != 0:
            raise SystemExit(f"No joystick in slot {index}.")
        self.caps = caps
        self.name = f"joystick {index}: {caps.name or 'game controller'} (VID_{caps.mid:04X}&PID_{caps.pid:04X})"
        self.ranges = {a: (getattr(caps, a + "min"), getattr(caps, a + "max")) for a in "xyzruv"}
        self.mapping = []
        for part in axes.split(","):
            target, _, source = part.partition("=")
            sign = -1 if source.strip().startswith("-") else 1
            source = source.strip().lstrip("-")
            if target.strip() not in AXES or source not in "xyzruv" or not source:
                raise SystemExit(f"--joystick-axes: cannot read {part!r} (example: lx=x,ly=-y,rx=z,ry=-r)")
            self.mapping.append((target.strip(), source, sign))

    @staticmethod
    def count():
        ctypes, _ = _windows()
        return ctypes.WinDLL("winmm").joyGetNumDevs()

    def connected(self):
        return self._winmm.joyGetPosEx(self.index, self._ctypes.byref(self._info)) == 0

    def read(self):
        if not self.connected():
            return None
        info = self._info
        buttons = [f"B{n + 1}" for n in range(32) if info.buttons >> n & 1]
        if info.pov != 0xFFFF and info.pov <= 36000:
            angle = info.pov / 100
            for name, center in (("Up", 0), ("Right", 90), ("Down", 180), ("Left", 270)):
                if min(abs(angle - center), 360 - abs(angle - center)) < 67.5:
                    buttons.append(name)
        state = {"b": buttons}
        for target, source, sign in self.mapping:
            low, high = self.ranges[source]
            value = getattr(info, source)
            norm = 0.0 if high <= low else (value - low) / (high - low) * 2 - 1
            state[target] = round(max(-1.0, min(1.0, sign * norm)), 3)
        return state


def find_pads():
    pads = []
    for i in range(4):
        pad = XInputPad(i)
        if pad.connected():
            pads.append(("xinput", i, pad.name))
    for i in range(JoystickPad.count()):
        try:
            pad = JoystickPad(i)
        except SystemExit:
            continue
        if pad.connected():
            pads.append(("joystick", i, pad.name))
    return pads


def open_pad(args):
    if args.backend == "joystick":
        return JoystickPad(args.index or 0, args.joystick_axes)
    if args.backend == "xinput":
        return XInputPad(args.index or 0)
    pads = find_pads()
    if not pads:
        raise SystemExit("No controller found. Is it plugged in and switched on? Try `list`.")
    backend, index, _ = pads[0]
    return XInputPad(index) if backend == "xinput" else JoystickPad(index, args.joystick_axes)


# --------------------------------------------------------------------------- steps

def label_order(label):
    if label in ORDER:
        return (0, ORDER.index(label), "")
    if label[:2] in ("L:", "R:"):
        return (1, "LR".index(label[0]), label)
    number = re.fullmatch(r"B(\d+)", label)
    return (2, int(number.group(1)) if number else 999, label)


def direction(x, y, dead):
    if math.hypot(x, y) < dead:
        return ""
    angle = math.degrees(math.atan2(y, x)) % 360
    return DIRECTIONS[int((angle + 22.5) // 45) % 8]


def step_key(state, opts):
    """What a macro step would hold: buttons, an 8-way direction per stick, triggers as buttons."""
    if not state or state.get("lost"):
        return ()
    labels = set(state.get("b", ()))
    for side in "lr":
        d = direction(state.get(side + "x", 0), state.get(side + "y", 0), opts.deadzone)
        if d:
            labels.add(f"{side.upper()}:{d}")
    for trigger in ("lt", "rt"):
        if state.get(trigger, 0) >= opts.trigger:
            labels.add(trigger.upper())
    return tuple(sorted(labels - set(opts.ignore), key=label_order))


def describe(key):
    return " + ".join(key) if key else "(nothing)"


class Step:
    __slots__ = ("key", "start", "end")

    def __init__(self, key, start, end):
        self.key, self.start, self.end = key, start, end

    @property
    def length(self):
        return self.end - self.start


def segments(states, t0, t1, opts):
    """Split [t0, t1) into runs of the same step key, dropping glitches shorter than --min-ms."""
    times = [t for t, _ in states]
    i = bisect.bisect_right(times, t0)
    runs = [[step_key(states[i - 1][1], opts) if i else (), t0, t1]]
    for t, state in states[i:]:
        if t >= t1:
            break
        key = step_key(state, opts)
        if key != runs[-1][0]:
            runs[-1][2] = t
            runs.append([key, t, t1])
    floor = opts.min_ms / 1000
    out = []
    for key, a, b in runs:
        if out and (b - a < floor or out[-1][0] == key):
            out[-1][2] = b
        else:
            out.append([key, a, b])
    return [Step(*run) for run in out]


def trim(steps):
    while steps and not steps[0].key:
        steps = steps[1:]
    while steps and not steps[-1].key:
        steps = steps[:-1]
    return steps


def bursts(steps, gap):
    """Runs of activity separated by at least `gap` seconds of nothing pressed."""
    found, current = [], None
    for step in steps:
        if step.key:
            if current is None:
                current = [step.start, step.end]
            current[1] = step.end
        elif current is not None and step.length >= gap:
            found.append(tuple(current))
            current = None
    if current is not None:
        found.append(tuple(current))
    return found


# --------------------------------------------------------------------------- logs and takes

def load_log(path):
    header, states, marks, end, bad = {}, [], {}, None, 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                bad += 1  # e.g. a last line cut short when the PC lost power
                continue
            kind = rec.get("type")
            if kind == "header":
                header = rec
            elif kind == "mark":
                marks[rec["n"]] = rec["t"]
            elif kind == "end":
                end = rec["t"]
            elif "t" in rec:
                states.append((rec["t"], rec))
    if header.get("tool") != "pad_logger":
        raise SystemExit(f"{path} is not a pad_logger log.")
    if bad:
        print(f"note: skipped {bad} unreadable line(s) in {path}", file=sys.stderr)
    if end is None:
        end = states[-1][0] if states else 0.0
    return header, states, marks, end


SPEC = re.compile(r"^(?P<path>.+?)(?:#(?P<burst>\d+)|@(?P<a>[^:@#]*):(?P<b>[^:@#]*))?$")


class Take:
    def __init__(self, spec, opts):
        self.spec = spec
        match = SPEC.match(spec)
        path = spec if Path(spec).exists() else match.group("path")
        self.header, self.states, self.marks, self.end = load_log(path)
        t0, t1 = 0.0, self.end
        if not Path(spec).exists() and match.group("burst"):
            found = bursts(segments(self.states, 0.0, self.end, opts), opts.gap)
            n = int(match.group("burst"))
            if not 1 <= n <= len(found):
                raise SystemExit(f"{spec}: the log has {len(found)} burst(s) with --gap {opts.gap}")
            t0, t1 = found[n - 1]
        elif not Path(spec).exists() and match.group("a") is not None:
            t0 = self._time(match.group("a"), 0.0, spec)
            t1 = self._time(match.group("b"), self.end, spec)
        self.window = (t0, t1)
        self.steps = trim(segments(self.states, t0, t1, opts))

    def _time(self, text, default, spec):
        text = text.strip()
        if not text:
            return default
        if text[0] in "mM":
            n = int(text[1:])
            if n not in self.marks:
                raise SystemExit(f"{spec}: no mark {n} (marks: {sorted(self.marks) or 'none'})")
            return self.marks[n]
        return float(text)

    @property
    def origin(self):
        return self.steps[0].start if self.steps else self.window[0]


# --------------------------------------------------------------------------- commands

def cmd_list(args):
    pads = find_pads()
    if not pads:
        print("No controller found.")
        return
    for backend, index, name in pads:
        print(f"{backend:8} --index {index}   {name}")


def _key_waiting(keys):
    try:
        return keys.kbhit()
    except OSError:  # no console attached
        return False


def cmd_record(args):
    out = Path(args.output)
    if out.exists() and not args.force:
        raise SystemExit(f"{out} exists; pick another name or pass --force.")
    pad = open_pad(args)
    if not pad.connected():
        raise SystemExit(f"{pad.name} is not connected.")
    ctypes, _ = _windows()
    winmm = ctypes.WinDLL("winmm")
    winmm.timeBeginPeriod(1)
    keys = None
    if sys.stdin.isatty():
        import msvcrt
        keys = msvcrt
    period = 1 / args.rate
    polls = events = lost = 0
    marks = 0
    last = last_key = None
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        def write(rec):
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")

        write({"type": "header", "tool": "pad_logger", "version": 1,
               "backend": type(pad).__name__, "device": pad.name, "rate": args.rate,
               "started": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
               "note": args.note or ""})
        print(f"Recording {pad.name} to {out}.")
        print("Press M to add a mark, Q or Ctrl+C to stop." if keys else "Ctrl+C to stop.")
        start = time.perf_counter()
        due = start
        t = 0.0
        try:
            while not args.seconds or t < args.seconds:
                t = time.perf_counter() - start
                state = pad.read()
                polls += 1
                if state is None:
                    state = {"lost": True}
                if (last is None or state.get("lost") != last.get("lost") or state.get("b") != last.get("b")
                        or any(abs(state.get(a, 0) - last.get(a, 0)) >= args.stick_step for a in AXES)):
                    lost += bool(state.get("lost")) and not (last or {}).get("lost")
                    write({"t": round(t, 6), **state})
                    events += 1
                    last = state
                    key = ("lost",) if state.get("lost") else step_key(state, args)
                    if key != last_key and not args.quiet:
                        print(f"{t:10.3f}  {'(controller lost)' if state.get('lost') else describe(key)}")
                    last_key = key
                if keys and _key_waiting(keys):
                    ch = keys.getwch().lower()
                    if ch == "q":
                        break
                    if ch == "m":
                        marks += 1
                        write({"type": "mark", "t": round(t, 6), "n": marks})
                        print(f"{t:10.3f}  --- mark {marks} ---")
                due += period
                delay = due - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
                else:
                    due = time.perf_counter()
        except KeyboardInterrupt:
            pass
        finally:
            winmm.timeEndPeriod(1)
            t = time.perf_counter() - start
            write({"type": "end", "t": round(t, 6), "polls": polls, "events": events,
                   "marks": marks, "lost": lost})
    rate = polls / t if t else 0
    print(f"Stopped after {t:.1f} s: {events} changes, {marks} marks, polled at {rate:.0f} Hz.")
    if lost:
        print(f"The controller disconnected {lost} time(s) during the take.")


def cmd_bursts(args):
    header, states, marks, end = load_log(args.log)
    steps = segments(states, 0.0, end, args)
    found = bursts(steps, args.gap)
    print(f"{args.log}: {header.get('device', '?')}, {end:.1f} s, recorded {header.get('started', '?')}")
    for n, t in sorted(marks.items()):
        print(f"  mark {n} at {t:.3f} s")
    if not found:
        print("  no activity")
    for n, (a, b) in enumerate(found, 1):
        inside = trim(segments(states, a, b, args))
        print(f"  #{n}: {a:8.3f} - {b:8.3f} s  ({b - a:.3f} s, {len(inside)} steps)")


def match_steps(a, b):
    matcher = difflib.SequenceMatcher(None, [s.key for s in a], [s.key for s in b], autojunk=False)
    rows = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            rows += [(i1 + k, j1 + k) for k in range(i2 - i1)]
        else:
            rows += [(i, None) for i in range(i1, i2)] + [(None, j) for j in range(j1, j2)]
    return rows


def fit(points):
    """Least-squares line b = slope * a + offset through matched step starts."""
    if not points:
        return 1.0, 0.0
    xs, ys = zip(*points)
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    var = sum((x - mx) ** 2 for x in xs)
    if len(points) < 2 or var == 0:
        return 1.0, my - mx
    slope = sum((x - mx) * (y - my) for x, y in points) / var
    return slope, my - slope * mx


def analyze(take_a, take_b):
    a, b = take_a.steps, take_b.steps
    rows = match_steps(a, b)
    oa, ob = take_a.origin, take_b.origin
    pairs = [(a[i], b[j]) for i, j in rows if i is not None and j is not None]
    slope, offset = fit([(sa.start - oa, sb.start - ob) for sa, sb in pairs])
    start_err = [abs((sb.start - ob) - (slope * (sa.start - oa) + offset)) * 1000 for sa, sb in pairs]
    dur_err = [(sb.length - sa.length) * 1000 for sa, sb in pairs]
    span = lambda steps, o: (steps[-1].end - o) if steps else 0.0
    summary = {
        "a": {"take": take_a.spec, "steps": len(a), "active_s": span(a, oa), "from_s": oa},
        "b": {"take": take_b.spec, "steps": len(b), "active_s": span(b, ob), "from_s": ob},
        "matched": len(pairs),
        "missing_in_b": sum(1 for i, j in rows if j is None),
        "extra_in_b": sum(1 for i, j in rows if i is None),
        "same_order": len(pairs) == len(a) == len(b),
        "speed": slope, "offset_ms": offset * 1000,
        "start_error_ms": {"median": statistics.median(start_err), "max": max(start_err)} if start_err else None,
        "duration_error_ms": ({"median": statistics.median(map(abs, dur_err)), "max": max(map(abs, dur_err)),
                               "mean": statistics.fmean(dur_err)} if dur_err else None),
    }
    table = []
    for i, j in rows:
        sa = a[i] if i is not None else None
        sb = b[j] if j is not None else None
        row = {"input": describe((sa or sb).key)}
        if sa:
            row.update(a_start=sa.start - oa, a_len=sa.length)
        if sb:
            row.update(b_start=sb.start - ob, b_len=sb.length)
        if sa and sb:
            row.update(d_start_ms=((sb.start - ob) - (sa.start - oa)) * 1000,
                       d_len_ms=(sb.length - sa.length) * 1000)
        table.append(row)
    notes = []
    if len(a) > 40:
        notes.append(f"A has {len(a)} steps. The G01 screen firmware keeps at most 40 steps per macro; "
                     "the Manba's limit is not confirmed.")
    if not a:
        notes.append("A has no input at all. On stock V2.21 that is expected while the screen menu is open.")
    if not b:
        notes.append("B has no input at all.")
    return summary, table, notes


def fmt_ms(value):
    return "" if value is None else f"{value:+7.1f}"


def print_report(summary, table, notes):
    for side in "ab":
        s = summary[side]
        print(f"{side.upper()}: {s['take']}: {s['steps']} steps, {s['active_s']:.3f} s active, from {s['from_s']:.3f} s")
    print(f"Order: {summary['matched']} matched, {summary['missing_in_b']} missing in B, "
          f"{summary['extra_in_b']} extra in B -> {'same steps in the same order' if summary['same_order'] else 'DIFFERENT'}")
    if summary["start_error_ms"]:
        print(f"Timing: B runs at {summary['speed']:.4f} x A's speed, offset {summary['offset_ms']:+.1f} ms; "
              f"step starts after that fit: median {summary['start_error_ms']['median']:.1f} ms, "
              f"max {summary['start_error_ms']['max']:.1f} ms")
        d = summary["duration_error_ms"]
        print(f"Durations: B - A median |{d['median']:.1f}| ms, max |{d['max']:.1f}| ms, mean {d['mean']:+.1f} ms")
    print()
    print(f"{'#':>3}  {'input':<28}{'A start':>9}{'A len':>9}{'B start':>9}{'B len':>9}{'d start':>9}{'d len':>9}")
    print(f"{'':>3}  {'':<28}{'s':>9}{'ms':>9}{'s':>9}{'ms':>9}{'ms':>9}{'ms':>9}")
    for n, row in enumerate(table, 1):
        sec = lambda k: f"{row[k]:9.3f}" if k in row else f"{'-':>9}"
        ms = lambda k: f"{row[k] * 1000:9.1f}" if k in row else f"{'-':>9}"
        print(f"{n:>3}  {row['input'][:27]:<28}{sec('a_start')}{ms('a_len')}{sec('b_start')}{ms('b_len')}"
              f"{fmt_ms(row.get('d_start_ms')):>9}{fmt_ms(row.get('d_len_ms')):>9}")
    for note in notes:
        print("note:", note)


def html_report(take_a, take_b, summary, table, notes, trigger):
    lanes = sorted({label for take in (take_a, take_b) for s in take.steps for label in s.key}, key=label_order)
    spans = {}
    for side, take in (("a", take_a), ("b", take_b)):
        o = take.origin
        for label in lanes:
            runs = []
            for s in take.steps:
                if label in s.key:
                    if runs and abs(runs[-1][1] - (s.start - o)) < 1e-9:
                        runs[-1][1] = s.end - o
                    else:
                        runs.append([s.start - o, s.end - o])
            spans[side, label] = runs
    total = max(summary["a"]["active_s"], summary["b"]["active_s"], 0.001)
    left, width, row_h, top = 96, 1000, 26, 24
    plot = width - left - 16
    x = lambda t: left + t / total * plot
    height = top + row_h * max(len(lanes), 1) + 30
    tick = next(s for s in (0.01, 0.02, 0.05, 0.1, 0.2, 0.25, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300, 600)
                if total / s <= 10) if total <= 6000 else 600
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Timeline of each input: '
             f'take A above, take B below each lane, times from each take\'s first step">']
    t = 0.0
    while t <= total + 1e-9:
        parts.append(f'<line class="grid" x1="{x(t):.1f}" x2="{x(t):.1f}" y1="{top - 6}" y2="{height - 24}"/>'
                     f'<text class="tick" x="{x(t):.1f}" y="{height - 8}" text-anchor="middle">{t:g} s</text>')
        t += tick
    for n, label in enumerate(lanes):
        y = top + n * row_h
        parts.append(f'<text class="lane" x="{left - 8}" y="{y + row_h / 2 + 4:.1f}" text-anchor="end">'
                     f'{html.escape(label)}</text>')
        for side, dy in (("a", 3), ("b", 13)):
            for a, b in spans[side, label]:
                w = max(x(b) - x(a), 1.5)
                tip = f"{side.upper()} · {label} · {a:.3f}–{b:.3f} s ({(b - a) * 1000:.0f} ms)"
                parts.append(f'<rect class="{side}" x="{x(a):.1f}" y="{y + dy}" width="{w:.1f}" height="9" rx="2">'
                             f'<title>{html.escape(tip)}</title></rect>')
    parts.append("</svg>")
    svg = "".join(parts)

    def cell(row, key, scale=1.0, digits=3, signed=False):
        if key not in row:
            return "<td class=none>–</td>"
        v = row[key] * scale
        return f"<td>{v:+.1f}</td>" if signed else f"<td>{v:.{digits}f}</td>"

    rows = "".join(
        f"<tr class=\"{'' if 'd_start_ms' in r else 'miss'}\"><td>{n}</td><td class=in>{html.escape(r['input'])}</td>"
        f"{cell(r, 'a_start')}{cell(r, 'a_len', 1000, 1)}{cell(r, 'b_start')}{cell(r, 'b_len', 1000, 1)}"
        f"{cell(r, 'd_start_ms', signed=True)}{cell(r, 'd_len_ms', signed=True)}</tr>"
        for n, r in enumerate(table, 1))
    s = summary
    verdict = "Same steps in the same order" if s["same_order"] else (
        f"Different: {s['missing_in_b']} step(s) missing in B, {s['extra_in_b']} extra")
    timing = ""
    if s["start_error_ms"]:
        timing = (f"<li>B runs at <b>{s['speed']:.4f}×</b> A's speed (offset {s['offset_ms']:+.1f} ms); after that, "
                  f"step starts differ by median <b>{s['start_error_ms']['median']:.1f} ms</b>, "
                  f"max {s['start_error_ms']['max']:.1f} ms</li>"
                  f"<li>Step lengths B − A: median |{s['duration_error_ms']['median']:.1f}| ms, "
                  f"max |{s['duration_error_ms']['max']:.1f}| ms, mean {s['duration_error_ms']['mean']:+.1f} ms</li>")
    note_html = "".join(f"<li>{html.escape(n)}</li>" for n in notes)
    take_line = lambda k: (f"{html.escape(s[k]['take'])}: {s[k]['steps']} steps, "
                           f"{s[k]['active_s']:.3f} s, from {s[k]['from_s']:.3f} s in the log")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pad take comparison</title>
<style>
:root{{color-scheme:light dark;--bg:#fff;--fg:#1d1d1d;--muted:#666;--rule:#e3e3e3;--a:#257de0;--b:#f47230}}
@media (prefers-color-scheme:dark){{:root{{--bg:#191919;--fg:#efefef;--muted:#9c9c9c;--rule:#333;--a:#338ced;--b:#e76624}}}}
body{{background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,sans-serif;max-width:1040px;margin:24px auto;padding:0 16px}}
h1{{font-size:20px;margin:0 0 4px}} .muted{{color:var(--muted)}} ul{{padding-left:20px}}
.legend span{{display:inline-flex;align-items:center;gap:6px;margin-right:18px}}
.legend i{{width:14px;height:9px;border-radius:2px;display:inline-block}}
svg{{width:100%;height:auto;margin:8px 0 16px}} svg text{{fill:currentColor;font-size:12px}}
.grid{{stroke:var(--rule)}} .tick{{fill:var(--muted)!important}} rect.a{{fill:var(--a)}} rect.b{{fill:var(--b)}}
table{{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}}
th,td{{padding:3px 8px;border-bottom:1px solid var(--rule);text-align:right}} th{{font-weight:600}}
td.in,th.in{{text-align:left}} tr.miss td{{color:var(--muted);font-style:italic}} td.none{{color:var(--muted)}}
</style></head><body>
<h1>Pad take comparison</h1>
<p class="muted">Steps are what a macro step can hold: buttons, an 8-way direction per stick, triggers past
{trigger:.0%}. Times start at each take's first step. Polling jitter is about 1–2 ms.</p>
<p class="legend"><span><i style="background:var(--a)"></i>A (upper bar): {take_line('a')}</span><br>
<span><i style="background:var(--b)"></i>B (lower bar): {take_line('b')}</span></p>
<ul><li><b>{verdict}</b> ({s['matched']} matched)</li>{timing}{note_html}</ul>
{svg}
<table><thead><tr><th>#</th><th class=in>Input</th><th>A start (s)</th><th>A length (ms)</th>
<th>B start (s)</th><th>B length (ms)</th><th>Δ start (ms)</th><th>Δ length (ms)</th></tr></thead>
<tbody>{rows}</tbody></table>
</body></html>
"""


def cmd_compare(args):
    take_a, take_b = Take(args.a, args), Take(args.b, args)
    summary, table, notes = analyze(take_a, take_b)
    print_report(summary, table, notes)
    if args.html:
        page = html_report(take_a, take_b, summary, table, notes, args.trigger)
        Path(args.html).write_text(page, encoding="utf-8")
        print(f"\nWrote {args.html}")
    if args.json:
        Path(args.json).write_text(json.dumps({"summary": summary, "steps": table, "notes": notes}, indent=1),
                                   encoding="utf-8")
        print(f"Wrote {args.json}")


# --------------------------------------------------------------------------- a take as a macro

MACRO_HOLD = {"A": "a", "B": "b", "X": "x", "Y": "y", "LB": "lb", "RB": "rb", "LT": "lt", "RT": "rt",
              "LS": "ls", "RS": "rs", "Up": "up", "Down": "down", "Left": "left", "Right": "right"}
MACRO_ORDER = list(MACRO_HOLD.values())
MACRO_DIR = {"U": "up", "UL": "up-left", "L": "left", "DL": "down-left", "D": "down", "DR": "down-right",
             "R": "right", "UR": "up-right"}
MACRO_STEPS, MACRO_UNIT, MACRO_LONGEST = 40, 5, 0xFFFF * 5


def macro_steps(steps):
    """(macro steps for the tool's Macros tab, inputs a macro can't hold) from a take's steps.

    A macro step holds buttons, the D-pad, fully pressed triggers and one of eight full-tilt
    directions per stick, for a multiple of 5 ms. The controller plays each step about 5 ms longer
    than it says (seen in the emulator), so that much is taken off: the macro plays as logged.
    """
    out, dropped = [], set()
    for step in steps:
        st = {"hold": []}
        for label in step.key:
            if label in MACRO_HOLD:
                st["hold"].append(MACRO_HOLD[label])
            elif label[:2] in ("L:", "R:"):
                st["left_stick" if label[0] == "L" else "right_stick"] = MACRO_DIR[label[2:]]
            else:
                dropped.add(label)
        st["hold"].sort(key=MACRO_ORDER.index)
        ms = step.length * 1000
        same = out and {k: v for k, v in out[-1].items() if k != "_ms"} == st
        if same:                                       # equal once an input was dropped: one step
            out[-1]["_ms"] += ms
        else:
            out.append(dict(st, _ms=ms))
    while out and not (out[0]["hold"] or len(out[0]) > 2):
        out.pop(0)
    while out and not (out[-1]["hold"] or len(out[-1]) > 2):
        out.pop()
    for st in out:
        ms = st.pop("_ms")
        st["ms"] = min(MACRO_LONGEST, max(MACRO_UNIT, round((ms - MACRO_UNIT) / MACRO_UNIT) * MACRO_UNIT))
    return out, sorted(dropped, key=label_order)


class MacroRecorder:
    """A macro recorded live: feed it what the controller reads. It starts at the first input and
    ends after ``quiet`` seconds with nothing held (that tail is not part of the macro), at a full
    macro, or when finish() is called."""

    def __init__(self, quiet=5.0, deadzone=0.5, trigger=0.5, min_ms=4.0):
        self.opts = argparse.Namespace(deadzone=deadzone, trigger=trigger, min_ms=min_ms, ignore=[], gap=quiet)
        self.quiet = quiet
        self.changes = []                  # (t, state) at every change of what is held
        self.started = self.last_input = None
        self.held, self.done, self.full = (), False, False
        self._steps = ([], [])

    def feed(self, t, state):
        """One reading at ``t`` seconds (None: the controller is gone). False once it has ended."""
        if self.done:
            return False
        key = step_key(state, self.opts)
        if self.started is None:
            if not key:
                return True
            self.started = t
        if key:
            self.last_input = t
        if key != self.held or not self.changes:
            self.held = key
            self.changes.append((t, state))
            self._steps = self._convert(t)
            if len(self._steps[0]) > MACRO_STEPS:
                self.full = True
                self.finish()
        elif not key and t - self.last_input >= self.quiet:
            self.finish()
        return not self.done

    def finish(self):
        """End now. What was held last counts up to the last reading that still had it."""
        self.done = True
        if self.started is not None:
            self._steps = self._convert(self.last_input)

    def _convert(self, end):
        return macro_steps(trim(segments(self.changes, self.started, max(end, self.started), self.opts)))

    @property
    def steps(self):
        """The macro steps so far (while recording, the step being held is not counted in full)."""
        steps = self._steps[0][:MACRO_STEPS]
        while steps and not (steps[-1]["hold"] or len(steps[-1]) > 2):     # a full macro cut at a pause
            steps = steps[:-1]
        return steps

    @property
    def dropped(self):
        """Inputs that were pressed but that a macro can't hold (Back, Start, Guide)."""
        return self._steps[1]


def cmd_macro(args):
    take = Take(args.take, args)
    steps, dropped = macro_steps(take.steps)
    if not steps:
        raise SystemExit(f"{args.take}: nothing a macro can hold was pressed.")
    if len(steps) > MACRO_STEPS:
        raise SystemExit(f"{args.take}: {len(steps)} steps, a macro holds {MACRO_STEPS}. Pick a shorter part "
                         "(file.jsonl@from:to) or raise --min-ms.")
    import mods                                    # the tool's macro text (tools/mods.py)
    steps = mods._check(mods.BY_KEY["macros"], {"m1": steps})["m1"]
    out = Path(args.out)
    if out.exists() and not args.force:
        raise SystemExit(f"{out} exists (use --force to overwrite).")
    out.write_text(mods.macro_text(steps), encoding="utf-8")
    for n, st in enumerate(steps, 1):
        sticks = [f"{side} stick {st[key]}" for side, key in (("left", "left_stick"), ("right", "right_stick")) if key in st]
        print(f"  {n:2}  {st['ms']:6} ms  {' + '.join(st['hold'] + sticks) or 'nothing'}")
    total = sum(st["ms"] + MACRO_UNIT for st in steps) / 1000
    print(f"Wrote {out}: {len(steps)} steps, {total:.2f} s. In the tool's macros folder it shows on the Macros tab.")
    if dropped:
        print(f"Left out, a macro can't hold them: {', '.join(dropped)}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def step_options(p):
        p.add_argument("--deadzone", type=float, default=0.5, help="stick distance that counts as a direction (0-1, default 0.5)")
        p.add_argument("--trigger", type=float, default=0.5, help="trigger travel that counts as pressed (default 0.5)")
        p.add_argument("--min-ms", type=float, default=4.0, help="ignore steps shorter than this (default 4 ms)")
        p.add_argument("--ignore", action="append", default=[], metavar="INPUT",
                       help="leave an input out of the steps, e.g. the button that starts the macro (repeatable)")
        p.add_argument("--gap", type=float, default=2.0, help="idle seconds that separate bursts (default 2)")

    p = commands.add_parser("list", help="show the controllers this PC sees")
    p.set_defaults(func=cmd_list)

    p = commands.add_parser("record", help="log every input change with a timestamp")
    p.add_argument("output", help="new .jsonl log file")
    p.add_argument("--backend", choices=("auto", "xinput", "joystick"), default="auto")
    p.add_argument("--index", type=int, help="controller number from `list`")
    p.add_argument("--joystick-axes", default="lx=x,ly=-y,rx=z,ry=-r",
                   help="joystick backend axis mapping (default lx=x,ly=-y,rx=z,ry=-r)")
    p.add_argument("--seconds", type=float, help="stop after this many seconds")
    p.add_argument("--rate", type=float, default=1000, help="polls per second (default 1000)")
    p.add_argument("--stick-step", type=float, default=0.01, help="smallest stick/trigger change logged (default 0.01)")
    p.add_argument("--note", help="free text stored in the log header (firmware, test name, ...)")
    p.add_argument("--quiet", action="store_true", help="don't print each step")
    p.add_argument("--force", action="store_true", help="overwrite an existing log")
    step_options(p)
    p.set_defaults(func=cmd_record)

    p = commands.add_parser("bursts", help="list marks and bursts of activity in a log")
    p.add_argument("log")
    step_options(p)
    p.set_defaults(func=cmd_bursts)

    p = commands.add_parser("compare", help="compare two takes step by step")
    p.add_argument("a", help="reference take, e.g. take.jsonl#1 (what you pressed)")
    p.add_argument("b", help="take to check, e.g. take.jsonl#2 (the replay)")
    p.add_argument("--html", help="also write an HTML report with a timeline")
    p.add_argument("--json", help="also write the results as JSON")
    step_options(p)
    p.set_defaults(func=cmd_compare)

    p = commands.add_parser("macro", help="turn a take into a macro text file for the tool's macros folder")
    p.add_argument("take", help="what to turn into a macro, e.g. take.jsonl#2 (the replay of a macro)")
    p.add_argument("--out", required=True, help="new macro text file, e.g. macros/combo.txt")
    p.add_argument("--force", action="store_true", help="overwrite an existing file")
    step_options(p)
    p.set_defaults(func=cmd_macro)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
