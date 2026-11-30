#!/usr/bin/env python3
"""Manba One V2 modder: pick tweaks in a window, get a patched updater .exe.

It only builds a file. It never talks to the controller and never runs the
updater; you flash the result yourself with the usual procedure (controller
off, hold LS, plug in, run the .exe). To go back, run
updater\\ManbaOne_V2.21_modded_to_update_already_updated.exe.

  python tools\\manba_modder.py                                  # window
  python tools\\manba_modder.py --settings my.json --out my.exe  # no window

Settings files are JSON: {"poll_hid_1ms": true, "rumble_min": 60, ...}; keys
are listed with --list. Standard library only (tkinter).
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import firmware_tool  # noqa: E402
import mods  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
STOCK_UPDATER = ROOT / "updater" / "ManbaOne_V2.21.exe"
STOCK_SHA256 = "8ee648c9d5edbc34632089fef045205fa88e7ad1cae28e077c879b54e1f59f84"
PASSTHROUGH = "macro-passthrough"

NOT_POSSIBLE = [
    ("Background, boot logo, QR code", "Every picture is stored in the screen chip (a separate JieLi "
     "chip), not in this firmware. Nobody has a copy of the Manba screen firmware yet, so changing "
     "it now could not be undone. Lead: BETOP's KP50, the same platform, takes wallpapers over "
     "Bluetooth; that may work here without flashing and is being checked."),
    ("Menu words ('Close' -> 'Off') and the LED colour list", "The menu text and the colour list are "
     "pictures in the screen chip too. The LED pattern option (advanced) gets around the short "
     "colour list."),
    ("'Hold HOME 3 s for the menu'", "The screen chip times that hold; the main firmware only passes "
     "the button state along."),
]


def build(source_path, settings, passthrough=True):
    """Return (exe bytes, list of change lines). Raises ValueError/ModError on any problem."""
    source = Path(source_path).read_bytes()
    if hashlib.sha256(source).hexdigest() != STOCK_SHA256:
        raise ValueError(f"{source_path} is not the stock ManbaOne_V2.21.exe (SHA-256 differs); "
                         "start from the original updater")
    report = []

    def edit(sections):
        new, changes = mods.apply(sections["XCOD"], settings)
        report.extend(label for label, *_ in changes)
        sections["XCOD"] = new
        return sections

    names = [PASSTHROUGH] if passthrough else []
    exe, applied, _branch = firmware_tool.build_patched(source, names, edit=edit)
    if passthrough:
        report.insert(0, "macro pass-through (tested on hardware)")
    return exe, report


def write_output(out, exe, settings, passthrough, report):
    out = Path(out)
    if out.exists():
        raise FileExistsError(f"{out} already exists; pick a new name")
    out.write_bytes(exe)
    sha = hashlib.sha256(exe).hexdigest()
    side = out.with_suffix(".json")
    if not side.exists():
        side.write_text(json.dumps({"settings": settings, "macro_passthrough": passthrough,
                                    "changes": report, "sha256": sha}, indent=2))
    return sha


# ----------------------------------------------------------------------------- window
def run_gui():
    import tkinter as tk
    from tkinter import colorchooser, filedialog, messagebox, ttk

    root = tk.Tk()
    root.title("Manba One V2 modder (V2.21)")
    root.geometry(f"880x{min(980, root.winfo_screenheight() - 120)}")
    root.minsize(700, 500)
    style = ttk.Style()
    try:
        style.theme_use("vista")
    except tk.TclError:
        pass

    top = ttk.Frame(root, padding=8)
    top.pack(fill="x")
    ttk.Label(top, text="Stock updater:").pack(side="left")
    src = tk.StringVar(value=str(STOCK_UPDATER))
    ttk.Button(top, text="...", width=3, command=lambda: src.set(
        filedialog.askopenfilename(filetypes=[("Updater", "*.exe")]) or src.get())).pack(side="right")
    ttk.Entry(top, textvariable=src, width=20).pack(side="left", padx=4, fill="x", expand=True)

    # scrollable body
    outer = ttk.Frame(root)
    outer.pack(fill="both", expand=True)
    canvas = tk.Canvas(outer, highlightthickness=0)
    bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
    body = ttk.Frame(canvas, padding=(10, 0))
    body.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
    win = canvas.create_window((0, 0), window=body, anchor="nw")
    canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win, width=e.width))
    canvas.configure(yscrollcommand=bar.set)
    canvas.pack(side="left", fill="both", expand=True)
    bar.pack(side="right", fill="y")
    root.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(int(-e.delta / 120), "units"))

    variables = {}
    advanced_frames = []
    wrap = 760

    def help_label(parent, text):
        ttk.Label(parent, text=text, foreground="#555", wraplength=wrap, justify="left").pack(
            anchor="w", padx=(22, 0), pady=(0, 6))

    passthrough = tk.BooleanVar(value=True)
    frame = ttk.LabelFrame(body, text="Already tested", padding=6)
    frame.pack(fill="x", pady=4)
    ttk.Checkbutton(frame, text="Macro pass-through (buttons reach the PC/console while the menu is "
                    "open)", variable=passthrough).pack(anchor="w")
    help_label(frame, "Flashed and working on one controller. Leave it on to keep what you have now.")

    groups = {}
    led_buttons = []
    for mod in mods.MODS:
        name = mod.group + (" (advanced, not tested)" if mod.experimental else "")
        if name not in groups:
            groups[name] = ttk.LabelFrame(body, text=name, padding=6)
            if mod.experimental:
                advanced_frames.append(groups[name])
            else:
                groups[name].pack(fill="x", pady=4)
        parent = groups[name]
        row = ttk.Frame(parent)
        row.pack(fill="x")
        shown = ("on" if mod.default else "off") if mod.kind == "bool" else mod.default
        stock = f"stock: {shown}{mod.unit}" if mod.kind != "leds" else ""
        if mod.kind == "bool":
            var = tk.BooleanVar(value=mod.default)
            ttk.Checkbutton(row, text=mod.title, variable=var).pack(side="left")
        elif mod.kind == "int":
            ttk.Label(row, text=mod.title + ":").pack(side="left")
            var = tk.IntVar(value=mod.default)
            value_label = ttk.Label(row, width=6)
            scale = ttk.Scale(row, from_=mod.lo, to=mod.hi, length=260,
                              command=lambda v, var=var, lab=value_label, u=mod.unit:
                              (var.set(round(float(v))), lab.configure(text=f"{var.get()}{u}")))
            scale.set(mod.default)
            scale.pack(side="left", padx=6)
            value_label.configure(text=f"{mod.default}{mod.unit}")
            value_label.pack(side="left")
            var.scale = scale
        elif mod.kind == "choice":
            ttk.Label(row, text=mod.title + ":").pack(side="left")
            var = tk.StringVar(value=str(mod.default))
            labels = [str(c) if not (mod.key == "idle_off_min" and c == 0) else "0 (never)"
                      for c in mod.choices]
            box = ttk.Combobox(row, values=labels, width=16, state="readonly")
            box.set(labels[mod.choices.index(mod.default)])
            box.bind("<<ComboboxSelected>>", lambda e, var=var, box=box, m=mod:
                     var.set(str(m.choices[box.current()])))
            box.pack(side="left", padx=6)
            var.box = box
        elif mod.kind == "text":
            ttk.Label(row, text=mod.title + ":").pack(side="left")
            var = tk.StringVar(value=mod.default)
            count = ttk.Label(row, width=8)
            entry = ttk.Entry(row, textvariable=var, width=18)
            entry.pack(side="left", padx=6)
            count.pack(side="left")

            def update_count(*_, var=var, count=count, limit=mod.hi):
                n = len(var.get())
                ok = 0 < n <= limit and all(32 <= ord(ch) < 127 for ch in var.get())
                count.configure(text=f"{n}/{limit}", foreground="#070" if ok else "#c00")
            var.trace_add("write", update_count)
            update_count()
        elif mod.kind == "leds":
            var = [tk.StringVar(value=c) for c in mod.default]
            ttk.Label(row, text=mod.title + ":").pack(side="left")
            for i, cvar in enumerate(var):
                button = tk.Button(row, width=3, bg=cvar.get(), relief="groove")

                def pick(cvar=cvar, button=button, i=i):
                    chosen = colorchooser.askcolor(cvar.get(), title=f"LED {i + 1}")[1]
                    if chosen:
                        cvar.set(chosen)
                        button.configure(bg=chosen)
                button.configure(command=pick)
                button.pack(side="left", padx=2)
                led_buttons.append(button)
        if stock and mod.kind != "text":
            ttk.Label(row, text=stock, foreground="#888").pack(side="left", padx=8)
        if mod.help:
            help_label(parent, mod.help)
        variables[mod.key] = (mod, var)

    show_adv = tk.BooleanVar(value=False)

    def toggle_advanced():
        for f in advanced_frames:
            if show_adv.get():
                f.pack(fill="x", pady=4, before=impossible)
            else:
                f.pack_forget()
    adv_row = ttk.Frame(body)
    adv_row.pack(fill="x", pady=(8, 2))
    ttk.Checkbutton(adv_row, text="Show advanced options (new code or unclear effect; not for the "
                    "first test)", variable=show_adv, command=toggle_advanced).pack(anchor="w")

    impossible = ttk.LabelFrame(body, text="Not possible yet (screen chip)", padding=6)
    impossible.pack(fill="x", pady=4)
    for title, text in NOT_POSSIBLE:
        ttk.Label(impossible, text=title, font=("Segoe UI", 9, "bold")).pack(anchor="w")
        help_label(impossible, text)

    def collect():
        settings = {}
        for key, (mod, var) in variables.items():
            if mod.experimental and not show_adv.get():
                continue
            if mod.kind == "leds":
                value = [v.get() for v in var]
            elif mod.kind == "choice":
                value = mod.choices[[str(c) for c in mod.choices].index(var.get())]
            else:
                value = var.get()
            if value != mod.default:
                settings[key] = value
        return settings

    def reset():
        for key, (mod, var) in variables.items():
            if mod.kind == "leds":
                for v, c, b in zip(var, mod.default, led_buttons):
                    v.set(c)
                    b.configure(bg=c)
            elif mod.kind == "choice":
                var.set(str(mod.default))
                var.box.current(mod.choices.index(mod.default))
            elif mod.kind == "int":
                var.scale.set(mod.default)
            else:
                var.set(mod.default)
        passthrough.set(True)

    bottom = ttk.Frame(root, padding=8)
    bottom.pack(fill="x")
    log = tk.Text(bottom, height=5, wrap="word")

    def do_build():
        settings = collect()
        log.delete("1.0", "end")
        try:
            exe, report = build(src.get(), settings, passthrough.get())
        except Exception as error:  # show every failure in the window
            log.insert("end", f"Not built: {error}\n")
            return
        if not report:
            log.insert("end", "Nothing to change: everything is stock.\n")
            return
        out = filedialog.asksaveasfilename(
            initialdir=str(ROOT / "updater"), initialfile="ManbaOne_V2.21_custom.exe",
            defaultextension=".exe", filetypes=[("Updater", "*.exe")])
        if not out:
            return
        try:
            sha = write_output(out, exe, settings, passthrough.get(), report)
        except Exception as error:
            log.insert("end", f"Not written: {error}\n")
            return
        log.insert("end", f"Wrote {out}\nSHA-256 {sha}\nEvery checksum verified; the image was "
                   "decoded again and matches.\nChanges:\n" + "".join(f"  - {r}\n" for r in report))
        log.insert("end", "\nTo flash: controller off, hold LS, plug in, run the new .exe. To go back: "
                   "ManbaOne_V2.21_modded_to_update_already_updated.exe.\n")
        messagebox.showinfo("Built", f"Wrote {Path(out).name}\n\n{len(report)} change(s). Settings saved "
                            "next to it as .json.")

    buttons = ttk.Frame(bottom)
    buttons.pack(fill="x")
    ttk.Button(buttons, text="Build patched updater...", command=do_build).pack(side="left")
    ttk.Button(buttons, text="Reset to stock", command=reset).pack(side="left", padx=6)
    ttk.Label(buttons, text="Builds a file only. Nothing is sent to the controller.",
              foreground="#555").pack(side="left", padx=10)
    log.pack(fill="x", pady=(6, 0))
    root.mainloop()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--settings", type=Path, help="JSON settings file; builds without a window")
    parser.add_argument("--out", type=Path, help="new updater .exe to write")
    parser.add_argument("--source", type=Path, default=STOCK_UPDATER, help="stock ManbaOne_V2.21.exe")
    parser.add_argument("--no-passthrough", action="store_true", help="leave out the macro pass-through patch")
    parser.add_argument("--list", action="store_true", help="list the settings keys and exit")
    args = parser.parse_args(argv)
    if args.list:
        for m in mods.MODS:
            extra = f" {m.lo}-{m.hi}" if m.kind == "int" else (f" {m.choices}" if m.kind == "choice" else "")
            print(f"{m.key:22} {m.kind}{extra}  default {m.default!r}{'  [advanced]' if m.experimental else ''}")
        return 0
    if args.settings is None:
        run_gui()
        return 0
    if args.out is None:
        parser.error("--settings needs --out")
    settings = json.loads(args.settings.read_text())
    settings = settings.get("settings", settings)
    try:
        exe, report = build(args.source, settings, not args.no_passthrough)
        sha = write_output(args.out, exe, settings, not args.no_passthrough, report)
    except Exception as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print("\n".join(f"  - {r}" for r in report))
    print(f"Wrote {args.out}\nSHA-256 {sha}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
