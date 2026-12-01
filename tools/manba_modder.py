#!/usr/bin/env python3
"""Manba One V2 modder: pick tweaks in a window, get an updater .exe.

The window builds a patched copy of the stock updater and, at the end, can
start it for you; the updater then flashes as usual (controller off, hold LS,
plug in, click through). To go back, run
updater\\ManbaOne_V2.21_modded_to_update_already_updated.exe.

Settings are saved to and loaded from JSON, and can also be loaded from any
updater .exe (stock or built here): the values are read from its firmware.

  python tools\\manba_modder.py                                  # window
  python tools\\manba_modder.py --settings my.json --out my.exe  # no window
  python tools\\manba_modder.py --read some_updater.exe          # show its settings

Settings files are JSON: {"macro_passthrough": true, "rumble_min": 60, ...};
keys are listed with --list, and keys left out stay stock. Standard library
only (tkinter).
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import firmware_tool  # noqa: E402
import light_fx as fx  # noqa: E402
import mods  # noqa: E402

VERSION = "0.8.0"
try:                                            # written by the GitHub build: the commit it came from
    from _build import BUILD  # noqa: E402
except ImportError:
    BUILD = ""
FROZEN = getattr(sys, "frozen", False)          # the release .exe (PyInstaller)
if FROZEN:
    ROOT = Path(sys.executable).resolve().parent
    OUT_DIR = ROOT                              # builds go next to the .exe
    STOCK_UPDATER = Path(sys._MEIPASS) / "ManbaOne_V2.21.exe"    # bundled stock updater
else:
    ROOT = Path(__file__).resolve().parent.parent
    OUT_DIR = ROOT / "updater"
    STOCK_UPDATER = OUT_DIR / "ManbaOne_V2.21.exe"
STOCK_SHA256 = "8ee648c9d5edbc34632089fef045205fa88e7ad1cae28e077c879b54e1f59f84"
RECOVERY = "ManbaOne_V2.21_modded_to_update_already_updated.exe"
PROTECTED = {"ManbaOne_V2.21.exe", "ManbaOne_V2.21_macro_passthrough.exe", RECOVERY}
ISSUES = "https://github.com/eried/ManbaOneV2/issues"
DOWNLOAD_PAGE = "https://www.manba.cc/pages/manba-one-connection-of-switch2"
DOWNLOAD_FOLDER = "https://drive.google.com/drive/folders/1xQXh8jabB7FnKUf2rDNfSlkkE3Q-S1qu"
GET_IT = (f"Get ManbaOne_V2.21.exe from this repository (updater folder), Manba's page "
          f"{DOWNLOAD_PAGE} or their download folder {DOWNLOAD_FOLDER}")
START = {"macro_passthrough": True}
DATA_DIR = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent / "data"
# Seen as the player holds the controller, LEDs 1-5 run up the right grip (bottom to top) and 6-10
# down the left grip (top to bottom), so LED 1 follows LED 10 around the controller.
PHOTO_BAR = ((210, 389), (303, 228))   # the right grip's light bar in data/manba_leds.png, bottom to top


def _glow(size, segments, core=4, halo=7, strength=2.5):
    """A soft light mask (RGB) along line segments [(x0, y0, x1, y1)]."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    for x0, y0, x1, y1 in segments:
        d.line([(x0, y0), (x1, y1)], fill=255, width=core)
        for x, y in ((x0, y0), (x1, y1)):
            d.ellipse([x - core / 2, y - core / 2, x + core / 2, y + core / 2], fill=255)
    sharp = m.filter(ImageFilter.GaussianBlur(1))
    soft = m.filter(ImageFilter.GaussianBlur(halo)).point(lambda v: min(255, int(v * strength)))
    return ImageChops.lighter(sharp, soft).convert("RGB")


# Where the LEDs sit on data/manba_front.png (0..1 of width, height): 1-5 up the right grip's bar,
# 6-10 down the left grip's edge (its bar faces away in this photo)
FRONT_SPOTS = [(0.9258, 0.6245), (0.9134, 0.5415), (0.9011, 0.4432), (0.8799, 0.3450), (0.8693, 0.2467),
               (0.1060, 0.2467), (0.0866, 0.3450), (0.0636, 0.4432), (0.0477, 0.5415), (0.0424, 0.6245)]


def _front(width):
    """Manba's front product photo, light bar greyed out: both grips, all 10 LEDs."""
    from PIL import Image
    im = Image.open(DATA_DIR / "manba_front.png").convert("RGB")
    w, h = im.size
    size = (width, round(h * width / w))
    pts = [(x * size[0], y * size[1]) for x, y in FRONT_SPOTS]
    glows = []
    for i, (x, y) in enumerate(pts):
        # reach most of the way to the neighbors on the same grip, so the bar looks continuous
        grip = pts[0:5] if i < 5 else pts[5:10]
        j = i % 5
        up = grip[j - 1] if j > 0 else (2 * x - grip[1][0], 2 * y - grip[1][1])
        down = grip[j + 1] if j < 4 else (2 * x - grip[3][0], 2 * y - grip[3][1])
        a = (x + (up[0] - x) * 0.42, y + (up[1] - y) * 0.42)
        b = (x + (down[0] - x) * 0.42, y + (down[1] - y) * 0.42)
        glows.append(_glow(size, [(a[0], a[1], b[0], b[1])], core=5, halo=6, strength=2.4))
    return im.resize(size, Image.LANCZOS), glows


def _photo(width):
    """The product render of the right grip: LEDs 1 (bottom) to 5 (top) along its whole light bar."""
    from PIL import Image
    im = Image.open(DATA_DIR / "manba_leds.png").convert("RGB")
    w, h = im.size
    f = width / w
    size = (width, round(h * f))
    (ax, ay), (bx, by) = PHOTO_BAR
    glows = []
    for n in range(5):
        t0, t1 = 0.2 * n + 0.03, 0.2 * n + 0.17
        glows.append(_glow(size, [((ax + (bx - ax) * t0) * f, (ay + (by - ay) * t0) * f,
                                   (ax + (bx - ax) * t1) * f, (ay + (by - ay) * t1) * f)]))
    return im.resize(size, Image.LANCZOS), glows + [None] * 5


def led_views(width):
    """{view name: (picture, [glow mask or None] x 10)}."""
    return {"Front": _front(width), "Close-up": _photo(width)}


def _mix(a, b, frac):
    out = []
    for ch in (1, 3, 5):
        va, vb = int(a[ch:ch + 2], 16), int(b[ch:ch + 2], 16)
        out.append(va + ((vb - va) * frac >> 8))
    return out


def led_colors(anim, t, tint="#ff8000", lt=0, rt=0, ls=0, rs=0, held=False, battery=60):
    """The 10 colors the firmware shows ``t`` ms into ``anim`` (same math as the engine).

    lt, rt: triggers 0..255; ls, rs: how far each stick is pushed 0..255.
    """
    frames, ms = anim["frames"], anim["ms"]
    n = len(frames)
    idx = (t // ms) % n
    frac = ((t % ms) << 8) // ms if anim["fade"] else 0
    tr, tg, tb = int(tint[1:3], 16), int(tint[3:5], 16), int(tint[5:7], 16)
    react = anim["react"]
    left = right = 255
    fill = react in ("triggers", "battery")
    if react in ("triggers", "triggers_glow"):
        left, right = lt, rt
    elif react == "sticks":
        left, right = ls, rs
    elif react in mods.BUTTON_MASK or react in ("turbo", "macro"):
        left = right = 255 if held else 48
    elif react == "battery":
        left = right = min(battery, 100) * 255 // 100
    out = []
    for i in range(10):
        rgb = _mix(frames[idx][i], frames[(idx + 1) % n][i], frac)
        if anim["menu_color"]:
            v = max(rgb)
            rgb = [v * tr // 255, v * tg // 255, v * tb // 255]
        level, height = (right, i) if i < 5 else (left, 9 - i)
        f = max(0, min(255, level * 5 - height * 255)) if fill else level
        out.append("#%02x%02x%02x" % tuple(c * f // 255 for c in rgb))
    return out


def stock_colors(slot, t, tint="#ff8000", speed=1.0):
    """A rough picture of the stock light modes, for the preview."""
    import colorsys
    if slot == "led_on_multi":
        return list(mods.STOCK_PATTERN)
    if slot == "led_on_color":
        return [tint] * 10
    if slot == "led_breathe_multi":
        h = (t * speed / 6000) % 1
        return ["#%02x%02x%02x" % tuple(int(255 * c) for c in colorsys.hsv_to_rgb(h, 1, 1))] * 10
    v = 0.5 - 0.5 * __import__("math").cos(t / 1000 * 3.1416)
    return ["#%02x%02x%02x" % tuple(int(c * v) for c in _mix(tint, tint, 0))] * 10


def build(source_path, settings):
    """Return (exe bytes, list of change lines). Raises ValueError/ModError on any problem."""
    if not Path(source_path).is_file():
        raise FileNotFoundError(f"{source_path} not found. {GET_IT}")
    source = Path(source_path).read_bytes()
    if hashlib.sha256(source).hexdigest() != STOCK_SHA256:
        raise ValueError(f"{source_path} is not the stock ManbaOne_V2.21.exe (SHA-256 differs). "
                         + GET_IT)
    report = []

    def edit(sections):
        new, changes = mods.apply(sections["XCOD"], settings)
        report.extend(label for label, *_ in changes)
        sections["XCOD"] = new
        return sections

    exe, _applied, _branch = firmware_tool.build_patched(source, [], edit=edit)
    return exe, report


def read_updater(path):
    """Settings held by the firmware inside an updater .exe or FOT image."""
    from bluetrum import problems, unpack_fot
    image = unpack_fot(firmware_tool.load_fot(Path(path).read_bytes()))
    issues = problems(image)
    if issues:
        raise ValueError("the firmware in this file fails its checks: " + ", ".join(issues))
    return mods.read(image["sections"]["XCOD"]["data"])


def load_settings(path):
    """Full settings from an updater .exe or a JSON file (missing keys = stock)."""
    path = Path(path)
    if path.suffix.lower() == ".exe" or path.read_bytes()[:2] == b"MZ":
        return read_updater(path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if "settings" in data:                     # older files: {"settings": {...}, "macro_passthrough": ...}
        data = dict(data["settings"], macro_passthrough=data.get("macro_passthrough", False))
    if "led_colors" in data:                   # files from before animations
        data["led_frames"] = [data.pop("led_colors")]
    old = {"every colour": "every color", "multicolour only": "multicolor only"}
    if data.get("led_mode") in old:            # files from before US spelling
        data["led_mode"] = old[data["led_mode"]]
    if "led_mode" in data:                     # files from before the four menu combinations
        mode = data.pop("led_mode")
        data["led_on_multi"] = mode in ("multicolor only", "every color")
        data["led_on_color"] = mode == "every color"
    if "led_frames" in data or "led_frame_ms" in data:   # files from before one animation per mode
        old = {"frames": data.pop("led_frames", [list(mods.STOCK_PATTERN)]),
               "ms": data.pop("led_frame_ms", 200), "fade": False, "menu_color": False, "react": "none"}
        for key in mods.ANIM_OF.values():
            data.setdefault(key, dict(old))
    unknown = set(data) - set(mods.BY_KEY)
    if unknown:
        raise ValueError(f"unknown settings in {path.name}: {', '.join(sorted(unknown))}")
    settings = mods.stock_settings()
    settings.update(data)
    return settings


def save_settings(path, settings):
    Path(path).write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")


def suggested_name(settings, limit=6):
    """A file name that says what the build changes, e.g. ManbaOne_V2.21_passthru_turbo2.5x_anim12.exe."""
    import re
    d = changed(settings)
    full = dict(mods.stock_settings(), **settings)
    tags = []
    if d.get("macro_passthrough"):
        tags.append("passthru")
    if "turbo_factor" in d:
        f = d["turbo_factor"]
        tags.append(f"turbo{10 / f:.2g}x" if f < 10 else f"turbo-slow{f / 10:.2g}x")
    if "trigger_point" in d:
        tags.append(f"trig{d['trigger_point']}")
    if "turbo_duty" in d:
        tags.append(f"duty{round(100 * d['turbo_duty'])}")
    if "stick_outer" in d or "stick_curve" in d:
        tags.append("sticks")
    if "dpad" in d:
        tags.append("dpad4")
    if "battery_off" in d:
        tags.append(f"batt{d['battery_off']}")
    if "rumble_min" in d or "rumble_max" in d:
        tags.append(f"rumble{full['rumble_min']}-{full['rumble_max']}")
    if "idle_off_min" in d:
        tags.append("idle-never" if d["idle_off_min"] == 0 else f"idle{d['idle_off_min']}m")
    if "force_off_s" in d:
        tags.append(f"off{d['force_off_s']}s")
    if d.get("poll_hid_1ms") or d.get("poll_switch_1ms"):
        tags.append("1ms")
    if "snap_window" in d:
        tags.append(f"snap{d['snap_window']}")
    if any(k.startswith("name_") for k in d):
        tags.append("names")
    if "rainbow_speed" in d:
        tags.append(f"rainbow{d['rainbow_speed']:g}x")
    n = sum(bool(full[k]) for k in mods.LED_SLOTS)
    if n:
        tags.append(f"leds{n}")
    if len(tags) > limit:
        tags = tags[:limit - 1] + [f"plus{len(tags) - limit + 1}"]
    name = "_".join(["ManbaOne_V2.21"] + (tags or ["custom"]))
    return re.sub(r"[^A-Za-z0-9._-]", "", name) + ".exe"


def changed(settings):
    """Only the values that differ from stock (an animation counts only when its mode uses it)."""
    return {k: v for k, v in settings.items() if v != mods.BY_KEY[k].default
            and not (k in mods.SLOT_OF and not settings.get(mods.SLOT_OF[k]))}


def write_output(out, exe, overwrite=False):
    out = Path(out)
    if out.name in PROTECTED and out.resolve().parent in (OUT_DIR.resolve(), (ROOT / "updater").resolve()):
        raise FileExistsError(f"{out.name} is one of the original updaters; pick another name")
    if out.exists() and not overwrite:
        raise FileExistsError(f"{out} already exists; pick a new name")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(exe)
    return hashlib.sha256(exe).hexdigest()


def update_mode_present():
    """True/False if the controller's update-mode disk (8087:1024) is plugged in, None if unknown."""
    try:
        import usb_watch
        return any("VID_8087&PID_1024" in i.upper() for i in usb_watch.present_ids())
    except Exception:
        return None


def free_name(path):
    """path, or "name (2).exe", "name (3).exe"... if that file is already there."""
    path, n = Path(path), 2
    out = path
    while out.exists():
        out = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return out


def show_in_folder(path):
    subprocess.Popen(["explorer", "/select,", str(Path(path))])


def start_updater(path):
    """Start the updater (Windows asks for admin if it needs it); return a handle to wait on."""
    import ctypes
    from ctypes import wintypes

    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR),
                    ("lpParameters", wintypes.LPCWSTR), ("lpDirectory", wintypes.LPCWSTR),
                    ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY), ("dwHotKey", wintypes.DWORD),
                    ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]
    path = Path(path)
    info = ShellExecuteInfo(cbSize=ctypes.sizeof(ShellExecuteInfo), fMask=0x40,   # NOCLOSEPROCESS
                            lpVerb="open", lpFile=str(path), lpDirectory=str(path.parent), nShow=1)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    return info.hProcess


def wait_for(handle):
    """Block until the process behind handle ends."""
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
    kernel32.CloseHandle(handle)


# ----------------------------------------------------------------------------- window
def run_gui():
    import tkinter as tk
    from tkinter import colorchooser, filedialog, messagebox, ttk

    try:                                   # sharp text on scaled screens (the .exe has no manifest for it)
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        # own taskbar entry and icon instead of Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("eried.ManbaOneV2.modder")
    except Exception:
        pass
    root = tk.Tk()
    try:
        root.iconbitmap(default=str(DATA_DIR / "manba_modder.ico"))
    except Exception:
        pass
    root.title(f"Manba One V2 Tool v{VERSION}" + (f" ({BUILD})" if BUILD else ""))
    tall = min(1180, root.winfo_screenheight() - 60)
    root.geometry(f"900x{tall}")
    root.minsize(860, min(1100, tall))
    style = ttk.Style()
    try:
        style.theme_use("vista")
    except tk.TclError:
        pass
    style.configure("Changed.TLabel", foreground="#0050c0")
    style.configure("Changed.TCheckbutton", foreground="#0050c0")
    style.configure("Changed.TCombobox", foreground="#0050c0")
    style.map("Changed.TCombobox", foreground=[("readonly", "#0050c0")])

    import webbrowser
    bar_bg, bar_fg = "#ffd43b", "#3a2c00"
    warn = tk.Frame(root, bg=bar_bg, padx=12, pady=7)
    warn.pack(fill="x")
    tk.Label(warn, text="EXPERIMENTAL: use at your own risk.",
             bg=bar_bg, fg=bar_fg, font=("Segoe UI", 9, "bold")).pack(side="left")
    link = tk.Label(warn, text="Feedback and bugs", bg=bar_bg, fg="#003f9e", cursor="hand2",
                    font=("Segoe UI", 9, "underline"))
    link.pack(side="right")
    link.bind("<Button-1>", lambda e: webbrowser.open(ISSUES))
    src = tk.StringVar(value=str(STOCK_UPDATER))
    out_dir = tk.StringVar(value=str(OUT_DIR))

    # bottom first, so it keeps its space when the window is small
    bottom = ttk.Frame(root, padding=8)
    bottom.pack(side="bottom", fill="x")

    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=8, pady=(8, 0))
    canvases = []

    def make_tab(name):
        outer = ttk.Frame(notebook)
        canvas = tk.Canvas(outer, highlightthickness=0)
        bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        body = ttk.Frame(canvas, padding=(12, 10))
        body.columnconfigure(0, weight=1)
        body.bind("<Configure>", lambda e, c=canvas: c.configure(scrollregion=c.bbox("all")))
        win = canvas.create_window((0, 0), window=body, anchor="nw")
        canvas.bind("<Configure>", lambda e, c=canvas, w=win: c.itemconfigure(w, width=e.width))
        canvas.configure(yscrollcommand=bar.set)
        canvas.pack(side="left", fill="both", expand=True)
        bar.pack(side="right", fill="y")
        notebook.add(outer, text=name)
        canvases.append(canvas)
        return body

    root.bind_all("<MouseWheel>", lambda e: canvases[notebook.index("current")].yview_scroll(
        int(-e.delta / 120), "units"))

    wrap = 740
    widgets = {}          # key -> dict(get=..., set=..., mark=widget, item=frame)
    group_frames = {}
    group_items = {}
    ready = []

    def refresh(*_):
        if not ready:
            return
        diff = changed(get_values())
        marks = {}
        for key, w in widgets.items():
            mark, was = marks.get(str(w["mark"]), (w["mark"], False))
            marks[str(mark)] = (mark, was or key in diff)
        for mark, on in marks.values():
            mark.configure(style=("Changed." if on else "") + mark.winfo_class())
        for i, group in enumerate(mods.GROUPS):
            dot = " *" if any(mods.BY_KEY[k].group == group for k in diff) else ""
            notebook.tab(i, text=group + dot)
        summary.configure(text=f"{len(diff)} setting(s) differ from stock" if diff
                          else "All settings are stock")

    for group in mods.GROUPS:
        group_frames[group] = make_tab(group)
        group_items[group] = []

    hidden = {m.key: m.default for m in mods.MODS if m.hidden}   # loaded values of options not shown
    for mod in mods.MODS:
        if mod.hidden or mod.group == "Light Show":
            continue
        parent = group_frames[mod.group]
        item = ttk.Frame(parent)
        item.grid(row=len(group_items[mod.group]), column=0, sticky="ew", pady=(2, 4))
        group_items[mod.group].append(mod.key)
        row = ttk.Frame(item)
        row.pack(fill="x")
        w = {"item": item}

        if mod.kind == "bool":
            var = tk.BooleanVar(value=mod.default)
            mark = ttk.Checkbutton(row, text=mod.title, variable=var, command=refresh)
            mark.pack(side="left")
            w.update(get=var.get, set=var.set)
        else:
            mark = ttk.Label(row, text=mod.title + ":", width=28)
            mark.pack(side="left")
        if mod.kind == "int":
            var = tk.IntVar(value=mod.default)
            value_label = ttk.Label(row, width=9)

            def moved(v, var=var, lab=value_label, m=mod):
                var.set(round(float(v)))
                lab.configure(text=m.label(var.get()))
                refresh()
            scale = ttk.Scale(row, from_=mod.lo, to=mod.hi, length=240, command=moved)
            scale.pack(side="left", padx=6)
            value_label.pack(side="left")

            def set_int(v, scale=scale, var=var, lab=value_label, m=mod):
                scale.set(v)
                var.set(v)
                lab.configure(text=m.label(v))
            set_int(mod.default)
            w.update(get=var.get, set=set_int)
        elif mod.kind == "choice":
            box = ttk.Combobox(row, values=mod.labels or [str(c) for c in mod.choices],
                               width=24, state="readonly")
            box.pack(side="left", padx=6)
            box.bind("<<ComboboxSelected>>", refresh)
            w.update(get=lambda box=box, m=mod: m.choices[box.current()],
                     set=lambda v, box=box, m=mod: box.current(m.choices.index(v)))
            w["set"](mod.default)
        elif mod.kind == "text":
            var = tk.StringVar(value=mod.default)
            entry = ttk.Entry(row, textvariable=var, width=18)
            entry.pack(side="left", padx=6)
            count = ttk.Label(row, width=7)
            count.pack(side="left")

            def update_count(*_, var=var, count=count, limit=mod.hi):
                text = var.get()
                ok = 0 < len(text.strip()) and len(text) <= limit and all(32 <= ord(c) < 127 for c in text)
                count.configure(text=f"{len(text)}/{limit}", foreground="#070" if ok else "#c00")
                refresh()
            var.trace_add("write", update_count)
            w.update(get=var.get, set=var.set, count=update_count)

        stock = ttk.Label(row, text=f"stock: {mod.label(mod.default)}", foreground="#888",
                          cursor="hand2")
        stock.pack(side="left", padx=10)

        def restore(e, w=w, m=mod):
            w["set"](m.default)
            refresh()
        stock.bind("<Button-1>", restore)
        stock.bind("<Enter>", lambda e: e.widget.configure(foreground="#0050c0",
                                                           font=("Segoe UI", 9, "underline")))
        stock.bind("<Leave>", lambda e: e.widget.configure(foreground="#888", font=("Segoe UI", 9)))
        if mod.help:
            ttk.Label(item, text=mod.help, foreground="#555", wraplength=wrap, justify="left").pack(
                anchor="w", padx=(22, 0))
        w["mark"] = mark
        widgets[mod.key] = w

    # ------------------------------------------------------------------ Lights tab
    def build_lights(parent):
        import colorsys
        import copy
        import math
        import random
        import time
        bold = ("Segoe UI", 10, "bold")
        slots = list(mods.LED_SLOTS)
        tab_names = {"led_on_multi": "Always on, Multicolor", "led_on_color": "Always on, a color",
                     "led_breathe_multi": "Breathing, Multicolor", "led_breathe_color": "Breathing, a color"}
        stock_info = {"led_on_multi": "Stock: a still rainbow.",
                      "led_on_color": "Stock: the color picked in the menu.",
                      "led_breathe_multi": "Stock: a flowing rainbow.",
                      "led_breathe_color": "Stock: the color picked in the menu, fading in and out."}
        anims = {mods.ANIM_OF[s]: copy.deepcopy(mods.BY_KEY[mods.ANIM_OF[s]].default) for s in slots}
        custom = {s: tk.BooleanVar(value=False) for s in slots}
        cur = [0]

        head = ttk.Frame(parent)
        head.grid(row=0, column=0, sticky="ew")
        head.columnconfigure(0, weight=1)
        ttk.Label(head, text="One tab per LED mode and color of the controller menu, each with its own effects. "
                  "A theme sets all four.", foreground="#555", wraplength=wrap, justify="left").grid(
            row=0, column=0, sticky="w")

        # strips of small animated tiles, scrolled sideways (mouse wheel over a strip scrolls it)
        tiles = []           # [canvas, dots, anim] to animate
        strip_canvases = set()

        def wheel(e):
            w = root.winfo_containing(e.x_root, e.y_root)
            while w is not None:
                if w in strip_canvases:
                    w.xview_scroll(int(-e.delta / 120), "units")
                    return
                w = w.master
            canvases[notebook.index("current")].yview_scroll(int(-e.delta / 120), "units")
        root.bind_all("<MouseWheel>", wheel)

        def strip(master):
            outer = ttk.Frame(master)
            cv = tk.Canvas(outer, height=90, highlightthickness=0, bg=ttk.Style().lookup("TFrame", "background"))
            bar = ttk.Scrollbar(outer, orient="horizontal", command=cv.xview)
            inner = ttk.Frame(cv)
            inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
            cv.create_window((0, 0), window=inner, anchor="nw")
            cv.configure(xscrollcommand=bar.set, xscrollincrement=40)
            cv.pack(fill="x", expand=True)
            bar.pack(fill="x")
            strip_canvases.add(cv)
            return outer, inner

        def add_tile(inner, column, name, anim_, on_click):
            cell = ttk.Frame(inner, width=68, height=88)
            cell.grid(row=0, column=column, padx=(0, 4))
            cell.pack_propagate(False)
            c = tk.Canvas(cell, width=56, height=44, bg="#16181d", highlightthickness=2,
                          highlightbackground="#16181d", cursor="hand2")
            c.pack()
            dots = [None] * 10
            for i in range(10):                      # left grip 6-10 top to bottom, right grip 5-1
                x, row = (20, i - 5) if i >= 5 else (40, 4 - i)
                y = 7 + row * 8
                dots[i] = c.create_oval(x - 3, y - 3, x + 3, y + 3, outline="", fill="#000000")
            ttk.Label(cell, text=name, font=("Segoe UI", 7), wraplength=64, justify="center",
                      anchor="n").pack(fill="x")
            for w in (c, cell):
                w.bind("<Button-1>", lambda e: on_click(name))
            entry = [c, dots, anim_]
            tiles.append(entry)
            return entry

        def effect_anim(name, colors=None, speed=1.0):
            e = fx.BY_NAME[name]
            frames_, ms, fade = e.make(*(colors if colors is not None else e.colors))
            return {"frames": frames_, "ms": max(20, min(2000, round(ms / speed))), "fade": fade,
                    "menu_color": False, "react": "none"}

        # ---- themes: collapsed by default; a theme sets all four light modes
        theme_head = ttk.Frame(parent)
        theme_head.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        theme_toggle = ttk.Label(theme_head, font=bold, cursor="hand2")
        theme_toggle.pack(side="left")
        ttk.Button(theme_head, text="Import...", command=lambda: import_show()).pack(side="right")
        ttk.Button(theme_head, text="Export...", command=lambda: export_show()).pack(side="right", padx=(0, 4))
        theme_body = ttk.Frame(parent)
        theme_open = [False]

        def toggle_themes(e=None):
            if e is not None:
                theme_open[0] = not theme_open[0]
            theme_toggle.configure(text=("▾" if theme_open[0] else "▸")
                                   + " Themes: set all four light modes at once")
            if theme_open[0]:
                theme_body.grid(row=2, column=0, sticky="ew", pady=(4, 0))
            else:
                theme_body.grid_forget()
        theme_toggle.bind("<Button-1>", toggle_themes)
        toggle_themes()
        theme_strip, theme_inner = strip(theme_body)
        theme_strip.pack(fill="x")
        theme_about = ttk.Label(theme_body, foreground="#555")
        theme_about.pack(anchor="w", pady=(2, 0))

        def load_theme(name):
            if any(custom[s].get() for s in slots) and not messagebox.askyesno(
                    "Load theme", f"Replace all four light modes with “{name}”?", parent=root):
                return
            if name == "Stock":
                for s in slots:
                    custom[s].set(False)
                theme_about.configure(text="Stock: every light mode shows its stock effect.")
            else:
                for s, a in zip(slots, fx.THEMES[name][1]()):
                    anims[mods.ANIM_OF[s]] = a
                    custom[s].set(True)
                theme_about.configure(text=f"{name}: {fx.THEMES[name][0]}")
            cur[0] = 0
            place_editor()

        stock_tile = {"frames": [list(mods.STOCK_PATTERN)], "ms": 200, "fade": False, "menu_color": False,
                      "react": "none"}
        add_tile(theme_inner, 0, "Stock", stock_tile, load_theme)
        for k, name in enumerate(fx.THEMES):
            add_tile(theme_inner, k + 1, name, fx.THEMES[name][1]()[0], load_theme)

        # ---- effects for one light mode: shown inside the tab, a click applies it to that mode
        fx_box = ttk.Frame(parent)
        fx_cat = tk.StringVar(value=fx.CATEGORIES[0])
        fx_cats = ttk.Frame(fx_box)
        fx_cats.pack(anchor="w")
        ttk.Label(fx_cats, text="Effects", font=bold).pack(side="left", padx=(0, 10))
        fx_strip, fx_inner = strip(fx_box)
        fx_strip.pack(fill="x", pady=(4, 0))
        fx_params = ttk.Frame(fx_box)
        fx_params.pack(anchor="w", pady=(2, 0))
        last = {}            # slot -> {"name", "colors", "speed"} of the effect applied last
        fx_tiles = {}

        def apply_effect(name, colors=None, speed=1.0):
            s = slot()
            e = fx.BY_NAME[name]
            last[s] = {"name": name, "colors": list(colors if colors is not None else e.colors), "speed": speed}
            a = effect_anim(name, last[s]["colors"], speed)
            custom[s].set(True)
            set_animation(a["frames"], ms=a["ms"], fade=a["fade"])
            place_editor()

        def show_params(*_):
            for w in fx_params.winfo_children():
                w.destroy()
            p = last.get(slot())
            for name_, entry in fx_tiles.items():
                entry[0].configure(highlightbackground="#0078d4" if p and p["name"] == name_ else "#16181d")
            if not p:
                ttk.Label(fx_params, text="Click an effect to use it in this light mode.", foreground="#888").pack(
                    side="left")
                return
            e = fx.BY_NAME[p["name"]]
            ttk.Label(fx_params, text=p["name"], font=("Segoe UI", 9, "bold")).pack(side="left")
            ttk.Label(fx_params, text=e.about, foreground="#555").pack(side="left", padx=(8, 12))
            for k, col in enumerate(p["colors"]):
                def change(k=k):
                    c = colorchooser.askcolor(p["colors"][k], title=f"{p['name']}: color {k + 1}", parent=root)[1]
                    if c:
                        colors = list(p["colors"])
                        colors[k] = c
                        apply_effect(p["name"], colors, p["speed"])
                tk.Button(fx_params, width=2, relief="flat", bd=0, bg=col, activebackground=col, cursor="hand2",
                          highlightthickness=1, highlightbackground="#999", command=change).pack(side="left", padx=(0, 4))
            ttk.Label(fx_params, text="Speed").pack(side="left", padx=(8, 4))
            sp = tk.DoubleVar(value=p["speed"])
            scale = ttk.Scale(fx_params, from_=0.25, to=4, length=120, variable=sp)
            scale.pack(side="left")
            lbl = ttk.Label(fx_params, text=f"{p['speed']:.2g}x", width=5)
            lbl.pack(side="left", padx=4)
            scale.bind("<ButtonRelease-1>", lambda e_: apply_effect(p["name"], p["colors"], round(sp.get(), 2)))
            sp.trace_add("write", lambda *a_: lbl.configure(text=f"{sp.get():.2g}x"))

        def show_effects(*_):
            for w in fx_inner.winfo_children():
                w.destroy()
            tiles[:] = [t for t in tiles if t[0].winfo_exists()]
            fx_tiles.clear()
            for k, e in enumerate([e for e in fx.EFFECTS if e.category == fx_cat.get()]):
                fx_tiles[e.name] = add_tile(fx_inner, k, e.name, effect_anim(e.name), lambda n: apply_effect(n))
            show_params()
        for name in fx.CATEGORIES:
            ttk.Radiobutton(fx_cats, text=name, value=name, variable=fx_cat, style="Toolbutton",
                            command=show_effects).pack(side="left", padx=(0, 2))

        # a light show on its own (the four light modes and the rainbow speed), to share
        show_keys = list(mods.LED_SLOTS) + list(mods.ANIM_OF.values()) + ["rainbow_speed"]

        def export_show():
            path = filedialog.asksaveasfilename(
                title="Export light show", initialdir=str(OUT_DIR), initialfile="my_light_show.json",
                defaultextension=".json", filetypes=[("Light show", "*.json")])
            if path:
                save_settings(path, {k: widgets[k]["get"]() for k in show_keys})
                say(f"Exported the light show to {path}\n")

        def import_show():
            path = filedialog.askopenfilename(title="Import light show", initialdir=str(OUT_DIR),
                                              filetypes=[("Light show or settings", "*.json")])
            if not path:
                return
            try:
                data = load_settings(path)
                for k in show_keys:
                    mods._check(mods.BY_KEY[k], data[k])
            except Exception as error:
                messagebox.showerror("Not imported", str(error), parent=root)
                return
            for k in show_keys:
                widgets[k]["set"](data[k])
            place_editor()
            say(f"Imported the light show from {Path(path).name}; other settings unchanged.\n")

        def animate_tiles():
            t = int(time.monotonic() * 1000)
            lt = int(255 * (0.5 + 0.5 * math.sin(t / 700)))
            ls = int(255 * abs(math.sin(t / 900)))
            sim = dict(lt=lt, rt=255 - lt, ls=ls, rs=255 - ls, held=(t // 900) % 2 == 0, battery=(t // 60) % 101)
            for c, dots, a in tiles:
                if c.winfo_exists() and c.winfo_ismapped():
                    for d, col in zip(dots, led_colors(a, t, **sim)):
                        c.itemconfigure(d, fill=col)
            root.after(80, animate_tiles)
        root.after(400, animate_tiles)


        tabs = ttk.Notebook(parent)
        tabs.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        pages = {}
        checks = {}
        speeds = mods.RAINBOW_SPEEDS
        speed_box = None
        for slot in slots:
            page = ttk.Frame(tabs, padding=(12, 10))
            tabs.add(page, text=tab_names[slot])
            pages[slot] = page
            top = ttk.Frame(page)
            top.grid(row=0, column=0, sticky="w")
            chk = ttk.Checkbutton(top, text="Customize animation", variable=custom[slot],
                                  command=lambda slot=slot: customize(slot))
            chk.pack(side="left")
            checks[slot] = chk
            info = ttk.Label(top, text=stock_info[slot], foreground="#555")
            info.pack(side="left", padx=(16, 0))
            if slot == "led_breathe_multi":
                ttk.Label(top, text="Speed:", foreground="#555").pack(side="left", padx=(16, 4))
                speed_box = ttk.Combobox(top, values=mods.BY_KEY["rainbow_speed"].labels, width=14,
                                         state="readonly")
                speed_box.pack(side="left")
                speed_box.current(0)
                speed_box.bind("<<ComboboxSelected>>", lambda e: refresh())
            key = mods.ANIM_OF[slot]
            widgets[slot] = dict(get=custom[slot].get,
                                 set=lambda v, slot=slot: (custom[slot].set(v), place_editor()), mark=chk)
            widgets[key] = dict(get=lambda key=key: copy.deepcopy(anims[key]),
                                set=lambda v, key=key: (anims.__setitem__(key, copy.deepcopy(v)), show()),
                                mark=chk)
        widgets["rainbow_speed"] = dict(get=lambda: speeds[speed_box.current()],
                                        set=lambda v: speed_box.current(speeds.index(v)), mark=speed_box)


        def slot():
            return slots[tabs.index("current")]

        def anim():
            return anims[mods.ANIM_OF[slot()]]

        def frames():
            return anim()["frames"]

        def customize(s):
            place_editor()

        # the editor lives in the light-mode tab being shown
        editor = ttk.Frame(parent)

        def place_editor(*_):
            s = slot()
            for i, sl in enumerate(slots):
                tabs.tab(i, text=tab_names[sl] + (" *" if custom[sl].get() else ""))
            fx_box.grid(in_=pages[s], row=1, column=0, sticky="ew", pady=(10, 0))
            fx_box.lift()
            pages[s].columnconfigure(0, weight=1)
            if custom[s].get():
                editor.grid(in_=pages[s], row=2, column=0, sticky="nw", pady=(12, 0))
                editor.lift()
            else:
                editor.grid_forget()
            show()
            show_params()
        tabs.bind("<<NotebookTabChanged>>", place_editor)

        def edited():
            show()

        def show():
            a = anim()
            cur[0] = min(cur[0], len(a["frames"]) - 1)
            for b, c in zip(swatches, a["frames"][cur[0]]):
                b.configure(bg=c, activebackground=c)
            frame_label.configure(text=f"Frame {cur[0] + 1} of {len(a['frames'])}")
            del_btn.state(["!disabled"] if len(a["frames"]) > 1 else ["disabled"])
            for b in (add_btn, dup_btn):
                b.state(["!disabled"] if len(a["frames"]) < mods.MAX_FRAMES else ["disabled"])
            set_ms(a["ms"])
            fade_var.set(a["fade"])
            menu_var.set(a["menu_color"])
            menu_ok = mods.ANIM_OF[slot()] in mods.MENU_COLOR_OK
            if menu_ok:
                menu_row.grid()
            else:
                menu_row.grid_remove()
            react_box.current(mods.REACT.index(a["react"]))
            if ready:
                s = dict(mods.stock_settings(), **get_values())
                used, room = mods.led_used(s), mods.led_space()
                space.configure(text=f"Space used: {used} of {room} bytes",
                                foreground="#c00" if used > room else "#888")
            refresh()

        def edit_frame(colors):
            frames()[cur[0]] = list(colors)
            edited()

        def grey(c):
            v = max(int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))
            return f"#{v:02x}{v:02x}{v:02x}"

        def set_animation(new, ms=None, fade=None):
            a = anim()
            if a["menu_color"]:
                new = [[grey(c) for c in f] for f in new]
            a["frames"] = new[:mods.MAX_FRAMES]
            if ms:
                a["ms"] = ms
            if fade is not None:
                a["fade"] = fade
            cur[0] = 0
            edited()

        def ask(initial, title_):
            if anim()["menu_color"]:
                return "#ffffff"            # the menu color fills it in
            return colorchooser.askcolor(initial, title=title_, parent=root)[1]

        # frames
        nav = ttk.Frame(editor)
        nav.grid(row=0, column=0, sticky="ew")

        def go(step):
            cur[0] = (cur[0] + step) % len(frames())
            show()

        def add(copy_it):
            f = frames()
            f.insert(cur[0] + 1, list(f[cur[0]]) if copy_it else ["#000000"] * 10)
            cur[0] += 1
            edited()

        def delete():
            if len(frames()) > 1:
                del frames()[cur[0]]
                edited()
        ttk.Button(nav, text="<", width=3, command=lambda: go(-1)).pack(side="left")
        frame_label = ttk.Label(nav, width=12, anchor="center")
        frame_label.pack(side="left")
        ttk.Button(nav, text=">", width=3, command=lambda: go(1)).pack(side="left", padx=(0, 8))
        add_btn = ttk.Button(nav, text="Add", width=9, command=lambda: add(False))
        add_btn.pack(side="left", padx=(0, 4))
        dup_btn = ttk.Button(nav, text="Duplicate", width=9, command=lambda: add(True))
        dup_btn.pack(side="left", padx=(0, 4))
        del_btn = ttk.Button(nav, text="Delete", width=9, command=delete)
        del_btn.pack(side="left")
        space = ttk.Label(nav, foreground="#888")
        space.pack(side="right")

        # the 10 colors of this frame, as they sit on the grips
        strip = ttk.Frame(editor)
        strip.grid(row=1, column=0, sticky="w", pady=(10, 0))
        swatches = [None] * 10
        for g, (label, order) in enumerate((("Left grip, top to bottom", range(5, 10)),
                                            ("Right grip, bottom to top", range(0, 5)))):
            grip = ttk.Frame(strip)
            grip.pack(side="left", padx=(0 if g == 0 else 24, 0))
            ttk.Label(grip, text=label, foreground="#555").pack(anchor="w")
            cells = ttk.Frame(grip)
            cells.pack(anchor="w")
            for i in order:
                cell = ttk.Frame(cells)
                cell.pack(side="left", padx=(0, 3))

                def pick(i=i):
                    if anim()["menu_color"]:
                        levels = ["#ffffff", "#c0c0c0", "#808080", "#404040", "#000000"]
                        now = frames()[cur[0]][i]
                        f = list(frames()[cur[0]])
                        f[i] = levels[(levels.index(now) + 1) % 5] if now in levels else "#ffffff"
                        edit_frame(f)
                        return
                    chosen = colorchooser.askcolor(frames()[cur[0]][i], title=f"LED {i + 1}", parent=root)[1]
                    if chosen:
                        f = list(frames()[cur[0]])
                        f[i] = chosen
                        edit_frame(f)
                b = tk.Button(cell, width=4, height=2, relief="flat", bd=0, cursor="hand2", command=pick,
                              highlightthickness=1, highlightbackground="#999")
                b.pack()
                ttk.Label(cell, text=str(i + 1), foreground="#999").pack()
                swatches[i] = b

        # tools: LEDs 0-4 are the right grip (bottom to top), 5-9 the left grip (top to bottom)
        def two(t1, t2, c1, c2):
            a = ask(c1, t1)
            b = a and ask(c2, t2)
            return (a, b) if a and b else None

        # fill this frame
        def gradient():
            ab = two("Gradient: LED 1", "Gradient: LED 10", frames()[cur[0]][0], frames()[cur[0]][-1])
            if ab:
                edit_frame([fx.blend(ab[0], ab[1], i / 9) for i in range(10)])

        def one_color():
            c = ask(frames()[cur[0]][0], "All LEDs")
            if c:
                edit_frame([c] * 10)

        def grip_colors():
            ab = two("Left grip", "Right grip", "#ff0040", "#0080ff")
            if ab:
                edit_frame(fx.grips(*ab)[0][0])

        def height_gradient():
            ab = two("Bottom", "Top", "#ff2000", "#ffd000")
            if ab:
                edit_frame(fx.height_gradient(*ab)[0][0])

        def mirror():
            f = list(frames()[cur[0]])
            edit_frame(f[:5] + f[:5][::-1])

        def shift():
            f = frames()[cur[0]]
            edit_frame(f[-1:] + f[:-1])

        def scale(k):
            edit_frame([fx.dim(c, k) for c in frames()[cur[0]]])

        def buttons(r, title_, items, cols=5, width=13):
            ttk.Label(editor, text=title_, foreground="#555").grid(row=r, column=0, sticky="w", pady=(12, 3))
            box = ttk.Frame(editor)
            box.grid(row=r + 1, column=0, sticky="w")
            for n, (text, command) in enumerate(items):
                ttk.Button(box, text=text, width=width, command=command).grid(
                    row=n // cols, column=n % cols, padx=(0, 4), pady=(0, 4), sticky="w")

        buttons(2, "Fill this frame", [
            ("Rainbow", lambda: edit_frame([fx.hue(i / 10) for i in range(10)])),
            ("Gradient...", gradient), ("One color...", one_color), ("Grip colors...", grip_colors),
            ("Bottom to top...", height_gradient), ("Mirror grips", mirror), ("Shift one", shift),
            ("Random", lambda: edit_frame([fx.hue(random.random()) for _ in range(10)])),
            ("Brighter", lambda: scale(1.4)), ("Darker", lambda: scale(0.6)),
            ("Off", lambda: edit_frame([fx.OFF] * 10))])
        # options
        opts = ttk.Frame(editor)
        opts.grid(row=6, column=0, sticky="w", pady=(12, 0))
        ttk.Label(opts, text="Frame time").grid(row=0, column=0, sticky="w")
        ms_label = ttk.Label(opts, width=8)
        quiet = [False]

        def moved(v):
            if quiet[0]:
                return
            anim()["ms"] = round(float(v))
            ms_label.configure(text=f"{anim()['ms']} ms")
            refresh()
        ms_scale = ttk.Scale(opts, from_=20, to=2000, length=260, command=moved)
        ms_scale.grid(row=0, column=1, sticky="w", padx=8)
        ms_label.grid(row=0, column=2, sticky="w")

        def set_ms(v):
            quiet[0] = True
            ms_scale.set(v)
            quiet[0] = False
            ms_label.configure(text=f"{v} ms")

        def toggle(key, var):
            anim()[key] = var.get()
            if key == "menu_color" and var.get():
                anim()["frames"] = [[grey(c) for c in f] for f in anim()["frames"]]
            edited()
        fade_var = tk.BooleanVar()
        ttk.Checkbutton(opts, text="Smooth fade between frames", variable=fade_var,
                        command=lambda: toggle("fade", fade_var)).grid(row=1, column=0, columnspan=3,
                                                                       sticky="w", pady=(6, 0))
        menu_var = tk.BooleanVar()
        menu_row = ttk.Frame(opts)
        menu_row.grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(menu_row, text="Use the color picked in the controller menu (frames become "
                        "brightness)", variable=menu_var, command=lambda: toggle("menu_color", menu_var)).pack(
            side="left")
        react_row = ttk.Frame(opts)
        react_row.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(react_row, text="React to").pack(side="left")
        react_names = {"none": "Nothing", "triggers": "Triggers: LT and RT fill their grip from the bottom",
                       "triggers_glow": "Triggers: each grip lights up as its trigger is pulled",
                       "sticks": "Sticks: each grip lights up as its stick moves",
                       "buttons": "Any button: brighter while one is held",
                       "battery": "Battery: both grips fill to the charge level",
                       "turbo": "Turbo: brighter while turbo is on",
                       "macro": "Macro: brighter while a macro plays"}
        for key, name in (("a", "A"), ("b", "B"), ("x", "X"), ("y", "Y"), ("lb", "LB"), ("rb", "RB"),
                          ("back", "Back"), ("start", "Start"), ("ls", "LS click"), ("rs", "RS click"),
                          ("dpad", "D-pad"), ("home", "Home"), ("capture", "Capture"),
                          ("paddles", "Back buttons M1-M4")):
            react_names[f"button_{key}"] = f"{name}: brighter while held"
        react_box = ttk.Combobox(react_row, values=[react_names[k] for k in mods.REACT], width=50,
                                 state="readonly")
        react_box.pack(side="left", padx=8)

        def react_changed(e):
            anim()["react"] = mods.REACT[react_box.current()]
            edited()
        react_box.bind("<<ComboboxSelected>>", react_changed)

        # floating preview, shown while this tab is open
        pw = tk.Toplevel(root)
        pw.title("Light Show preview")
        pw.resizable(False, False)
        pw.protocol("WM_DELETE_WINDOW", lambda: None)
        try:
            pw.attributes("-toolwindow", True)
        except tk.TclError:
            pass
        pw.withdraw()
        views = led_views(300)
        view = tk.StringVar(value="Front")
        body = ttk.Frame(pw, padding=8)
        body.pack()
        pv_title = ttk.Label(body, font=bold)
        pv_title.pack(anchor="w")
        pv = tk.Label(body, bd=0, bg="#16181d")
        pv.pack(anchor="w", pady=(4, 0))
        row_ = ttk.Frame(body)
        row_.pack(anchor="w", pady=(6, 0))
        for name in views:
            ttk.Radiobutton(row_, text=name, value=name, variable=view).pack(side="left", padx=(0, 8))
        playing = tk.BooleanVar(value=True)
        ttk.Checkbutton(row_, text="Play", variable=playing).pack(side="left", padx=(8, 0))
        tint = ["#ff8000"]
        inputs_open = tk.BooleanVar(value=False)
        inputs_toggle = ttk.Label(body, foreground="#555", cursor="hand2")
        inputs_toggle.pack(anchor="w", pady=(8, 0))
        inputs = ttk.Frame(body)
        tint_row = ttk.Frame(inputs)
        tint_row.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Label(tint_row, text="Menu color for the preview", foreground="#888").pack(side="left")

        def pick_tint():
            c = colorchooser.askcolor(tint[0], title="Menu color for the preview", parent=pw)[1]
            if c:
                tint[0] = c
                tint_btn.configure(bg=c, activebackground=c)
        tint_btn = tk.Button(tint_row, width=3, relief="flat", bd=0, bg=tint[0], activebackground=tint[0],
                             highlightthickness=1, highlightbackground="#999", command=pick_tint, cursor="hand2")
        tint_btn.pack(side="left", padx=(8, 0))

        # inputs: simulated until More is opened, then set by hand
        level = {k: tk.IntVar(value=v) for k, v in (("lt", 0), ("rt", 0), ("ls", 0), ("rs", 0), ("battery", 60))}
        held = [False]
        for r, (key, text, top) in enumerate((("lt", "LT", 255), ("rt", "RT", 255), ("ls", "Left stick", 255),
                                              ("rs", "Right stick", 255), ("battery", "Battery %", 100))):
            ttk.Label(inputs, text=text, foreground="#555").grid(row=r + 1, column=0, sticky="w")
            ttk.Scale(inputs, from_=0, to=top, length=190,
                      command=lambda v, key=key: level[key].set(round(float(v)))).grid(row=r + 1, column=1, padx=6)
        press = ttk.Button(inputs, text="Hold to press a button")
        press.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))
        press.bind("<ButtonPress-1>", lambda e: held.__setitem__(0, True))
        press.bind("<ButtonRelease-1>", lambda e: held.__setitem__(0, False))

        def toggle_inputs(e=None):
            if e is not None:
                inputs_open.set(not inputs_open.get())
            if inputs_open.get():
                inputs_toggle.configure(text="▾ More: menu color and inputs")
                inputs.pack(anchor="w", pady=(4, 0), after=inputs_toggle)
            else:
                inputs_toggle.configure(text="▸ More: menu color and inputs")
                inputs.pack_forget()
        inputs_toggle.bind("<Button-1>", toggle_inputs)
        toggle_inputs()
        placed = [False]

        def follow(*_):
            lights = notebook.index("current") == mods.GROUPS.index("Light Show")
            if lights and root.state() != "iconic":
                if not placed[0]:
                    pw.transient(root)
                    root.update_idletasks()
                    x = root.winfo_rootx() + root.winfo_width() + 8
                    if x + 330 > root.winfo_screenwidth():
                        x = root.winfo_rootx() + root.winfo_width() - 340
                    pw.geometry(f"+{x}+{root.winfo_rooty() + 40}")
                    placed[0] = True
                pw.deiconify()
            else:
                pw.withdraw()
        notebook.bind("<<NotebookTabChanged>>", follow, add="+")
        root.bind("<Unmap>", lambda e: e.widget is root and pw.withdraw(), add="+")
        root.bind("<Map>", lambda e: e.widget is root and follow(), add="+")

        def render():
            from PIL import Image, ImageChops, ImageTk
            s = slot()
            t = int(time.monotonic() * 1000)
            if custom[s].get():
                a = anim()
                if not playing.get():
                    t = cur[0] * a["ms"]
                if inputs_open.get():
                    lt, rt, ls, rs = (level[k].get() for k in ("lt", "rt", "ls", "rs"))
                    pressed, battery = held[0], level["battery"].get()
                else:
                    now = int(time.monotonic() * 1000)
                    lt = int(255 * (0.5 + 0.5 * math.sin(now / 700)))
                    ls = int(255 * abs(math.sin(now / 900)))
                    rt, rs = 255 - lt, 255 - ls
                    pressed, battery = (now // 900) % 2 == 0, (now // 60) % 101
                colors = led_colors(a, t, tint[0], lt=lt, rt=rt, ls=ls, rs=rs, held=pressed, battery=battery)
                pv_title.configure(text=f"{tab_names[s]}: custom")
            else:
                colors = stock_colors(s, t, tint[0], speeds[speed_box.current()])
                pv_title.configure(text=f"{tab_names[s]}: stock")
            base, glows = views[view.get()]
            out = base
            for glow, c in zip(glows, colors):
                if glow is not None and c != "#000000":
                    out = ImageChops.add(out, ImageChops.multiply(Image.new("RGB", base.size, c), glow))
            pv.image = ImageTk.PhotoImage(out)
            pv.configure(image=pv.image)
            root.after(40, render)
        root.after(300, render)
        show_effects()
        place_editor()
        return place_editor

    led_refresh = build_lights(group_frames["Light Show"])

    # ------------------------------------------------------------------ Screen tab
    def build_screen(parent):
        import screen_theme
        bold = ("Segoe UI", 10, "bold")
        ttk.Label(parent, text="Screen themes recolor every picture of a screen firmware, or swap in your own. "
                  "They need the screen firmware file: the Manba's is not available yet (it needs a dump "
                  "from the screen chip, see screen/README.md); the Anbernic RG G01's public .ufw works.",
                  foreground="#555", wraplength=wrap, justify="left").grid(row=0, column=0, sticky="w")
        ttk.Label(parent, text="Never flash a G01 screen firmware to a Manba. Nothing here is sent to a device.",
                  foreground="#b00020", font=("Segoe UI", 9, "bold")).grid(row=1, column=0, sticky="w", pady=(4, 10))
        form = ttk.Frame(parent)
        form.grid(row=2, column=0, sticky="w")
        source = tk.StringVar()
        ttk.Label(form, text="Screen firmware").grid(row=0, column=0, sticky="w")
        ttk.Entry(form, textvariable=source, width=62).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Button(form, text="...", width=3, command=lambda: source.set(filedialog.askopenfilename(
            title="Screen firmware (.ufw or flash dump)", filetypes=[("Screen firmware", "*.ufw *.bin"),
                                                                     ("All files", "*.*")]) or source.get())).grid(
            row=0, column=2)
        themes = list(screen_theme.THEMES) + ["hue"]
        labels = [f"{n}: {screen_theme.THEMES[n][0]}" for n in screen_theme.THEMES] + ["hue: rotate every color"]
        ttk.Label(form, text="Theme").grid(row=1, column=0, sticky="w", pady=(8, 0))
        theme_box = ttk.Combobox(form, values=labels, width=40, state="readonly")
        theme_box.grid(row=1, column=1, sticky="w", padx=6, pady=(8, 0))
        theme_box.current(0)
        hue = tk.IntVar(value=120)
        hue_row = ttk.Frame(form)
        hue_row.grid(row=2, column=1, sticky="w", padx=6, pady=(4, 0))
        ttk.Label(hue_row, text="Hue rotation").pack(side="left")
        ttk.Scale(hue_row, from_=0, to=359, length=200, variable=hue,
                  command=lambda v: hue_lbl.configure(text=f"{int(float(v))} deg")).pack(side="left", padx=6)
        hue_lbl = ttk.Label(hue_row, text="120 deg", width=8)
        hue_lbl.pack(side="left")
        pictures = tk.StringVar()
        ttk.Label(form, text="Own pictures").grid(row=3, column=0, sticky="w", pady=(8, 0))
        ttk.Entry(form, textvariable=pictures, width=62).grid(row=3, column=1, sticky="w", padx=6, pady=(8, 0))
        ttk.Button(form, text="...", width=3, command=lambda: pictures.set(filedialog.askdirectory(
            title="Folder of NUMBER.png pictures") or pictures.get())).grid(row=3, column=2, pady=(8, 0))
        ttk.Label(form, text="Optional: NUMBER.png replaces picture NUMBER (numbers from screen-unpack).",
                  foreground="#888").grid(row=4, column=1, sticky="w", padx=6)
        actions = ttk.Frame(parent)
        actions.grid(row=3, column=0, sticky="w", pady=(10, 0))
        preview = ttk.Frame(parent)
        preview.grid(row=4, column=0, sticky="w", pady=(10, 0))
        state = {"images": None, "app_of": None, "photos": []}

        def choice():
            name = themes[theme_box.current()]
            return (None, hue.get()) if name == "hue" else (name, None)

        def load_images(path):
            import screen_images
            import screen_tool
            if state["app_of"] != path:
                _, app, _ = screen_tool.read_firmware(Path(path).read_bytes())
                state["images"], state["app_of"] = screen_images.find_images(app), path
            return state["images"]

        def show_preview(images, error):
            from PIL import Image, ImageTk
            import screen_images
            for w in preview.winfo_children():
                w.destroy()
            state["photos"].clear()
            if error is not None:
                ttk.Label(preview, text=f"Could not read it: {error}", foreground="#b00020").grid(row=0, column=0)
                return
            name, deg = choice()
            fn = screen_theme.theme_function(name, deg)
            def colored(img):        # pixels a theme can change: neither grey nor nearly black
                import colorsys
                n = 0
                for v in set(img["pixels"]):
                    r, g, b = (c / 255 for c in screen_images.rgb565_to_rgb(v))
                    h, sat, val = colorsys.rgb_to_hsv(r, g, b)
                    n += sat >= 0.15 and val >= 0.08
                return n * min(img["width"] * img["height"], 20000)
            ranked = sorted(range(len(images)), key=lambda n: -colored(images[n]))
            shown = [n for n in ranked if screen_theme.themed_picture(images[n], fn) is not None][:6]
            ttk.Label(preview, text=f"{len(images)} pictures. The most colorful ones, before and after:",
                      foreground="#555").grid(row=0, column=0, columnspan=4, sticky="w")
            for k, n in enumerate(shown):
                img = images[n]
                before = Image.new("RGB", (img["width"], img["height"]))
                before.putdata([screen_images.rgb565_to_rgb(v) for v in img["pixels"]])
                after = screen_theme.themed_picture(img, fn)
                for j, pic in enumerate((before, after)):
                    pic = pic.copy()
                    pic.thumbnail((190, 140))
                    photo = ImageTk.PhotoImage(pic)
                    state["photos"].append(photo)
                    tk.Label(preview, image=photo, bd=0, bg="#16181d").grid(
                        row=1 + (k // 2), column=(k % 2) * 2 + j, padx=2, pady=2)

        def do_preview():
            path = source.get()
            if not path:
                messagebox.showinfo("Screen themes", "Pick a screen firmware file first.", parent=root)
                return
            run_busy([root], actions, lambda: load_images(path), show_preview)

        def do_save():
            path = source.get()
            if not path:
                messagebox.showinfo("Screen themes", "Pick a screen firmware file first.", parent=root)
                return
            out = filedialog.asksaveasfilename(title="Save themed screen firmware", defaultextension=Path(path).suffix,
                                               initialfile=f"{Path(path).stem}_themed{Path(path).suffix}")
            if not out:
                return
            out = free_name(Path(out))
            name, deg = choice()

            def work():
                data, report, _, _ = screen_theme.make_theme(Path(path).read_bytes(), name, deg,
                                                             pictures.get() or None)
                out.write_bytes(data)
                return len(report)

            def done(count, error):
                if error is not None:
                    messagebox.showerror("Not saved", str(error), parent=root)
                    return
                say(f"Wrote {out}: {count} pictures changed, every checksum fixed and every picture verified.\n"
                    "Never flash a G01 screen firmware to a Manba.\n")
            run_busy([root], actions, work, done)
        ttk.Button(actions, text="Preview", command=do_preview).pack(side="left")
        ttk.Button(actions, text="Save themed file...", command=do_save).pack(side="left", padx=(6, 0))

    build_screen(group_frames["Screen"])


    def get_values():
        return dict(hidden, **{key: w["get"]() for key, w in widgets.items()})

    def set_values(settings):
        for key, value in settings.items():
            if key in hidden:
                hidden[key] = value
            else:
                widgets[key]["set"](value)
        refresh()
        led_refresh()

    # ------------------------------------------------------------------ actions
    log = tk.Text(bottom, height=4, wrap="word", font=("Segoe UI", 9))

    log_open = [False]

    def show_log():
        lines = log.get("1.0", "end").strip().splitlines()
        if log_open[0]:
            log_toggle.configure(text="\u25be Details")
            log.pack(in_=details, fill="x", pady=(4, 0))
        else:
            log_toggle.configure(text="\u25b8 Details" + (f": {lines[-1]}" if lines else ""))
            log.pack_forget()

    def say(text):
        log.delete("1.0", "end")
        log.insert("end", text)
        show_log()

    def add_log(text):
        log.insert("end", text)
        show_log()

    def all_widgets(w):
        yield w
        for c in w.winfo_children():
            yield from all_widgets(c)

    def run_busy(windows, host, work, done):
        """Run work() in the background with every widget in windows disabled, then done(result, error).

        A moving bar appears in host if it takes more than a moment.
        """
        old_grab = root.grab_current()
        disabled = []
        for win in windows:
            win.configure(cursor="watch")
            win.protocol("WM_DELETE_WINDOW", lambda: None)
            for w in all_widgets(win):
                try:
                    if isinstance(w, ttk.Widget):
                        if not w.instate(["disabled"]):
                            w.state(["disabled"])
                            disabled.append((w, None))
                    elif "state" in w.keys() and str(w.cget("state")) != "disabled":
                        disabled.append((w, w.cget("state")))
                        w.configure(state="disabled")
                except tk.TclError:
                    pass
        holder = ttk.Frame(host)
        holder.pack(side="right", padx=(0, 8))
        holder.update_idletasks()
        holder.grab_set()                      # clicks and keys anywhere in the app go nowhere
        bar = ttk.Progressbar(holder, mode="indeterminate", length=110)
        root.after(400, lambda: holder.winfo_exists() and (bar.pack(), bar.start(12)))
        result = {}

        def worker():
            try:
                result["value"] = work()
            except Exception as error:  # handed to done()
                result["error"] = error

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

        def check():
            if thread.is_alive():
                root.after(50, check)
                return
            holder.grab_release()
            holder.destroy()
            for w, state in disabled:
                try:
                    w.state(["!disabled"]) if state is None else w.configure(state=state)
                except tk.TclError:
                    pass
            for win in windows:
                win.configure(cursor="")
                win.protocol("WM_DELETE_WINDOW", win.destroy)
            if old_grab is not None and old_grab.winfo_exists():
                old_grab.grab_set()
            done(result.get("value"), result.get("error"))
        check()

    def do_load():
        path = filedialog.askopenfilename(
            title="Load settings", initialdir=str(OUT_DIR),
            filetypes=[("Updater or settings", "*.exe *.json"), ("All files", "*.*")])
        if path:
            run_busy([root], buttons, lambda: load_settings(path), lambda settings, error: loaded(path, settings, error))

    def loaded(path, settings, error):
        if error is not None:
            say(f"Could not load {Path(path).name}: {error}\n")
            return
        set_values(settings)
        diff = changed(settings)
        say(f"Loaded {Path(path).name}: " + (", ".join(
            f"{mods.BY_KEY[k].title} = {mods.BY_KEY[k].label(v) if mods.BY_KEY[k].kind != 'frames' else f'{len(v)} frame(s)'}"
            for k, v in diff.items()) if diff else "everything stock") + "\n")

    def do_save():
        path = filedialog.asksaveasfilename(
            title="Save settings", initialdir=str(OUT_DIR), initialfile="my_manba.json",
            defaultextension=".json", filetypes=[("Settings", "*.json")])
        if path:
            save_settings(path, get_values())
            say(f"Saved {path}\n")

    def do_reset():
        set_values(mods.stock_settings())
        say("Every setting is back to stock (macro pass-through off too).\n")

    def do_build():
        settings = get_values()
        if not changed(settings):
            say("Nothing to change: everything is stock. Use the original updater for that.\n")
            return
        dlg = tk.Toplevel(root)
        dlg.title("Build")
        dlg.transient(root)
        dlg.resizable(False, False)
        f = ttk.Frame(dlg, padding=16)
        f.pack(fill="both")
        f.columnconfigure(0, weight=1)

        ttk.Label(f, text="Stock V2.21 updater to patch", font=("Segoe UI", 9, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Entry(f, textvariable=src, width=64).grid(row=1, column=0, sticky="ew", pady=(2, 0))
        ttk.Button(f, text="...", width=3, command=lambda: src.set(filedialog.askopenfilename(
            parent=dlg, filetypes=[("Updater", "*.exe")]) or src.get())).grid(row=1, column=1, padx=(4, 0))
        note = ttk.Frame(f)
        note.grid(row=2, column=0, columnspan=2, sticky="w", pady=(2, 10))
        ttk.Label(note, text="Download it from", foreground="#666").pack(side="left")
        for text, url in (("Manba", DOWNLOAD_PAGE), ("Google Drive", DOWNLOAD_FOLDER)):
            lab = ttk.Label(note, text=text, foreground="#0050c0", cursor="hand2",
                            font=("Segoe UI", 9, "underline"))
            lab.pack(side="left", padx=(4, 0))
            lab.bind("<Button-1>", lambda e, url=url: webbrowser.open(url))

        ttk.Label(f, text="Save to", font=("Segoe UI", 9, "bold")).grid(row=3, column=0, sticky="w")
        ttk.Entry(f, textvariable=out_dir, width=64).grid(row=4, column=0, sticky="ew", pady=(2, 0))
        ttk.Button(f, text="...", width=3, command=lambda: out_dir.set(filedialog.askdirectory(
            parent=dlg, initialdir=out_dir.get()) or out_dir.get())).grid(row=4, column=1, padx=(4, 0))
        name = tk.StringVar(value=suggested_name(settings))
        ttk.Label(f, text="File name", font=("Segoe UI", 9, "bold")).grid(
            row=5, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(f, textvariable=name, width=64).grid(row=6, column=0, sticky="ew", pady=(2, 10))

        after = tk.StringVar(value="start")
        then = ttk.Frame(f)
        then.grid(row=7, column=0, columnspan=2, sticky="w")
        ttk.Label(then, text="When done", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        for value, text in (("start", "Start the updater"), ("folder", "Open the folder"),
                            ("nothing", "Do nothing")):
            ttk.Radiobutton(then, text=text, value=value, variable=after).pack(anchor="w", pady=(2, 0))
        mode = ttk.Label(f, foreground="#666")
        mode.grid(row=8, column=0, columnspan=2, sticky="w", pady=(2, 12))

        def poll():
            if not dlg.winfo_exists():
                return
            present = update_mode_present()
            mode.configure(text={True: "Controller is in update mode.",
                                 False: "Update mode: turn the controller off, hold LS and plug it in.",
                                 None: "Update mode: could not check."}[present],
                           foreground="#070" if present else "#666")
            dlg.after(1000, poll)
        poll()

        def go():
            filename = name.get().strip()
            if not filename.lower().endswith(".exe"):
                filename += ".exe"
            out = free_name(Path(out_dir.get()) / filename)
            source = src.get()

            def work():
                exe, report = build(source, changed(settings))
                return write_output(out, exe), report

            run_busy([root, dlg], row, work, lambda value, error: built(out, value, error))

        def built(out, value, error):
            if error is not None:
                messagebox.showerror("Not built", str(error), parent=dlg)
                return
            sha, report = value
            dlg.destroy()
            say(f"Wrote {out}\nSHA-256 {sha}. All checksums verified.\nChanges: " + ", ".join(report)
                + f"\nTo go back: {RECOVERY}\n")
            try:
                if after.get() == "start":
                    handle = start_updater(out)
                    add_log("Updater started. This window waits until you close it.\n")
                    if handle:
                        run_busy([root], buttons, lambda: wait_for(handle),
                                 lambda value, error: add_log("Updater closed.\n"))
                elif after.get() == "folder":
                    show_in_folder(out)
            except Exception as error:
                add_log(f"Could not open it: {error}\n")

        row = ttk.Frame(f)
        row.grid(row=9, column=0, columnspan=2, sticky="e")
        ttk.Button(row, text="Cancel", command=dlg.destroy).pack(side="right")
        ttk.Button(row, text="Build", command=go).pack(side="right", padx=(0, 6))
        dlg.bind("<Return>", lambda e: go())
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.update_idletasks()                 # center on the main window
        x = root.winfo_rootx() + (root.winfo_width() - dlg.winfo_reqwidth()) // 2
        y = root.winfo_rooty() + (root.winfo_height() - dlg.winfo_reqheight()) // 2
        dlg.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        dlg.grab_set()

    buttons = ttk.Frame(bottom)
    buttons.pack(fill="x")
    ttk.Button(buttons, text="Load...", command=do_load).pack(side="left")
    ttk.Button(buttons, text="Save...", command=do_save).pack(side="left", padx=(6, 0))
    ttk.Button(buttons, text="Reset", command=do_reset).pack(side="left", padx=(6, 0))
    summary = ttk.Label(buttons, foreground="#555")
    summary.pack(side="left", padx=12)
    ttk.Button(buttons, text="Build...", command=do_build).pack(side="right")
    details = ttk.Frame(bottom)
    details.pack(fill="x", pady=(6, 0))
    log_toggle = ttk.Label(details, foreground="#555", cursor="hand2")
    log_toggle.pack(anchor="w")
    log_toggle.bind("<Button-1>", lambda e: (log_open.__setitem__(0, not log_open[0]), show_log()))
    say("Load reads settings from a .json file or from any updater built here.\n")

    ready.append(True)
    for key, w in widgets.items():
        if "count" in w:
            w["count"]()
    set_values(dict(mods.stock_settings(), **START))
    root.mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--settings", type=Path, help="JSON settings or updater .exe; builds without a window")
    parser.add_argument("--out", type=Path, help="new updater .exe to write")
    parser.add_argument("--source", type=Path, default=STOCK_UPDATER, help="stock ManbaOne_V2.21.exe")
    parser.add_argument("--read", type=Path, metavar="FILE", help="print the settings of an updater .exe")
    parser.add_argument("--list", action="store_true", help="list the settings keys and exit")
    parser.add_argument("--version", action="version",
                        version=f"Manba One V2 Tool {VERSION}" + (f" ({BUILD})" if BUILD else ""))
    args = parser.parse_args(argv)
    if args.list:
        for m in mods.MODS:
            extra = f" {m.lo}-{m.hi}" if m.kind == "int" else (f" {m.choices}" if m.kind == "choice" else "")
            print(f"{m.key:22} {m.kind}{extra}  stock {m.default!r}{'  [advanced]' if m.advanced else ''}")
        return 0
    if args.read:
        try:
            print(json.dumps(load_settings(args.read), indent=2))
        except Exception as error:
            print(f"error: {error}", file=sys.stderr)
            return 1
        return 0
    if args.settings is None:
        run_gui()
        return 0
    if args.out is None:
        parser.error("--settings needs --out")
    try:
        settings = changed(load_settings(args.settings))
        exe, report = build(args.source, settings)
        sha = write_output(args.out, exe)
    except Exception as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print("\n".join(f"  - {r}" for r in report))
    print(f"Wrote {args.out}\nSHA-256 {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
