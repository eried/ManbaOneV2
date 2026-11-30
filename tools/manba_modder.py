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
PREVIEW_CONFIG = Path(os.environ.get("APPDATA", str(Path.home()))) / "ManbaModder" / "preview.json"     # the window opens with what is on the controller now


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
    icon_dir = Path(sys._MEIPASS) if FROZEN else Path(__file__).resolve().parent / "data"
    try:
        root.iconbitmap(default=str(icon_dir / "manba_modder.ico"))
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
        for key, w in widgets.items():
            w["mark"].configure(style=("Changed." if key in diff else "") + w["mark"].winfo_class())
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
        if mod.hidden:
            continue
        parent = group_frames[mod.group]
        item = ttk.Frame(parent)
        item.grid(row=len(group_items[mod.group]), column=0, sticky="ew", pady=(2, 4))
        group_items[mod.group].append(mod.key)
        if mod.key == "led_on_multi":
            ttk.Label(item, text="Play my LEDs when the controller menu is set to:",
                      font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 6))
        if mod.key == "led_frames":
            ttk.Label(item, text="My LEDs", font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(10, 6))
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
        elif mod.kind == "frames":
            import colorsys
            frames = [list(f) for f in mod.default]      # list of frames, 10 colors each
            cur = [0]
            led_buttons = []

            def use_pattern():
                # editing colors only matters with a pattern mode on
                if not any(widgets[k]["get"]() for k in mods.LED_SLOTS):
                    for k in ("led_on_multi", "led_on_color"):
                        widgets[k]["set"](True)
                refresh()

            def show():
                cur[0] = min(cur[0], len(frames) - 1)
                for b, c in zip(led_buttons, frames[cur[0]]):
                    b.configure(bg=c)
                frame_label.configure(text=f"Frame {cur[0] + 1} of {len(frames)}")
                for b in (del_btn,):
                    b.state(["!disabled"] if len(frames) > 1 else ["disabled"])
                for b in (add_btn, dup_btn):
                    b.state(["!disabled"] if len(frames) < mods.MAX_FRAMES else ["disabled"])
                refresh()

            def set_frames(v):
                frames[:] = [list(f) for f in v]
                show()

            def edit_frame(colors):
                frames[cur[0]] = list(colors)
                show()
                use_pattern()

            def set_animation(new):
                frames[:] = new
                cur[0] = 0
                show()
                use_pattern()

            # 5 LEDs per grip, mirrored: LEDs 1-5 top to bottom on one grip, 10-6 on the other
            # (from the stock multicolor code; which grip is which is not confirmed)
            led_buttons[:] = [None] * 10
            strip = ttk.Frame(row)
            strip.pack(side="left", padx=6)
            for side, (title, order) in enumerate((("Left grip", range(0, 5)),
                                                   ("Right grip", range(9, 4, -1)))):
                group = ttk.Frame(strip)
                group.pack(side="left", padx=(0 if side == 0 else 18, 0))
                ttk.Label(group, text=title + ", top to bottom", foreground="#555").pack(anchor="w")
                cells = ttk.Frame(group)
                cells.pack(anchor="w")
                for i in order:
                    cell = ttk.Frame(cells)
                    cell.pack(side="left", padx=2)
                    button = tk.Button(cell, width=3, height=2, relief="groove")
                    button.pack()
                    ttk.Label(cell, text=str(i + 1), foreground="#999").pack()

                    def pick(i=i):
                        chosen = colorchooser.askcolor(frames[cur[0]][i], title=f"LED {i + 1}")[1]
                        if chosen:
                            f = list(frames[cur[0]])
                            f[i] = chosen
                            edit_frame(f)
                    button.configure(command=pick)
                    led_buttons[i] = button

            # frame navigation
            nav = ttk.Frame(item)
            nav.pack(anchor="w", padx=(22, 0), pady=(4, 0))

            def go(step):
                cur[0] = (cur[0] + step) % len(frames)
                show()

            def add(copy):
                frames.insert(cur[0] + 1, list(frames[cur[0]]) if copy else ["#000000"] * 10)
                cur[0] += 1
                show()
                use_pattern()

            def delete():
                if len(frames) > 1:
                    del frames[cur[0]]
                    show()
                    use_pattern()
            ttk.Button(nav, text="<", width=3, command=lambda: go(-1)).pack(side="left")
            frame_label = ttk.Label(nav, width=14, anchor="center")
            frame_label.pack(side="left")
            ttk.Button(nav, text=">", width=3, command=lambda: go(1)).pack(side="left", padx=(0, 10))
            add_btn = ttk.Button(nav, text="Add frame", command=lambda: add(False))
            add_btn.pack(side="left", padx=(0, 6))
            dup_btn = ttk.Button(nav, text="Duplicate", command=lambda: add(True))
            dup_btn.pack(side="left", padx=(0, 6))
            del_btn = ttk.Button(nav, text="Delete", command=delete)
            del_btn.pack(side="left")

            def hexc(r, g, b):
                return f"#{round(r):02x}{round(g):02x}{round(b):02x}"

            def hue(h, v=1.0):
                return hexc(*(255 * c for c in colorsys.hsv_to_rgb(h % 1, 1, v)))

            # tools for this frame
            def gradient():
                a = colorchooser.askcolor(frames[cur[0]][0], title="Gradient: first LED")[0]
                b = a and colorchooser.askcolor(frames[cur[0]][-1], title="Gradient: last LED")[0]
                if a and b:
                    edit_frame([hexc(*(a[k] + (b[k] - a[k]) * i / 9 for k in range(3))) for i in range(10)])

            def single():
                c = colorchooser.askcolor(frames[cur[0]][0], title="All LEDs")[1]
                if c:
                    edit_frame([c] * 10)

            this = ttk.Frame(item)
            this.pack(anchor="w", padx=(22, 0), pady=(4, 0))
            ttk.Label(this, text="This frame:", foreground="#555").pack(side="left", padx=(0, 6))
            for text, command in (
                    ("Rainbow", lambda: edit_frame([hue(i / 10) for i in range(10)])),
                    ("Gradient...", gradient), ("All one color...", single),
                    ("Left to right", lambda: edit_frame(frames[cur[0]][:5] + frames[cur[0]][:5][::-1])),
                    ("Off", lambda: edit_frame(["#000000"] * 10))):
                ttk.Button(this, text=text, command=command).pack(side="left", padx=(0, 6))

            # whole animations
            def chase():
                c = colorchooser.askcolor("#00a0ff", title="Chase color")[1]
                if c:
                    set_animation([[c if j == i else "#000000" for j in range(10)] for i in range(10)])

            def blink():
                c = colorchooser.askcolor("#ffffff", title="Blink color")[1]
                if c:
                    set_animation([[c] * 10, ["#000000"] * 10])

            def order_test():
                # LED n alone, one second each, each in its own color: shows the order
                set_animation([[hue(i / 10) if j == i else "#000000" for j in range(10)]
                               for i in range(10)])
                if "led_frame_ms" in widgets:
                    widgets["led_frame_ms"]["set"](1000)
                    refresh()

            def pulse():
                c = colorchooser.askcolor("#ff0040", title="Pulse color")[0]
                if c:
                    levels = [0.15, 0.4, 0.7, 1.0, 0.7, 0.4]
                    set_animation([[hexc(*(k * v for k in c))] * 10 for v in levels])

            anim = ttk.Frame(item)
            anim.pack(anchor="w", padx=(22, 0), pady=(4, 0))
            ttk.Label(anim, text="Animation:", foreground="#555").pack(side="left", padx=(0, 6))
            for text, command in (
                    ("Rainbow cycle", lambda: set_animation(
                        [[hue(i / 10 + f / 12) for i in range(10)] for f in range(12)])),
                    ("Chase...", chase), ("Blink...", blink), ("Pulse...", pulse),
                    ("Order test", order_test),
                    ("Stock", lambda m=mod: set_animation([list(f) for f in m.default]))):
                ttk.Button(anim, text=text, command=command).pack(side="left", padx=(0, 6))

            # preview: plays the frames on a drawing of the controller, or on your own photo
            prev = ttk.Frame(item)
            prev.pack(anchor="w", padx=(22, 0), pady=(10, 2))
            W, H = 440, 330
            pv = tk.Canvas(prev, width=W, height=H, bg="#16181d", highlightthickness=0)
            pv.pack(side="left", anchor="n")
            cfg_path = PREVIEW_CONFIG
            dots = [[] for _ in range(10)]      # drawing mode: canvas items per LED
            photo = {}                          # photo mode: base image, glow masks, canvas image
            placing = {"on": False, "points": None, "i": 0, "strip": 1}

            def load_cfg():
                try:
                    return json.loads(cfg_path.read_text(encoding="utf-8"))
                except Exception:
                    return {}

            def save_cfg(cfg):
                cfg_path.parent.mkdir(parents=True, exist_ok=True)
                cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

            def dot(x, y, r=8):
                return pv.create_oval(x - r, y - r, x + r, y + r, outline="", fill="#000000")

            def draw_drawing():
                pv.configure(width=W, height=H)
                oy = 50
                half = [(220, 42), (110, 42), (62, 52), (36, 80), (22, 130), (18, 180), (34, 212),
                        (70, 218), (100, 196), (130, 166), (170, 156), (220, 156)]
                outline = [(x, y + oy) for x, y in half + [(W - x, y) for x, y in reversed(half)]]
                pv.create_polygon([c for pt in outline for c in pt], smooth=True, fill="#3a3d45", outline="")
                pv.create_rectangle(W / 2 - 44, 58 + oy, W / 2 + 44, 112 + oy, fill="#0d0e11", outline="")
                pv.create_text(W / 2, 85 + oy, text="MANBA", fill="#555", font=("Segoe UI", 8, "bold"))
                for cx in (110, W - 110):
                    pv.create_oval(cx - 16, 92 + oy, cx + 16, 124 + oy, fill="#555a64", outline="")
                edge = [(40, 102), (34, 126), (32, 150), (35, 174), (44, 196)]
                for k, (x, y) in enumerate(edge):   # 5 per grip, top to bottom: 1-5 and 10-6
                    dots[k].append(dot(x, y + oy))
                    dots[9 - k].append(dot(W - x, y + oy))

            def open_photo(path):
                from PIL import Image, ImageEnhance, ImageOps
                im = Image.open(path).convert("RGB")
                im.thumbnail((520, 400))
                base = ImageEnhance.Brightness(ImageOps.grayscale(im)).enhance(0.45).convert("RGB")
                photo.clear()
                photo.update(base=base, size=base.size, masks=None)
                pv.configure(width=base.size[0], height=base.size[1])

            def make_masks(points):
                # one soft glow per LED: a bright core plus a wide blur, like a diffused light bar
                from PIL import Image, ImageChops, ImageDraw, ImageFilter
                w_, h_ = photo["size"]
                masks = []
                for pts in points:
                    core = Image.new("L", (w_, h_), 0)
                    d = ImageDraw.Draw(core)
                    for nx, ny in pts:
                        x, y = nx * w_, ny * h_
                        d.ellipse([x - 4, y - 4, x + 4, y + 4], fill=255)
                    # soft center, wide halo
                    center = core.filter(ImageFilter.GaussianBlur(4)).point(lambda v: int(v * 0.85))
                    halo = core.filter(ImageFilter.GaussianBlur(16)).point(lambda v: min(255, int(v * 7)))
                    masks.append(ImageChops.lighter(center, halo) if pts else None)
                photo["masks"] = masks

            def render_photo(colors):
                from PIL import Image, ImageChops, ImageTk
                out = photo["base"]
                for mask, c in zip(photo["masks"] or [], colors):
                    if mask is None:
                        continue
                    layer = Image.new("RGB", photo["size"], c)
                    out = ImageChops.add(out, ImageChops.multiply(layer, mask.convert("RGB")))
                photo["tk"] = ImageTk.PhotoImage(out)
                if "item" in photo:
                    pv.itemconfigure(photo["item"], image=photo["tk"])
                else:
                    photo["item"] = pv.create_image(0, 0, image=photo["tk"], anchor="nw")

            def show_markers(points):
                pv.delete("marker")
                w_, h_ = photo["size"]
                for i, pts in enumerate(points):
                    for nx, ny in pts:
                        x, y = nx * w_, ny * h_
                        pv.create_oval(x - 6, y - 6, x + 6, y + 6, outline="white", width=2, tags="marker")
                        pv.create_text(x + 12, y, text=str(i + 1), fill="white", anchor="w",
                                       font=("Segoe UI", 8, "bold"), tags="marker")

            def redraw():
                pv.delete("all")
                for items in dots:
                    items.clear()
                photo.clear()
                cfg = load_cfg()
                if cfg.get("image"):
                    try:
                        open_photo(cfg["image"])
                        points = cfg.get("points") or [[] for _ in range(10)]
                        if any(points):
                            make_masks(points)
                        else:
                            hint.configure(text="Click Mark the lights, then click each light on the photo.")
                        render_photo(frames[cur[0]])
                        return
                    except Exception as error:
                        photo.clear()
                        hint.configure(text=f"Photo not shown: {error}")
                draw_drawing()

            def choose_photo():
                path = filedialog.askopenfilename(
                    title="Controller photo", filetypes=[("Pictures", "*.png *.jpg *.jpeg *.webp *.bmp")])
                if path:
                    save_cfg({"image": path, "points": [[] for _ in range(10)]})
                    redraw()
                    start_placing()

            def start_placing():
                if "base" not in photo:
                    hint.configure(text="Pick a photo first.")
                    return
                photo["masks"] = None
                render_photo(frames[cur[0]])
                placing.update(on=True, points=[[] for _ in range(10)], i=0, strip=1)
                hint.configure(text="Click where LED 1 is.")

            def on_click(e):
                if not placing["on"] or "base" not in photo:
                    return
                w_, h_ = photo["size"]
                nx, ny = e.x / w_, e.y / h_
                if not (0 <= nx <= 1 and 0 <= ny <= 1):
                    return
                placing["points"][placing["i"]].append([round(nx, 4), round(ny, 4)])
                show_markers(placing["points"])
                placing["i"] += 1
                if placing["i"] < 10:
                    hint.configure(text=f"Click where LED {placing['i'] + 1} is"
                                        + (" on the other grip." if placing["strip"] == 2 else "."))
                    return
                if placing["strip"] == 1 and messagebox.askyesno(
                        "Other grip", "Does the other grip show the same 10 colors on its own lights?\n\n"
                        "Yes: click them too, LED 1 first.", parent=root):
                    placing.update(i=0, strip=2)
                    hint.configure(text="Click where LED 1 is on the other grip.")
                    return
                cfg = load_cfg()
                cfg["points"] = placing["points"]
                save_cfg(cfg)
                placing["on"] = False
                pv.delete("marker")
                make_masks(placing["points"])
                hint.configure(text="")
            pv.bind("<Button-1>", on_click)

            def use_drawing():
                placing["on"] = False
                save_cfg({})
                hint.configure(text="")
                redraw()

            side = ttk.Frame(prev)
            side.pack(side="left", padx=12, anchor="n")
            playing = tk.BooleanVar(value=True)
            ttk.Checkbutton(side, text="Play", variable=playing).pack(anchor="w")
            pv_label = ttk.Label(side, foreground="#888", width=12)
            pv_label.pack(anchor="w", pady=(2, 12))
            for text, command in (("Use my photo...", choose_photo), ("Mark the lights", start_placing),
                                  ("Use the sketch", use_drawing)):
                ttk.Button(side, text=text, command=command, width=16).pack(anchor="w", pady=2)
            hint = ttk.Label(side, foreground="#666", wraplength=160, justify="left")
            hint.pack(anchor="w", pady=(10, 0))
            redraw()
            step = [0]

            def tick():
                n = len(frames)
                if playing.get():
                    step[0] = (step[0] + 1) % n
                else:
                    step[0] = cur[0]
                f = frames[step[0] % n]
                if photo.get("masks") and not placing["on"]:
                    render_photo(f)
                for items, c in zip(dots, f):
                    for d in items:
                        pv.itemconfigure(d, fill=c)
                pv_label.configure(text=f"frame {step[0] % n + 1}/{n}")
                ms = widgets["led_frame_ms"]["get"]() if "led_frame_ms" in widgets else 200
                root.after(max(20, int(ms)) if n > 1 and playing.get() else 150, tick)
            root.after(300, tick)

            w.update(get=lambda: [list(f) for f in frames], set=set_frames)
            show()

        if mod.kind != "frames" and mod.key not in mods.LED_SLOTS:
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

    def get_values():
        return dict(hidden, **{key: w["get"]() for key, w in widgets.items()})

    def set_values(settings):
        for key, value in settings.items():
            if key in hidden:
                hidden[key] = value
            else:
                widgets[key]["set"](value)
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
