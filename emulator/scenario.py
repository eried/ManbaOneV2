"""Scenarios: drive the emulated controller step by step and check what it does, without a window.

A scenario is JSON (or the same dict from Python):

    {"firmware": {"settings": {...}},          # tool settings, built now; or "stock", or "path/to/updater.exe"
     "steps": [
        {"wait": 400},                          # milliseconds of controller time
        {"screen": {"led_mode": "always on", "color": "multicolor", "brightness": 100}},
        {"record": "sweep"},                    # keep every LED frame from here, with what the engine saw
        {"ramp": {"lt": [0, 1]}, "over": 600},
        {"stop": "sweep"},
        {"expect": {"engine": "sweep", "changing": "sweep", "lit": [6, 7, 8, 9, 10]}}]}

Everything is deterministic: time is the emulator's, and inputs change only between steps, so a
scenario gives the same frames on every run and machine.

Steps:
  wait N                     let N ms pass
  press NAME | [NAMES]       hold buttons ("for": N holds them N ms, then lets go)
  release NAME | [..] | "all"
  set {axis: value}          lx ly rx ry (-1..1, +x right, +y up), lt rt (0..1)
  ramp {axis: [from, to]}    move axes in a straight line "over" N ms ("step" ms, default 10)
  motion {"accel": [x y z] g, "gyro": [x y z] dps}
  battery N                  the level the screen reports (percent)
  vbus true|false            USB power
  power true|false           the power switch
  usb "xinput"|"hid"|"switch"|false   as if a PC had (or had not) configured it
  screen {"led_mode": "off"|"always on"|"breathing", "color": NAME, "brightness": 0..100,
          "vibration": 0..5}        what the screen sends for its settings (cmd 01 / 02)
  send {"cmd": N, "payload": [..]}  a raw screen command
  menu [KEYS]                open the menu (hold Home 3 s) then tap keys: up down left right start back
  record NAME / stop NAME    collect LED frames under NAME
  expect {...}               checks; any failure fails the scenario:
     leds [10 colors] | led {"5": "#ff0000"} | lit [LEDs 1..10] | dark [..]
     engine NAME             every frame recorded under NAME equals the LED engine's math for the
                             light mode in use, given what the firmware saw (modded light modes only)
     changing NAME           frames under NAME are not all the same
     steady NAME             frames under NAME are all the same
     xinput {"buttons": [..], "lt": N, ...}
     page NAME               the screen page ("home", "menu", "LED Colors", ...)
     event REGEX             an event ("kind: text", see monitor.py) matching it happened
     no_event REGEX          none did
     healthy true            no crash and no stuck main loop
     status {"battery": N, "charging": bool, "menu_open": bool}
  picture PATH               save the screen and the 10 LEDs as a PNG
"""

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tools")]

import mods  # noqa: E402
from manba import Manba  # noqa: E402
from screen import LED_MODES, MENU_COLORS, Screen  # noqa: E402

SLOT = {(1, True): "led_on_multi", (1, False): "led_on_color", (2, True): "led_breathe_multi",
        (2, False): "led_breathe_color"}
SCALE_TABLE = 0x17DA8          # the stock per-LED brightness, percent, applied after the engine


class Failure(Exception):
    pass


def firmware(spec, base=None):
    """(xcod bytes or None for an updater path, updater path or None, settings or None)."""
    import core
    if spec in (None, "stock"):
        return core.load_xcod(), None, mods.stock_settings()
    if isinstance(spec, str):
        path = Path(spec) if Path(spec).is_absolute() or base is None else Path(base) / spec
        x = core.load_xcod(path)
        return x, path, mods.read(x)
    settings = spec.get("settings")
    if settings is None and "settings_file" in spec:
        f = Path(spec["settings_file"])
        f = f if f.is_absolute() or base is None else Path(base) / f
        settings = json.loads(f.read_text(encoding="utf-8"))
    s = dict(mods.stock_settings(), **(settings or {}))
    x, _ = mods.apply(core.load_xcod(), s)
    return x, None, s


class Run:
    def __init__(self, scenario, base=None, log=None):
        self.sc = scenario
        self.base = base
        self.log = log or (lambda line: None)
        xcod, _, self.settings = firmware(scenario.get("firmware"), base)
        self.engine_version = mods.engine_version(xcod)          # v7 reads M1-M4 from the shift register
        self.e = Manba(xcod=xcod, slice_instr=scenario.get("slice", 10000))
        self.e.boot()
        self.screen = Screen(self.e)
        self.records = {}
        self.results = []          # (step index, description, ok, detail)
        self.scale = None

    # ------------------------------------------------------------------ time
    def run_ms(self, ms):
        for _ in range(int(ms) // 10):
            self.e.run_ms(10)
            self.screen.update()
        if int(ms) % 10:
            self.e.run_ms(int(ms) % 10)
            self.screen.update()

    # ------------------------------------------------------------------ steps
    def step(self, k, st):
        e = self.e
        if "wait" in st:
            self.run_ms(st["wait"])
        elif "press" in st:
            names = [st["press"]] if isinstance(st["press"], str) else st["press"]
            e.press(*names)
            if "for" in st:
                self.run_ms(st["for"])
                e.release(*names)
        elif "release" in st:
            r = st["release"]
            e.release() if r == "all" else e.release(*([r] if isinstance(r, str) else r))
        elif "set" in st:
            e.set_axes(**st["set"])
        elif "ramp" in st:
            over, every = st.get("over", 500), st.get("step", 10)
            n = max(1, over // every)
            for i in range(1, n + 1):
                e.set_axes(**{a: v0 + (v1 - v0) * i / n for a, (v0, v1) in st["ramp"].items()})
                self.run_ms(every)
        elif "motion" in st:
            e.set_motion(**st["motion"])
        elif "battery" in st:
            self.screen.battery = st["battery"]
            self.screen.last_battery_ms = -10_000          # report it now
        elif "vbus" in st:
            e.board.vbus = bool(st["vbus"])
        elif "power" in st:
            e.board.power_on = bool(st["power"])
        elif "usb" in st:
            if st["usb"]:
                e.usb_connect(st["usb"])
            else:
                e.m.w8(0x1101B, 0)
        elif "screen" in st:
            self.set_screen(st["screen"])
        elif "send" in st:
            self.screen.send(st["send"]["cmd"], st["send"].get("payload", []))
        elif "menu" in st:
            self.menu(st["menu"])
        elif "record" in st:
            self.records[st["record"]] = []
            e.recording = self.records[st["record"]]
        elif "stop" in st:
            e.recording = None
        elif "expect" in st:
            for what, want in st["expect"].items():
                self.check(k, what, want)
        elif "picture" in st:
            self.picture(st["picture"])
        else:
            raise ValueError(f"step {k}: unknown {st}")

    def set_screen(self, cfg):
        led = self.screen.led
        if "led_mode" in cfg:
            led["mode"] = [m.lower() for m in LED_MODES].index(cfg["led_mode"].lower())
        if "color" in cfg:
            led["color"] = [c.lower() for c, _ in MENU_COLORS].index(cfg["color"].lower())
        if "brightness" in cfg:
            led["brightness"] = int(cfg["brightness"])
        if {"led_mode", "color", "brightness"} & set(cfg):
            self.screen.send_led()
        if "vibration" in cfg:
            self.screen.rumble = int(cfg["vibration"])
            self.screen.send_rumble()
        self.run_ms(20)                                     # let it go out and be taken

    def menu(self, keys):
        e = self.e
        if self.screen.page not in ("menu",) and self.screen.page != "home":
            pass
        if self.screen.page == "home":
            e.press("home")
            self.run_ms(3100)
            e.release("home")
            self.run_ms(60)
        for key in keys:
            e.press(key)
            self.run_ms(60)
            e.release(key)
            self.run_ms(60)

    # ------------------------------------------------------------------ checks
    def check(self, k, what, want):
        try:
            detail = getattr(self, "check_" + what)(want)
            self.results.append((k, what, True, detail or ""))
            self.log(f"  ok    {what}" + (f": {detail}" if detail else ""))
        except Failure as f:
            self.results.append((k, what, False, str(f)))
            self.log(f"  FAIL  {what}: {f}")

    def leds_now(self):
        return self.e.leds

    def check_leds(self, want):
        if [c.lower() for c in want] != self.leds_now():
            raise Failure(f"LEDs are {' '.join(self.leds_now())}")

    def check_led(self, want):
        for n, c in want.items():
            if self.leds_now()[int(n) - 1] != c.lower():
                raise Failure(f"LED {n} is {self.leds_now()[int(n) - 1]}, not {c}")

    def check_lit(self, want):
        off = [n for n in want if self.leds_now()[n - 1] == "#000000"]
        if off:
            raise Failure(f"LEDs {off} are off: {' '.join(self.leds_now())}")

    def check_dark(self, want):
        on = [n for n in want if self.leds_now()[n - 1] != "#000000"]
        if on:
            raise Failure(f"LEDs {on} are lit: {' '.join(self.leds_now())}")

    def frames(self, name):
        if name not in self.records:
            raise Failure(f"nothing recorded as {name!r}")
        if not self.records[name]:
            raise Failure(f"no LED frames under {name!r}")
        return self.records[name]

    def check_changing(self, name):
        fr = self.frames(name)
        if len({tuple(f["leds"]) for f in fr}) < 2:
            raise Failure(f"all {len(fr)} frames are {' '.join(fr[0]['leds'])}")
        return f"{len({tuple(f['leds']) for f in fr})} different frames of {len(fr)}"

    def check_steady(self, name):
        fr = self.frames(name)
        if len({tuple(f["leds"]) for f in fr}) != 1:
            raise Failure(f"{len({tuple(f['leds']) for f in fr})} different frames")

    def expected(self, f):
        """What the LED engine should send for frame context ``f`` (None: a stock light mode)."""
        mode = f["mode"]
        multi = f["color"] == b"\0\0\0"
        slot = SLOT.get((mode, multi))
        eff = mods._effective(self.settings)
        if slot is None or not eff.get(slot):
            return None
        anim = eff[mods.ANIM_OF[slot]]
        playing, step, count, elapsed, duration = f["macro"]
        progress = mods.macro_progress(playing, step, count, elapsed, duration)
        paddles = mods.paddle_bits(f["m_raw"]) if (self.engine_version or 0) >= 7 else None
        raw = mods.engine_frame(anim, f["t"], f["report"], f["color"], f["brightness"], f["battery"], f["flags"],
                                self.settings.get("menu_colors"), progress, paddles, f.get("charge", 0x0C))
        if self.scale is None:
            self.scale = list(self.e.m.read(SCALE_TABLE, 10))
        return ["#%02x%02x%02x" % tuple(raw[3 * i + j] * self.scale[i] // 100 for j in (1, 0, 2)) for i in range(10)]

    def check_engine(self, name):
        fr = self.frames(name)
        checked = 0
        for f in fr:
            want = self.expected(f)
            if want is None:
                continue
            checked += 1
            if want != f["leds"]:
                bad = [i + 1 for i in range(10) if want[i] != f["leds"][i]]
                raise Failure(f"t={f['t']} ms (LT {f['report'][8]}, RT {f['report'][9]}): LEDs {bad} are "
                              f"{' '.join(f['leds'][i - 1] for i in bad)}, the engine's math gives "
                              f"{' '.join(want[i - 1] for i in bad)}")
        if not checked:
            raise Failure(f"none of the {len(fr)} frames is from a modded light mode")
        return f"{checked} frames match"

    def check_event(self, pattern):
        """An event whose "kind: text" matches the regular expression happened since the start."""
        rx = re.compile(pattern)
        for t, kind, text, _ in self.e.events:
            if rx.search(f"{kind}: {text}"):
                return f"at {t} ms: {kind}: {text}"
        raise Failure(f"no event matches {pattern!r}")

    def check_no_event(self, pattern):
        rx = re.compile(pattern)
        for t, kind, text, _ in self.e.events:
            if rx.search(f"{kind}: {text}"):
                raise Failure(f"at {t} ms: {kind}: {text}")

    def check_healthy(self, want=True):
        """No crash and no stuck main loop so far."""
        bad = [f"{t} ms {kind}: {text}" for t, kind, text, _ in self.e.events if kind in ("crash", "stuck")]
        if bad:
            raise Failure("; ".join(bad[:3]))
        return f"{self.e.now} ms without a crash or a stuck main loop"

    def check_xinput(self, want):
        x = self.e.xinput()
        for key, v in want.items():
            got = sorted(x["buttons"]) if key == "buttons" else x[key]
            if key == "buttons":
                v = sorted(v)
            if got != v:
                raise Failure(f"{key} is {got}, not {v}")

    def check_page(self, want):
        if self.screen.page != want:
            raise Failure(f"the screen shows {self.screen.page!r}")

    def check_status(self, want):
        f = self.e.screen_frames[-1]
        got = {"battery": f[2], "charging": f[3] == 2, "menu_open": bool(f[19] & 1)}
        for key, v in want.items():
            if got[key] != v:
                raise Failure(f"{key} is {got[key]}, not {v}")

    # ------------------------------------------------------------------ output
    def picture(self, path):
        from PIL import Image, ImageDraw
        scr = self.screen.render()
        im = Image.new("RGB", (scr.width, scr.height + 40), "#16181d")
        im.paste(scr, (0, 0))
        d = ImageDraw.Draw(im)
        for i, c in enumerate(self.e.leds):
            x = 16 + 30 * i
            d.ellipse((x, scr.height + 8, x + 24, scr.height + 32), fill=c, outline="#555")
        p = Path(path) if Path(path).is_absolute() or self.base is None else Path(self.base) / path
        im.save(p)

    def run(self):
        for k, st in enumerate(self.sc.get("steps", [])):
            self.log(f"[{self.e.now:6d} ms] {json.dumps(st)[:100]}")
            self.step(k, st)
        failed = [r for r in self.results if not r[2]]
        return not failed


def run_file(path, log=print):
    path = Path(path)
    sc = json.loads(path.read_text(encoding="utf-8"))
    r = Run(sc, base=path.parent, log=log)
    ok = r.run()
    return ok, r
