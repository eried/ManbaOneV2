"""Play with the emulated controller: the real firmware, the rebuilt screen and the LEDs, driven by a
real controller (any XInput pad, e.g. the Manba itself in PC mode) or the keyboard.

    python emulator\\live.py [updater.exe]
    python emulator\\live.py --check [updater.exe]    boot it, run 2 s, print what it did, exit

Keyboard: arrows D-pad, Z A, X B, C X, V Y, Q LB, E RB, Backspace - (Back), Enter + (Start),
H Home, F Capture, 1-4 M1-M4, I/K/J/L left stick, T / G triggers. M1-M4 never reach a PC in any
mode, so they are keys even with a pad.
"""

import ctypes
import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tools")]

from PIL import Image, ImageChops, ImageTk  # noqa: E402

from manba import Manba  # noqa: E402
from screen import Screen  # noqa: E402

KEYS = {"Up": "up", "Down": "down", "Left": "left", "Right": "right", "z": "a", "x": "b", "c": "x",
        "v": "y", "q": "lb", "e": "rb", "BackSpace": "back", "Return": "start", "h": "home", "f": "capture",
        "1": "m1", "2": "m2", "3": "m3", "4": "m4"}
XI_BUTTONS = {0x0001: "up", 0x0002: "down", 0x0004: "left", 0x0008: "right", 0x0010: "start", 0x0020: "back",
              0x0040: "ls", 0x0080: "rs", 0x0100: "lb", 0x0200: "rb", 0x0400: "home", 0x1000: "a",
              0x2000: "b", 0x4000: "x", 0x8000: "y"}


class XInputState(ctypes.Structure):
    _fields_ = [("packet", ctypes.c_uint32), ("buttons", ctypes.c_uint16), ("lt", ctypes.c_uint8),
                ("rt", ctypes.c_uint8), ("lx", ctypes.c_int16), ("ly", ctypes.c_int16), ("rx", ctypes.c_int16),
                ("ry", ctypes.c_int16)]


class Pad:
    """The first connected XInput pad (Home through the undocumented XInputGetStateEx)."""

    def __init__(self):
        self.get = None
        for dll in ("xinput1_4", "xinput1_3"):
            try:
                lib = ctypes.WinDLL(dll)
            except OSError:
                continue
            try:
                self.get = lib[100]                  # XInputGetStateEx: also reports Guide (Home)
            except (AttributeError, OSError):
                self.get = lib.XInputGetState
            break
        self.index = None

    def read(self):
        if self.get is None:
            return None
        st = XInputState()
        for i in ([self.index] if self.index is not None else range(4)):
            if self.get(i, ctypes.byref(st)) == 0:
                self.index = i
                return st
        self.index = None
        return None


class Live:
    def __init__(self, updater=None):
        self.root = tk.Tk()
        self.root.title("Manba One V2 emulator (EXPERIMENTAL): "
                        + (Path(updater).name if updater else "stock V2.21"))
        try:
            import manba_modder
            self.root.iconbitmap(default=str(manba_modder.DATA_DIR / "manba_modder.ico"))
        except Exception:  # an icon is not worth failing over
            pass
        self.updater = updater
        self.keys = set()
        self.stick_keys = set()
        self.pad = Pad()
        self.pc = tk.BooleanVar(value=False)
        self.speed = 1.0
        self.views = None
        self.build_ui()
        self.start()
        self.root.after(20, self.tick)

    def build_ui(self):
        top = ttk.Frame(self.root, padding=8)
        top.pack(fill="both", expand=True)
        self.screen_lbl = tk.Label(top, bg="#000000")
        self.screen_lbl.grid(row=0, column=0, padx=(0, 10))
        self.leds_lbl = tk.Label(top, bg="#16181d")
        self.leds_lbl.grid(row=0, column=1)
        bar = ttk.Frame(top)
        bar.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        ttk.Button(bar, text="Load updater...", command=self.load).pack(side="left")
        ttk.Button(bar, text="Restart", command=self.start).pack(side="left", padx=6)
        ttk.Checkbutton(bar, text="Plugged into a PC (XInput)", variable=self.pc,
                        command=self.plug).pack(side="left", padx=6)
        self.status = ttk.Label(top, foreground="#555", justify="left")
        self.status.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.root.bind("<KeyPress>", lambda ev: self.keys.add(ev.keysym if len(ev.keysym) > 1 else ev.keysym.lower()))
        self.root.bind("<KeyRelease>", lambda ev: self.keys.discard(ev.keysym if len(ev.keysym) > 1 else ev.keysym.lower()))

    def start(self):
        self.e = Manba(self.updater, slice_instr=10000)
        self.e.boot()
        self.scr = Screen(self.e)
        self.plug()

    def load(self):
        path = filedialog.askopenfilename(title="Updater to run", filetypes=[("Updater", "*.exe")])
        if path:
            self.updater = path
            self.start()

    def plug(self):
        if self.pc.get():
            self.e.usb_connect("xinput")
        else:
            self.e.m.w8(0x1101B, 0)

    def inputs(self):
        e = self.e
        pressed = {KEYS[k] for k in self.keys if k in KEYS}
        axes = {"lx": 0.0, "ly": 0.0, "rx": 0.0, "ry": 0.0, "lt": 0.0, "rt": 0.0}
        k = self.keys
        axes["lx"] = (1 if "l" in k else 0) - (1 if "j" in k else 0)
        axes["ly"] = (1 if "i" in k else 0) - (1 if "k" in k else 0)
        axes["lt"] = 1.0 if "t" in k else 0.0
        axes["rt"] = 1.0 if "g" in k else 0.0
        st = self.pad.read()
        if st is not None:
            pressed |= {n for bit, n in XI_BUTTONS.items() if st.buttons & bit}
            axes.update(lx=st.lx / 32767, ly=st.ly / 32767, rx=st.rx / 32767, ry=st.ry / 32767,
                        lt=st.lt / 255, rt=st.rt / 255)
        e.release()
        if pressed:
            e.press(*pressed)
        e.set_axes(**{n: max(-1.0, min(1.0, v)) for n, v in axes.items()})
        return st is not None

    def tick(self):
        t = time.perf_counter()
        has_pad = self.inputs()
        budget = 20                                        # ms of controller time per frame
        for _ in range(budget // 10):
            self.e.run_ms(10)
            self.scr.update()
        took = time.perf_counter() - t
        self.speed = 0.9 * self.speed + 0.1 * (budget / 1000 / max(took, 1e-3))
        self.draw(has_pad)
        self.root.after(max(1, int(20 - took * 1000)), self.tick)

    def draw(self, has_pad):
        img = self.scr.render().resize((480, 360), Image.NEAREST)
        self.screen_img = ImageTk.PhotoImage(img)
        self.screen_lbl.configure(image=self.screen_img)
        if self.views is None:
            import manba_modder
            self.views = manba_modder.led_views(420)["Front"]
        base, glows = self.views
        out = base
        for glow, c in zip(glows, self.e.leds):
            if glow is not None and c != "#000000":
                out = ImageChops.add(out, ImageChops.multiply(Image.new("RGB", base.size, c), glow))
        self.leds_img = ImageTk.PhotoImage(out)
        self.leds_lbl.configure(image=self.leds_img)
        e = self.e
        x = e.xinput() if self.pc.get() else None
        pc = ("PC sees: " + (", ".join(sorted(x["buttons"])) or "no buttons")
              + f"   LX {x['lx']} LY {x['ly']}  RX {x['rx']} RY {x['ry']}  LT {x['lt']} RT {x['rt']}") if x else ""
        self.status.configure(text=f"{'Pad' if has_pad else 'Keyboard'} input   speed x{self.speed:.2f}   "
                                   f"time {e.now / 1000:.1f} s   page {self.scr.page}\n{pc}")


def check(updater=None):
    """Boot the firmware without a window and show that it runs (for builds and CI)."""
    e = Manba(updater, slice_instr=10000)
    e.boot()
    scr = Screen(e)
    for _ in range(200):
        e.run_ms(10)
        scr.update()
    ok = e.now == 2000 and bool(e.screen_frames) and any(c != "#000000" for c in e.leds)
    print(f"{'ok' if ok else 'FAILED'}: {Path(updater).name if updater else 'stock V2.21'} ran {e.now} ms, "
          f"{len(e.screen_frames)} screen frames, {e.led_frames} LED frames, LEDs {' '.join(e.leds)}")
    return 0 if ok else 1


def main():
    args = sys.argv[1:]
    if args and args[0] == "--check":
        sys.exit(check(args[1] if len(args) > 1 else None))
    Live(args[0] if args else None).root.mainloop()


if __name__ == "__main__":
    main()
