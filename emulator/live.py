"""Play with the emulated controller: the real firmware, the rebuilt screen and the LEDs, driven by a
real controller (any XInput pad, e.g. the Manba itself in PC mode) or the keyboard.

    python emulator\\live.py [updater.exe]            the 3D view in the browser (webview.py)
    python emulator\\live.py --tk [updater.exe]       this plain window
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

from PIL import Image  # noqa: E402

from manba import Manba  # noqa: E402
from screen import Screen  # noqa: E402

KEYS = {"Up": "up", "Down": "down", "Left": "left", "Right": "right", "z": "a", "x": "b", "c": "x",
        "v": "y", "q": "lb", "e": "rb", "BackSpace": "back", "Return": "start", "h": "home", "f": "capture",
        "1": "m1", "2": "m2", "3": "m3", "4": "m4"}
# what the key reference shows: (key as printed, what it is on the controller)
KEY_HELP = [("Arrows", "D-pad"), ("Z", "A"), ("X", "B"), ("C", "X"), ("V", "Y"), ("Q", "LB"), ("E", "RB"),
            ("T", "LT"), ("G", "RT"), ("Backspace", "- (Back)"), ("Enter", "+ (Start)"),
            ("H", "Home (hold 3 s: menu)"), ("F", "Capture"), ("I J K L", "Left stick"), ("1", "M1"), ("2", "M2"),
            ("3", "M3"), ("4", "M4")]
KEY_OF = {"Up": "Arrows", "Down": "Arrows", "Left": "Arrows", "Right": "Arrows", "BackSpace": "Backspace",
          "Return": "Enter", "i": "I J K L", "j": "I J K L", "k": "I J K L", "l": "I J K L",
          **{c: c.upper() for c in "zxcvqetghf"}}
# the screen's corners in tools/data/manba_front.png (566 x 458): top left, top right, bottom right,
# bottom left; the live screen is warped into them
PHOTO_SCREEN = [(149, 20), (329, 16), (306, 150), (157, 152)]
PHOTO_WIDTH = 566


def perspective(dst, src):
    """PIL PERSPECTIVE coefficients mapping output points ``dst`` to input points ``src``."""
    m = []
    for (x, y), (u, v) in zip(dst, src):
        m += [[x, y, 1, 0, 0, 0, -u * x, -u * y, u], [0, 0, 0, x, y, 1, -v * x, -v * y, v]]
    n = 8                                       # Gaussian elimination with partial pivoting (no numpy)
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        for r in range(n):
            if r != c:
                f = m[r][c] / m[c][c]
                m[r] = [a - f * b for a, b in zip(m[r], m[c])]
    return [m[k][n] / m[k][k] for k in range(n)]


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
        try:                         # the emulator's own icon (the tool's, on blue)
            web = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "web"
            self.root.iconbitmap(default=str(web / "favicon.ico"))
        except Exception:  # an icon is not worth failing over
            pass
        self.updater = updater
        self.keys = set()
        self.stick_keys = set()
        self.pad = Pad()
        self.pc = tk.BooleanVar(value=False)
        self.speed = 1.0
        self.views = None
        self.shown = {}                 # what each part of the window shows now: redrawn only on a change
        self.build_ui()
        self.start()
        self.clock = self.paced = time.perf_counter()     # real time the controller has caught up with
        self.paced_ms = 0
        self.root.after(10, self.tick)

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
        line = ttk.Frame(top)
        line.grid(row=2, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.source = ttk.Label(line, foreground="#0050c0", cursor="hand2", font=("Segoe UI", 9, "underline"))
        self.source.pack(side="left", anchor="n")
        self.source.bind("<Button-1>", lambda ev: self.toggle_keys())
        self.status = ttk.Label(line, foreground="#555", justify="left")
        self.status.pack(side="left", anchor="n", padx=(10, 0))
        # the key reference, opened from the input label or F1; a held key lights up
        self.keys_box = ttk.Frame(top)
        self.key_cells = {}
        for k, (key, name) in enumerate(KEY_HELP):
            cell = tk.Label(self.keys_box, text=key, width=10, relief="groove", bg="#f4f4f4",
                            font=("Segoe UI", 9, "bold"))
            cell.grid(row=k % 9, column=(k // 9) * 2, sticky="ew", padx=(0, 4), pady=1)
            ttk.Label(self.keys_box, text=name, foreground="#555", width=22).grid(
                row=k % 9, column=(k // 9) * 2 + 1, sticky="w", padx=(0, 14))
            self.key_cells[key] = cell
        ttk.Label(self.keys_box, text="M1-M4 never reach a PC in any mode, so they are keys even with a pad. "
                  "F1 opens or closes this.", foreground="#888").grid(row=9, column=0, columnspan=6, sticky="w",
                                                                    pady=(4, 0))
        self.keys_open = False
        self.root.bind("<F1>", lambda ev: self.toggle_keys())
        self.key_by_code = {}       # physical key -> the name it went down as (Shift can change the keysym)
        self.root.bind("<KeyPress>", self.key_down)
        self.root.bind("<KeyRelease>", self.key_up)

    def key_down(self, ev):
        name = self.key_by_code.setdefault(ev.keycode, ev.keysym if len(ev.keysym) > 1 else ev.keysym.lower())
        self.keys.add(name)

    def key_up(self, ev):
        self.keys.discard(self.key_by_code.pop(ev.keycode, ev.keysym if len(ev.keysym) > 1 else ev.keysym.lower()))

    def toggle_keys(self):
        self.keys_open = not self.keys_open
        if self.keys_open:
            self.keys_box.grid(row=3, column=0, columnspan=2, sticky="w", pady=(8, 0))
        else:
            self.keys_box.grid_forget()

    def start(self):
        self.e = Manba(self.updater, slice_instr=10000)
        self.e.boot()
        self.scr = Screen(self.e)
        self.plug()
        self.clock = self.paced = time.perf_counter()
        self.paced_ms = 0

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
        """The controller keeps up with real time: each tick runs the 10 ms steps that are due (at
        most 50 ms at once, so a slow computer shows slow motion and not a freeze), then draws."""
        now = time.perf_counter()
        has_pad = self.inputs()
        steps = min(5, int((now - self.clock) * 100))
        for _ in range(steps):
            self.e.run_ms(10)
            self.scr.update()
        self.clock = max(self.clock + steps * 0.01, now - 0.05)
        self.paced_ms += steps * 10
        if now - self.paced >= 0.5:                       # 1.0 = real time
            self.speed, self.paced, self.paced_ms = self.paced_ms / 1000 / (now - self.paced), now, 0
        self.draw(has_pad)
        self.root.after(5, self.tick)

    def screen_on_photo(self, photo, flat):
        """The live screen ``flat`` put into the controller picture's screen, in perspective."""
        from PIL import ImageDraw
        if getattr(self, "_warp", None) is None or self._warp[0] != photo.size:
            k = photo.size[0] / PHOTO_WIDTH
            quad = [(x * k, y * k) for x, y in PHOTO_SCREEN]
            coeffs = perspective(quad, [(0, 0), (320, 0), (320, 240), (0, 240)])
            mask = Image.new("L", photo.size, 0)
            ImageDraw.Draw(mask).polygon(quad, fill=255)
            box = mask.getbbox()                          # only the screen's part of the picture is warped
            self._warp = (photo.size, coeffs, mask.crop(box), box)
        _, coeffs, mask, box = self._warp
        if self.shown.get("warped_from") is not flat:
            # the same transform, for the pixels of the box only: output (x, y) is box (x - x0, y - y0)
            a, b, c, d, e, f, g, h = coeffs
            x0, y0 = box[:2]
            shifted = (a, b, c + a * x0 + b * y0, d, e, f + d * x0 + e * y0, g, h, 1 + g * x0 + h * y0)
            shifted = [v / shifted[8] for v in shifted[:8]]
            self.shown["warped"] = flat.transform(mask.size, Image.PERSPECTIVE, shifted, Image.BILINEAR)
            self.shown["warped_from"] = flat
        photo.paste(self.shown["warped"], box[:2], mask)
        return photo

    def draw(self, has_pad):
        import manba_modder
        shown = self.shown
        flat = self.scr.render()
        raw = flat.tobytes()
        new_screen = raw != shown.get("screen")
        if new_screen:
            shown["screen"], shown["flat"] = raw, flat
            manba_modder.show_picture(self.screen_lbl, flat.resize((480, 360), Image.NEAREST))
        if self.views is None:
            self.views = manba_modder.led_views(420)["Front"]
        leds = tuple(self.e.leds)
        if new_screen or leds != shown.get("leds"):
            shown["leds"] = leds
            manba_modder.show_picture(self.leds_lbl, self.screen_on_photo(manba_modder.light_up(self.views, leds),
                                                                         shown["flat"]))
        e = self.e
        x = e.xinput() if self.pc.get() else None
        pc = ("PC sees: " + (", ".join(sorted(x["buttons"])) or "no buttons")
              + f"   LX {x['lx']} LY {x['ly']}  RX {x['rx']} RY {x['ry']}  LT {x['lt']} RT {x['rt']}") if x else ""
        texts = ((self.source, ("Pad" if has_pad else "Keyboard") + " input" + ("" if self.keys_open else " (keys: F1)")),
                 (self.status, f"speed x{self.speed:.2f}   time {e.now / 1000:.1f} s   page {self.scr.page}"
                               + ("\n" + pc if pc else "")))
        for label, text in texts:
            if shown.get(label) != text:
                shown[label] = text
                label.configure(text=text)
        if self.keys_open:
            held = {KEY_OF.get(k, k) for k in self.keys}
            for key, cell in self.key_cells.items():
                bg = "#f0a020" if key in held else "#f4f4f4"
                if shown.get(cell) != bg:
                    shown[cell] = bg
                    cell.configure(bg=bg)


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
    if args and args[0] == "--tk":                     # the plain window, without the 3D view
        Live(args[1] if len(args) > 1 else None).root.mainloop()
        return
    import webview                                     # the 3D view in the browser (default)
    webview.main(args)


if __name__ == "__main__":
    main()
