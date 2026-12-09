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
import math
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import firmware_tool  # noqa: E402
import light_fx as fx  # noqa: E402
import mods  # noqa: E402

VERSION = "0.17.0"
try:                                            # written by the GitHub build: the commit it came from
    from _build import BUILD  # noqa: E402
except ImportError:
    BUILD = ""
FROZEN = getattr(sys, "frozen", False)          # the release .exe (PyInstaller)
if FROZEN:
    ROOT = Path(sys.executable).resolve().parent
    OUT_DIR = ROOT / "build"                    # builds go in a folder next to the .exe
    STOCK_UPDATER = Path(sys._MEIPASS) / "ManbaOne_V2.21.exe"    # bundled stock updater
else:
    ROOT = Path(__file__).resolve().parent.parent
    OUT_DIR = ROOT / "updater"
    STOCK_UPDATER = OUT_DIR / "ManbaOne_V2.21.exe"
STOCK_SHA256 = "8ee648c9d5edbc34632089fef045205fa88e7ad1cae28e077c879b54e1f59f84"
RECOVERY = "ManbaOne_V2.21_modded_to_update_already_updated.exe"
PROTECTED = {"ManbaOne_V2.21.exe", "ManbaOne_V2.21_macro_passthrough.exe", RECOVERY}
ISSUES = "https://github.com/eried/ManbaOneV2/issues"
SCREEN_README = "https://github.com/eried/ManbaOneV2/blob/main/screen/README.md"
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
        d.line([(x0, y0), (x1, y1)], fill=255, width=round(core))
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
        glows.append(_glow(size, [(a[0], a[1], b[0], b[1])], core=5 * width / 300, halo=6 * width / 300,
                           strength=2.4))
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
                                   (ax + (bx - ax) * t1) * f, (ay + (by - ay) * t1) * f)],
                           core=4 * width / 300, halo=7 * width / 300))
    return im.resize(size, Image.LANCZOS), glows + [None] * 5


def led_views(width):
    """{view name: (picture, [(box, glow mask inside it) or None] x 10)}."""
    def boxed(view):
        base, glows = view
        return base, [g and (g.getbbox(), g.crop(g.getbbox())) for g in glows]
    return {"Front": boxed(_front(width)), "Close-up": boxed(_photo(width))}


def light_up(view, colors):
    """A view's picture with its LEDs lit. Each LED only redoes the part of the picture its glow
    reaches, so a frame costs little."""
    from PIL import Image, ImageChops
    base, glows = view
    out = base.copy()
    for glow, c in zip(glows, colors):
        if glow is not None and c != "#000000":
            box, mask = glow
            out.paste(ImageChops.add(out.crop(box), ImageChops.multiply(Image.new("RGB", mask.size, c), mask)), box)
    return out


def show_picture(label, picture):
    """Show a PIL picture in a Tk label. The label keeps one Tk image and the picture is pasted into
    it: a new Tk image per frame costs 20 times more (and far more when the old one is dropped while
    the label still shows it)."""
    from PIL import ImageTk
    shown = getattr(label, "image", None)
    if shown is not None and (shown.width(), shown.height()) == picture.size:
        shown.paste(picture)
        return
    new = ImageTk.PhotoImage(picture)
    label.configure(image=new)
    label.image = new                           # the old one goes only after the label let go of it


def _mix(a, b, frac):
    out = []
    for ch in (1, 3, 5):
        va, vb = int(a[ch:ch + 2], 16), int(b[ch:ch + 2], 16)
        out.append(va + ((vb - va) * frac >> 8))
    return out


def led_colors(anim, t, tint="#ff8000", lt=0, rt=0, ls=0, rs=0, buttons=(0, 0, 0, 0), battery=60, flags=0,
               progress=0, charge=0x0C):
    """The 10 colors the firmware shows ``t`` ms into ``anim`` (same math as the engine).

    lt, rt: triggers 0..255; ls, rs: how far each stick is pushed 0..255; buttons: report bytes
    0, 1, 2 and 10; flags: 4 turbo on, 16 macro playing; progress: how far the macro is, 0..255.
    """
    frames, ms = anim["frames"], anim["ms"]
    n = len(frames)
    idx = (t // ms) % n
    frac = ((t % ms) << 8) // ms if anim["fade"] else 0
    tr, tg, tb = int(tint[1:3], 16), int(tint[3:5], 16), int(tint[5:7], 16)
    report = [buttons[0], buttons[1], buttons[2], 0, min(255, 128 + (ls + 1) // 2), 128,
              min(255, 128 + (rs + 1) // 2), 128, lt, rt, buttons[3]]
    left, right, fill = mods.react_levels(anim, report, battery, flags, progress, charge=charge)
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


def simulated_inputs(t):
    """Inputs that move by themselves, for previews: triggers and sticks swing, buttons go none,
    left side, right side, both; turbo and macro blink (the macro runs while on); the battery
    counts up."""
    lt = int(255 * (0.5 + 0.5 * math.sin(t / 700)))
    ls = int(255 * abs(math.sin(t / 900)))
    phase = (t // 800) % 4
    left, right = mods.BUTTON_SIDES
    buttons = tuple((left[k] if phase & 1 else 0) | (right[k] if phase & 2 else 0) for k in range(4))
    battery = (t // 60) % 101
    charge = 0x0C if (t // 6060) % 3 == 0 else 4 if battery == 100 else 2   # on battery, then charging
    return dict(lt=lt, rt=255 - lt, ls=ls, rs=255 - ls, buttons=buttons, battery=battery,
                flags=20 if phase & 1 else 0, progress=(t % 800) * 255 // 800 if phase & 1 else 0, charge=charge)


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
    data.pop("macro_files", None)              # which file is on M1 to M4: see load_macro_files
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


# the light show on its own: the four light modes, their animations, the rainbow speed, the menu
# colors and the LED brightness. Load can take only these from a file.
SHOW_KEYS = list(mods.LED_SLOTS) + list(mods.ANIM_OF.values()) + ["rainbow_speed", "menu_colors", "led_even"]


def load_differs(current, loaded):
    """(light show differs, other settings differ) between what the tool shows and a loaded file.
    Only when both do is there a choice: load everything, or only the light show."""
    show = any(loaded[k] != current[k] for k in SHOW_KEYS)
    rest = any(v != current[k] for k, v in loaded.items() if k not in SHOW_KEYS)
    return show, rest


def choose(root, title, text, options):
    """A question with named buttons (& marks the Alt letter); the index picked, or None for Cancel."""
    import tkinter as tk
    from tkinter import ttk
    picked = [None]
    dlg = tk.Toplevel(root)
    dlg.withdraw()                             # shown once it is placed
    dlg.title(title)
    dlg.transient(root)
    dlg.resizable(False, False)
    f = ttk.Frame(dlg, padding=16)
    f.pack(fill="both")
    ttk.Label(f, text=text, wraplength=400, justify="left").pack(anchor="w")
    row = ttk.Frame(f)
    row.pack(anchor="e", pady=(14, 0))

    def pick(k):
        picked[0] = k
        dlg.destroy()
    mnemonic(dlg, ttk.Button(row, command=dlg.destroy), "&Cancel").pack(side="right")
    for k, label in reversed(list(enumerate(options))):
        mnemonic(dlg, ttk.Button(row, width=max(10, len(label) + 2), command=lambda k=k: pick(k)), label).pack(
            side="right", padx=(0, 6))
    dlg.bind("<Escape>", lambda e: dlg.destroy())
    dlg.update_idletasks()
    center_on(root, dlg, dlg.winfo_reqwidth(), dlg.winfo_reqheight())
    dlg.deiconify()
    dlg.lift()
    dlg.focus_force()
    dlg.grab_set()
    root.wait_window(dlg)
    return picked[0]


MACRO_DIR = ROOT / "macros"                     # one text file per macro, next to the tool
# The Macros tab is hidden until its macros are seen to play on a controller: the screen chip sends
# its own macro list at every start, and the code that puts the built-in ones back after that has
# only run in the emulator (firmware/MAP.md 1.7). Hidden, no macro goes into a build.
SHOW_MACROS = False
MACRO_RULES = """# One step per line: held, then ms
# Buttons: A B X Y LB RB LT RT LS RS
# Write a direction after dpad,
# left stick or right stick: up,
# down, left, right, up-left...
# Sticks tilt fully, LT RT press fully
# Hold several with +, pause with wait
# Like:
#   A + B 200
#   wait 150
#   dpad down 100
#   X + left stick down-right 300
"""
MACRO_EXAMPLE = MACRO_RULES + "A 200\nwait 100\nB + left stick up 300\n"


# The folders next to the tool. Each gets a file whose name says what goes there: no extension, so it
# reads in the folder listing and is not taken for a macro or an updater.
FOLDER_NOTES = {
    "build": ("Updaters you build go here", "Updaters built with the tool and settings you save go here.\n"),
    "macros": ("Macro files go here", "One text file per macro, like example.txt. The tool's Macros tab lists them.\n"),
}


def make_folder(path, kind):
    """Make the build or macros folder with its note (macros also gets the example). Nothing when the
    folder is already there; True when it was made."""
    path = Path(path)
    if path.exists():
        return False
    path.mkdir(parents=True)
    name, text = FOLDER_NOTES[kind]
    (path / name).write_text(text, encoding="utf-8")
    if kind == "macros":
        (path / "example.txt").write_text(MACRO_EXAMPLE, encoding="utf-8")
    return True


def make_folders(root):
    """Both folders in ``root``: the GitHub build calls this on the release folder before it zips."""
    for kind in FOLDER_NOTES:
        if kind != "macros" or SHOW_MACROS:
            make_folder(Path(root) / kind, kind)


# The back of the controller (data/manba_back.png, 810 x 596): where each paddle is, 0..1 of its
# width and height. Seen from the back, M1 and M2 are on the left and M3 and M4 on the right.
MACRO_SPOTS = {"m1": (0.3235, 0.4983), "m2": (0.3173, 0.5973), "m3": (0.6765, 0.4983), "m4": (0.6852, 0.5973)}
MACRO_BAND = 300                                # height of the picture's panel on the Macros tab
# Windows' own icon font (Segoe MDL2 Assets, or Segoe Fluent Icons): add, rename, delete
MACRO_GLYPHS = {"new": "", "rename": "", "delete": ""}


def macro_icons(height):
    """{name: (picture, greyed picture)} for the buttons under the macro list, ``height`` pixels: a
    red dot for Record and Windows' icons for the rest. Empty without Pillow, and a name is left out
    when the icon font is not there: that button then shows its word."""
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageTk
    except ImportError:
        return {}
    size = max(12, round(height * 0.8))
    out = {}

    def pair(draw):
        made = []
        for color in ("#333333", "#a0a0a0"):
            big = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
            draw(ImageDraw.Draw(big), size * 4, color)
            made.append(ImageTk.PhotoImage(big.resize((size, size), Image.LANCZOS)))
        return tuple(made)
    out["record"] = pair(lambda d, s, color: d.ellipse(
        (s * 0.2, s * 0.2, s * 0.8, s * 0.8), fill="#d01818" if color == "#333333" else color))
    font = None
    for name in ("segmdl2.ttf", "SegoeIcons.ttf"):
        try:
            font = ImageFont.truetype(name, size * 4)
            break
        except OSError:
            pass
    if font is not None:
        for name, glyph in MACRO_GLYPHS.items():
            out[name] = pair(lambda d, s, color, glyph=glyph: d.text((s / 2, s / 2), glyph, font=font, fill=color, anchor="mm"))
    return out


def macro_library(folder=None):
    """{name: (text, steps, error)} for every .txt in the macros folder. steps is None when the
    text has an error, and empty for a file with no steps."""
    out = {}
    for path in sorted(Path(folder or MACRO_DIR).glob("*.txt"), key=lambda p: p.stem.lower()):
        try:
            text = path.read_text(encoding="utf-8")
            out[path.stem] = (text, mods.macro_from_text(text), "")
        except mods.ModError as error:
            out[path.stem] = (text, None, str(error))
        except (OSError, UnicodeDecodeError) as error:
            out[path.stem] = ("", None, f"can't read the file: {error}")
    return out


def macro_name_ok(name):
    return bool(name) and name == name.strip() and name not in (".", "..") and not any(
        c in '\\/:*?"<>|' or ord(c) < 32 for c in name)


def free_macro_name(base, folder=None):
    """``base``, or ``base 2``, ``base 3``... : a name no file in the macros folder has."""
    folder, name, n = Path(folder or MACRO_DIR), base, 1
    while (folder / f"{name}.txt").exists():
        n += 1
        name = f"{base} {n}"
    return name


def take_macro_file(path, folder=None):
    """Copy a text file into the macros folder (as UTF-8) and return its name there. A file that is
    already in the folder, or whose text the folder has under that name, is not copied; a taken name
    gets a number."""
    path, folder = Path(path), Path(folder or MACRO_DIR)
    if path.parent.resolve() == folder.resolve():
        return path.stem
    if path.stat().st_size > 100_000:
        raise OSError("too big to be a macro")
    data = path.read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", "replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    base = path.stem.strip() or "macro"
    try:
        if (folder / f"{base}.txt").read_text(encoding="utf-8") == text:
            return base
    except (OSError, UnicodeDecodeError):
        pass
    name = free_macro_name(base, folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.txt").write_text(text, encoding="utf-8")
    return name


def load_macro_files(path):
    """{"m1": "combo", ...} from a settings file: the macro file each button had when it was saved.
    Empty for an updater and for files without it."""
    try:
        names = json.loads(Path(path).read_text(encoding="utf-8")).get("macro_files", {})
    except (OSError, ValueError, AttributeError):
        return {}
    if not isinstance(names, dict):
        return {}
    return {k: v for k, v in names.items() if k in mods.MACRO_KEYS and isinstance(v, str) and macro_name_ok(v)}


def keep_macro(steps, base, folder=None):
    """The name of the macro file that holds ``steps``: ``base`` when it has them, else another one
    of the folder that does, else a new one (``base``, or ``base 2`` when that name is taken)."""
    folder = Path(folder or MACRO_DIR)
    lib = macro_library(folder)
    if lib.get(base, ("", None, ""))[1] == steps:
        return base
    for name, (_, have, _) in lib.items():
        if have == steps:
            return name
    folder.mkdir(parents=True, exist_ok=True)
    name = free_macro_name(base, folder)
    (folder / f"{name}.txt").write_text(mods.macro_text(steps), encoding="utf-8")
    return name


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
    if d.get("macro_exact"):
        tags.append("asplayed")
    if d.get("macro_stretch"):
        tags.append(f"macrotime{d['macro_stretch'] * 5}")
    if d.get("macro_toggle"):
        tags.append("toggle")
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
    if d.get("led_even"):
        tags.append("even")
    n = sum(bool(full[k]) for k in mods.LED_SLOTS)
    if n:
        tags.append(f"leds{n}")
    if full.get("menu_colors"):
        tags.append(f"menucolors{len(full['menu_colors'])}")
    if full.get("macros"):
        tags.append(f"macros{len(full['macros'])}")
    if len(tags) > limit:
        tags = tags[:limit - 1] + [f"plus{len(tags) - limit + 1}"]
    name = "_".join(["ManbaOne_V2.21"] + (tags or ["custom"]))
    return re.sub(r"[^A-Za-z0-9._-]", "", name) + ".exe"


def changed(settings):
    """Only the values that differ from stock (an animation counts only when its mode uses it)."""
    return {k: v for k, v in settings.items() if v != mods.BY_KEY[k].default
            and not (k in mods.SLOT_OF and not settings.get(mods.SLOT_OF[k]))}


def dangers(settings):
    """The changed options that have broken a controller (Mod.danger)."""
    return [mods.BY_KEY[k] for k in changed(settings) if mods.BY_KEY[k].danger]


def danger_link(mod):
    return "Issue #" + mod.danger.rsplit("/", 1)[-1]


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


EMULATOR_EXE = "ManbaEmulator.exe"


def emulator_command(updater):
    """How to open ``updater`` in the emulator, or None: the emulator .exe next to this tool, or
    emulator/live.py when run from the repository (with unicorn installed)."""
    if FROZEN:
        exe = ROOT / EMULATOR_EXE
        return [str(exe), str(updater)] if exe.is_file() else None
    live = ROOT / "emulator" / "live.py"
    import importlib.util
    if live.is_file() and importlib.util.find_spec("unicorn"):
        return [sys.executable, str(live), str(updater)]
    return None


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
    path = Path(path).resolve()                 # a relative path would be looked for in its own folder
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
# what each menu color looks like on a screen (the LEDs get the firmware's values, mods.MENU_COLORS)
MENU_SHOWN = {"red": "#ff0000", "orange": "#ff8000", "yellow": "#ffff00", "green": "#00ff00",
              "cyan": "#00ffff", "blue": "#0040ff", "purple": "#d000ff"}
TAB_KEYS = {"Buttons": 1, "Macros": 4, "Light Show": 2, "Sticks": 1, "Rumble": 2, "Power": 0, "Connection": 0,
            "Names": 0, "Advanced": 0}     # Alt + the letter at this index opens the tab


_CUES = {}      # toplevel -> [(set underline, index)]: shortcut letters, underlined only while Alt is held


def alt_cues(win):
    """The list of underlines ``win`` shows while Alt is held (made on first use)."""
    import tkinter as tk
    if str(win) not in _CUES:
        items = _CUES[str(win)] = []

        def show(on):
            for set_underline, i in items:
                try:
                    set_underline(i if on else -1)
                except tk.TclError:
                    pass
        for key in ("Alt_L", "Alt_R"):
            win.bind(f"<KeyPress-{key}>", lambda e: show(True), add="+")
            win.bind(f"<KeyRelease-{key}>", lambda e: show(False), add="+")
        win.bind("<FocusOut>", lambda e: show(False), add="+")
    return _CUES[str(win)]


def mnemonic(win, widget, text):
    """``text`` with & before a letter: Alt + that letter clicks ``widget`` in ``win``; the letter is
    underlined while Alt is held."""
    import tkinter as tk
    i = text.find("&")
    widget.configure(text=text.replace("&", "", 1), underline=-1)
    if i >= 0:
        alt_cues(win).append((lambda k, w=widget: w.configure(underline=k), i))
        def fire(e):
            try:
                if widget.winfo_viewable() and not widget.instate(["disabled"]):
                    widget.focus_set()
                    widget.invoke()
            except tk.TclError:
                pass
            return "break"
        for key in {text[i + 1].lower(), text[i + 1].upper()}:
            win.bind(f"<Alt-KeyPress-{key}>", fire, add="+")
    return widget


def tooltip(widget, text):
    """A small note under ``widget`` while the mouse rests on it."""
    import tkinter as tk
    tip = {}

    def show(e):
        words = text() if callable(text) else text
        if tip or not words:
            return
        w = tip["w"] = tk.Toplevel(widget)
        w.wm_overrideredirect(True)
        w.attributes("-topmost", True)
        tk.Label(w, text=words, bg="#ffffe1", fg="#222", relief="solid", bd=1, padx=6, pady=2,
                 font=("Segoe UI", 9)).pack()
        w.geometry(f"+{widget.winfo_rootx()}+{widget.winfo_rooty() + widget.winfo_height() + 2}")

    def hide(e=None):
        if tip:
            tip.pop("w").destroy()
    widget.bind("<Enter>", lambda e: widget.after(400, lambda: widget.winfo_containing(
        *widget.winfo_pointerxy()) is widget and show(e)), add="+")
    widget.bind("<Leave>", hide, add="+")
    widget.bind("<ButtonPress>", hide, add="+")
    return widget


def monitor_area(win):
    """(left, top, right, bottom) of the work area of the screen ``win`` is on (Windows, any of
    several screens, coordinates may be negative); elsewhere the main screen."""
    try:
        import ctypes
        from ctypes import wintypes

        class Info(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]
        user32 = ctypes.windll.user32
        hwnd = user32.GetParent(win.winfo_id()) or win.winfo_id()
        info = Info()
        info.cbSize = ctypes.sizeof(Info)
        if user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):   # 2: nearest
            r = info.rcWork
            return r.left, r.top, r.right, r.bottom
    except Exception:  # noqa: BLE001 - not Windows
        pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()


def center_on(root, dlg, w, h, up=0):
    """Place ``dlg`` (inside size w x h) with its inside centered on the main window's inside, ``up``
    pixels higher, and kept on the main window's screen (any of several: left of or above the main
    screen the coordinates are negative)."""
    cx = root.winfo_rootx() + root.winfo_width() // 2
    cy = root.winfo_rooty() + root.winfo_height() // 2 - up
    fx = dlg.winfo_rootx() - dlg.winfo_x() if dlg.winfo_ismapped() else root.winfo_rootx() - root.winfo_x()
    fy = dlg.winfo_rooty() - dlg.winfo_y() if dlg.winfo_ismapped() else root.winfo_rooty() - root.winfo_y()
    left, top, right, bottom = monitor_area(root)
    x = min(max(cx - w // 2 - fx, left), right - w - 2 * fx)
    y = min(max(cy - h // 2 - fy, top), bottom - h - fy - fx)
    dlg.geometry(f"+{x}+{y}")


def accept_files(win, handler):
    """Windows: files dragged from Explorer and let go on ``win`` reach ``handler(paths, x, y)``, with
    x, y where on the screen. False where that can't be set up.

    The window procedure only notes the files and a timer hands them over: a Tk call from inside
    it leaves tkinter without its thread state, and the next Tk callback ends the program."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32, shell32 = ctypes.WinDLL("user32"), ctypes.WinDLL("shell32")    # own copies: argtypes set here
        result = ctypes.c_ssize_t
        proc_type = ctypes.WINFUNCTYPE(result, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        set_proc = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        set_proc.argtypes, set_proc.restype = (wintypes.HWND, ctypes.c_int, ctypes.c_void_p), ctypes.c_void_p
        user32.CallWindowProcW.argtypes = (ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                           wintypes.LPARAM)
        user32.CallWindowProcW.restype = result
        user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
        shell32.DragAcceptFiles.argtypes = (wintypes.HWND, wintypes.BOOL)
        shell32.DragQueryFileW.argtypes = (ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT)
        shell32.DragQueryFileW.restype = wintypes.UINT
        shell32.DragQueryPoint.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.POINT))
        shell32.DragFinish.argtypes = (ctypes.c_void_p,)
        hwnd = win.winfo_id()
        old, waiting = [], []

        def proc(h, msg, wparam, lparam):
            if msg != 0x0233:                                               # WM_DROPFILES
                return user32.CallWindowProcW(old[0], h, msg, wparam, lparam)
            try:
                paths = []
                for i in range(shell32.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)):
                    name = ctypes.create_unicode_buffer(shell32.DragQueryFileW(wparam, i, None, 0) + 1)
                    shell32.DragQueryFileW(wparam, i, name, len(name))
                    paths.append(name.value)
                at = wintypes.POINT()
                shell32.DragQueryPoint(wparam, ctypes.byref(at))
                user32.ClientToScreen(h, ctypes.byref(at))
                shell32.DragFinish(wparam)
                waiting.append((paths, at.x, at.y))
            except Exception:  # noqa: BLE001 - nothing may escape into Windows
                pass
            return 0
        win._drop_proc = proc_type(proc)                                    # kept: Windows calls it
        old.append(set_proc(hwnd, -4, ctypes.cast(win._drop_proc, ctypes.c_void_p)))     # GWL_WNDPROC
        shell32.DragAcceptFiles(hwnd, True)

        def hand_over():
            while waiting:
                handler(*waiting.pop(0))
            win.after(100, hand_over)
        hand_over()
        return True
    except Exception:  # noqa: BLE001
        return False


TIMING_HELP = ("Capture what the controller sends in sets and line them up: a baseline first (presses by hand, a "
               "macro while it is recorded, or a replay), then as many comparisons as you like. It shows how long "
               "every input and every pause lasts in each set, when each input starts, and what differs.")
PAD_COLORS = {"A": "#3d9b35", "B": "#cf3a31", "X": "#2f6fd0", "Y": "#d9a400"}
PAD_WAYS = {"U": (0, -1), "D": (0, 1), "L": (-1, 0), "R": (1, 0)}


def first_xinput():
    """The first XInput controller, or None."""
    import pad_logger
    pads = [i for backend, i, _ in pad_logger.find_pads() if backend == "xinput"]
    return pad_logger.XInputPad(pads[0]) if pads else None


def input_width(label, size, font):
    """How wide ``draw_input`` draws the input ``label``."""
    round_one = label in PAD_COLORS or label in ("Up", "Down", "Left", "Right") or label[1:2] == ":"
    return size if round_one else max(size, font.measure(label) + round(size * 0.7))


def draw_input(canvas, label, x, y, size, font):
    """One held input as an icon with its top left at (x, y): a colored disc for A B X Y, a d-pad
    with one arm lit, a stick with an arrow where it points ("L:UR"), a key for the rest."""
    r = size / 2
    cx, cy = x + r, y + r
    if label in PAD_COLORS:
        canvas.create_oval(x, y, x + size, y + size, fill=PAD_COLORS[label], outline="")
        canvas.create_text(cx, cy, text=label, fill="#ffffff", font=font)
    elif label in ("Up", "Down", "Left", "Right"):
        arm = size / 3
        canvas.create_rectangle(x + arm, y, x + 2 * arm, y + size, fill="#c4c4c4", outline="")
        canvas.create_rectangle(x, y + arm, x + size, y + 2 * arm, fill="#c4c4c4", outline="")
        dx, dy = PAD_WAYS[label[0]]
        ax, ay = cx + dx * arm, cy + dy * arm
        canvas.create_rectangle(ax - arm / 2, ay - arm / 2, ax + arm / 2, ay + arm / 2, fill="#1f1f1f", outline="")
    elif label[1:2] == ":":
        dx, dy = (sum(PAD_WAYS[c][k] for c in label[2:] if c in PAD_WAYS) for k in (0, 1))
        far = (dx * dx + dy * dy) ** 0.5 or 1.0
        dx, dy = dx / far, dy / far
        canvas.create_oval(x, y, x + size, y + size, fill="#ececec", outline="#8a8a8a")
        canvas.create_line(cx - dx * r * 0.1, cy - dy * r * 0.1, cx + dx * r * 0.9, cy + dy * r * 0.9, fill="#1f1f1f",
                           width=max(2, round(size / 9)), arrow="last",
                           arrowshape=(size * 0.3, size * 0.34, size * 0.14))
        canvas.create_text(cx - dx * r * 0.52, cy - dy * r * 0.52, text=label[0], fill="#555555", font=font)
    else:
        w = input_width(label, size, font)
        canvas.create_oval(x, y, x + size, y + size, fill="#4a4a4a", outline="")
        canvas.create_oval(x + w - size, y, x + w, y + size, fill="#4a4a4a", outline="")
        canvas.create_rectangle(x + r, y, x + w - r, y + size, fill="#4a4a4a", outline="")
        canvas.create_text(x + w / 2, cy, text=label, fill="#ffffff", font=font)


def draw_inputs(canvas, seq, font, head="", empty=""):
    """The inputs of a set on ``canvas``, left to right in rows: each step as icons with how long
    it was held under them, and between two steps an arrow with the pause under it. ``seq``:
    (what is held, start, end) in order, a pause as a step that holds nothing, end None for a
    step still held. Returns (the text item of the step still held, its start), or None."""
    canvas.delete("all")
    width = max(canvas.winfo_width(), 320)
    line = font.metrics("linespace")
    size, pad = round(line * 1.8), 14
    gap, arrow, row = size // 5, round(size * 1.7), size + line + 24
    x, y, live = pad, pad, None
    if head:
        canvas.create_text(pad, y, anchor="nw", text=head, font=font, fill="#555555")
        y += line + 12
    steps = list(seq)
    while steps and not steps[0][0]:                 # a set starts and ends with an input
        steps.pop(0)
    while steps and not steps[-1][0]:
        steps.pop()
    if not steps and empty:
        canvas.create_text(pad, y, anchor="nw", text=empty, font=font, fill="#8a8a8a", width=width - 2 * pad)
    items = []                                       # an arrow between two inputs, with or without a pause
    for n, step in enumerate(steps):
        if n and step[0] and steps[n - 1][0]:
            items.append(((), None, None))
        items.append(step)
    for key, start, end in items:
        said = "" if start is None else "0 ms" if end is None else f"{(end - start) * 1000:.0f} ms"
        icons = sum(input_width(k, size, font) for k in key) + gap * (len(key) - 1)
        w = (max(icons, font.measure("0000 ms" if end is None else said)) if key else
             max(arrow, font.measure(said) + gap) if said else arrow * 0.6)
        if x > pad and x + w > width - pad:
            x, y = pad, y + row
        if key:
            at = x + (w - icons) / 2
            for k in key:
                draw_input(canvas, k, at, y, size, font)
                at += input_width(k, size, font) + gap
            item = canvas.create_text(x + w / 2, y + size + 5, anchor="n", text=said, font=font, fill="#1f1f1f")
            if end is None:
                live = (item, start)
        else:
            canvas.create_line(x + 2, y + size / 2, x + w - 2, y + size / 2, fill="#8a8a8a", width=2, arrow="last")
            canvas.create_text(x + w / 2, y + size + 5, anchor="n", text=said, font=font, fill="#8a8a8a")
        x += w + gap
    canvas.configure(scrollregion=(0, 0, width, y + row))
    return live


def timing_window(root, folder=None, find=first_xinput, show=None):
    """The "Macro timing test" window. What the PC gets is captured in sets: the first is the
    baseline, the others are compared with it. Every step is a click: Record waits for the first
    input, a status line says when it records, Stop ends the set. The set is drawn as it comes in:
    each input as an icon with how long it is held, arrows with the pauses between. Compare lines
    every set up against the baseline (the first unless another is chosen), step by step: how long
    each input and pause lasts, when each input starts, the speed and what differs
    (macro_compare.compare_sets). The log and the report page go to ``folder``; ``show(path)``
    opens the page."""
    import queue
    import time
    import tkinter as tk
    import webbrowser
    from tkinter import font as tkfont
    from tkinter import messagebox, ttk
    import macro_compare
    pad = find()
    if pad is None:
        messagebox.showinfo("Macro timing test", "No controller found.\n\nConnect it by USB cable in Xbox (XInput) "
                            "mode and try again.", parent=root)
        return None
    folder = Path(folder or OUT_DIR / "macro_timing")
    show = show or (lambda path: webbrowser.open(Path(path).as_uri()))
    win = tk.Toplevel(root)
    win.withdraw()
    win.title("Macro timing test")
    win.transient(root)
    f = ttk.Frame(win, padding=12)
    f.pack(fill="both", expand=True)
    events = queue.Queue()                           # from the logging thread: Tk is touched only here
    state = {"rec": None, "log": None, "sets": [], "ref": 0, "seq": [], "live": None, "shown": None,
             "compared": False, "timer": None, "told": "", "gone": False}
    face = tkfont.nametofont("TkDefaultFont")
    bold = face.copy()
    bold.configure(weight="bold")
    unit = face.measure("0")                         # sizes follow the font, so the screen's scaling too

    steps = ttk.Frame(f)                             # where the test is: 1 baseline, 2 comparisons, 3 compare
    steps.pack(anchor="w")
    stage = []
    for n, title in enumerate(("1  Baseline", "2  Comparisons", "3  Compare")):
        if n:
            ttk.Label(steps, text="  ›  ", foreground="#8a8a8a").pack(side="left")
        stage.append(ttk.Label(steps, text=title))
        stage[-1].pack(side="left")
    status = ttk.Frame(f)
    status.pack(anchor="w", pady=(8, 2))
    dot = tk.Label(status, text="●", font=(face.actual("family"), face.actual("size") + 3))
    dot.pack(side="left")
    said = ttk.Label(status, font=bold)
    said.pack(side="left", padx=(6, 0))
    lines = ttk.Frame(f, height=2 * face.metrics("linespace") + 8)    # two lines, so nothing moves when it wraps
    lines.pack(fill="x")
    lines.pack_propagate(False)
    guide = ttk.Label(lines, justify="left", anchor="nw")
    guide.pack(fill="both", expand=True)
    ttk.Style(win).configure("Sets.Treeview", rowheight=face.metrics("linespace") + 6)
    tree = ttk.Treeview(f, columns=("set", "what", "length", "inputs", "result"), show="headings", height=5,
                        selectmode="browse", style="Sets.Treeview")
    for column, title, width, anchor in (("set", "Set", 5, "center"), ("what", "What", 14, "w"),
                                         ("length", "Length", 10, "e"), ("inputs", "Inputs", 9, "e"),
                                         ("result", "Against the baseline", 66, "w")):
        tree.heading(column, text=title, anchor=anchor)
        tree.column(column, width=width * unit, anchor=anchor, stretch=column == "result")
    tree.pack(fill="x", pady=(8, 4))
    tabs = ttk.Notebook(f)
    tabs.pack(fill="both", expand=True, pady=(4, 4))
    drawn = ttk.Frame(tabs)
    canvas = tk.Canvas(drawn, background="#ffffff", highlightthickness=0)
    down = ttk.Scrollbar(drawn, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=down.set)
    canvas.pack(side="left", fill="both", expand=True)
    down.pack(side="right", fill="y")
    written = ttk.Frame(tabs)
    text = tk.Text(written, width=104, height=16, wrap="none", font=("Consolas", 9), state="disabled")
    bar = ttk.Scrollbar(written, orient="vertical", command=text.yview)
    across = ttk.Scrollbar(written, orient="horizontal", command=text.xview)
    text.configure(yscrollcommand=bar.set, xscrollcommand=across.set)
    across.pack(side="bottom", fill="x")
    text.pack(side="left", fill="both", expand=True)
    bar.pack(side="right", fill="y")
    tabs.add(drawn, text="  Inputs  ")
    tabs.add(written, text="  Report  ")
    win.update_idletasks()
    guide.configure(wraplength=text.winfo_reqwidth())        # as wide as the list below it
    now = ttk.Label(f, font=("Consolas", 9))
    now.pack(anchor="w")
    row = ttk.Frame(f)
    row.pack(fill="x", pady=(8, 0))

    def write(report):
        text.configure(state="normal")
        text.delete("1.0", "end")
        text.insert("end", report + "\n")
        text.configure(state="disabled")

    def phase():
        rec = state["rec"]
        return "recording" if rec.open is not None else "armed" if rec.armed else "idle"

    def selected():
        return int(tree.selection()[0]) if tree.selection() else None

    def role(n):
        return "baseline" if n == state["ref"] else "comparison"

    def view():
        """Draw the set that is recorded, else the selected one, else the last."""
        if state["rec"] is None:
            return
        now_phase, sets = phase(), state["sets"]
        if now_phase != "idle":
            n = len(sets)
            head = f"Set {n + 1} ({'baseline' if not sets else 'comparison'})"
            seq, empty = state["seq"], "Waiting for your first input."
        elif sets:
            n = len(sets) - 1 if selected() is None else selected()
            head = (f"Set {n + 1} ({role(n)}): {sets[n]['inputs']} inputs in {sets[n]['length']:.2f} s"
                    + ("  (the controller was not connected for part of it)" if sets[n]["gone"] else ""))
            seq, empty = sets[n]["seq"], ""
            if state["told"] and selected() is None:
                head, seq, empty = "", [], state["told"]
        else:
            head, seq = "", []
            empty = state["told"] or ("Nothing recorded yet. A set is drawn here as it comes in: each input, how long "
                                      "it is held, and the pauses between.")
        state["live"] = draw_inputs(canvas, seq, face, head, empty)
        if now_phase != "idle":
            canvas.yview_moveto(1.0)

    def begin():
        """A new test: a new log, no sets."""
        if state["rec"] is not None:
            state["rec"].stop()
        folder.mkdir(parents=True, exist_ok=True)
        state.update(log=folder / f"take_{time.strftime('%Y%m%d_%H%M%S')}.jsonl", sets=[], ref=0, seq=[], shown=None,
                     compared=False)
        state["rec"] = macro_compare.Recorder(state["log"], note="Macro timing test", layout="sets",
                                              on_step=lambda t, key: events.put(("step", t, key)),
                                              on_state=lambda t, s: events.put(("state", s)))
        state["rec"].start(pad)
        write("Record a baseline and one set more, then click Compare: the report is here and in the browser.")
        tabs.select(drawn)
        fill()
        update()
        view()

    def fill(keep=False):
        """The list of sets again; ``keep`` the selection when the sets are the same ones."""
        was = selected() if keep else None
        tree.delete(*tree.get_children())
        for n, s in enumerate(state["sets"]):
            tree.insert("", "end", iid=str(n), values=(n + 1, role(n).capitalize(), f"{s['length']:.2f} s", s["inputs"],
                                                       "  " + s.get("result", "")))
        if was is not None:
            tree.selection_set(str(was))

    def update():
        """The steps, the status line, the guide and the buttons for where the test is."""
        now_phase, n = phase(), len(state["sets"]) + 1
        rec = state["rec"]
        what = "the baseline" if n == 1 else f"set {n} (a comparison)"
        if now_phase == "idle":
            dot.configure(fg="#9a9a9a")
            said.configure(text=f"Not recording. Next: {what}.")
        elif now_phase == "armed":
            dot.configure(fg="#d99a00")
            said.configure(text=f"Waiting: {what} starts with your first input.")
        else:
            dot.configure(fg="#c62828" if int(time.perf_counter() * 2) % 2 else "#e8a3a3")
            inputs = sum(1 for step in state["seq"] if step[0])
            said.configure(text=f"Recording {what}:  {rec.t - rec.open:.1f} s,  {inputs} inputs")
        shown = (now_phase, n, bool(tree.selection()), state["compared"])
        if shown != state["shown"]:
            state["shown"] = shown
            at = 2 if state["compared"] and now_phase == "idle" else 0 if n == 1 else 1
            for k, label in enumerate(stage):
                label.configure(font=bold if k == at else face, foreground="" if k == at else "#8a8a8a")
            do = ("do on the controller what the other sets will be compared with: press the inputs by hand, record a "
                  "macro on a back button, or play a macro. Long holds and pauses show the timing best." if n == 1 else
                  "play the macro once (or repeat the inputs) and wait until it has finished.")
            guide.configure(text={
                "idle": f"Click Record, then {do} "
                        + ("" if n == 1 else "Record as many sets as you like, then click Compare."),
                "armed": ("Nothing is recorded yet: it starts with the first input the PC gets. While the controller's "
                          "menu is open the PC gets inputs only with Macro pass-through; without it, play a macro."
                          if n == 1 else f"Nothing is recorded yet. Go ahead: {do} Then click Stop."),
                "recording": f"{do[0].upper() + do[1:]} Then click Stop.",
            }[now_phase])
            main.configure(text={"idle": "Record baseline" if n == 1 else f"Record set {n}", "armed": "Cancel",
                                 "recording": "Stop"}[now_phase])
            idle = now_phase == "idle"
            compare.configure(state="normal" if idle and n > 2 else "disabled")
            for button in (drop, refer):
                button.configure(state="normal" if idle and tree.selection() else "disabled")
            again.configure(state="normal" if idle and state["sets"] else "disabled")

    def stop_set():
        rec = state["rec"]
        s = rec.close_set("")
        seq = [(key, a, s["to"] if b is None else b) for key, a, b in state["seq"]]
        while seq and not seq[-1][0]:                # what comes after the last input is no pause
            seq.pop()
        while seq and not seq[0][0]:
            seq.pop(0)
        if not seq:                                  # a stick that moved a little: nothing to compare
            rec.note("drop", s["from"])
            state["told"] = "No input came in, so that set was not kept."
            return
        s.update(seq=seq, inputs=sum(1 for step in seq if step[0]), length=seq[-1][2] - seq[0][1], gone=state["gone"])
        state["sets"].append(s)
        fill()

    def step():
        """The one button: Record, then Cancel while it waits, then Stop."""
        now_phase = phase()
        state["told"] = ""
        if now_phase == "idle":
            state.update(seq=[], compared=False, gone=False)
            tree.selection_set(())
            tabs.select(drawn)
            state["rec"].arm()
        elif now_phase == "armed":
            state["rec"].arm(False)
        else:
            stop_set()
        update()
        view()

    def changed():
        for s in state["sets"]:
            s.pop("result", None)
        state["compared"] = False
        fill()
        update()
        view()

    def drop_set():
        n = selected()
        if n is None:
            return
        state["rec"].note("drop", state["sets"].pop(n)["from"])
        state["ref"] = 0 if n == state["ref"] else state["ref"] - (n < state["ref"])
        changed()

    def set_baseline():
        n = selected()
        if n is None:
            return
        state["rec"].note("reference", state["sets"][n]["from"])
        state["ref"] = n
        changed()

    def finish():
        report, lines = macro_compare.compare_sets(state["log"])
        page = state["log"].with_suffix(".html")
        page.write_text(macro_compare.sets_page("Macro timing test", report, lines), encoding="utf-8")
        write("\n".join(lines) + f"\n\nSaved: {page}")
        tabs.select(written)
        state["compared"] = True
        if report["baseline"]:                       # the part of it the other sets play
            state["sets"][state["ref"]]["result"] = (f"compared: {report['baseline']['inputs']} inputs in "
                                                     f"{report['baseline']['seconds']:.2f} s")
        for entry in report["sets"]:
            numbers = entry["numbers"]
            state["sets"][entry["n"] - 1]["result"] = (
                "nothing alike" if numbers is None else
                f"{'the same inputs' if numbers['same'] else 'OTHER inputs'}, {numbers['scale']:.0%} of the length, "
                f"a step starts up to {abs(numbers['delay_ms']):.0f} ms {'later' if numbers['delay_ms'] > 0 else 'earlier'}")
        fill(keep=True)
        update()
        if report["tracks"]:
            show(page)

    def poll():
        rec = state["rec"]
        if rec is None:
            return
        fresh = False
        try:
            while True:
                event = events.get_nowait()
                if event[0] == "step" and rec.open is not None and event[1] >= rec.open - 1e-5:
                    seq = state["seq"]
                    if seq:
                        seq[-1] = (seq[-1][0], seq[-1][1], event[1])
                    seq.append((event[2], event[1], None))
                    fresh = True
                elif event[0] == "state":
                    now.configure(text=macro_compare.now_line(event[1]).strip())
                    if rec.open is not None and event[1].get("lost"):
                        state["gone"] = True
        except queue.Empty:
            pass
        if fresh:
            view()
        elif state["live"] and rec.open is not None:  # the step still held counts up
            canvas.itemconfigure(state["live"][0], text=f"{max(rec.t - state['live'][1], 0.0) * 1000:.0f} ms")
        update()
        state["timer"] = win.after(50, poll)

    def close():
        if state["rec"] is not None:
            state["rec"].stop()
            state["rec"] = None
        if state["timer"]:
            win.after_cancel(state["timer"])
        win.destroy()
    main = ttk.Button(row, command=step, width=16)
    main.pack(side="left")
    compare = ttk.Button(row, text="Compare", command=finish, width=12)
    compare.pack(side="left", padx=(6, 0))
    drop = ttk.Button(row, text="Delete set", command=drop_set, width=12)
    drop.pack(side="left", padx=(18, 0))
    refer = ttk.Button(row, text="Use as baseline", command=set_baseline, width=16)
    refer.pack(side="left", padx=(6, 0))
    again = ttk.Button(row, text="New test", command=lambda: begin(), width=10)
    again.pack(side="left", padx=(6, 0))
    ttk.Button(row, text="Close", command=close, width=10).pack(side="right")

    def picked(_event):
        update()
        if phase() == "idle" and tree.selection():
            view()
    tree.bind("<<TreeviewSelect>>", picked)
    canvas.bind("<Configure>", lambda e: view())
    win.protocol("WM_DELETE_WINDOW", close)
    win.bind("<Escape>", lambda e: close())
    begin()
    poll()
    win.update_idletasks()
    center_on(root, win, win.winfo_reqwidth(), win.winfo_reqheight())
    win.deiconify()
    win.lift()
    return win


def hide_close_button(win):
    """Windows: take the close button off the title bar of ``win``."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = int(win.wm_frame(), 16)
        style = user32.GetWindowLongW(hwnd, -16)                        # GWL_STYLE
        if style & 0x00080000:                                          # WS_SYSMENU
            user32.SetWindowLongW(hwnd, -16, style & ~0x00080000)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0027)            # FRAMECHANGED, keep place and size
    except Exception:
        pass


def run_gui():
    import tkinter as tk
    from tkinter import font as tkfont
    from tkinter import colorchooser, filedialog, messagebox, ttk

    try:                                   # sharp text on scaled screens (the .exe has no manifest for it)
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        # own taskbar entry and icon instead of Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("eried.ManbaOneV2.modder")
    except Exception:
        pass
    if FROZEN:
        try:
            make_folder(OUT_DIR, "build")  # so the file dialogs open in it
        except OSError:
            pass
    root = tk.Tk()
    try:
        root.iconbitmap(default=str(DATA_DIR / "manba_modder.ico"))
    except Exception:
        pass
    root.title(f"Manba One V2 Tool v{VERSION}" + (f" ({BUILD})" if BUILD else ""))
    tall = min(1260, root.winfo_screenheight() - 60)
    root.geometry(f"900x{tall}")
    root.minsize(860, min(1160, tall))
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
    screen_link = tk.Label(warn, text="Screen research", bg=bar_bg, fg="#003f9e", cursor="hand2",
                           font=("Segoe UI", 9, "underline"))
    screen_link.pack(side="right", padx=(0, 14))
    screen_link.bind("<Button-1>", lambda e: webbrowser.open(SCREEN_README))
    src = tk.StringVar(value=str(STOCK_UPDATER))
    out_dir = tk.StringVar(value=str(OUT_DIR))

    # bottom first, so it keeps its space when the window is small
    bottom = ttk.Frame(root, padding=8)
    bottom.pack(side="bottom", fill="x")

    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=8, pady=(8, 0))
    notebook.enable_traversal()            # Ctrl+Tab
    canvases = []
    preview = {}                           # "hide" and "show" for the Light Show preview window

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
        if name == "Macros" and not SHOW_MACROS:
            notebook.hide(outer)
        elif name in TAB_KEYS:                 # Alt + a letter of the name opens the tab
            k = TAB_KEYS[name]
            alt_cues(root).append((lambda u, tab=outer: notebook.tab(tab, underline=u), k))
            for key in {name[k].lower(), name[k].upper()}:
                root.bind(f"<Alt-KeyPress-{key}>", lambda e, tab=outer: (notebook.select(tab), "break")[1],
                          add="+")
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
        if mod.hidden or mod.group in ("Light Show", "Macros"):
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
        if mod.danger:
            box = tk.Frame(item, bg="#fde3e3", padx=8, pady=5)
            box.pack(anchor="w", padx=(22, 0), pady=(2, 0))
            tk.Label(box, text=mod.help, bg="#fde3e3", fg="#a40000", font=("Segoe UI", 9, "bold"),
                     wraplength=wrap - 40, justify="left").pack(anchor="w")
            more = tk.Label(box, text=danger_link(mod), bg="#fde3e3", fg="#003f9e", cursor="hand2",
                            font=("Segoe UI", 9, "underline"))
            more.pack(anchor="w")
            more.bind("<Button-1>", lambda e, url=mod.danger: webbrowser.open(url))
        elif mod.help:
            ttk.Label(item, text=mod.help, foreground="#555", wraplength=wrap, justify="left").pack(
                anchor="w", padx=(22, 0))
        w["mark"] = mark
        widgets[mod.key] = w

    item = ttk.Frame(group_frames["Buttons"])        # not an option: a test of the macro options above
    item.grid(row=len(group_items["Buttons"]), column=0, sticky="ew", pady=(10, 4))
    ttk.Button(item, text="Macro timing test...", command=lambda: timing_window(root)).pack(anchor="w")
    ttk.Label(item, text=TIMING_HELP, foreground="#555", wraplength=wrap, justify="left").pack(
        anchor="w", padx=(22, 0), pady=(2, 0))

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
        even = tk.BooleanVar(value=False)       # all ten LEDs at full (stock: all but two at 20%)
        even_row = ttk.Frame(head)
        even_row.grid(row=1, column=0, sticky="w", pady=(4, 0))
        even_chk = ttk.Checkbutton(even_row, text=mods.BY_KEY["led_even"].title, variable=even, command=refresh)
        even_chk.pack(side="left")
        ttk.Label(even_row, text="Stock dims all but the two LEDs by the shoulders to 20%.",
                  foreground="#888").pack(side="left", padx=(8, 0))
        widgets["led_even"] = dict(get=even.get, set=lambda v: even.set(bool(v)), mark=even_chk)

        # strips of small animated tiles, scrolled sideways (mouse wheel over a strip scrolls it)
        tiles = []           # [canvas, dots, anim, colors shown, strip canvas, x in the strip] to animate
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

        tile_font = tkfont.Font(root=root, family="Segoe UI", size=7)
        tile_w = max(68, round(68 * root.winfo_fpixels("1i") / 96))
        tile_h = 50 + 2 * tile_font.metrics("linespace") + 6

        def strip(master):
            outer = ttk.Frame(master)
            cv = tk.Canvas(outer, height=tile_h + 2, highlightthickness=0, bg=ttk.Style().lookup("TFrame", "background"))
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
            cell = ttk.Frame(inner, width=tile_w, height=tile_h)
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
            ttk.Label(cell, text=name, font=tile_font, wraplength=tile_w - 4, justify="center",
                      anchor="n").pack(fill="x")
            for w in (c, cell):
                w.bind("<Button-1>", lambda e: on_click(name))
            entry = [c, dots, anim_, ["#000000"] * 10, inner.master, column * (tile_w + 4)]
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
        theme_body = ttk.Frame(parent)
        theme_open = [False]

        def toggle_themes(e=None):
            if e is not None:
                theme_open[0] = not theme_open[0]
            theme_toggle.configure(text=("▾" if theme_open[0] else "▸")
                                   + " Themes")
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

        theme_base = [None]                 # the four light modes as the last theme or load left them

        def light_state():
            return json.dumps([(custom[s].get(), anims[mods.ANIM_OF[s]]) for s in slots], sort_keys=True)

        def load_theme(name):
            edited_by_hand = theme_base[0] is not None and light_state() != theme_base[0]
            if edited_by_hand and not messagebox.askyesno(
                    "Load theme", f"Replace your changes to the light modes with “{name}”?", parent=root):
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
            theme_base[0] = light_state()

        stock_tile = {"frames": [list(mods.STOCK_PATTERN)], "ms": 200, "fade": False, "menu_color": False,
                      "react": "none"}
        add_tile(theme_inner, 0, "Stock", stock_tile, load_theme)
        for k, name in enumerate(fx.THEMES):
            add_tile(theme_inner, k + 1, name, fx.THEMES[name][1]()[0], load_theme)

        # ---- menu colors: what each color of the controller menu shows as (all light modes)
        menu_map = {}                       # menu color name -> "#rrggbb"
        menu_head = ttk.Frame(parent)
        menu_head.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        menu_toggle = ttk.Label(menu_head, font=bold, cursor="hand2")
        menu_toggle.pack(side="left")
        menu_body = ttk.Frame(parent)
        menu_open = [False]

        def toggle_menu(e=None):
            if e is not None:
                menu_open[0] = not menu_open[0]
            menu_toggle.configure(text=("▾" if menu_open[0] else "▸") + " Menu colors")
            if menu_open[0]:
                menu_body.grid(row=4, column=0, sticky="ew", pady=(4, 0))
            else:
                menu_body.grid_forget()
        menu_toggle.bind("<Button-1>", toggle_menu)
        toggle_menu()
        ttk.Label(menu_body, text="What each color picked in the controller menu shows as on the LEDs (the "
                  "screen keeps its own). Click a color to change it; right-click puts it back.",
                  foreground="#555", wraplength=wrap, justify="left").pack(anchor="w")
        menu_swatches = ttk.Frame(menu_body)
        menu_swatches.pack(anchor="w", pady=(4, 0))
        menu_cells = {}
        tint_hooks = []                     # the preview's swatches follow these colors
        for k, name_ in enumerate(mods.MENU_COLORS):
            cell = ttk.Frame(menu_swatches)
            cell.grid(row=0, column=k, padx=(0, 6))
            b = tk.Button(cell, width=6, height=2, relief="flat", bd=0, cursor="hand2", highlightthickness=1,
                          highlightbackground="#999", command=lambda n=name_: pick_menu(n))
            b.pack()
            b.bind("<Button-3>", lambda e, n=name_: set_menu(n, None))
            lab = ttk.Label(cell, font=("Segoe UI", 8))
            lab.pack()
            menu_cells[name_] = (b, lab)
        menu_note = ttk.Label(menu_body, foreground="#888", wraplength=wrap, justify="left")
        menu_note.pack(anchor="w", pady=(4, 0))

        def show_menu():
            for name_, (b, lab) in menu_cells.items():
                c = menu_map.get(name_, MENU_SHOWN[name_])
                b.configure(bg=c, activebackground=c)
                lab.configure(text=name_.capitalize() + (" *" if name_ in menu_map else ""),
                              foreground="#0050c0" if name_ in menu_map else "")
            menu_note.configure(text="Always on and Breathing with a color use them even when not customized "
                                "(Breathing then takes 2 s per breath), and so do animations that use the menu "
                                "color." if menu_map else "")
            for hook in tint_hooks:
                hook()

        def pick_menu(name_):
            c = colorchooser.askcolor(menu_map.get(name_, MENU_SHOWN[name_]),
                                      title=f"Menu color {name_} shows as", parent=root)[1]
            if c:
                set_menu(name_, c)

        def set_menu(name_, c):
            if c is None:
                menu_map.pop(name_, None)
            else:
                menu_map[name_] = c.lower()
            show_menu()
            show()

        def load_menu(v):
            menu_map.clear()
            menu_map.update(v or {})
            show_menu()
        widgets["menu_colors"] = dict(get=lambda: dict(menu_map), set=load_menu, mark=menu_toggle)
        show_menu()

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

        def animate_tiles():
            """Only the tiles in view (a strip shows a few of its tiles), and only the dots that changed."""
            if notebook.index("current") != mods.GROUPS.index("Light Show") or root.state() == "iconic":
                root.after(250, animate_tiles)
                return
            t = int(time.monotonic() * 1000)
            sim = simulated_inputs(t)
            seen = {}                               # strip canvas -> the part of it in view, or None
            for entry in tiles:
                c, dots, a, shown, cv, x = entry
                if cv not in seen:
                    left = cv.canvasx(0) if cv.winfo_exists() and cv.winfo_viewable() else None
                    seen[cv] = None if left is None else (left - tile_w, left + cv.winfo_width())
                if seen[cv] is None or not seen[cv][0] < x < seen[cv][1]:
                    continue
                colors = led_colors(a, t, **sim)
                if colors != shown:
                    for d, col, old in zip(dots, colors, shown):
                        if col != old:
                            c.itemconfigure(d, fill=col)
                    entry[3] = colors
            root.after(66, animate_tiles)
        root.after(400, animate_tiles)


        tabs = ttk.Notebook(parent)
        tabs.grid(row=5, column=0, sticky="ew", pady=(10, 0))
        pages = {}
        checks = {}
        stock_rows = {}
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
            stock_rows[slot] = stock_row = ttk.Frame(top)       # shown only while the stock effect runs
            ttk.Label(stock_row, text=stock_info[slot], foreground="#555").pack(side="left", padx=(16, 0))
            if slot == "led_breathe_multi":
                ttk.Label(stock_row, text="Rainbow speed:", foreground="#555").pack(side="left", padx=(16, 4))
                speed_box = ttk.Combobox(stock_row, values=mods.BY_KEY["rainbow_speed"].labels, width=14,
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
                if custom[sl].get():
                    stock_rows[sl].pack_forget()
                else:
                    stock_rows[sl].pack(side="left")
            pages[s].columnconfigure(0, weight=1)
            if custom[s].get():
                fx_box.grid(in_=pages[s], row=1, column=0, sticky="ew", pady=(10, 0))
                fx_box.lift()
                editor.grid(in_=pages[s], row=2, column=0, sticky="nw", pady=(12, 0))
                editor.lift()
            else:
                fx_box.grid_forget()
                editor.grid_forget()
            show()
            show_params()
        tabs.bind("<<NotebookTabChanged>>", place_editor)

        def edited():
            show()

        def show():
            a = anim()
            cur[0] = min(cur[0], len(a["frames"]) - 1)
            for i, c in enumerate(a["frames"][cur[0]]):
                draw_cell(i, c, a["menu_color"])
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
            show_react()
            show_fill_tiles()
            if ready:
                s = dict(mods.stock_settings(), **get_values())
                used, room = mods.led_used(s), mods.led_space() - mods.macro_used(s)
                fits = mods.led_fits(s)
                space.configure(text=f"Space used: {used} of {room} bytes" + ("" if fits else ", doesn't fit"),
                                foreground="#888" if fits else "#c00")
            refresh()

        def edit_frame(colors):
            frames()[cur[0]] = list(colors)
            edited()

        def set_animation(new, ms=None, fade=None):
            a = anim()
            a["frames"] = new[:mods.MAX_FRAMES]
            if ms:
                a["ms"] = ms
            if fade is not None:
                a["fade"] = fade
            cur[0] = 0
            edited()

        def ask(initial, title_):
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
        colors_row = ttk.Frame(editor)
        colors_row.grid(row=1, column=0, sticky="w", pady=(10, 0))
        swatches = [None] * 10             # canvases: the LED as it lights; with the menu color, its
        px = root.winfo_fpixels("1i") / 96  # brightness in grey and the frame's own color in a circle
        cell_w, cell_h = round(38 * px), round(36 * px)

        def draw_cell(i, c, menu):
            cv = swatches[i]
            cv.delete("all")
            v = max(int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))
            cv.configure(bg=f"#{v:02x}{v:02x}{v:02x}" if menu else c)
            if menu:
                r = round(7 * px)
                x, y = cell_w - r - round(4 * px), cell_h - r - round(4 * px)
                ring = "#ffffff" if v < 128 else "#202020"
                cv.create_oval(x - r, y - r, x + r, y + r, fill=c, outline=ring, width=max(1, round(1.5 * px)))
                cv.create_text(round(5 * px), round(4 * px), text=f"{round(v * 100 / 255)}%", anchor="nw",
                               fill=ring, font=("Segoe UI", 7))

        def brighter_step(c):
            """The next brightness of c, keeping its color: 100, 75, 50, 25, 0 %, then 100 % again."""
            rgb = [int(c[k:k + 2], 16) for k in (1, 3, 5)]
            v = max(rgb)
            levels = [255, 191, 128, 64, 0]
            nxt = next((l for l in levels if l < v - 2), 255) if v else 255
            if not v:
                return "#ffffff"
            return "#%02x%02x%02x" % tuple(round(x * nxt / v) for x in rgb)
        for g, (label, order) in enumerate((("Left grip, top to bottom", range(5, 10)),
                                            ("Right grip, bottom to top", range(0, 5)))):
            grip = ttk.Frame(colors_row)
            grip.pack(side="left", padx=(0 if g == 0 else 24, 0))
            head_ = ttk.Frame(grip)
            head_.pack(fill="x")
            ttk.Label(head_, text=label, foreground="#555").pack(side="left")
            side = "left" if g == 0 else "right"
            for icon, tip, action in (("▲", "Move this grip's lights up one LED (all frames)", "up"),
                                      ("▼", "Move this grip's lights down one LED (all frames)", "down"),
                                      ("◀", "This grip one frame earlier than the other", "earlier"),
                                      ("▶", "This grip one frame later than the other", "later"),
                                      ("⇅", "Flip this grip top to bottom (all frames)", "flip"),
                                      ("⧉", "Copy this grip to the other one (all frames)", "copy")):
                tb = ttk.Button(head_, text=icon, width=2, style="Toolbutton",
                                command=lambda side=side, action=action: grip_tool(side, action))
                tb.pack(side="right")
                tooltip(tb, tip)
            cells = ttk.Frame(grip)
            cells.pack(anchor="w")
            for i in order:
                cell = ttk.Frame(cells)
                cell.pack(side="left", padx=(0, 3))

                def pick(e=None, i=i, color=False):
                    f = list(frames()[cur[0]])
                    if anim()["menu_color"] and not color:      # click: next brightness
                        f[i] = brighter_step(f[i])
                        edit_frame(f)
                        return
                    chosen = colorchooser.askcolor(f[i], title=f"LED {i + 1}", parent=root)[1]
                    if chosen:
                        f[i] = chosen
                        edit_frame(f)
                b = tk.Canvas(cell, width=cell_w, height=cell_h, highlightthickness=1, highlightbackground="#999",
                              cursor="hand2", bd=0)
                b.bind("<Button-1>", pick)
                b.bind("<Button-3>", lambda e, i=i: pick(i=i, color=True))
                b.pack()
                ttk.Label(cell, text=str(i + 1), foreground="#999").pack()
                swatches[i] = b

        def grip_tool(side, action):
            """Change one grip in every frame. By height, bottom first: right LEDs 0-4, left 9-5."""
            leds = {"right": [0, 1, 2, 3, 4], "left": [9, 8, 7, 6, 5]}
            mine, other = leds[side], leds["left" if side == "right" else "right"]
            fs = [list(f) for f in frames()]
            n = len(fs)
            old = [[f[i] for i in mine] for f in fs]
            for k, f in enumerate(fs):
                col = old[k]
                if action == "up":
                    col = col[-1:] + col[:-1]
                elif action == "down":
                    col = col[1:] + col[:1]
                elif action == "flip":
                    col = col[::-1]
                elif action == "earlier":
                    col = old[(k + 1) % n]
                elif action == "later":
                    col = old[(k - 1) % n]
                for i, c in zip(other if action == "copy" else mine, col):
                    f[i] = c
            anim()["frames"] = fs
            edited()

        # tools: LEDs 0-4 are the right grip (bottom to top), 5-9 the left grip (top to bottom)
        def two(t1, t2, c1, c2):
            a = ask(c1, t1)
            b = a and ask(c2, t2)
            return (a, b) if a and b else None

        # frame tools: tools that work on this frame (their tiles preview the result)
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

        def brightness(k):
            edit_frame([fx.dim(c, k) for c in frames()[cur[0]]])

        rainbow = [fx.hue(i / 10) for i in range(10)]
        random_frame = [fx.hue(random.random()) for _ in range(10)]
        fill_tools = [   # name, what it does, a picture of the result from this frame
            ("Rainbow", lambda: edit_frame(rainbow), lambda f: rainbow),
            ("Gradient...", gradient, lambda f: [fx.blend("#ff0040", "#0080ff", i / 9) for i in range(10)]),
            ("One color...", one_color, lambda f: ["#ff8000"] * 10),
            ("Grip colors...", grip_colors, lambda f: fx.grips("#ff0040", "#0080ff")[0][0]),
            ("Bottom to top...", height_gradient, lambda f: fx.height_gradient("#ff2000", "#ffd000")[0][0]),
            ("Mirror grips", mirror, lambda f: f[:5] + f[:5][::-1]),
            ("Shift one", shift, lambda f: f[-1:] + f[:-1]),
            ("Random", lambda: edit_frame([fx.hue(random.random()) for _ in range(10)]), lambda f: random_frame),
            ("Brighter", lambda: brightness(1.4), lambda f: [fx.dim(c, 1.4) for c in f]),
            ("Darker", lambda: brightness(0.6), lambda f: [fx.dim(c, 0.6) for c in f]),
            ("Off", lambda: edit_frame([fx.OFF] * 10), lambda f: [fx.OFF] * 10)]
        ttk.Label(editor, text="Frame tools", foreground="#555").grid(row=2, column=0, sticky="w", pady=(12, 3))
        fill_strip, fill_inner = strip(editor)
        fill_strip.grid(row=3, column=0, sticky="ew")
        fill_tiles = []
        for k, (name, command, _) in enumerate(fill_tools):
            fill_tiles.append(add_tile(fill_inner, k, name, {"frames": [[fx.OFF] * 10], "ms": 200, "fade": False,
                                                            "menu_color": False, "react": "none"},
                                       lambda n_, command=command: command()))

        def show_fill_tiles():
            f = list(frames()[cur[0]])
            for entry, (_, _, picture) in zip(fill_tiles, fill_tools):
                entry[2] = {"frames": [picture(f)], "ms": 200, "fade": False, "menu_color": False, "react": "none"}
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
            anim()[key] = var.get()             # with the menu color the frames keep their colors: the
            edited()                            # controller only takes each LED's brightness
        fade_var = tk.BooleanVar()
        ttk.Checkbutton(opts, text="Smooth fade between frames", variable=fade_var,
                        command=lambda: toggle("fade", fade_var)).grid(row=1, column=0, columnspan=3,
                                                                       sticky="w", pady=(6, 0))
        menu_var = tk.BooleanVar()
        menu_row = ttk.Frame(opts)
        menu_row.grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(menu_row, text="Follow the menu color", variable=menu_var,
                        command=lambda: toggle("menu_color", menu_var)).pack(anchor="w")
        ttk.Label(menu_row, text="The LEDs take the color picked in the controller menu and the frames set only "
                  "how bright. Click an LED for its next brightness; right-click changes its own color.",
                  foreground="#888", wraplength=wrap - 40, justify="left").pack(anchor="w", padx=(20, 0))
        react_row = ttk.Frame(opts)
        react_row.grid(row=3, column=0, columnspan=3, sticky="w", pady=(8, 0))
        ttk.Label(react_row, text="React to").pack(side="left")
        button_names = {"buttons": "Any button", "button_a": "A", "button_b": "B", "button_x": "X",
                        "button_y": "Y", "button_lb": "LB", "button_rb": "RB", "button_back": "Back",
                        "button_start": "Start", "button_ls": "LS click", "button_rs": "RS click",
                        "button_dpad": "D-pad", "button_home": "Home", "button_capture": "Capture",
                        "button_paddles": "Back buttons M1-M4"}
        react_names = {"none": "Nothing", "triggers": "Triggers: LT and RT fill their grip from the bottom",
                       "triggers_glow": "Triggers: each grip follows its trigger",
                       "sticks": "Sticks: each grip follows its stick",
                       "buttons_sides": "Buttons: each grip the buttons on its side",
                       "battery": "Battery: both grips fill to the charge level",
                       "turbo": "Turbo", "macro": "Macro playing",
                       "macro_progress": "Macro progress: both grips fill as the macro plays",
                       "charging": "Charging: both grips fill to the charge level (off on battery)",
                       "charging_glow": "Charging: both grips glow with the charge level (off on battery)",
                       **{k: v if k == "buttons" else f"Button: {v}" for k, v in button_names.items()}}
        react_box = ttk.Combobox(react_row, values=[react_names[k] for k in mods.REACT], width=44,
                                 state="readonly", height=24)
        react_box.pack(side="left", padx=8)
        # the right grip can follow another button
        right_row = ttk.Frame(opts)
        ttk.Label(right_row, text="Right grip").pack(side="left")
        right_keys = list(mods.BUTTON_MASK)
        right_box = ttk.Combobox(right_row, values=["Same button"] + [button_names[k] for k in right_keys],
                                 width=22, state="readonly", height=16)
        right_box.pack(side="left", padx=8)
        ttk.Label(right_row, text="The left grip follows the button above.", foreground="#888").pack(side="left")
        # how bright a grip is when the reaction is off and when it is fully on
        level_row = ttk.Frame(opts)
        level_words = {"triggers": ("Released", "Pulled"), "triggers_glow": ("Released", "Pulled"),
                       "sticks": ("Centered", "Pushed"), "battery": ("Empty", "Full"),
                       "turbo": ("Off", "On"), "macro": ("Not playing", "Playing"),
                       "macro_progress": ("Start", "End"), "charging": ("On battery", "Full"),
                       "charging_glow": ("On battery", "Full")}
        level_vars, level_labels, level_values = {}, {}, {}
        for col, key in enumerate(("low", "high")):
            level_labels[key] = ttk.Label(level_row, width=11)
            level_labels[key].grid(row=0, column=col * 3, sticky="w")
            level_vars[key] = tk.IntVar()
            ttk.Scale(level_row, from_=0, to=255, length=140, variable=level_vars[key],
                      command=lambda v, key=key: level_moved(key)).grid(row=0, column=col * 3 + 1, padx=4)
            level_values[key] = ttk.Label(level_row, width=5)
            level_values[key].grid(row=0, column=col * 3 + 2, sticky="w", padx=(0, 12))
        ttk.Button(level_row, text="Swap", width=6, command=lambda: swap_levels()).grid(row=0, column=6)
        ttk.Label(level_row, text="How bright each grip is. Swap them to go darker when it happens.",
                  foreground="#888").grid(row=1, column=0, columnspan=7, sticky="w")
        react_quiet = [False]

        def show_react():
            a = anim()
            react_quiet[0] = True
            if a["react"] in mods.BUTTON_MASK:
                right_row.grid(row=4, column=0, columnspan=3, sticky="w", pady=(6, 0))
                right = a.get("react_right", a["react"])
                right_box.current(0 if right == a["react"] else right_keys.index(right) + 1)
            else:
                right_row.grid_forget()
            if a["react"] == "none":
                level_row.grid_forget()
            else:
                level_row.grid(row=5, column=0, columnspan=3, sticky="w", pady=(6, 0))
                words = level_words.get(a["react"], ("Released", "Held"))
                for key, value, word in zip(("low", "high"), mods.react_range(a), words):
                    level_vars[key].set(value)
                    level_labels[key].configure(text=word)
                    level_values[key].configure(text=f"{round(value * 100 / 255)}%")
            react_quiet[0] = False

        def level_moved(key):
            if react_quiet[0]:
                return
            v = int(level_vars[key].get())
            anim()[key] = v
            level_values[key].configure(text=f"{round(v * 100 / 255)}%")
            refresh()

        def swap_levels():
            a = anim()
            a["low"], a["high"] = mods.react_range(a)[::-1]
            edited()

        def react_changed(e):
            a = anim()
            a["react"] = mods.REACT[react_box.current()]
            for k in ("low", "high", "react_right"):
                a.pop(k, None)
            edited()
        react_box.bind("<<ComboboxSelected>>", react_changed)

        def right_changed(e):
            a = anim()
            k = right_box.current()
            if k == 0 or right_keys[k - 1] == a["react"]:
                a.pop("react_right", None)
            else:
                a["react_right"] = right_keys[k - 1]
            edited()
        right_box.bind("<<ComboboxSelected>>", right_changed)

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
        views = {}                           # by size (1 compact, 2 normal), made when first shown
        compact = tk.BooleanVar(value=False)
        view = tk.StringVar(value="Front")
        body = ttk.Frame(pw, padding=8)
        body.pack()
        pv_title = ttk.Label(body, font=bold)
        pv_title.pack(anchor="w")
        pv = tk.Label(body, bd=0, bg="#16181d")
        pv.pack(anchor="w", pady=(4, 0))
        row_ = ttk.Frame(body)
        row_.pack(anchor="w", pady=(6, 0))
        for name in ("&Front", "C&lose-up"):
            mnemonic(pw, ttk.Radiobutton(row_, value=name.replace("&", ""), variable=view), name).pack(
                side="left", padx=(0, 8))
        playing = tk.BooleanVar(value=True)
        mnemonic(pw, ttk.Checkbutton(row_, variable=playing), "&Play").pack(side="left", padx=(8, 0))
        tint_name = ["orange"]

        def tint():                          # the preview's menu color, as menu colors change it
            return menu_map.get(tint_name[0], MENU_SHOWN[tint_name[0]])
        inputs_open = tk.BooleanVar(value=False)
        auto_inputs = tk.BooleanVar(value=True)  # the inputs move by themselves until one is set by hand
        inputs_toggle = ttk.Label(row_, foreground="#555", cursor="hand2")      # More: the last in the row
        inputs_toggle.pack(side="left", padx=(12, 0))
        more = ttk.Frame(body)                   # what More opens: options, then the inputs
        more_top = ttk.Frame(more)
        more_top.pack(anchor="w", pady=(0, 6))
        mnemonic(pw, ttk.Checkbutton(more_top, variable=compact), "&Compact").pack(side="left")
        ttk.Checkbutton(more_top, text="Animate inputs", variable=auto_inputs).pack(side="left", padx=(12, 0))
        reset_link = ttk.Label(more_top, text="Reset", foreground="#0050c0", cursor="hand2",
                               font=("Segoe UI", 9, "underline"))
        inputs = ttk.Frame(more)
        inputs.pack(anchor="w")
        tint_row = ttk.Frame(inputs)
        tint_row.grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 6))
        ttk.Label(tint_row, text="Menu color", foreground="#555").pack(side="left", padx=(0, 6))
        tr = round(9 * px)                       # circles as in the controller menu; the picked one is
        step = 2 * tr + round(10 * px)           # ringed and ticked
        tint_cv = tk.Canvas(tint_row, width=step * 7, height=2 * tr + round(10 * px), highlightthickness=0,
                            bg=ttk.Style().lookup("TFrame", "background"))
        tint_cv.pack(side="left")
        tint_drawn = [None]

        def tint_used():
            s_ = slot()
            return s_ in mods.STOCK_LIKE and (not custom[s_].get() or anim()["menu_color"])

        def show_tints(force=True):
            used = tint_used()
            key = (used, slot(), tint_name[0], tuple(sorted(menu_map.items())))
            if key == tint_drawn[0] and not force:
                return
            tint_drawn[0] = key
            tint_cv.delete("all")
            back = ttk.Style().lookup("TFrame", "background") or "#f0f0f0"
            cy = tr + round(5 * px)
            for k, name_ in enumerate(mods.MENU_COLORS):
                c = menu_map.get(name_, MENU_SHOWN[name_])
                if not used:
                    c = fx.blend(c, "#d8d8d8", 0.75)
                cx = step * k + step // 2
                picked = used and name_ == tint_name[0]
                r = tr
                if picked:
                    tint_cv.create_oval(cx - r - 3, cy - r - 3, cx + r + 3, cy + r + 3, outline="#1a1a1a",
                                        width=max(2, round(2 * px)))
                tint_cv.create_oval(cx - r, cy - r, cx + r, cy + r, fill=c, outline="#ffffff" if picked else "#999")
                if picked:
                    rgb = [int(c[j:j + 2], 16) for j in (1, 3, 5)]
                    ink = "#000000" if 0.3 * rgb[0] + 0.6 * rgb[1] + 0.1 * rgb[2] > 140 else "#ffffff"
                    tint_cv.create_line(cx - r * 0.45, cy, cx - r * 0.1, cy + r * 0.4, cx + r * 0.5, cy - r * 0.4,
                                        fill=ink, width=max(2, round(2 * px)))
            tint_cv.configure(cursor="hand2" if used else "")

        def pick_tint(e):
            if tint_used():
                tint_name[0] = list(mods.MENU_COLORS)[max(0, min(6, e.x // step))]
                show_tints()
        tint_cv.bind("<Button-1>", pick_tint)
        tooltip(tint_cv, lambda: "" if tint_used() else "Multicolor mode: no menu color"
                if slot() not in mods.STOCK_LIKE else "This animation has its own colors")
        tint_hooks.append(show_tints)

        def fit_screen():          # keep the bigger window on the screen
            pw.update_idletasks()
            left, _, edge, _ = monitor_area(pw)
            right = edge - pw.winfo_width() - 8
            if pw.winfo_x() > right:
                pw.geometry(f"+{max(left, right)}+{pw.winfo_y()}")
        compact.trace_add("write", lambda *_: root.after(150, fit_screen))

        # inputs: animated while "Animate inputs" is on (the controls follow), else as set by hand;
        # setting one by hand turns the animation off. More only shows or hides the controls.
        sliders = (("lt", "LT", 0), ("rt", "RT", 0), ("ls", "Left stick", 0), ("rs", "Right stick", 0),
                   ("battery", "Battery", 60), ("macro", "Macro progress", 0))     # all in %
        level = {k: tk.IntVar(value=v) for k, _, v in sliders}
        scales = {}
        mirroring = [False]                      # True while the animation moves the controls

        def by_hand(*_):
            if not mirroring[0]:
                auto_inputs.set(False)

        def moved_input(v, key, shown):
            level[key].set(round(float(v)))
            shown.configure(text=f"{level[key].get()}%")
            by_hand()
        for r, (key, text, start) in enumerate(sliders):
            ttk.Label(inputs, text=text, foreground="#555").grid(row=r + 1, column=0, sticky="w")
            shown = ttk.Label(inputs, text=f"{start}%", width=5, foreground="#555")
            scale = ttk.Scale(inputs, from_=0, to=100, length=190,
                              command=lambda v, key=key, shown=shown: moved_input(v, key, shown))
            scales[key] = scale
            mirroring[0] = True
            scale.set(start)
            mirroring[0] = False
            scale.grid(row=r + 1, column=1, padx=6)
            shown.grid(row=r + 1, column=2, sticky="w")
        ttk.Label(inputs, text="Macro progress counts while Macro playing is on.", foreground="#888").grid(
            row=len(sliders) + 1, column=0, columnspan=3, sticky="w")
        # buttons: click to hold one, click again to let go (several at once is fine)
        held = {}
        pads = ttk.Frame(inputs)
        pads.grid(row=len(sliders) + 2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        for r, (side, keys) in enumerate((("Left", ("lb", "back", "ls", "dpad", "capture")),
                                          ("Right", ("a", "b", "x", "y", "rb", "start", "rs", "home")),
                                          ("Back", ("paddles",)))):
            ttk.Label(pads, text=side, foreground="#555", width=6).grid(row=r, column=0, sticky="w")
            for c, key in enumerate(keys):
                held[key] = tk.BooleanVar(value=False)
                ttk.Checkbutton(pads, text=button_names[f"button_{key}"].replace("Back buttons ", ""),
                                variable=held[key], style="Toolbutton", command=by_hand).grid(
                    row=r, column=c + 1, padx=1, pady=1)
        flag_vars = {4: tk.BooleanVar(value=False), 16: tk.BooleanVar(value=False)}
        flag_row = ttk.Frame(inputs)
        flag_row.grid(row=len(sliders) + 3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Checkbutton(flag_row, text="Turbo on", variable=flag_vars[4], command=by_hand).pack(side="left")
        ttk.Checkbutton(flag_row, text="Macro playing", variable=flag_vars[16], command=by_hand).pack(
            side="left", padx=(10, 0))
        charge_states = (("On battery", 0x0C), ("Charging", 2), ("Full", 4))
        charge_box = ttk.Combobox(flag_row, values=[n for n, _ in charge_states], width=11, state="readonly")
        charge_box.current(0)
        charge_box.pack(side="left", padx=(10, 0))
        charge_box.bind("<<ComboboxSelected>>", by_hand)

        def inputs_reset():                  # back to the start: animated, sliders, buttons and flags as new
            mirroring[0] = True
            for key, _, start in sliders:
                scales[key].set(start)
                level[key].set(start)
            for var in list(held.values()) + list(flag_vars.values()):
                var.set(False)
            charge_box.current(0)
            mirroring[0] = False
            auto_inputs.set(True)
        reset_link.bind("<Button-1>", lambda e: inputs_reset())

        def show_reset(*_):                  # only when the inputs were set by hand
            if auto_inputs.get():
                reset_link.pack_forget()
            elif not reset_link.winfo_ismapped():
                reset_link.pack(side="left", padx=(10, 0))
        auto_inputs.trace_add("write", show_reset)

        def held_bytes():
            out = [0, 0, 0, 0]
            for key, var in held.items():
                if var.get():
                    out = [x | m for x, m in zip(out, mods.BUTTON_MASK[f"button_{key}"])]
            return tuple(out)

        def toggle_inputs(e=None):
            if e is not None:
                inputs_open.set(not inputs_open.get())
            if inputs_open.get():
                inputs_toggle.configure(text="▾ More")
                more.pack(anchor="w", pady=(8, 0), after=row_)
            else:
                inputs_toggle.configure(text="▸ More")
                more.pack_forget()
        inputs_toggle.bind("<Button-1>", toggle_inputs)
        toggle_inputs()
        placed = [False]

        def follow(*_):
            lights = notebook.index("current") == mods.GROUPS.index("Light Show")
            if lights and root.state() != "iconic" and root.grab_current() in (None, root):
                if not placed[0]:
                    pw.transient(root)
                    root.update_idletasks()
                    width = (300 if compact.get() else 600) + 24
                    left, _, right, _ = monitor_area(root)
                    x = root.winfo_rootx() + root.winfo_width() + 8
                    if x + width > right:
                        x = max(left, right - width - 8)
                    pw.geometry(f"+{x}+{root.winfo_rooty() + 40}")
                    placed[0] = True
                pw.deiconify()
                hide_close_button(pw)
            else:
                pw.withdraw()
        notebook.bind("<<NotebookTabChanged>>", follow, add="+")
        preview.update(hide=pw.withdraw, show=lambda: root.after(50, follow))
        root.bind("<Unmap>", lambda e: e.widget is root and pw.withdraw(), add="+")
        root.bind("<Map>", lambda e: e.widget is root and follow(), add="+")

        def dimmed(colors):                 # as the controller shows them: the per-LED brightness, as
            if even.get():                  # bright as it looks (20% looks about half)
                return colors
            out = []
            for c, pct in zip(colors, mods.LED_SCALE_STOCK):
                f = (pct / 100) ** (1 / 2.2)
                out.append("#%02x%02x%02x" % tuple(round(int(c[k:k + 2], 16) * f) for k in (1, 3, 5)))
            return out

        drawn = [None, None]                # the picture and the title the preview shows now

        def render():
            if not pw.winfo_viewable():         # another tab, or minimized: nothing to draw
                root.after(200, render)
                return
            s = slot()
            t = int(time.monotonic() * 1000)
            if custom[s].get():
                a = anim()
                if not playing.get():
                    t = cur[0] * a["ms"]
                if auto_inputs.get():
                    sim = simulated_inputs(int(time.monotonic() * 1000))
                    if inputs_open.get():           # the controls show what the animation does
                        mirroring[0] = True
                        for k in ("lt", "rt", "ls", "rs"):
                            scales[k].set(sim[k] * 100 // 255)
                        scales["battery"].set(sim["battery"])
                        scales["macro"].set(sim["progress"] * 100 // 255)
                        for key, var in held.items():
                            m = mods.BUTTON_MASK[f"button_{key}"]
                            var.set(any(b & mm for b, mm in zip(sim["buttons"], m)))
                        for bit, var in flag_vars.items():
                            var.set(bool(sim["flags"] & bit))
                        charge_box.current([v for _, v in charge_states].index(sim["charge"]))
                        mirroring[0] = False
                else:
                    sim = {k: level[k].get() * 255 // 100 for k in ("lt", "rt", "ls", "rs")}
                    sim["battery"] = level["battery"].get()
                    sim["buttons"] = held_bytes()
                    sim["flags"] = sum(bit for bit, var in flag_vars.items() if var.get())
                    sim["progress"] = level["macro"].get() * 255 // 100 if sim["flags"] & 16 else 0
                    sim["charge"] = charge_states[charge_box.current()][1]
                colors = dimmed(led_colors(a, t, tint(), **sim))
                title = f"{tab_names[s]}: custom"
            else:
                colors = dimmed(stock_colors(s, t, tint(), speeds[speed_box.current()]))
                title = f"{tab_names[s]}: stock"
            if title != drawn[1]:
                drawn[1] = title
                pv_title.configure(text=title)
            show_tints(force=False)
            k = 1 if compact.get() else 2
            if k not in views:
                views[k] = led_views(300 * k)
            picture = (k, view.get(), tuple(colors))
            if picture != drawn[0]:             # a still animation is drawn once
                drawn[0] = picture
                show_picture(pv, light_up(views[k][view.get()], colors))
            root.after(25, render)
        root.after(300, render)
        show_effects()
        place_editor()
        theme_base[0] = light_state()

        def loaded():                       # settings loaded or reset: the new starting point
            place_editor()
            theme_base[0] = light_state()
        return loaded

    led_refresh = build_lights(group_frames["Light Show"])

    # ------------------------------------------------------------------ Macros tab
    def build_macros(parent):
        from tkinter import simpledialog
        mod = mods.BY_KEY["macros"]
        bold = ("Segoe UI", 10, "bold")
        try:
            if SHOW_MACROS:
                make_folder(MACRO_DIR, "macros")
        except OSError:
            pass
        lib = {}                                        # name -> (text, steps or None, error)
        slots = {k: {"name": None, "steps": []} for k in mods.MACRO_KEYS}    # what M1 to M4 get
        cur = [None]                                    # the file in the editor
        pending = [None]                                # the timer of an edit not saved yet
        loading = [False]
        seen = [None]                                   # the folder as last read (names and times)
        iid_of, name_of = {}, {}

        wanted = {}                                     # the file names a loaded settings file gives

        # ---- top: the folder's macros with their buttons, and the text of the selected one
        body = ttk.Frame(parent)
        body.grid(row=1, column=0, sticky="ew")
        body.columnconfigure(1, weight=1)
        body.rowconfigure(1, weight=1)
        left = ttk.Frame(body)
        left.grid(row=0, column=0, rowspan=2, sticky="nsew")
        ttk.Label(left, text="Macros folder", font=bold).pack(anchor="w")
        style.configure("Macro.Treeview", rowheight=tkfont.nametofont("TkDefaultFont").metrics("linespace") + 6)
        tree = ttk.Treeview(left, columns=("name", "info"), show="headings", height=9, selectmode="browse",
                            style="Macro.Treeview")
        tree.heading("name", text="Name", anchor="w")
        tree.heading("info", text="Length", anchor="w")
        tree.column("name", width=210, anchor="w")
        tree.column("info", width=150, anchor="w")
        tree.pack(fill="x", pady=(4, 0))
        row = ttk.Frame(left)
        row.pack(anchor="w", pady=(6, 0))
        style.configure("Tool.TButton", padding=(6, 2))
        icons = macro_icons(tkfont.nametofont("TkDefaultFont").metrics("linespace"))
        buttons_ = {}
        for name, label, tip in (("record", "Record...", ""), ("new", "New", "New macro"),
                                 ("rename", "Rename", "Rename"), ("delete", "Delete", "Delete"),
                                 ("folder", "Open folder", "")):
            b = buttons_[name] = ttk.Button(row, text=label, style="Tool.TButton", width=0)
            if name in icons:
                b.icons = icons[name]                       # kept: Tk drops an image nothing holds
                b.configure(image=[b.icons[0], "disabled", b.icons[1]],
                            compound="left" if name == "record" else "image")
            if tip and name in icons:
                tooltip(b, tip)
            b.pack(side="left", fill="y", padx=(0, 6))

        edit_title = ttk.Label(body, font=bold)
        edit_title.grid(row=0, column=1, sticky="w", padx=(16, 0))
        text = tk.Text(body, height=6, width=20, wrap="none", font=("Consolas", 10), undo=True)
        text.grid(row=1, column=1, sticky="nsew", padx=(16, 0), pady=(4, 0))
        text.tag_configure("badline", background="#ffe4e4")
        text.tag_configure("bad", foreground="#c00000", underline=True)
        info = ttk.Label(parent, foreground="#555", wraplength=wrap, justify="left")
        info.grid(row=2, column=0, sticky="w", pady=(6, 0))

        # ---- bottom: M1 to M4 where they are on the back of the controller
        title = ttk.Label(parent, text="Controller macros", font=bold)
        title.grid(row=3, column=0, sticky="w", pady=(12, 0))
        band = tk.Canvas(parent, height=MACRO_BAND, bg="white", highlightthickness=1, highlightbackground="#bbb")
        band.grid(row=4, column=0, sticky="ew", pady=(4, 0))
        slot_w = {}
        for n, key in enumerate(mods.MACRO_KEYS, 1):
            f = tk.Frame(band, bd=1, relief="solid", bg="white", padx=8, pady=5)
            tag = tk.Label(f, text=key.upper(), bg="white", font=bold, anchor="w")
            tag.pack(side="left")
            x = tk.Label(f, bg="white", fg="#888", width=2, cursor="hand2")
            x.pack(side="right")
            what = tk.Label(f, bg="white", anchor="w")
            what.pack(side="left", fill="x", expand=True, padx=(8, 0))
            x.bind("<Button-1>", lambda e, k=key: assign(k, None))
            what.bind("<Button-1>", lambda e, k=key: slots[k]["name"] in lib and show(slots[k]["name"]))
            for w in (f, tag, what):
                tooltip(w, lambda k=key, n=n: slots[k]["name"] if slots[k]["steps"] else
                        f"Drag a macro here from the Macros folder, or select it and press {n}")
            slot_w[key] = (f, what, x)
        back = {}
        try:
            from PIL import Image, ImageTk
            back["picture"] = Image.open(DATA_DIR / "manba_back.png").convert("RGB")
        except Exception:  # noqa: BLE001 - no Pillow or no picture: the four buttons alone
            pass

        def lay_out(e=None):
            """The picture in the middle, M1 and M2 left of it and M3 and M4 right, a line to each paddle."""
            w = band.winfo_width()
            if w < 200:
                return
            band.delete("all")
            high = MACRO_BAND - 16
            wide = round(high * 810 / 596)
            x0, y0 = (w - wide) // 2, 8
            if "picture" in back:
                if back.get("size") != (wide, high):
                    back["size"] = (wide, high)
                    back["tk"] = ImageTk.PhotoImage(back["picture"].resize((wide, high), Image.LANCZOS))
                band.create_image(x0, y0, image=back["tk"], anchor="nw")
            side = max(120, x0 - 24)
            for n, key in enumerate(mods.MACRO_KEYS):
                on_left, lower = n < 2, n % 2
                sx = 12 if on_left else w - 12 - side
                sy = y0 + round(high * (0.66 if lower else 0.40))
                if "picture" in back:
                    px, py = x0 + MACRO_SPOTS[key][0] * wide, y0 + MACRO_SPOTS[key][1] * high
                    band.create_line(sx + side if on_left else sx, sy, px, py, fill="#777")
                band.create_window(sx, sy, window=slot_w[key][0], anchor="w", width=side)
        band.bind("<Configure>", lay_out)

        def length(name):
            _, steps, _ = lib[name]
            if steps is None:
                return "has an error"
            if not steps:
                return "empty"
            return f"{len(steps)} step{'s' if len(steps) != 1 else ''}, {mods.macro_ms(steps) / 1000:.2f} s"

        def folder_state():
            try:
                return sorted((p.name, p.stat().st_mtime_ns) for p in MACRO_DIR.glob("*.txt"))
            except OSError:
                return []

        def scan(select=None):
            """Read the folder again, and take changed files into the buttons that use them."""
            flush()
            lib.clear()
            lib.update(macro_library())
            seen[0] = folder_state()
            took = follow()
            tree.delete(*tree.get_children())
            iid_of.clear()
            name_of.clear()
            for n, name in enumerate(lib):
                iid_of[name], name_of[f"i{n}"] = f"i{n}", name
                tree.insert("", "end", iid=f"i{n}", values=(name, length(name)))
            want = select if select in lib else cur[0] if cur[0] in lib else next(iter(lib), None)
            cur[0] = None
            show(want)
            if took:
                refresh()

        def follow():
            """Buttons take the new steps of their file; True when one changed."""
            took = False
            for slot in slots.values():
                steps = lib.get(slot["name"], ("", None, ""))[1]
                if steps and steps != slot["steps"]:
                    slot["steps"], took = steps, True
            return took

        def show(name):
            """A file into the editor."""
            flush()
            cur[0] = name
            loading[0] = True
            text.configure(state="normal")
            text.delete("1.0", "end")
            if name is None:
                edit_title.configure(text="No macro yet: record one, or make a new one.")
                text.configure(state="disabled")
            else:
                text.insert("1.0", lib[name][0])
                text.edit_reset()
                edit_title.configure(text=f'Edit "{name}"')
                if tree.selection() != (iid_of[name],):
                    tree.selection_set(iid_of[name])
                tree.see(iid_of[name])
            loading[0] = False
            status()

        def mark():
            """The line an error names gets a red background, and the part it names is underlined."""
            import re
            text.tag_remove("badline", "1.0", "end")
            text.tag_remove("bad", "1.0", "end")
            found = re.match(r"line (\d+): (?:'([^']*)')?", lib.get(cur[0], ("", None, ""))[2])
            if not found:
                return
            n = found.group(1)
            text.tag_add("badline", f"{n}.0", f"{n}.0 lineend +1c")
            part = found.group(2) and re.search(r"\s*".join(map(re.escape, found.group(2).split())),
                                                text.get(f"{n}.0", f"{n}.0 lineend"), re.I)
            if part:
                text.tag_add("bad", f"{n}.{part.start()}", f"{n}.{part.end()}")

        def status():
            name = cur[0]
            mark()
            for b in ("rename", "delete"):
                buttons_[b].state(["disabled"] if name is None else ["!disabled"])
            for key, (f, what, x) in slot_w.items():
                slot = slots[key]
                if not slot["steps"]:
                    label, color = "(empty)", "#888"
                elif slot["name"] not in lib:
                    label, color = f"{slot['name']} (file gone)", "#a40000"
                elif lib[slot["name"]][1] is None:
                    label, color = f"{slot['name']} (has an error)", "#a40000"
                else:
                    label, color = slot["name"], "#000"
                what.configure(text=label, fg=color)
                x.configure(text="×" if slot["steps"] else "")
            if name is None:
                info.configure(text="")
            elif lib[name][1] is None:
                info.configure(text=lib[name][2], foreground="#c00")
            else:
                used = mods.macro_used({"macros": get()})
                info.configure(foreground="#555", text=length(name).capitalize() + "." + (
                    f" The macros on M1 to M4 take {used} bytes of the free space the light show also uses."
                    if used else ""))

        def assign(key, name):
            """Put a macro on a button (None empties it)."""
            flush()
            if name is None:
                slots[key] = {"name": None, "steps": []}
            elif not lib[name][1]:
                say(f"{name} can't go on {key.upper()}: " + (lib[name][2] or "it has no steps") + ".\n")
                return
            else:
                slots[key] = {"name": name, "steps": lib[name][1]}
            status()
            refresh()

        def edited(e=None):
            if loading[0] or cur[0] is None:
                return
            if pending[0]:
                root.after_cancel(pending[0])
            pending[0] = root.after(400, flush)

        def flush(e=None):
            """The editor's text into its file, and into the buttons that use it."""
            if pending[0]:
                root.after_cancel(pending[0])
                pending[0] = None
            name = cur[0]
            if name is None or name not in lib:
                return
            new = text.get("1.0", "end-1c")
            if new.rstrip("\n") == lib[name][0].rstrip("\n"):
                return
            new = new.rstrip("\n") + "\n"
            try:
                (MACRO_DIR / f"{name}.txt").write_text(new, encoding="utf-8")
            except OSError as error:
                say(f"Could not save {name}: {error}\n")
                return
            try:
                lib[name] = (new, mods.macro_from_text(new), "")
            except mods.ModError as error:
                lib[name] = (new, None, str(error))
            seen[0] = folder_state()
            tree.set(iid_of[name], "info", length(name))
            took = follow()
            status()
            if took:
                refresh()

        # ---- drag a macro onto a button
        drag = {"name": None, "tip": None, "over": None, "from": (0, 0)}

        def slot_at(x, y):
            w = root.winfo_containing(x, y)
            while w is not None:
                for key, (f, _, _) in slot_w.items():
                    if w is f:
                        return key
                w = w.master
            return None

        def lit(key):
            if drag["over"] != key:
                drag["over"] = key
                for k, (f, _, _) in slot_w.items():
                    for w in (f, *f.winfo_children()):
                        w.configure(bg="#fff3b0" if k == key else "white")

        def press(e):
            drag["name"], drag["from"] = name_of.get(tree.identify_row(e.y)), (e.x_root, e.y_root)

        def motion(e):
            if drag["name"] is None:
                return
            if drag["tip"] is None:
                if abs(e.x_root - drag["from"][0]) + abs(e.y_root - drag["from"][1]) < 6:
                    return
                drag["tip"] = tk.Toplevel(root)
                drag["tip"].overrideredirect(True)
                drag["tip"].attributes("-topmost", True)
                tk.Label(drag["tip"], text=drag["name"], bg="#ffd43b", padx=8, pady=3).pack()
            drag["tip"].geometry(f"+{e.x_root + 14}+{e.y_root + 10}")
            lit(slot_at(e.x_root, e.y_root))

        def release(e):
            name, tip = drag["name"], drag["tip"]
            drag["name"] = drag["tip"] = None
            if tip is not None:
                tip.destroy()
                key = slot_at(e.x_root, e.y_root)
                lit(None)
                if key:
                    assign(key, name)

        tree.bind("<ButtonPress-1>", press, add="+")
        tree.bind("<B1-Motion>", motion, add="+")
        tree.bind("<ButtonRelease-1>", release, add="+")
        tree.bind("<<TreeviewSelect>>", lambda e: tree.selection() and name_of.get(tree.selection()[0]) != cur[0]
                  and show(name_of.get(tree.selection()[0])))
        for n, key in enumerate(mods.MACRO_KEYS, 1):
            tree.bind(str(n), lambda e, k=key: cur[0] is not None and assign(k, cur[0]))
        text.bind("<KeyRelease>", edited)
        text.bind("<<Paste>>", lambda e: root.after(1, edited))
        text.bind("<<Cut>>", lambda e: root.after(1, edited))
        text.bind("<FocusOut>", flush)

        def came_back(e):
            """The window is in front again: the files may have been edited elsewhere."""
            if e.widget is root and not pending[0] and folder_state() != seen[0]:
                scan()
        root.bind("<FocusIn>", came_back, add="+")

        def dropped(paths, x, y):
            """Files dragged in from Explorer: each .txt is copied into the macros folder. One let go
            on M1 to M4 also goes on that button."""
            flush()
            took, left_out = [], []
            for path in map(Path, paths):
                try:
                    if path.suffix.lower() != ".txt" or not path.is_file():
                        raise OSError("not a .txt file")
                    took.append(take_macro_file(path))
                except OSError as error:
                    left_out.append(f"{path.name}: {error.strerror or error}")
            if took:
                notebook.select(mods.GROUPS.index("Macros"))
                root.update_idletasks()
                scan(took[-1])
            say("".join(f"{name} is in the macros folder.\n" for name in took)
                + "".join(f"Left out, {line}.\n" for line in left_out))
            key = slot_at(x, y)
            if key and len(took) == 1:
                assign(key, took[0])
        if SHOW_MACROS:
            accept_files(root, dropped)

        # ---- the buttons under the list
        def new():
            name = free_macro_name("macro")
            (MACRO_DIR / f"{name}.txt").write_text(MACRO_RULES + "A 100\n", encoding="utf-8")
            scan(name)
            text.focus_set()

        def rename():
            old = cur[0]
            flush()
            name = simpledialog.askstring("Rename", "New name:", initialvalue=old, parent=root)
            if not name or name.strip() == old:
                return
            name = name.strip()
            if not macro_name_ok(name) or (MACRO_DIR / f"{name}.txt").exists():
                say(f"Can't rename to '{name}': the name is taken or not a file name.\n")
                return
            (MACRO_DIR / f"{old}.txt").rename(MACRO_DIR / f"{name}.txt")
            for slot in slots.values():
                if slot["name"] == old:
                    slot["name"] = name
            cur[0] = None
            scan(name)

        def delete():
            name = cur[0]
            on = [k.upper() for k, slot in slots.items() if slot["name"] == name]
            if not messagebox.askyesno("Delete", f"Delete the macro {name}? Its file is removed from the macros "
                                       "folder." + (f"\n\n{', '.join(on)} will be empty." if on else ""),
                                       icon="warning", default="no", parent=root):
                return
            if pending[0]:
                root.after_cancel(pending[0])
                pending[0] = None
            cur[0] = None
            try:
                (MACRO_DIR / f"{name}.txt").unlink()
            except OSError as error:
                say(f"Could not delete {name}: {error}\n")
            for key, slot in slots.items():
                if slot["name"] == name:
                    slots[key] = {"name": None, "steps": []}
            scan()
            refresh()

        def record():
            """Record from a connected controller: starts at the first press."""
            import time
            import pad_logger
            flush()
            dlg = tk.Toplevel(root)
            dlg.withdraw()                             # shown once it is placed
            dlg.title("Record a macro")
            dlg.transient(root)
            dlg.resizable(False, False)
            box = ttk.Frame(dlg, padding=14)
            box.pack()
            state = ttk.Label(box, font=bold, width=54)
            state.pack(anchor="w")
            detail = ttk.Label(box, foreground="#555", wraplength=430, justify="left")
            detail.pack(anchor="w", pady=(4, 0))
            shown = tk.Text(box, height=8, width=54, wrap="none", font=("Consolas", 10), state="disabled")
            quiet_row = ttk.Frame(box)
            quiet_row.pack(anchor="w", pady=(10, 0))
            ttk.Label(quiet_row, text="Stop recording after").pack(side="left")
            quiet = tk.StringVar(value="5")
            ttk.Spinbox(quiet_row, from_=3, to=60, textvariable=quiet, width=4).pack(side="left", padx=6)
            ttk.Label(quiet_row, text="seconds without inputs").pack(side="left")
            name_row = ttk.Frame(box)
            ttk.Label(name_row, text="Name:").pack(side="left")
            name_var = tk.StringVar()
            name_box = ttk.Entry(name_row, textvariable=name_var, width=30)
            name_box.pack(side="left", padx=6)
            row_ = ttk.Frame(box)
            row_.pack(anchor="e", pady=(12, 0), fill="x")
            cancel_btn = ttk.Button(row_, text="Cancel")
            cancel_btn.pack(side="right")
            save_btn = ttk.Button(row_, text="Save")
            again_btn = ttk.Button(row_, text="Record again")
            stop_btn = ttk.Button(row_, text="Stop")
            run = {}

            def seconds():
                try:
                    return max(3.0, min(60.0, float(quiet.get())))
                except ValueError:
                    return 5.0

            def worker(rec, stop, out):
                try:
                    pads = pad_logger.find_pads()
                    if not pads:
                        out["error"] = "No controller found."
                        return
                    backend, index, out["pad"] = pads[0]
                    pad = pad_logger.XInputPad(index) if backend == "xinput" else pad_logger.JoystickPad(index)
                    while not stop.is_set() and rec.feed(time.perf_counter(), pad.read()):
                        time.sleep(0.001)
                except (Exception, SystemExit) as error:       # pad_logger exits when XInput is missing
                    out["error"] = str(error) or "The controller can't be read on this PC."

            def start():
                for w in (save_btn, again_btn, name_row, shown):
                    w.pack_forget()
                stop_btn.pack(side="right", padx=(0, 6))
                run.update(rec=pad_logger.MacroRecorder(quiet=seconds()), stop=threading.Event(), out={})
                run["thread"] = threading.Thread(target=worker, args=(run["rec"], run["stop"], run["out"]), daemon=True)
                run["thread"].start()
                state.configure(text="Looking for a controller...")
                detail.configure(text="")
                tick()

            def tick():
                if not dlg.winfo_exists():
                    return
                rec = run["rec"]
                if rec.done or not run["thread"].is_alive():
                    finished()
                    return
                rec.quiet = seconds()
                if rec.started is None:
                    if run["out"].get("pad"):
                        state.configure(text="Press anything on the controller to start.")
                        detail.configure(text=run["out"]["pad"])
                else:
                    state.configure(text=f"Recording: {len(rec.steps)} step{'s' if len(rec.steps) != 1 else ''}")
                    left_s = rec.quiet - (time.perf_counter() - rec.last_input)
                    held = [f"{'left' if k[0] == 'L' else 'right'} stick {pad_logger.MACRO_DIR[k[2:]]}"
                            if k[:2] in ("L:", "R:") else k for k in rec.held]
                    detail.configure(text="Held: " + " + ".join(held) if held
                                     else f"Nothing held: stops in {max(0, left_s):.0f} s")
                dlg.after(60, tick)

            def finished():
                rec = run["rec"]
                run["stop"].set()
                if not rec.done:
                    rec.finish()
                stop_btn.pack_forget()
                again_btn.pack(side="right", padx=(0, 6))
                error = run["out"].get("error")
                if error or not rec.steps:
                    state.configure(text=error or "Nothing recorded.")
                    detail.configure(text="" if error or not rec.dropped else
                                     f"Left out, a macro can't hold them: {', '.join(rec.dropped)}.")
                    return
                steps = mods._check(mod, {"m1": rec.steps})["m1"]
                run["steps"] = steps
                state.configure(text=f"Recorded {len(steps)} step{'s' if len(steps) != 1 else ''}, "
                                f"{mods.macro_ms(steps) / 1000:.2f} s.")
                notes = []
                if rec.full:
                    notes.append(f"A macro holds {mods.MACRO_MAX_STEPS} steps: the rest is left out.")
                if rec.dropped:
                    notes.append(f"Left out, a macro can't hold them: {', '.join(rec.dropped)}.")
                detail.configure(text=" ".join(notes))
                shown.configure(state="normal")
                shown.delete("1.0", "end")
                shown.insert("1.0", mods.macro_text(steps))
                shown.configure(state="disabled")
                shown.pack(anchor="w", pady=(8, 0), before=quiet_row)
                name_var.set(free_macro_name("recording"))
                name_row.pack(anchor="w", pady=(10, 0), before=row_)
                save_btn.pack(side="right", padx=(0, 6))
                name_box.focus_set()
                name_box.select_range(0, "end")

            def save():
                name = name_var.get().strip()
                if not macro_name_ok(name) or (MACRO_DIR / f"{name}.txt").exists():
                    detail.configure(text=f"'{name}' is taken or not a file name. Pick another name.")
                    return
                (MACRO_DIR / f"{name}.txt").write_text(mods.macro_text(run["steps"]), encoding="utf-8")
                close()
                scan(name)
                say(f"Recorded {name}: {length(name)}. Drag it onto M1 to M4.\n")

            def close():
                run["stop"].set()
                dlg.destroy()

            stop_btn.configure(command=lambda: run["stop"].set())
            again_btn.configure(command=start)
            save_btn.configure(command=save)
            cancel_btn.configure(command=close)
            name_box.bind("<Return>", lambda e: save())
            dlg.protocol("WM_DELETE_WINDOW", close)
            dlg.bind("<Escape>", lambda e: close())
            start()
            dlg.update_idletasks()
            center_on(root, dlg, dlg.winfo_reqwidth(), dlg.winfo_reqheight(), up=90)    # room to grow
            dlg.deiconify()
            dlg.update_idletasks()
            center_on(root, dlg, dlg.winfo_width(), dlg.winfo_height(), up=90)
            dlg.lift()
            dlg.focus_force()
            dlg.grab_set()

        for name, command in (("record", record), ("new", new), ("rename", rename), ("delete", delete),
                              ("folder", lambda: os.startfile(str(MACRO_DIR)))):
            buttons_[name].configure(command=command)

        def get():
            return {k: [dict(st, hold=list(st["hold"])) for st in slot["steps"]] for k, slot in slots.items()
                    if slot["steps"]}

        def set_(value):
            """Loaded settings: each macro goes on its button as a file of the folder. The file the
            settings name when it still has those steps, else any file that has them, else a new one
            under that name ("loaded m1" for an updater, which has no names)."""
            try:
                value = mods._check(mod, value or {})
            except mods.ModError:
                value = {}
            for key in mods.MACRO_KEYS:
                steps = value.get(key)
                try:
                    slots[key] = {"name": keep_macro(steps, wanted.get(key) or f"loaded {key}"), "steps": steps} \
                        if steps else {"name": None, "steps": []}
                except OSError:
                    slots[key] = {"name": wanted.get(key) or f"loaded {key}", "steps": steps}
            wanted.clear()
            scan()

        def files():
            return {k: slot["name"] for k, slot in slots.items() if slot["steps"] and slot["name"]}

        def names(given):
            wanted.clear()
            wanted.update(given)

        widgets["macros"] = dict(get=get, set=set_, mark=title, files=files, names=names)
        scan()

    build_macros(group_frames["Macros"])



    def get_values():
        values = dict(hidden, **{key: w["get"]() for key, w in widgets.items()})
        return values if SHOW_MACROS else dict(values, macros={})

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
        name = Path(path).name
        if all(load_differs(get_values(), settings)):          # a light show and other settings: which?
            pick = choose(root, "Load", f"Load everything from {name}, or only its light show?\n\n"
                          "Only the light show keeps your other settings as they are.",
                          ["&Everything", "Only the &light show"])
            if pick is None:
                say(f"Nothing loaded from {name}.\n")
                return
            if pick == 1:
                set_values({k: settings[k] for k in SHOW_KEYS})
                say(f"Loaded the light show from {name}; other settings unchanged.\n")
                return
        widgets["macros"]["names"](load_macro_files(path))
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
            files = widgets["macros"]["files"]()       # which file is on M1 to M4, next to the steps
            save_settings(path, dict(get_values(), **({"macro_files": files} if files else {})))
            say(f"Saved {path}\n")

    def do_reset():
        set_values(mods.stock_settings())
        say("Every setting is back to stock (macro pass-through off too).\n")

    build_after = tk.StringVar(value="start")    # what to do when done: kept for the next build
    build_last = {}                               # the settings and file name of the last Build dialog

    def do_build():
        settings = get_values()
        if not changed(settings):
            say("Nothing to change: everything is stock. Use the original updater for that.\n")
            return
        for mod in dangers(settings):
            if not messagebox.askyesno(
                    "Danger", f"{mod.title} is changed.\n\n{mod.help}\n\n{danger_link(mod)}: {mod.danger}\n\n"
                    "Build with it anyway?", icon="warning", default="no", parent=root):
                say(f"Not built. Click \"stock:\" next to {mod.title} to put it back.\n")
                return
        dlg = tk.Toplevel(root)
        dlg.withdraw()                         # shown once it is placed
        dlg.title("Build")
        dlg.transient(root)                    # modal over the main window; the preview stays open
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
        same = build_last.get("settings") == settings      # nothing changed: keep the name as it was
        name = tk.StringVar(value=build_last["name"] if same and build_last.get("name") else suggested_name(settings))
        dlg.bind("<Destroy>", lambda e: e.widget is dlg and build_last.update(settings=settings, name=name.get()),
                 add="+")
        ttk.Label(f, text="File name", font=("Segoe UI", 9, "bold")).grid(
            row=5, column=0, sticky="w", pady=(10, 0))
        ttk.Entry(f, textvariable=name, width=64).grid(row=6, column=0, sticky="ew", pady=(2, 10))

        after = build_after
        then = ttk.Frame(f)
        then.grid(row=7, column=0, columnspan=2, sticky="w")
        ttk.Label(then, text="When done", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        can_emulate = emulator_command(Path("x.exe")) is not None
        if after.get() == "emulator" and not can_emulate:
            after.set("start")
        mode = None
        for value, text in (("start", "&Start the updater"), ("emulator", "Open in the &emulator"),
                            ("folder", "&Open the folder"), ("nothing", "Do &nothing")):
            if value == "emulator" and not can_emulate:
                text += " (not found)"
            rb = mnemonic(dlg, ttk.Radiobutton(then, value=value, variable=after), text)
            rb.pack(anchor="w", pady=(2, 0))
            if value == "emulator" and not can_emulate:
                rb.state(["disabled"])
            if value == "start":                # whether the controller is ready for it
                mode = ttk.Label(then, foreground="#666")
                mode.pack(anchor="w", padx=(22, 0))
        ttk.Frame(f, height=12).grid(row=8, column=0)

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
                elif after.get() == "emulator":
                    subprocess.Popen(emulator_command(out), cwd=str(Path(out).parent))
                    add_log("Opened in the emulator: nothing is sent to the controller.\n")
                elif after.get() == "folder":
                    show_in_folder(out)
            except Exception as error:
                add_log(f"Could not open it: {error}\n")

        row = ttk.Frame(f)
        row.grid(row=9, column=0, columnspan=2, sticky="e")
        mnemonic(dlg, ttk.Button(row, command=dlg.destroy), "&Cancel").pack(side="right")
        mnemonic(dlg, ttk.Button(row, command=go), "&Build").pack(side="right", padx=(0, 6))
        dlg.bind("<Return>", lambda e: go())
        dlg.bind("<Escape>", lambda e: dlg.destroy())
        dlg.update_idletasks()
        center_on(root, dlg, dlg.winfo_reqwidth(), dlg.winfo_reqheight())
        dlg.deiconify()
        dlg.update_idletasks()
        center_on(root, dlg, dlg.winfo_width(), dlg.winfo_height())     # again with its real size and frame
        dlg.lift()                             # above the preview too
        dlg.focus_force()
        dlg.grab_set()

    buttons = ttk.Frame(bottom)
    buttons.pack(fill="x")
    mnemonic(root, ttk.Button(buttons, command=do_load), "&Load...").pack(side="left")
    mnemonic(root, ttk.Button(buttons, command=do_save), "&Save...").pack(side="left", padx=(6, 0))
    mnemonic(root, ttk.Button(buttons, command=do_reset), "&Reset").pack(side="left", padx=(6, 0))
    summary = ttk.Label(buttons, foreground="#555")
    summary.pack(side="left", padx=12)
    mnemonic(root, ttk.Button(buttons, command=do_build), "&Build...").pack(side="right")
    details = ttk.Frame(bottom)
    details.pack(fill="x", pady=(6, 0))
    log_toggle = ttk.Label(details, foreground="#555", cursor="hand2")
    log_toggle.pack(anchor="w")
    log_toggle.bind("<Button-1>", lambda e: (log_open.__setitem__(0, not log_open[0]), show_log()))
    say("Load reads settings from a .json file or from any updater built here: all of them, or only "
        "the light show.\n")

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
            print(f"{m.key:22} {m.kind}{extra}  stock {m.default!r}{'  [advanced]' if m.advanced else ''}{'  [DANGER]' if m.danger else ''}")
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
        for mod in dangers(settings):
            print(f"DANGER: {mod.title} is changed. {mod.help} {mod.danger}", file=sys.stderr)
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
