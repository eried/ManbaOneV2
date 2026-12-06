"""What the emulated controller does, as a timed event log: what reaches the PC (and what is held
back), the screen link, LEDs, rumble, macros, turbo, power, and trouble (a stuck main loop, a crash).

    e = Manba(); e.boot(); e.run_ms(500)
    for ev in e.events: print(ev)          # (ms, kind, text)

Kinds: pc, held, screen, status, led, rumble, macro, turbo, power, stuck, crash.
It looks once per emulated millisecond at a handful of RAM bytes and registers, so it costs little.
"""

PWM_CON, PWM_DUTY = 0x940, (0x958, 0x95C)   # rumble: enable bits 10 / 11; duty = 0x1ff - 2 x level (inverted)
HELD_MS = 30                     # a press the PC has not seen for this long is "held but not sent"
WATCHDOG = 0x68                  # the main loop writes 0xa each pass; 0xa000110 is the hard power-off
POWER_OFF = 0x0A000110
STUCK_MS = 250                   # no main loop pass for this long: the real chip's watchdog would reset

CMD = {0x01: "LED settings", 0x02: "rumble strength", 0x04: "turbo", 0x05: "button mapping", 0x06: "stick response",
       0x07: "trigger response", 0x08: "macro", 0x09: "USB mode", 0x0A: "controller mode", 0x0B: "calibration",
       0x0C: "battery level", 0x0D: "menu", 0x0E: "settings", 0xF0: "power off", 0xFF: "factory reset"}
LED_MODE = {0: "off", 1: "always on", 2: "breathing"}
# cmd 05: 0x10, then what each of these 16 buttons sends (a code below), then 16 zero bytes
MAP_BUTTONS = ["A", "B", "X", "Y", "LB", "RB", "LT", "RT", "Down", "Up", "Right", "Left", "LS", "RS", "Back", "Start"]
MAP_CODES = {0x01: "A", 0x02: "B", 0x03: "X", 0x04: "Y", 0x05: "LB", 0x06: "RB", 0x07: "LT", 0x08: "RT",
             0x09: "Back", 0x0A: "Start", 0x0B: "LS", 0x0C: "RS", 0x0D: "Down", 0x0E: "Up", 0x0F: "Right",
             0x10: "Left", 0x11: "Home", 0x5D: "Back", 0x5E: "Start"}


class Monitor:
    def __init__(self, manba, limit=2000):
        self.e = manba
        self.events = []
        self.limit = limit
        self.seq = 0
        self.last = {}
        self.last_kick = None            # emulated ms of the last main loop pass (None: not running yet)
        self.stuck = False
        manba.sfr.writers[WATCHDOG] = self._watchdog

    def add(self, kind, text):
        self.seq += 1
        self.events.append((self.e.now, kind, text, self.seq))
        if len(self.events) > self.limit:
            del self.events[: len(self.events) - self.limit]

    def _watchdog(self, sfr, value, pc):
        if value == 0xA:
            self.last_kick = self.e.now
            if self.stuck:
                self.stuck = False
                self.add("stuck", "the main loop runs again")
        elif value == POWER_OFF:
            self.add("power", "the firmware switched the controller off (restart to switch it on)")
            self.e.power_off()

    def screen_command(self, cmd, payload):
        name = CMD.get(cmd, f"cmd {cmd:02x}")
        if cmd == 0x0C:                                       # every second; only log changes
            if self.last.get("battery_cmd") == payload[:1]:
                return
            self.last["battery_cmd"] = payload[:1]
        text = f"{name} {payload.hex(' ')}" if payload else name
        if cmd == 0x01 and len(payload) >= 7:
            text = (f"LED settings: {LED_MODE.get(payload[0], payload[0])}, color #{payload[1]:02x}{payload[2]:02x}"
                    f"{payload[3]:02x}, brightness {round(payload[6] * 100 / 255)}%")
        elif cmd == 0x0D and payload:
            text = "menu " + ("open: buttons stay off the PC" if payload[0] == 0xAA else "closed")
        elif cmd == 0x08 and payload:
            text = f"macro for M{payload[0] + 1} saved ({len(payload) - 1} bytes)"
        elif cmd == 0x05 and len(payload) >= 17:
            changed = [f"{name} sends {MAP_CODES.get(code, f'{code:02x}')}"
                       for name, code in zip(MAP_BUTTONS, payload[1:17]) if MAP_CODES.get(code) != name]
            text = "button mapping: " + (", ".join(changed) or "none")
        elif cmd == 0x06 and len(payload) >= 14:
            text = "stick response: " + ", ".join(
                f"{side} dead zone {payload[k]}%, outer {payload[k + 1]}%, "
                + ("its own curve" if payload[k + 6] & 8 else "the firmware's curve")
                for side, k in (("left", 0), ("right", 7)))
        elif cmd == 0x07 and len(payload) >= 14:
            text = "trigger response: " + ", ".join(f"{side} {payload[k]}% to {payload[k + 1]}%"
                                                    for side, k in (("LT", 0), ("RT", 7)))
        self.add("screen", "screen sends " + text)

    # ------------------------------------------------------------------ once per emulated ms
    def tick(self):
        e, m, last = self.e, self.e.m, self.last
        now = e.now
        if self.last_kick is None:            # the first millisecond after boot
            self.last_kick = now
        # the PC: what it gets, and what is held but not sent (the XInput report: XInput mode only)
        if m.u8(0x1101B) == 4 and m.u8(0x11026) == 0x5B:
            x = e.xinput()
            sent = x["buttons"]
            if sent != last.get("sent"):
                before = last.get("sent", set())
                on, off = sorted(sent - before), sorted(before - sent)
                if on or off:
                    self.add("pc", "PC gets " + " ".join([f"+{b}" for b in on] + [f"-{b}" for b in off]))
                last["sent"] = sent
            for k in ("lt", "rt"):
                v = x[k]
                if abs(v - last.get(k, 0)) >= 32 or (v in (0, 255) and v != last.get(k, 0)):
                    self.add("pc", f"PC gets {k.upper()} {v}")
                    last[k] = v
            held = {e.DPAD_NAME.get(p, p) for p in e.board.pressed} & XINPUT_NAMES
            since = last.setdefault("since", {})
            for b in held - sent:
                since.setdefault(b, now)
            for b in list(since):
                if b not in held or b in sent:
                    del since[b]
            missing = {b for b, t0 in since.items() if now - t0 >= HELD_MS}
            if missing != last.get("missing", set()):
                if missing:
                    self.add("held", "held but not sent to the PC: " + " ".join(sorted(missing)))
                elif last.get("missing"):
                    self.add("held", "everything held reaches the PC again")
                last["missing"] = missing
        # the status the main chip reports to the screen
        if e.screen_frames:
            f = e.screen_frames[-1]
            st = (bool(f[19] & 1), f[3], f[2], bool(f[15] & 4), bool(f[15] & 16))
            if st != last.get("status"):
                old = last.get("status")
                if old is None or old[0] != st[0]:
                    self.add("status", "menu open" if st[0] else "menu closed")
                if old is None or old[1] != st[1]:
                    self.add("status", {2: "charging", 4: "fully charged"}.get(st[1], "on battery"))
                if old is not None and old[3] != st[3]:
                    self.add("turbo", "turbo firing" if st[3] else "turbo stopped")
                last["status"] = st
        # LEDs: the mode and color the firmware holds
        led = (m.u8(0x115F9), m.read(0x1136D, 3), m.u8(0x11372))
        if led != last.get("led"):
            mode, rgb, b = led
            self.add("led", f"LED mode {LED_MODE.get(mode, mode)}, "
                            f"{'multicolor' if rgb == bytes(3) else '#' + rgb.hex()}, brightness {round(b * 100 / 255)}%")
            last["led"] = led
        # rumble
        con = e.sfr.regs.get(PWM_CON, 0)
        level = tuple(round(max(0, 0x1FF - e.sfr.regs.get(a, 0x1FF)) / 2 * 100 / 255) if con >> (10 + k) & 1 else 0
                      for k, a in enumerate(PWM_DUTY))
        if level != last.get("rumble", (0, 0)):
            self.add("rumble", "rumble off" if level == (0, 0) else "rumble left %d%%, right %d%%" % level)
            last["rumble"] = level
        # macros
        playing = m.u8(0x10FDD) & 15
        if playing != last.get("playing", 0):
            for k in range(4):
                was, now_on = last.get("playing", 0) >> k & 1, playing >> k & 1
                if now_on and not was:
                    self.add("macro", f"M{k + 1} macro plays ({m.u8(0x11AD8 + k)} steps)")
                elif was and not now_on:
                    self.add("macro", f"M{k + 1} macro ends")
            last["playing"] = playing
        # a stuck main loop (the firmware kicks its watchdog once per pass)
        if not self.stuck and now - self.last_kick > STUCK_MS:
            self.stuck = True
            self.add("stuck", f"no main loop pass for {STUCK_MS} ms (pc {m.reg('pc'):#x}): the real chip's "
                              "watchdog would reset it")


XINPUT_NAMES = {"a", "b", "x", "y", "lb", "rb", "back", "start", "ls", "rs", "home", "up", "down", "left", "right"}
