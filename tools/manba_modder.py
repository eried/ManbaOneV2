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

VERSION = "0.3.1"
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
# The 10 LEDs along the right grip's light bar in data/manba_leds.png (0..1 of width, height),
# bottom to top. Which LED is where on a real controller is not confirmed yet (Order test).
LED_SPOTS = [(0.4777, 0.8372), (0.4971, 0.8035), (0.5166, 0.7699), (0.5360, 0.7363), (0.5554, 0.7027),
             (0.5748, 0.6690), (0.5943, 0.6354), (0.6137, 0.6018), (0.6331, 0.5681), (0.6525, 0.5345)]


def led_preview(width):
    """The controller picture with its light bar greyed out, and one glow mask per LED."""
    from PIL import Image, ImageChops, ImageDraw, ImageFilter
    im = Image.open(DATA_DIR / "manba_leds.png").convert("RGB")
    w, h = im.size
    pts = [(x * w, y * h) for x, y in LED_SPOTS]
    hx, hy = (pts[1][0] - pts[0][0]) * 0.42, (pts[1][1] - pts[0][1]) * 0.42
    size = (width, round(h * width / w))
    glows = []
    for x, y in pts:
        core = Image.new("L", (w, h), 0)
        ImageDraw.Draw(core).line([(x - hx, y - hy), (x + hx, y + hy)], fill=255, width=4)
        sharp = core.filter(ImageFilter.GaussianBlur(1))
        halo = core.filter(ImageFilter.GaussianBlur(7)).point(lambda v: min(255, int(v * 2.5)))
        glows.append(ImageChops.lighter(sharp, halo).resize(size, Image.LANCZOS).convert("RGB"))
    return im.resize(size, Image.LANCZOS), glows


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
    if any(full[k] for k in mods.LED_SLOTS):
        n = len(full["led_frames"])
        tags.append(f"anim{n}" if n > 1 else "leds")
    if len(tags) > limit:
        tags = tags[:limit - 1] + [f"plus{len(tags) - limit + 1}"]
    name = "_".join(["ManbaOne_V2.21"] + (tags or ["custom"]))
    return re.sub(r"[^A-Za-z0-9._-]", "", name) + ".exe"


def changed(settings):
    """Only the values that differ from stock."""
    return {k: v for k, v in settings.items() if v != mods.BY_KEY[k].default}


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
    path = Path(path)
    try:
        os.startfile(str(path), cwd=str(path.parent))    # Python 3.10+; asks for admin if needed
    except TypeError:
        os.startfile(str(path))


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
        bold = ("Segoe UI", 10, "bold")
        MINE = "My animation"

        ttk.Label(parent, text="Light modes", font=bold).grid(row=0, column=0, sticky="w")
        ttk.Label(parent, text="The controller menu has four light modes. Pick what each one shows. "
                  "The menu brightness setting still works on all of them.",
                  foreground="#555", wraplength=wrap).grid(row=1, column=0, sticky="w", pady=(2, 8))
        modes = ttk.Frame(parent)
        modes.grid(row=2, column=0, sticky="w", padx=(12, 0))
        for c, text in ((1, "Multicolor"), (2, "Any other color")):
            ttk.Label(modes, text=text, foreground="#555").grid(row=0, column=c, sticky="w", padx=6)
        for r, text in ((1, "Always on"), (2, "Breathing")):
            ttk.Label(modes, text=text).grid(row=r, column=0, sticky="w", padx=(0, 10), pady=3)

        def mode_box(r, c, choices):
            box = ttk.Combobox(modes, values=choices + [MINE], width=30, state="readonly")
            box.grid(row=r, column=c, sticky="w", padx=6, pady=3)
            box.bind("<<ComboboxSelected>>", lambda e: (refresh(), used_hint()))
            box.current(0)
            return box

        for key, r, c, stock in (("led_on_multi", 1, 1, "Stock: still rainbow"),
                                 ("led_on_color", 1, 2, "Stock: that color"),
                                 ("led_breathe_color", 2, 2, "Stock: that color, fading")):
            box = mode_box(r, c, [stock])
            widgets[key] = dict(get=lambda b=box: b.current() == 1,
                                set=lambda v, b=box: b.current(1 if v else 0), mark=box)

        # Breathing + Multicolor: the stock flowing rainbow at each speed, or my animation
        speeds = mods.RAINBOW_SPEEDS
        labels = mods.BY_KEY["rainbow_speed"].labels
        box = mode_box(2, 1, ["Stock: flowing rainbow"] + [f"Stock: flowing rainbow, {t}" for t in labels[1:]])
        speed = [1.0]

        def speed_get(b=box):
            if b.current() < len(speeds):
                speed[0] = speeds[b.current()]
            return speed[0]

        def speed_set(v, b=box):
            speed[0] = v
            if b.current() < len(speeds):
                b.current(speeds.index(v))
        widgets["led_breathe_multi"] = dict(
            get=lambda b=box: b.current() == len(speeds),
            set=lambda v, b=box: b.current(len(speeds) if v else speeds.index(speed[0])), mark=box)
        widgets["rainbow_speed"] = dict(get=speed_get, set=speed_set, mark=box)

        ttk.Separator(parent).grid(row=3, column=0, sticky="ew", pady=14)
        title = ttk.Label(parent, text=MINE, font=bold)
        title.grid(row=4, column=0, sticky="w")
        hint = ttk.Label(parent, wraplength=wrap)
        hint.grid(row=5, column=0, sticky="w", pady=(2, 10))

        def used_hint():
            if any(widgets[k]["get"]() for k in mods.LED_SLOTS):
                hint.configure(text="Plays in the light modes set to My animation. Click a light "
                                    "below to change its color.", foreground="#555")
            else:
                hint.configure(text="Not used yet: set a light mode above to My animation.",
                               foreground="#b45309")

        editor = ttk.Frame(parent)
        editor.grid(row=6, column=0, sticky="w")
        base, glows = led_preview(320)
        pv = tk.Label(editor, bd=0, bg="#000000")
        pv.grid(row=0, column=0, sticky="nw")
        side = ttk.Frame(editor, padding=(16, 0, 0, 0))
        side.grid(row=0, column=1, sticky="nw")

        frames = [list(f) for f in mods.BY_KEY["led_frames"].default]   # 10 colors per frame
        cur = [0]

        def show():
            cur[0] = min(cur[0], len(frames) - 1)
            for b, c in zip(swatches, frames[cur[0]]):
                b.configure(bg=c, activebackground=c)
            frame_label.configure(text=f"Frame {cur[0] + 1} of {len(frames)}")
            del_btn.state(["!disabled"] if len(frames) > 1 else ["disabled"])
            for b in (add_btn, dup_btn):
                b.state(["!disabled"] if len(frames) < mods.MAX_FRAMES else ["disabled"])
            refresh()

        def set_frames(v):
            frames[:] = [list(f) for f in v]
            show()

        def edit_frame(colors):
            frames[cur[0]] = list(colors)
            show()

        def set_animation(new, ms=None):
            frames[:] = new
            cur[0] = 0
            if ms:
                set_ms(ms)
            show()

        def heading(text, r):
            ttk.Label(side, text=text, foreground="#555").grid(row=r, column=0, sticky="w", pady=(12, 3))

        # frames
        nav = ttk.Frame(side)
        nav.grid(row=0, column=0, sticky="w")

        def go(step):
            cur[0] = (cur[0] + step) % len(frames)
            show()

        def add(copy):
            frames.insert(cur[0] + 1, list(frames[cur[0]]) if copy else ["#000000"] * 10)
            cur[0] += 1
            show()

        def delete():
            if len(frames) > 1:
                del frames[cur[0]]
                show()
        ttk.Button(nav, text="<", width=3, command=lambda: go(-1)).pack(side="left")
        frame_label = ttk.Label(nav, width=10, anchor="center")
        frame_label.pack(side="left")
        ttk.Button(nav, text=">", width=3, command=lambda: go(1)).pack(side="left", padx=(0, 8))
        add_btn = ttk.Button(nav, text="Add", width=8, command=lambda: add(False))
        add_btn.pack(side="left", padx=(0, 4))
        dup_btn = ttk.Button(nav, text="Duplicate", width=8, command=lambda: add(True))
        dup_btn.pack(side="left", padx=(0, 4))
        del_btn = ttk.Button(nav, text="Delete", width=8, command=delete)
        del_btn.pack(side="left")

        # the 10 colors of this frame
        strip = ttk.Frame(side)
        strip.grid(row=1, column=0, sticky="w", pady=(10, 0))
        swatches = []
        for i in range(10):
            cell = ttk.Frame(strip)
            cell.pack(side="left", padx=(0, 3))

            def pick(i=i):
                chosen = colorchooser.askcolor(frames[cur[0]][i], title=f"LED {i + 1}")[1]
                if chosen:
                    f = list(frames[cur[0]])
                    f[i] = chosen
                    edit_frame(f)
            b = tk.Button(cell, width=3, height=2, relief="flat", bd=0, cursor="hand2", command=pick,
                          highlightthickness=1, highlightbackground="#999")
            b.pack()
            ttk.Label(cell, text=str(i + 1), foreground="#999").pack()
            swatches.append(b)

        def hexc(r, g, b):
            return f"#{round(r):02x}{round(g):02x}{round(b):02x}"

        def hue(h, v=1.0):
            return hexc(*(255 * c for c in colorsys.hsv_to_rgb(h % 1, 1, v)))

        def gradient():
            a = colorchooser.askcolor(frames[cur[0]][0], title="Gradient: LED 1")[0]
            b = a and colorchooser.askcolor(frames[cur[0]][-1], title="Gradient: LED 10")[0]
            if a and b:
                edit_frame([hexc(*(a[k] + (b[k] - a[k]) * i / 9 for k in range(3))) for i in range(10)])

        def one_color():
            c = colorchooser.askcolor(frames[cur[0]][0], title="All LEDs")[1]
            if c:
                edit_frame([c] * 10)

        def chase():
            c = colorchooser.askcolor("#00a0ff", title="Chase color")[1]
            if c:
                set_animation([[c if j == i else "#000000" for j in range(10)] for i in range(10)])

        def blink():
            c = colorchooser.askcolor("#ffffff", title="Blink color")[1]
            if c:
                set_animation([[c] * 10, ["#000000"] * 10])

        def pulse():
            c = colorchooser.askcolor("#ff0040", title="Pulse color")[0]
            if c:
                set_animation([[hexc(*(k * v for k in c))] * 10 for v in (0.15, 0.4, 0.7, 1.0, 0.7, 0.4)])

        def buttons(r, items, cols=3, width=12):
            box = ttk.Frame(side)
            box.grid(row=r, column=0, sticky="w")
            for n, (text, command) in enumerate(items):
                ttk.Button(box, text=text, width=width, command=command).grid(
                    row=n // cols, column=n % cols, padx=(0, 4), pady=(0, 4), sticky="w")

        heading("Fill this frame", 2)
        buttons(3, [("Rainbow", lambda: edit_frame([hue(i / 10) for i in range(10)])),
                    ("Gradient...", gradient), ("One color...", one_color),
                    ("Off", lambda: edit_frame(["#000000"] * 10))], cols=4, width=9)
        heading("Start a new animation", 4)
        buttons(5, [("Rainbow cycle", lambda: set_animation(
                        [[hue(i / 10 + f / 12) for i in range(10)] for f in range(12)])),
                    ("Chase...", chase), ("Blink...", blink), ("Pulse...", pulse),
                    # LED n alone for 1 s, each in its own color: shows the order on the controller
                    ("Order test", lambda: set_animation(
                        [[hue(i / 10) if j == i else "#000000" for j in range(10)] for i in range(10)], 1000)),
                    ("Stock colors", lambda: set_animation([list(mods.STOCK_PATTERN)]))])

        # speed and playback
        m = mods.BY_KEY["led_frame_ms"]
        speed_row = ttk.Frame(side)
        speed_row.grid(row=6, column=0, sticky="w", pady=(12, 0))
        ms_title = ttk.Label(speed_row, text="Frame time")
        ms_title.pack(side="left")
        ms_var = tk.IntVar(value=m.default)
        ms_label = ttk.Label(speed_row, width=8)

        def moved(v):
            ms_var.set(round(float(v)))
            ms_label.configure(text=m.label(ms_var.get()))
            refresh()
        ms_scale = ttk.Scale(speed_row, from_=m.lo, to=m.hi, length=200, command=moved)
        ms_scale.pack(side="left", padx=8)
        ms_label.pack(side="left")

        def set_ms(v):
            ms_scale.set(v)
            ms_var.set(v)
            ms_label.configure(text=m.label(v))

        play_row = ttk.Frame(side)
        play_row.grid(row=7, column=0, sticky="w", pady=(8, 0))
        playing = tk.BooleanVar(value=True)
        ttk.Checkbutton(play_row, text="Play the preview", variable=playing).pack(side="left")
        pv_label = ttk.Label(play_row, foreground="#888")
        pv_label.pack(side="left", padx=10)
        ttk.Label(side, text="The order of the lights on the bar is a guess until the Order test "
                  "runs on a controller.", foreground="#888", wraplength=400).grid(
            row=8, column=0, sticky="w", pady=(14, 0))

        step = [0]

        def render(colors):
            from PIL import Image, ImageChops, ImageTk
            out = base
            for glow, c in zip(glows, colors):
                out = ImageChops.add(out, ImageChops.multiply(Image.new("RGB", base.size, c), glow))
            pv.image = ImageTk.PhotoImage(out)
            pv.configure(image=pv.image)

        def tick():
            n = len(frames)
            step[0] = (step[0] + 1) % n if playing.get() else cur[0]
            render(frames[step[0] % n])
            pv_label.configure(text=f"frame {step[0] % n + 1} of {n}" if n > 1 else "")
            root.after(max(20, ms_var.get()) if n > 1 and playing.get() else 150, tick)
        root.after(300, tick)

        set_ms(m.default)
        widgets["led_frames"] = dict(get=lambda: [list(f) for f in frames], set=set_frames, mark=title)
        widgets["led_frame_ms"] = dict(get=ms_var.get, set=set_ms, mark=ms_title)
        show()
        used_hint()
        return used_hint

    led_hint = build_leds(group_frames["LEDs"])


    def get_values():
        return dict(hidden, **{key: w["get"]() for key, w in widgets.items()})

    def set_values(settings):
        for key, value in settings.items():
            if key in hidden:
                hidden[key] = value
            else:
                widgets[key]["set"](value)
        led_hint()
        refresh()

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
                    start_updater(out)
                    log.insert("end", "Updater started.\n")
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
