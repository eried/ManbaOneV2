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
import mods  # noqa: E402

VERSION = "0.4.0"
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
# LEDs 1-5 run up the left grip, 6-10 down the right one (seen on a controller with the Order
# test), so LED 1 follows LED 10 around the controller.
PHOTO_BAR = ((212, 386), (300, 234))   # the right grip's light bar in data/manba_leds.png, bottom to top


def _smooth(points, rounds=3):
    """Chaikin corner cutting of a closed polygon."""
    for _ in range(rounds):
        out = []
        for i, (x0, y0) in enumerate(points):
            x1, y1 = points[(i + 1) % len(points)]
            out += [(0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1), (0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1)]
        points = out
    return points


def _glow(size, segments, core=4, halo=7, strength=2.5):
    """A soft light mask (RGB) along line segments [(x0, y0, x1, y1)]."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    m = Image.new("L", size, 0)
    d = ImageDraw.Draw(m)
    for x0, y0, x1, y1 in segments:
        d.line([(x0, y0), (x1, y1)], fill=255, width=core)
        d.ellipse([x0 - core / 2, y0 - core / 2, x0 + core / 2, y0 + core / 2], fill=255)
    sharp = m.filter(ImageFilter.GaussianBlur(1))
    soft = m.filter(ImageFilter.GaussianBlur(halo)).point(lambda v: min(255, int(v * strength)))
    return ImageChops.lighter(sharp, soft).convert("RGB")


def _diagram(width):
    """The whole controller from the front, drawn after the product photos, with both light bars."""
    from PIL import Image, ImageDraw, ImageFont
    W, H, k, cx, top = 460, 450, 3, 230, 12
    im = Image.new("RGB", (W * k, H * k), "#16181d")
    d = ImageDraw.Draw(im)

    def at(dx, dy):
        return (cx + dx) * k, (top + dy) * k
    # right half of the outline (dx from the center, dy from the top), mirrored for the left
    half = [(0, 4), (112, 0), (140, 22), (172, 52), (186, 100), (194, 160), (199, 240), (195, 322),
            (180, 396), (152, 422), (122, 406), (102, 358), (82, 318), (42, 304), (0, 302)]
    outline = _smooth([(-x, y) for x, y in half] + [(x, y) for x, y in reversed(half[1:-1])])
    d.polygon([at(x, y) for x, y in outline], fill="#30333a", outline="#4a4f59", width=k)
    d.rounded_rectangle([at(-96, 2), at(96, 128)], 8 * k, fill="#0c0d10")

    def circle(dx, dy, r, fill):
        (x, y) = at(dx, dy)
        d.ellipse([x - r * k, y - r * k, x + r * k, y + r * k], fill=fill)
    for dx, dy in ((-138, 112), (62, 198)):                 # sticks
        circle(dx, dy, 38, "#22252b")
        circle(dx, dy, 27, "#4a4f59")
    for w, h in ((17, 54), (54, 17)):                        # d-pad
        d.rounded_rectangle([at(-74 - w / 2, 204 - h / 2), at(-74 + w / 2, 204 + h / 2)], 3 * k, fill="#4a4f59")
    for dx, dy in ((0, -29), (0, 29), (-29, 0), (29, 0)):    # A B X Y
        circle(146 + dx, 112 + dy, 15, "#4a4f59")
    for dx in (-72, -24, 24, 72):                            # BACK, capture, HOME, START
        d.rounded_rectangle([at(dx - 19, 276), at(dx + 19, 288)], 5 * k, fill="#3c4048")
    try:
        font = ImageFont.truetype("segoeui.ttf", 11 * k)
    except OSError:
        font = ImageFont.load_default()
    # light bars on the outer sides of the grips: LED 1 at the bottom of the left one, 5 at its
    # top; 6 at the top of the right one, 10 at its bottom
    left = [(-190, 268), (-188, 226), (-185, 184), (-181, 142), (-176, 100)]
    spots = [None] * 10
    for i, (dx, dy) in enumerate(left):
        spots[i] = (dx, dy)
        spots[9 - i] = (-dx, dy)
    for a, b in ((0, 4), (5, 9)):
        d.line([at(*p) for p in spots[a:b + 1]], fill="#0b0c0e", width=10 * k, joint="curve")
    for i, (dx, dy) in enumerate(spots):
        d.text(at(dx + 18 if i < 5 else dx - 18, dy), str(i + 1), fill="#8a909c", font=font, anchor="mm")
    size = (width, round(H * width / W))
    base = im.resize(size, Image.LANCZOS)
    f = width / W
    glows = [_glow(size, [((cx + dx) * f, (top + dy) * f) * 2], core=7, halo=6, strength=2.2)
             for dx, dy in spots]
    return base, glows


def _photo(width):
    """The product render of the right grip: LEDs 6 (top) to 10 (bottom) along its light bar."""
    from PIL import Image
    im = Image.open(DATA_DIR / "manba_leds.png").convert("RGB")
    w, h = im.size
    f = width / w
    size = (width, round(h * f))
    (ax, ay), (bx, by) = PHOTO_BAR
    glows = [None] * 5
    for n in range(5):                       # LED 6 near the top of the bar, LED 10 near the bottom
        t0, t1 = 0.86 - 0.18 * n, 0.74 - 0.18 * n
        glows.append(_glow(size, [((ax + (bx - ax) * t0) * f, (ay + (by - ay) * t0) * f,
                                   (ax + (bx - ax) * t1) * f, (ay + (by - ay) * t1) * f)]))
    return im.resize(size, Image.LANCZOS), glows


def led_views(width):
    """{view name: (picture, [glow mask or None] x 10)}."""
    return {"Diagram": _diagram(width), "Photo": _photo(width)}


def led_colors(anim, t, tint="#ff8000", lt=0, rt=0, held=False):
    """The 10 colors the firmware shows ``t`` ms into ``anim`` (same math as the engine)."""
    frames, ms = anim["frames"], anim["ms"]
    n = len(frames)
    idx = (t // ms) % n
    frac = ((t % ms) << 8) // ms if anim["fade"] else 0
    tr, tg, tb = int(tint[1:3], 16), int(tint[3:5], 16), int(tint[5:7], 16)
    out = []
    for i in range(10):
        a, b = frames[idx][i], frames[(idx + 1) % n][i]
        rgb = []
        for ch in (1, 3, 5):
            va, vb = int(a[ch:ch + 2], 16), int(b[ch:ch + 2], 16)
            rgb.append(va + ((vb - va) * frac >> 8))
        if anim["menu_color"]:
            v = max(rgb)
            rgb = [v * tr // 255, v * tg // 255, v * tb // 255]
        if anim["react"] == "triggers":
            level, height = (lt, i) if i < 5 else (rt, 9 - i)
            fill = max(0, min(255, level * 5 - height * 255))
            rgb = [c * fill // 255 for c in rgb]
        elif anim["react"] == "buttons":
            rgb = [c * (255 if held else 48) // 255 for c in rgb]
        out.append("#%02x%02x%02x" % tuple(rgb))
    return out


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
    root.geometry(f"880x{min(980, root.winfo_screenheight() - 120)}")
    root.minsize(700, 500)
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
        if mod.hidden or mod.group == "LEDs":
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

    # ------------------------------------------------------------------ LEDs tab
    def build_leds(parent):
        import colorsys
        import copy
        import math
        import random
        import time
        bold = ("Segoe UI", 10, "bold")
        MINE = "My animation"
        slots = list(mods.LED_SLOTS)
        names = {"led_on_multi": "Always on + Multicolor", "led_on_color": "Always on + any other color",
                 "led_breathe_multi": "Breathing + Multicolor", "led_breathe_color": "Breathing + any other color"}
        anims = {mods.ANIM_OF[s]: copy.deepcopy(mods.BY_KEY[mods.ANIM_OF[s]].default) for s in slots}
        editing = tk.StringVar(value=slots[0])
        boxes = {}
        style.configure("Changed.TRadiobutton", foreground="#0050c0")

        # ---- light modes
        head = ttk.Frame(parent)
        head.grid(row=0, column=0, sticky="ew")
        ttk.Label(head, text="Light modes", font=bold).pack(side="left")
        ttk.Label(parent, text="The controller menu has four light modes. Choose what each one shows; "
                  "click a mode to edit its animation. The menu brightness works on all of them.",
                  foreground="#555", wraplength=wrap).grid(row=1, column=0, sticky="w", pady=(2, 8))
        modes = ttk.Frame(parent)
        modes.grid(row=2, column=0, sticky="w", padx=(4, 0))

        def mode_changed(slot):
            editing.set(slot)
            refresh()
            show()

        speeds = mods.RAINBOW_SPEEDS
        speed = [1.0]
        stock_text = {"led_on_multi": ["Stock: still rainbow"], "led_on_color": ["Stock: that color"],
                      "led_breathe_multi": ["Stock: flowing rainbow"] + [
                          f"Stock: flowing rainbow, {t}" for t in mods.BY_KEY["rainbow_speed"].labels[1:]],
                      "led_breathe_color": ["Stock: that color, fading"]}
        for r, slot in enumerate(slots):
            radio = ttk.Radiobutton(modes, text=names[slot], value=slot, variable=editing,
                                    command=lambda: show())
            radio.grid(row=r, column=0, sticky="w", pady=2, padx=(0, 12))
            choices = stock_text[slot]
            box = ttk.Combobox(modes, values=choices + [MINE], width=34, state="readonly")
            box.grid(row=r, column=1, sticky="w", pady=2)
            box.current(0)
            box.bind("<<ComboboxSelected>>", lambda e, slot=slot: mode_changed(slot))
            boxes[slot] = box
            n_stock = len(choices)
            widgets[slot] = dict(get=lambda b=box, n=n_stock: b.current() == n,
                                 set=lambda v, b=box, n=n_stock, slot=slot: b.current(
                                     n if v else (speeds.index(speed[0]) if slot == "led_breathe_multi" else 0)),
                                 mark=box)
            key = mods.ANIM_OF[slot]
            widgets[key] = dict(get=lambda key=key: copy.deepcopy(anims[key]),
                                set=lambda v, key=key: (anims.__setitem__(key, copy.deepcopy(v)), show()),
                                mark=radio)
        rainbow_box = boxes["led_breathe_multi"]

        def speed_get():
            if rainbow_box.current() < len(speeds):
                speed[0] = speeds[rainbow_box.current()]
            return speed[0]

        def speed_set(v):
            speed[0] = v
            if rainbow_box.current() < len(speeds):
                rainbow_box.current(speeds.index(v))
        widgets["rainbow_speed"] = dict(get=speed_get, set=speed_set, mark=rainbow_box)

        def all_stock():
            for slot in slots:
                boxes[slot].current(0)
                anims[mods.ANIM_OF[slot]] = copy.deepcopy(mods.BY_KEY[mods.ANIM_OF[slot]].default)
            speed[0] = 1.0
            refresh()
            show()
        ttk.Button(head, text="All light modes back to stock", command=all_stock).pack(side="right")

        ttk.Separator(parent).grid(row=3, column=0, sticky="ew", pady=12)

        # ---- the animation of the selected mode
        top = ttk.Frame(parent)
        top.grid(row=4, column=0, sticky="ew")
        title = ttk.Label(top, font=bold)
        title.pack(side="left")
        space = ttk.Label(top, foreground="#888")
        space.pack(side="right")
        hint = ttk.Label(parent, wraplength=wrap, foreground="#555")
        hint.grid(row=5, column=0, sticky="w", pady=(2, 8))

        editor = ttk.Frame(parent)
        editor.grid(row=6, column=0, sticky="w")
        views = led_views(320)
        view = tk.StringVar(value="Diagram")
        left_col = ttk.Frame(editor)
        left_col.grid(row=0, column=0, sticky="nw")
        pv = tk.Label(left_col, bd=0, bg="#16181d")
        pv.pack(anchor="w")
        under = ttk.Frame(left_col)
        under.pack(anchor="w", pady=(6, 0))
        for name in views:
            ttk.Radiobutton(under, text=name, value=name, variable=view).pack(side="left", padx=(0, 8))
        playing = tk.BooleanVar(value=True)
        ttk.Checkbutton(under, text="Play", variable=playing).pack(side="left", padx=(8, 0))
        frame_now = ttk.Label(left_col, foreground="#888")
        frame_now.pack(anchor="w", pady=(4, 0))
        side = ttk.Frame(editor, padding=(16, 0, 0, 0))
        side.grid(row=0, column=1, sticky="nw")
        cur = [0]

        def anim():
            return anims[mods.ANIM_OF[editing.get()]]

        def frames():
            return anim()["frames"]

        def use_it():
            """An edit means this mode should play it."""
            slot = editing.get()
            box = boxes[slot]
            box.current(len(box.cget("values")) - 1)

        def edited():
            use_it()
            show()

        def show():
            slot = editing.get()
            a = anim()
            cur[0] = min(cur[0], len(a["frames"]) - 1)
            title.configure(text=f"Animation for {names[slot]}")
            for b, c in zip(swatches, a["frames"][cur[0]]):
                b.configure(bg=c, activebackground=c)
            frame_label.configure(text=f"Frame {cur[0] + 1} of {len(a['frames'])}")
            del_btn.state(["!disabled"] if len(a["frames"]) > 1 else ["disabled"])
            for b in (add_btn, dup_btn):
                b.state(["!disabled"] if len(a["frames"]) < mods.MAX_FRAMES else ["disabled"])
            set_ms(a["ms"])
            fade_var.set(a["fade"])
            menu_var.set(a["menu_color"])
            menu_ok = mods.ANIM_OF[slot] in mods.MENU_COLOR_OK
            menu_chk.state(["!disabled"] if menu_ok else ["disabled"])
            tint_btn.configure(state="normal" if menu_ok and a["menu_color"] else "disabled")
            react_box.current(mods.REACT.index(a["react"]))
            if widgets[slot]["get"]():
                hint.configure(text="Plays when the controller menu is set to this mode. Click a light to "
                                    "change its color.", foreground="#555")
            else:
                hint.configure(text="This mode plays the stock effect. Any change here switches it to "
                                    "My animation.", foreground="#b45309")
            s = dict(mods.stock_settings(), **get_values()) if ready else None
            if s:
                used, room = mods.led_used(s), mods.led_space()
                space.configure(text=f"Space: {used} of {room} bytes", foreground="#c00" if used > room else "#888")
            refresh()

        def edit_frame(colors):
            frames()[cur[0]] = list(colors)
            edited()

        def set_animation(new, ms=None, fade=None):
            a = anim()
            if a["menu_color"]:
                new = [[grey(c) for c in f] for f in new]
            a["frames"] = new
            if ms:
                a["ms"] = ms
            if fade is not None:
                a["fade"] = fade
            cur[0] = 0
            edited()

        def grey(c):
            v = max(int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))
            return f"#{v:02x}{v:02x}{v:02x}"

        def ask(initial, title_):
            if anim()["menu_color"]:
                return "#ffffff"            # the menu color fills it in
            return colorchooser.askcolor(initial, title=title_, parent=root)[1]

        # frames
        nav = ttk.Frame(side)
        nav.grid(row=0, column=0, sticky="w")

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
        frame_label = ttk.Label(nav, width=11, anchor="center")
        frame_label.pack(side="left")
        ttk.Button(nav, text=">", width=3, command=lambda: go(1)).pack(side="left", padx=(0, 8))
        add_btn = ttk.Button(nav, text="Add", width=8, command=lambda: add(False))
        add_btn.pack(side="left", padx=(0, 4))
        dup_btn = ttk.Button(nav, text="Duplicate", width=8, command=lambda: add(True))
        dup_btn.pack(side="left", padx=(0, 4))
        del_btn = ttk.Button(nav, text="Delete", width=8, command=delete)
        del_btn.pack(side="left")

        # the 10 colors of this frame, as they sit on the grips
        strip = ttk.Frame(side)
        strip.grid(row=1, column=0, sticky="w", pady=(10, 0))
        swatches = [None] * 10
        for g, (label, order) in enumerate((("Left grip, bottom to top", range(0, 5)),
                                            ("Right grip, top to bottom", range(5, 10)))):
            grip = ttk.Frame(strip)
            grip.pack(side="left", padx=(0 if g == 0 else 14, 0))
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
                        nxt = levels[(levels.index(now) + 1) % 5] if now in levels else "#ffffff"
                        f = list(frames()[cur[0]])
                        f[i] = nxt
                        edit_frame(f)
                        return
                    chosen = colorchooser.askcolor(frames()[cur[0]][i], title=f"LED {i + 1}", parent=root)[1]
                    if chosen:
                        f = list(frames()[cur[0]])
                        f[i] = chosen
                        edit_frame(f)
                b = tk.Button(cell, width=3, height=2, relief="flat", bd=0, cursor="hand2", command=pick,
                              highlightthickness=1, highlightbackground="#999")
                b.pack()
                ttk.Label(cell, text=str(i + 1), foreground="#999").pack()
                swatches[i] = b

        def hexc(r, g, b):
            return f"#{round(r):02x}{round(g):02x}{round(b):02x}"

        def hue(h, v=1.0):
            return hexc(*(255 * c for c in colorsys.hsv_to_rgb(h % 1, 1, v)))

        def rgb(c):
            return int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)

        def dim(c, v):
            return hexc(*(k * v for k in rgb(c)))

        def gradient():
            a = ask(frames()[cur[0]][0], "Gradient: LED 1")
            b = a and ask(frames()[cur[0]][-1], "Gradient: LED 10")
            if a and b:
                ra, rb = rgb(a), rgb(b)
                edit_frame([hexc(*(ra[k] + (rb[k] - ra[k]) * i / 9 for k in range(3))) for i in range(10)])

        def one_color():
            c = ask(frames()[cur[0]][0], "All LEDs")
            if c:
                edit_frame([c] * 10)

        def buttons(r, items, cols, width):
            box = ttk.Frame(side)
            box.grid(row=r, column=0, sticky="w")
            for n, (text, command) in enumerate(items):
                ttk.Button(box, text=text, width=width, command=command).grid(
                    row=n // cols, column=n % cols, padx=(0, 4), pady=(0, 4), sticky="w")

        def heading(text, r):
            ttk.Label(side, text=text, foreground="#555").grid(row=r, column=0, sticky="w", pady=(10, 3))

        heading("Fill this frame", 2)
        buttons(3, [("Rainbow", lambda: edit_frame([hue(i / 10) for i in range(10)])),
                    ("Gradient...", gradient), ("One color...", one_color),
                    ("Off", lambda: edit_frame(["#000000"] * 10))], 4, 10)

        # effects: the 10 LEDs form a loop (1-5 up the left grip, 6-10 down the right one)
        def height_frames(levels):
            """Same picture on both grips: levels[h] for heights 0 (bottom) to 4 (top)."""
            return [levels[i] if i < 5 else levels[9 - i] for i in range(10)]

        def comet():
            c = ask("#00a0ff", "Comet color")
            if c:
                tail = [1.0, 0.45, 0.18, 0.06]
                set_animation([[dim(c, tail[(p - i) % 10]) if (p - i) % 10 < 4 else "#000000"
                                for i in range(10)] for p in range(10)], ms=90, fade=True)

        def chase():
            c = ask("#00a0ff", "Chase color")
            if c:
                set_animation([[c if i == p else "#000000" for i in range(10)] for p in range(10)],
                              ms=120, fade=False)

        def bounce():
            c = ask("#ff2040", "Bounce color")
            if c:
                path = [0, 1, 2, 3, 4, 3, 2, 1]
                set_animation([height_frames([dim(c, max(0, 1 - abs(h - p) * 0.6)) for h in range(5)])
                               for p in path], ms=110, fade=True)

        def fill_up():
            c = ask("#40ff60", "Fill color")
            if c:
                steps = [[c if h < n else "#000000" for h in range(5)] for n in range(6)]
                steps += [[c if h >= n else "#000000" for h in range(5)] for n in range(1, 5)]
                set_animation([height_frames(s) for s in steps], ms=120, fade=True)

        def breathe():
            c = ask("#ff0040", "Breathe color")
            if c:
                set_animation([[c] * 10, [dim(c, 0.05)] * 10], ms=1200, fade=True)

        def twinkle():
            c = ask("#ffffff", "Twinkle color")
            if c:
                r = random.Random(5)
                set_animation([[dim(c, r.choice([0, 0, 0, 0.15, 1.0])) for _ in range(10)] for _ in range(16)],
                              ms=160, fade=True)

        def fire():
            r = random.Random(9)
            set_animation([[hexc(255 * v, 70 * v * r.random() + 20 * v, 0)
                            for v in (r.uniform(0.35, 1.0) for _ in range(10))] for _ in range(16)],
                          ms=90, fade=True)

        def police():
            red, blue, off = "#ff0000", "#0030ff", "#000000"
            left, right = [red] * 5 + [off] * 5, [off] * 5 + [blue] * 5
            set_animation([left, [off] * 10, left, [off] * 10, right, [off] * 10, right, [off] * 10],
                          ms=70, fade=False)

        def blink():
            c = ask("#ffffff", "Blink color")
            if c:
                set_animation([[c] * 10, ["#000000"] * 10], ms=400, fade=False)

        heading("Effects", 4)
        buttons(5, [("Rainbow cycle", lambda: set_animation(
                        [[hue(i / 10 + f / 10) for i in range(10)] for f in range(10)], ms=150, fade=True)),
                    ("Comet...", comet), ("Chase...", chase), ("Bounce...", bounce),
                    ("Fill up...", fill_up), ("Breathe...", breathe), ("Twinkle...", twinkle),
                    ("Fire", fire), ("Police", police), ("Blink...", blink),
                    # LED n alone for 1 s, each in its own color: shows the order on the controller
                    ("Order test", lambda: set_animation(
                        [[hue(i / 10) if j == i else "#000000" for j in range(10)] for i in range(10)],
                        ms=1000, fade=False)),
                    ("Stock colors", lambda: set_animation([list(mods.STOCK_PATTERN)]))], 3, 14)

        # options
        opts = ttk.Frame(side)
        opts.grid(row=6, column=0, sticky="w", pady=(10, 0))
        ttk.Label(opts, text="Frame time").grid(row=0, column=0, sticky="w")
        ms_label = ttk.Label(opts, width=8)
        quiet = [False]

        def moved(v):
            if quiet[0]:
                return
            anim()["ms"] = round(float(v))
            ms_label.configure(text=f"{anim()['ms']} ms")
            use_it()
            refresh()
        ms_scale = ttk.Scale(opts, from_=20, to=2000, length=200, command=moved)
        ms_scale.grid(row=0, column=1, sticky="w", padx=8)
        ms_label.grid(row=0, column=2, sticky="w")

        def set_ms(v):
            quiet[0] = True
            ms_scale.set(v)
            quiet[0] = False
            ms_label.configure(text=f"{v} ms")

        fade_var = tk.BooleanVar()

        def toggle(key, var):
            anim()[key] = var.get()
            if key == "menu_color" and var.get():
                anim()["frames"] = [[grey(c) for c in f] for f in anim()["frames"]]
            edited()
        ttk.Checkbutton(opts, text="Smooth fade between frames", variable=fade_var,
                        command=lambda: toggle("fade", fade_var)).grid(row=1, column=0, columnspan=3, sticky="w",
                                                                       pady=(6, 0))
        menu_var = tk.BooleanVar()
        menu_row = ttk.Frame(opts)
        menu_row.grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))
        menu_chk = ttk.Checkbutton(menu_row, text="Use the color picked in the controller menu",
                                   variable=menu_var, command=lambda: toggle("menu_color", menu_var))
        menu_chk.pack(side="left")
        tint = ["#ff8000"]

        def pick_tint():
            c = colorchooser.askcolor(tint[0], title="Preview color", parent=root)[1]
            if c:
                tint[0] = c
                tint_btn.configure(bg=c, activebackground=c)
        tint_btn = tk.Button(menu_row, width=2, relief="flat", bd=0, bg=tint[0], activebackground=tint[0],
                             highlightthickness=1, highlightbackground="#999", command=pick_tint, cursor="hand2")
        tint_btn.pack(side="left", padx=(8, 4))
        ttk.Label(menu_row, text="preview", foreground="#888").pack(side="left")
        react_row = ttk.Frame(opts)
        react_row.grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 0))
        ttk.Label(react_row, text="React to").pack(side="left")
        react_names = ["Nothing", "Triggers: LT and RT fill their grip", "Buttons: brighter while one is held"]
        react_box = ttk.Combobox(react_row, values=react_names, width=34, state="readonly")
        react_box.pack(side="left", padx=8)

        def react_changed(e):
            anim()["react"] = mods.REACT[react_box.current()]
            edited()
        react_box.bind("<<ComboboxSelected>>", react_changed)

        # preview: same math as the firmware; triggers and buttons are faked so they show
        def render():
            from PIL import Image, ImageChops, ImageTk
            a = anim()
            n = len(a["frames"])
            t = int(time.monotonic() * 1000) if playing.get() else cur[0] * a["ms"]
            lt = int(255 * (0.5 + 0.5 * math.sin(t / 700)))
            colors = led_colors(a, t, tint[0], lt, 255 - lt, (t // 900) % 2 == 0)
            base, glows = views[view.get()]
            out = base
            for glow, c in zip(glows, colors):
                if glow is not None and c != "#000000":
                    out = ImageChops.add(out, ImageChops.multiply(Image.new("RGB", base.size, c), glow))
            pv.image = ImageTk.PhotoImage(out)
            pv.configure(image=pv.image)
            frame_now.configure(text=f"frame {(t // a['ms']) % n + 1} of {n}" if n > 1 else "")
            root.after(40, render)
        root.after(300, render)
        show()
        return show

    led_refresh = build_leds(group_frames["LEDs"])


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

    def say(text):
        log.delete("1.0", "end")
        log.insert("end", text)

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
                    log.insert("end", "Updater started. This window waits until you close it.\n")
                    if handle:
                        run_busy([root], buttons, lambda: wait_for(handle),
                                 lambda value, error: log.insert("end", "Updater closed.\n"))
                elif after.get() == "folder":
                    show_in_folder(out)
            except Exception as error:
                log.insert("end", f"Could not open it: {error}\n")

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
    log.pack(fill="x", pady=(6, 0))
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
