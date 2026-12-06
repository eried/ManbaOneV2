"""The screen chip, rebuilt: its firmware is not available, so this is a model of what it shows and
sends, from the controller itself (photos, a review) and the link protocol (firmware/MAP.md 2).

It reads the main chip's 21-byte status frames (buttons, sticks, battery, mode) and answers with the
same commands the real screen sends (LED settings, rumble strength, menu open, battery level).

Pages: boot (faint logo), home (logo top left, connection and battery top right, dots that become
the big logo, "Press [home] 3s to enter menu"), and after holding Home 3 s the menu: Pairing on top,
Mode and Settings, then Display, More and Help. D-pad moves, + (Start) picks, - (Back) goes back.

What each menu entry sends is the protocol as the main firmware reads it; the exact values the real
screen uses are not captured yet [I].

Settings (Button mapping, Joystick, Trigger) and Mode: the commands are the firmware's own, each
byte checked by sending it to the running firmware and reading the XInput report. How the real
pages look, their steps and limits, and what a "Config" holds are not known [I]: here a Config is
a set of the Settings (vibration, mapping, sticks, triggers) that the screen keeps and sends when
it is picked.
"""

import math

from PIL import Image, ImageDraw, ImageFont

from monitor import MAP_BUTTONS, MAP_CODES

W, H = 320, 240
BG, FG, DIM, ACCENT, TEAL = "#101216", "#e8e8e8", "#7a7f88", "#f0a020", "#5fb8a8"
GOLD, TILE = "#e8b830", "#2a2d33"
MENU_COLORS = [("Red", (255, 0, 0)), ("Orange", (255, 16, 0)), ("Yellow", (255, 255, 0)), ("Green", (0, 255, 0)),
               ("Cyan", (0, 255, 255)), ("Blue", (0, 1, 255)), ("Purple", (255, 0, 255)), ("Multicolor", (0, 0, 0))]
SHOWN = {"Orange": "#ff8000", "Blue": "#0040ff", "Purple": "#d000ff", "Multicolor": None}
LED_MODES = ["Off", "Always on", "Breathing"]          # cmd 01 p0: 0 off, 1 static, 2 effect
HOLD_MS = 3000
BOOT_MS, DOTS_MS = 800, 1200     # faint logo, then the dots before the big logo [I: guessed, not timed]
USB_POWER = (2, 4)               # status byte 3 with USB power in: 2 charging, 4 fully charged (12 on battery)
OFF_MS = 2000                    # "Switching off" shown before the screen sends power off [I: not timed]
SEND_GAP_MS = 10

# cmd 05, button mapping (monitor.py): the 16 buttons in the record's order, then Home as a target
MAP_TARGETS = [(MAP_CODES[code], code) for code in (1, 2, 3, 4, 5, 6, 7, 8, 0x0D, 0x0E, 0x0F, 0x10, 0x0B, 0x0C,
                                                    0x5D, 0x5E, 0x11)]
# cmd 06, per stick: inner dead zone %, outer dead zone %, two curve knots (x, y of 255), flags
# (bit 3: use these knots; clear: the firmware's own curve). Past these limits the firmware's math
# wraps around (inner 90 or outer 50 give small values at full tilt).
CURVES = [("Default", None), ("Linear", (0x55, 0x55, 0xAA, 0xAA)), ("Precise", (0x55, 0x2B, 0xAA, 0x80)),
          ("Quick", (0x55, 0x80, 0xAA, 0xD5))]      # the names and the last two curves are made up [I]
STICK_INNER_MAX, STICK_OUTER_MAX = 50, 40
# cmd 07, per trigger: where it starts %, where it is fully pressed %, then 55 55 aa aa 00.
# 10 and 94 are what the firmware starts with (it keeps them as 2 x start and 2 x (100 - end)).
TRIGGER_START, TRIGGER_END = 10, 94
CONFIGS = ["Config 1", "Config 2", "Config 3", "Switch"]


def new_config():
    return {"rumble": 3, "map": list(range(16)),                      # each button sends itself
            "sticks": [{"inner": 0, "outer": 0, "curve": 0} for _ in range(2)],
            "triggers": [{"start": TRIGGER_START, "end": TRIGGER_END} for _ in range(2)]}

# status frame byte 14 (hat): up 02, down 01, left 08, right 04, home 10, capture 20; byte 13: back 04, start 08
KEYS = {"up": (14, 0x02), "down": (14, 0x01), "left": (14, 0x08), "right": (14, 0x04), "home": (14, 0x10),
        "back": (13, 0x04), "start": (13, 0x08), "a": (12, 0x01), "b": (12, 0x02), "x": (12, 0x08)}


def _font(size, bold=False):
    for name in (("segoeuib.ttf" if bold else "segoeui.ttf"), "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


class Screen:
    def __init__(self, manba, battery=100):
        self.e = manba
        self.battery = battery
        self.page = "boot"
        self.t0 = None
        self.sel = 0
        self.stack = []
        self.held = set()
        self.home_since = None
        self.off_at = None           # when this screen sends power off (the main chip asked for it)
        self.frame = bytes(21)
        self.seen = 0
        self.led = {"mode": 1, "color": 7, "brightness": 100}     # Always on, multicolor, 100 %
        self.configs = [new_config() for _ in CONFIGS]            # kept by the screen [I]
        self.config = 0
        self.calibrating = False
        self.sent = []                                             # (time, cmd, payload) for the log
        self.f_small, self.f_mid, self.f_big = _font(13), _font(17, True), _font(22, True)
        self.f_row = _font(14, True)
        self.last_battery_ms = -10_000
        self.queue = []
        self.last_sent = -10_000

    # ------------------------------------------------------------------ the link
    def send(self, cmd, payload):
        """Queue a command; one goes out every SEND_GAP_MS, as the main chip takes one frame at a time
        (a second frame right behind the first would overwrite it before the main loop reads it)."""
        self.queue.append((cmd, bytes(payload)))

    def flush(self):
        now = self.e.now
        if self.queue and now - self.last_sent >= SEND_GAP_MS:
            cmd, payload = self.queue.pop(0)
            self.e.send_screen(cmd, payload)
            self.last_sent = now
            self.sent.append((now, cmd, payload))
            del self.sent[:-30]

    def send_led(self):
        name, rgb = MENU_COLORS[self.led["color"]]
        mode = self.led["mode"]
        bright = round(self.led["brightness"] * 255 / 100)
        self.send(0x01, [mode, *rgb, 0, 0, bright])

    def send_rumble(self):
        pct = self.rumble * 20
        self.send(0x02, [pct, pct, 0, 0, 0, 0])

    @property
    def cfg(self):
        return self.configs[self.config]

    @property
    def rumble(self):                                              # of 5
        return self.cfg["rumble"]

    @rumble.setter
    def rumble(self, level):
        self.cfg["rumble"] = level

    def send_mapping(self):
        self.send(0x05, [0x10] + [MAP_TARGETS[k][1] for k in self.cfg["map"]] + [0] * 16)

    def send_sticks(self):
        out = []
        for stick in self.cfg["sticks"]:
            knots = CURVES[stick["curve"]][1]
            out += [stick["inner"], stick["outer"], *(knots or CURVES[1][1]), 8 if knots else 0]
        self.send(0x06, out)

    def send_triggers(self):
        out = []
        for trigger in self.cfg["triggers"]:
            out += [trigger["start"], trigger["end"], 0x55, 0x55, 0xAA, 0xAA, 0]
        self.send(0x07, out)

    def send_config(self):
        """All the Settings of the current Config, as when it is picked."""
        self.send_rumble()
        self.send_mapping()
        self.send_sticks()
        self.send_triggers()

    # ------------------------------------------------------------------ the Settings pages
    def rows(self, page):
        """(label, value) of each line of a Settings page."""
        c = self.cfg
        if page == "Button mapping":
            return [(name, MAP_TARGETS[c["map"][k]][0]) for k, name in enumerate(MAP_BUTTONS)]
        if page == "Joystick":
            return [row for side, stick in zip(("Left", "Right"), c["sticks"]) for row in (
                (f"{side} dead zone", f"{stick['inner']}%"), (f"{side} outer dead zone", f"{stick['outer']}%"),
                (f"{side} response", CURVES[stick["curve"]][0]))]
        return [row for side, trigger in zip(("LT", "RT"), c["triggers"]) for row in (
            (f"{side} starts at", f"{trigger['start']}%"), (f"{side} fully pressed at", f"{trigger['end']}%"))]

    def change_row(self, page, row, step):
        c = self.cfg
        if page == "Button mapping":
            c["map"][row] = (c["map"][row] + step) % len(MAP_TARGETS)
            self.send_mapping()
        elif page == "Joystick":
            stick, what = c["sticks"][row // 3], row % 3
            if what == 0:
                stick["inner"] = max(0, min(STICK_INNER_MAX, stick["inner"] + 5 * step))
            elif what == 1:
                stick["outer"] = max(0, min(STICK_OUTER_MAX, stick["outer"] + 5 * step))
            else:
                stick["curve"] = (stick["curve"] + step) % len(CURVES)
            self.send_sticks()
        else:
            trigger = c["triggers"][row // 2]
            if row % 2 == 0:
                trigger["start"] = max(0, min(trigger["end"] - 10, trigger["start"] + 5 * step))
            else:
                trigger["end"] = max(trigger["start"] + 10, min(100, trigger["end"] + 5 * step))
            self.send_triggers()

    # ------------------------------------------------------------------ per tick
    def update(self):
        e = self.e
        now = e.now
        if self.t0 is None:
            self.t0 = now
        self.e.board.charge_done = self.battery >= 100         # the charger stops when it is full
        if now - self.last_battery_ms >= 1000:                 # the screen reports the battery level
            self.send(0x0C, [max(0, min(100, int(self.battery)))])
            self.last_battery_ms = now
        self.flush()
        if e.screen_frames:
            self.frame = e.screen_frames[-1]
        pressed = {k for k, (i, m) in KEYS.items() if self.frame[i] & m}
        new = pressed - self.held
        self.held = pressed
        # Status bit 5 (screen_buttons[3]): the main chip wants to be off. It sets it for idle time
        # and low battery (power_flags bit 7, at 0x50236) and while the power switch is OFF. On
        # battery the screen answers with power off (cmd F0), which the main chip carries out
        # [C: F0 -> POWER_OFF]; with USB power in the main chip keeps running and the screen shows
        # the charge, as the real one does (a big battery) [I: its exact look]. The switch back ON
        # clears the bit and the home page returns.
        want_off, charging = bool(self.frame[15] & 0x20), self.frame[3] in USB_POWER
        if self.page == "boot":
            pass
        elif want_off and charging:
            if self.page != "charge":
                self.page, self.stack, self.off_at = "charge", [], None
        elif want_off and self.off_at is None:
            self.off_at, self.page, self.stack = now + OFF_MS, "off", []
        elif not want_off and self.page == "charge":
            self.page = "home"
        if self.off_at is not None and now >= self.off_at:
            self.send(0xF0, [])
            self.off_at = float("inf")                         # once
        if self.page in ("off", "charge"):
            return
        if self.page == "boot" and now - self.t0 > BOOT_MS:
            self.page = "home"
            self.send_led()                                    # its saved LED settings, once booted
            self.send_rumble()
        if "home" in pressed:
            if self.home_since is None:
                self.home_since = now
            elif self.page == "home" and now - self.home_since >= HOLD_MS:
                self.open_menu()
        else:
            self.home_since = None
        for k in ("up", "down", "left", "right", "start", "back", "x"):
            if k in new:
                self.key(k)
        if "home" in new and self.page != "home" and self.page != "boot":
            self.close_menu()

    def open_menu(self):
        self.page, self.sel, self.stack = "menu", 0, []
        self.send(0x0D, [0xAA])                                # menu open: inputs stay off the host

    def close_menu(self):
        if self.calibrating:                                   # Home in the middle of a calibration ends it
            self.send(0x0B, [0, 0])
            self.calibrating = False
        self.page, self.stack = "home", []
        self.send(0x0D, [0x00])

    # ------------------------------------------------------------------ navigation
    MAIN = ["Pairing", "Mode", "Settings", "Display", "More", "Help"]
    # moves on the main grid: Pairing / Mode Settings / Display More Help
    GRID = {0: {"down": 1}, 1: {"up": 0, "right": 2, "down": 3}, 2: {"up": 0, "left": 1, "down": 4},
            3: {"up": 1, "right": 4}, 4: {"up": 2, "left": 3, "right": 5}, 5: {"up": 2, "left": 4}}
    LISTS = {
        "Pairing": ["PC", "Switch", "Android", "TV", "Phone"],
        "Mode": CONFIGS,
        "Settings": ["Vibration", "Button mapping", "Joystick", "Trigger"],
        "Display": ["Brightness", "LED Colors", "LED Modes"],
        "More": ["Language", "Calibrate sticks", "Button test"],
    }
    ROW_PAGES = ("Button mapping", "Joystick", "Trigger")
    VISIBLE_ROWS = 6

    def key(self, k):
        if k == "x":                                           # Reset, on a Config's page
            if self.page in CONFIGS:
                self.configs[self.config] = new_config()
                self.send_config()
            return
        if self.page == "menu":
            if k in ("up", "down", "left", "right"):
                self.sel = self.GRID[self.sel].get(k, self.sel)
            elif k == "start":
                name = self.MAIN[self.sel]
                self.stack.append(("menu", self.sel))
                self.page, self.sel = name, 0
            elif k == "back":
                self.close_menu()
            return
        if self.page in self.LISTS:
            items = self.LISTS[self.page]
            if k == "up":
                self.sel = (self.sel - 1) % len(items)
            elif k == "down":
                self.sel = (self.sel + 1) % len(items)
            elif k == "start":
                self.pick(self.page, items[self.sel])
            elif k == "back":
                self.back()
            return
        if self.page in ("Brightness", "LED Colors", "LED Modes", "Vibration"):
            self.adjust(k)
            return
        if self.page in self.ROW_PAGES:
            n = len(self.rows(self.page))
            if k in ("up", "down"):
                self.sel = (self.sel + (1 if k == "down" else -1)) % n
            elif k in ("left", "right"):
                self.change_row(self.page, self.sel, 1 if k == "right" else -1)
            elif k == "back":
                self.back()
            return
        if k == "back":                                        # Help, Button test, not emulated pages
            if self.page == "Calibrate sticks" and self.calibrating:
                self.send(0x0B, [0, 0])                        # end calibration
                self.calibrating = False
            self.back()
        elif k == "start" and self.page == "Calibrate sticks":
            self.calibrating = not self.calibrating
            self.send(0x0B, [0, 0xAA] if self.calibrating else [0, 0])

    def back(self):
        if self.stack:
            self.page, self.sel = self.stack.pop()
        else:
            self.close_menu()

    def pick(self, group, item):
        self.stack.append((group, self.sel))
        if group == "Pairing":
            mode = self.LISTS["Pairing"].index(item) + 1       # [I] the real numbering is not captured
            self.send(0x0A, [mode, 0xAA])
            self.page, self.note = "Pairing...", f"Pairing as {item}"
        elif group == "Mode":                                  # picking a Config sends its Settings
            self.config = CONFIGS.index(item)
            self.send_config()
            self.page = item
        else:
            self.page = item
            self.sel = {"LED Colors": self.led["color"], "LED Modes": self.led["mode"]}.get(item, 0)

    def adjust(self, k):
        p = self.page
        if k == "back":
            self.back()
            return
        step = {"left": -1, "up": -1, "right": 1, "down": 1}.get(k)
        if step is None:
            return
        if p == "Brightness":
            self.led["brightness"] = max(0, min(100, self.led["brightness"] + 10 * (1 if k in ("right", "up") else -1)))
            self.send_led()
        elif p == "LED Colors":
            self.led["color"] = (self.led["color"] + step) % len(MENU_COLORS)
            self.send_led()
        elif p == "LED Modes":
            self.led["mode"] = (self.led["mode"] + step) % len(LED_MODES)
            self.send_led()
        elif p == "Vibration":
            self.rumble = max(0, min(5, self.rumble + (1 if k in ("right", "up") else -1)))
            self.send_rumble()

    # ------------------------------------------------------------------ drawing
    def render(self):
        if self.e.off:                                           # powered down: the screen is dark
            return Image.new("RGB", (W, H), (0, 0, 0))
        im = Image.new("RGB", (W, H), BG)
        d = ImageDraw.Draw(im)
        now = self.e.now
        if self.page == "boot":
            a = min(1.0, (now - (self.t0 or now)) / 800) * 0.45
            self.logo(d, W // 2, H // 2, 52, a)
            return im
        if self.page == "charge":                                # off, charging: a big battery
            lvl = self.frame[2] if self.frame[2] <= 100 else 0
            x0, y0, x1, y1 = W // 2 - 70, H // 2 - 34, W // 2 + 62, H // 2 + 34
            d.rounded_rectangle((x0, y0, x1, y1), 10, outline=FG, width=4)
            d.rounded_rectangle((x1 + 2, H // 2 - 14, x1 + 12, H // 2 + 14), 3, fill=FG)
            d.rectangle((x0 + 8, y0 + 8, x0 + 8 + (x1 - x0 - 16) * lvl / 100, y1 - 8), fill="#40d070")
            return im
        if self.page == "off":
            self.logo(d, W // 2, 104, 40, 0.5)
            msg = "Switching off"
            d.text(((W - d.textlength(msg, font=self.f_mid)) // 2, 168), msg, fill=FG, font=self.f_mid)
            return im
        if self.page == "home":
            self.header(d)
            since = now - (self.t0 or now) - BOOT_MS
            if since < DOTS_MS:                                  # the waiting dots
                for k in range(5):
                    ph = (since / 300 + k * 0.6) % (2 * math.pi)
                    r = 6 + 3 * math.sin(ph)
                    x = W // 2 - 48 + 24 * k
                    c = ["#ff3030", "#ffa020", "#ffe020", "#30e060", "#3090ff"][k]
                    d.ellipse((x - r, 118 - r, x + r, 118 + r), fill=c)
            else:
                self.logo(d, W // 2, 118, 46, 1.0)
            msg = "Press      3s to enter menu"
            tw = d.textlength(msg, font=self.f_small)
            x0 = (W - tw) // 2
            d.text((x0, 206), msg, fill=DIM, font=self.f_small)
            self.home_icon(d, x0 + d.textlength("Press ", font=self.f_small) + 9, 214)
            return im
        # a Config's page also offers Reset in the header [I: the real screen shows it only sometimes]
        self.menu_header(d, "Menu" if self.page == "menu" else self.page, reset=self.page in CONFIGS)
        if self.page == "menu":                                  # as in photos of the real menu
            boxes = [(14, 42, 306, 74), (14, 82, 156, 176), (164, 82, 306, 176)]
            for k, (name, box) in enumerate(zip(self.MAIN[:3], boxes)):
                on = k == self.sel
                d.rounded_rectangle(box, 9 if k else 16, fill="#16181c" if on else TILE,
                                    outline=GOLD if on else TILE, width=2)
                ink = GOLD if on else FG
                if k == 0:                                       # Pairing: icon and text on the left
                    self.icon(d, name, box[0] + 22, (box[1] + box[3]) // 2, ink)
                    d.text((box[0] + 38, box[1] + 5), name, fill=ink, font=self.f_mid)
                else:                                            # Mode, Settings: icon above the text
                    cx = (box[0] + box[2]) // 2
                    self.icon(d, name, cx, box[1] + 32, ink, big=True)
                    tw = d.textlength(name, font=self.f_mid)
                    d.text((cx - tw / 2, box[1] + 54), name, fill=ink, font=self.f_mid)
            for k, name in enumerate(self.MAIN[3:], 3):          # Display, More, Help: text only
                cx = 58 + 102 * (k - 3)
                on = k == self.sel
                ink = GOLD if on else FG
                tw = d.textlength(name, font=self.f_row)
                self.icon(d, name, int(cx - tw / 2) - 9, 198, ink)
                d.text((cx - tw / 2, 189), name, fill=ink, font=self.f_row)
                if on:
                    d.line((cx - tw / 2, 210, cx + tw / 2, 210), fill=GOLD, width=2)
            return im
        self.title(d, self.page)
        if self.page in self.LISTS:
            for k, item in enumerate(self.LISTS[self.page]):
                y = 62 + 30 * k
                on = k == self.sel
                d.rounded_rectangle((16, y, 304, y + 26), 8, fill=ACCENT if on else "#20242b")
                d.text((28, y + 3), item, fill="#101216" if on else FG, font=self.f_small)
                if self.page == "Mode" and k == self.config:
                    d.text((292 - d.textlength("in use", font=self.f_small), y + 3), "in use",
                           fill="#101216" if on else GOLD, font=self.f_small)
        elif self.page == "Brightness":
            self.bar(d, self.led["brightness"] / 100, f"{self.led['brightness']}%")
        elif self.page == "Vibration":
            self.bar(d, self.rumble / 5, f"{self.rumble} of 5")
        elif self.page == "LED Colors":
            for k, (name, rgb) in enumerate(MENU_COLORS):
                x = 34 + 36 * k
                c = SHOWN.get(name, "#%02x%02x%02x" % rgb)
                if c is None:
                    for j, cc in enumerate(("#ff3030", "#ffe020", "#30e060", "#3090ff")):
                        d.pieslice((x - 13, 120 - 13, x + 13, 120 + 13), 90 * j, 90 * j + 90, fill=cc)
                else:
                    d.ellipse((x - 13, 107, x + 13, 133), fill=c)
                if k == self.led["color"]:
                    d.ellipse((x - 17, 103, x + 17, 137), outline=FG, width=2)
            d.text((16, 160), MENU_COLORS[self.led["color"]][0], fill=FG, font=self.f_mid)
        elif self.page == "LED Modes":
            for k, name in enumerate(LED_MODES):
                y = 70 + 34 * k
                on = k == self.led["mode"]
                d.rounded_rectangle((16, y, 304, y + 28), 8, fill=ACCENT if on else "#20242b")
                d.text((28, y + 4), name, fill="#101216" if on else FG, font=self.f_small)
        elif self.page == "Help":
            self.qr(d, W // 2 - 60, 56, 120)
        elif self.page == "Button test":
            names = ["a", "b", "up", "down", "left", "right", "back", "start", "home"]
            d.text((16, 70), "Held: " + (", ".join(n for n in names if n in self.held) or "none"),
                   fill=FG, font=self.f_small)
            f = self.frame
            d.text((16, 96), f"Sticks  L {f[8]}% {f[9]}%   R {f[10]}% {f[11]}%", fill=DIM, font=self.f_small)
            d.text((16, 116), f"Triggers  {f[16]}% {f[17]}%", fill=DIM, font=self.f_small)
        elif self.page == "Calibrate sticks":
            d.text((16, 80), "Calibrating: move both sticks around, then press +" if self.calibrating
                   else "Press + to start", fill=FG, font=self.f_small)
        elif self.page in self.ROW_PAGES:
            rows = self.rows(self.page)
            first = max(0, min(self.sel - self.VISIBLE_ROWS // 2, len(rows) - self.VISIBLE_ROWS))
            for k, (label, value) in enumerate(rows[first:first + self.VISIBLE_ROWS], first):
                y = 44 + 31 * (k - first)
                on = k == self.sel
                d.rounded_rectangle((16, y, 304, y + 27), 8, fill=ACCENT if on else "#20242b")
                ink = "#101216" if on else FG
                d.text((28, y + 4), label, fill=ink, font=self.f_small)
                value = f"< {value} >" if on else value
                d.text((292 - d.textlength(value, font=self.f_small), y + 4), value, fill=ink, font=self.f_small)
            if len(rows) > self.VISIBLE_ROWS:                    # where this window is in the list
                top = 44 + 182 * first / len(rows)
                d.rounded_rectangle((308, top, 311, top + 182 * self.VISIBLE_ROWS / len(rows)), 2, fill=DIM)
        elif self.page in CONFIGS:
            c = self.cfg
            changed = sum(1 for k, target in enumerate(c["map"]) if target != k)
            lines = [f"Vibration  {c['rumble']} of 5",
                     f"Button mapping  {changed} changed" if changed else "Button mapping  none",
                     "Joystick  " + "   ".join(f"{side} {s['inner']}% / {s['outer']}% {CURVES[s['curve']][0]}"
                                               for side, s in zip("LR", c["sticks"])),
                     "Trigger  " + "   ".join(f"{side} {t['start']}-{t['end']}%"
                                              for side, t in zip(("LT", "RT"), c["triggers"]))]
            d.text((16, 46), "In use", fill=GOLD, font=self.f_mid)
            for k, line in enumerate(lines):
                d.text((16, 78 + 24 * k), line, fill=FG, font=self.f_small)
            d.text((16, 190), "Change these in Settings. X puts them back.", fill=DIM, font=self.f_small)
        elif self.page == "Language":
            d.rounded_rectangle((16, 62, 304, 88), 8, fill=ACCENT)
            d.text((28, 65), "English", fill="#101216", font=self.f_small)
            d.text((16, 104), "The real screen has five languages, as pictures", fill=DIM, font=self.f_small)
            d.text((16, 122), "in its own firmware. Only English is rebuilt here.", fill=DIM, font=self.f_small)
        else:
            d.text((16, 80), getattr(self, "note", ""), fill=DIM, font=self.f_small)
        return im

    def header(self, d):
        self.logo(d, 18, 16, 9, 1.0)
        d.text((32, 7), "Manba", fill=FG, font=self.f_small)
        f = self.frame
        mode, link = f[4], f[5]
        label = {0x5B: "PC", 0x5A: "PC", 0x59: "Switch"}.get(mode, "BT") if link == 4 else "BT"
        x = 252
        cx, cy = x - 26, 15
        if link == 4:                                                     # wired: a small plug
            d.rectangle((cx - 4, cy - 6, cx + 4, cy + 1), outline=FG, width=2)
            d.line((cx - 2, cy - 9, cx - 2, cy - 6), fill=FG, width=2)
            d.line((cx + 2, cy - 9, cx + 2, cy - 6), fill=FG, width=2)
            d.line((cx, cy + 1, cx, cy + 7), fill=FG, width=2)
        else:                                                             # wireless: the Bluetooth rune
            d.line([(cx - 4, cy - 3), (cx + 4, cy + 3), (cx, cy + 7), (cx, cy - 7), (cx + 4, cy - 3), (cx - 4, cy + 3)],
                   fill=FG, width=2, joint="curve")
        d.text((x - 18, 6), label, fill=FG, font=self.f_small)
        lvl = f[2] if f[2] <= 100 else 0
        d.rounded_rectangle((276, 9, 306, 22), 3, outline=FG)
        d.rectangle((306, 13, 308, 18), fill=FG)
        # the fill is the level: green while USB power is in (charging), white on battery
        d.rectangle((278, 11, 278 + 26 * lvl / 100, 20), fill="#40d070" if f[3] in USB_POWER else FG)

    def title(self, d, text):
        pass                                                     # the header shows it

    def menu_header(self, d, text, reset=False):
        self.logo(d, 16, 16, 9, 1.0)
        d.text((31, 6), text, fill=FG, font=self.f_small)
        keys = ([("x", "Reset")] if reset else []) + [("-", "Back"), ("+", "Yes")]
        x = 216 - (60 if reset else 0)
        for sign, word in keys:
            d.ellipse((x, 8, x + 15, 23), fill="#5a5e66")
            if sign == "x":                                      # a small X drawn, the font's is off-center
                d.line((x + 5, 12, x + 10, 19), fill=FG, width=2)
                d.line((x + 10, 12, x + 5, 19), fill=FG, width=2)
            else:
                d.text((x + 4 if sign == "+" else x + 5, 5), sign, fill=FG, font=self.f_small)
            d.text((x + 19, 6), word, fill=DIM, font=self.f_small)
            x += 60 if sign == "x" else 52
        d.line((10, 31, 310, 31), fill=GOLD, width=2)

    def icon(self, d, name, cx, cy, ink, big=False):
        r = 11 if big else 6
        if name == "Pairing":                                    # share-like: three linked dots
            for dx, dy in ((-4, 0), (4, -4), (4, 4)):
                d.ellipse((cx + dx - 2, cy + dy - 2, cx + dx + 2, cy + dy + 2), fill=ink)
            d.line((cx - 4, cy, cx + 4, cy - 4), fill=ink)
            d.line((cx - 4, cy, cx + 4, cy + 4), fill=ink)
        elif name == "Mode":                                     # four dots in a circle
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ink)
            for dx, dy in ((-4, -4), (4, -4), (-4, 4), (4, 4)):
                d.ellipse((cx + dx - 2, cy + dy - 2, cx + dx + 2, cy + dy + 2), fill="#16181c")
        elif name == "Settings":                                 # a gear
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=ink)
            for a in range(0, 360, 45):
                x, y = cx + r * 0.75 * math.cos(math.radians(a)), cy + r * 0.75 * math.sin(math.radians(a))
                d.ellipse((x - 2, y - 2, x + 2, y + 2), fill="#2a2d33")
            d.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill="#2a2d33")
        elif name == "Display":
            d.rectangle((cx - 5, cy - 4, cx + 5, cy + 3), outline=ink)
            d.line((cx - 3, cy + 5, cx + 3, cy + 5), fill=ink)
        elif name == "More":
            d.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), outline=ink)
            d.ellipse((cx - 1, cy - 1, cx + 1, cy + 1), fill=ink)
        else:                                                    # Help: an i
            d.ellipse((cx - 1, cy - 6, cx + 1, cy - 4), fill=ink)
            d.line((cx, cy - 2, cx, cy + 5), fill=ink, width=2)

    def bar(self, d, frac, label):
        d.rounded_rectangle((30, 110, 290, 130), 8, outline=FG)
        d.rounded_rectangle((32, 112, 32 + 256 * frac, 128), 7, fill=ACCENT)
        d.text((30, 140), label + "   (left / right)", fill=DIM, font=self.f_small)

    def logo(self, d, cx, cy, r, alpha):
        def mix(c):
            c = c.lstrip("#")
            bg = (0x10, 0x12, 0x16)
            return "#" + "".join("%02x" % round(bg[k] + (int(c[2 * k:2 * k + 2], 16) - bg[k]) * alpha)
                                 for k in range(3))
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=mix(TEAL), width=max(2, r // 7))
        # a fox head in profile, looking right (roughly the Manba logo)
        pts = [(-0.10, -0.78), (-0.42, -0.22), (-0.58, 0.18), (-0.40, 0.56), (0.02, 0.40), (0.30, 0.30),
               (0.68, 0.12), (0.40, -0.06), (0.10, -0.28), (0.06, -0.56)]
        k = r * 0.86
        d.polygon([(cx + x * k, cy + y * k) for x, y in pts], fill=mix(TEAL))
        ex, ey = cx + 0.12 * k, cy - 0.08 * k
        d.ellipse((ex - r * 0.07, ey - r * 0.07, ex + r * 0.07, ey + r * 0.07), fill=mix("#101216"))

    def home_icon(self, d, cx, cy):
        d.polygon([(cx - 6, cy), (cx, cy - 6), (cx + 6, cy)], outline=FG)
        d.rectangle((cx - 4, cy, cx + 4, cy + 6), outline=FG)

    def qr(self, d, x, y, size):
        import random
        rnd = random.Random(7)
        n, cell = 25, size / 25
        d.rectangle((x - 6, y - 6, x + size + 6, y + size + 6), fill="#ffffff")
        for i in range(n):
            for j in range(n):
                finder = any(i in r and j in c for r, c in ((range(7), range(7)), (range(7), range(n - 7, n)),
                                                            (range(n - 7, n), range(7))))
                if finder:
                    on = (i % 6 == 0 or j % 6 == 0 or (2 <= i % 18 <= 4 and 2 <= j % 18 <= 4)) and (
                        max(i, j) < 7 or i < 7 or j < 7)
                    ii, jj = i % 18 if i >= 18 else i, j % 18 if j >= 18 else j
                    on = ii in (0, 6) or jj in (0, 6) or (2 <= ii <= 4 and 2 <= jj <= 4)
                else:
                    on = rnd.random() < 0.5
                if on:
                    d.rectangle((x + j * cell, y + i * cell, x + (j + 1) * cell - 1, y + (i + 1) * cell - 1),
                                fill="#000000")
        d.text((x - 10, y + size + 12), "Help (a QR code on the real screen)", fill=DIM, font=self.f_small)
