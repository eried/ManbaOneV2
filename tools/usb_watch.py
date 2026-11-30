#!/usr/bin/env python3
"""Watch USB/PnP devices come and go while you try each button, one by one.

Made to look for the Manba screen chip's USB mode (a JieLi "BR25 UDISK"):
it walks you through plugging the controller in while holding each button,
prints every device that appears or disappears (name, class, VID:PID) as it
happens, logs everything to a .jsonl file and prints a summary at the end.
Windows only. Standard library only. It only reads Windows' device list; it
never opens, writes to or formats any device.

  python tools/usb_watch.py                       # guided, default button list
  python tools/usb_watch.py --buttons "A,B,Home"  # your own list
  python tools/usb_watch.py --watch               # no steps, just print changes

Keys while a step runs: Enter = done, next step   r = redo this step
                        s = skip   n = add a step with your own name   q = quit
"""

import argparse
import ctypes
import datetime
import json
import msvcrt
import re
import sys
import time
from ctypes import wintypes
from pathlib import Path

DEFAULT_BUTTONS = [
    "(nothing held)", "Home", "Capture/Share", "- (Select)", "+ (Start)",
    "A", "B", "X", "Y", "Up", "Down", "Left", "Right",
    "LB", "RB", "LT", "RT", "LS (click)", "RS (click)",
    "M1", "M2", "M3", "M4",
]

KNOWN = {
    "045E:028E": "Manba normal mode (Xbox 360 / XInput)",
    "8087:1024": "Manba main-chip update mode (\"Gamepad Updater\" disk)",
    "4C4A:2342": "*** JIELI BOOTLOADER *** (listed by BETOP's PC client)",
    "4C4A:3442": "*** JIELI BOOTLOADER *** (listed by BETOP's PC client)",
}
# Heuristic only: names JieLi's tools and firmware use, and JieLi's usual USB vendor ID.
JIELI = re.compile(r"JIELI|BR2\d|UDISK|VID_4C4A|\bJL\b", re.I)

# ----------------------------------------------------------------------------- cfgmgr32
cm = ctypes.WinDLL("cfgmgr32")
CR_SUCCESS, CR_BUFFER_SMALL = 0, 0x1A
CM_GETIDLIST_FILTER_PRESENT = 0x100
CM_DRP_DEVICEDESC, CM_DRP_HARDWAREID, CM_DRP_CLASS, CM_DRP_FRIENDLYNAME = 0x1, 0x2, 0x8, 0xD

cm.CM_Get_Device_ID_List_SizeW.argtypes = [ctypes.POINTER(wintypes.ULONG), wintypes.LPCWSTR, wintypes.ULONG]
cm.CM_Get_Device_ID_ListW.argtypes = [wintypes.LPCWSTR, ctypes.c_void_p, wintypes.ULONG, wintypes.ULONG]
cm.CM_Locate_DevNodeW.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.LPCWSTR, wintypes.ULONG]
cm.CM_Get_DevNode_Registry_PropertyW.argtypes = [
    wintypes.DWORD, wintypes.ULONG, ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p,
    ctypes.POINTER(wintypes.ULONG), wintypes.ULONG]


def present_ids():
    """Instance IDs of every device Windows currently has present."""
    for _ in range(5):
        size = wintypes.ULONG()
        if cm.CM_Get_Device_ID_List_SizeW(ctypes.byref(size), None, CM_GETIDLIST_FILTER_PRESENT):
            continue
        buf = ctypes.create_unicode_buffer(size.value)
        r = cm.CM_Get_Device_ID_ListW(None, buf, size.value, CM_GETIDLIST_FILTER_PRESENT)
        if r == CR_SUCCESS:
            return {s for s in ctypes.wstring_at(buf, size.value).split("\0") if s}
        if r != CR_BUFFER_SMALL:
            break
    raise OSError("CM_Get_Device_ID_ListW failed")


def _prop(devinst, prop):
    size = wintypes.ULONG(0)
    rtype = wintypes.ULONG()
    cm.CM_Get_DevNode_Registry_PropertyW(devinst, prop, ctypes.byref(rtype), None, ctypes.byref(size), 0)
    if not size.value:
        return ""
    buf = ctypes.create_string_buffer(size.value)
    if cm.CM_Get_DevNode_Registry_PropertyW(devinst, prop, ctypes.byref(rtype), buf, ctypes.byref(size), 0):
        return ""
    text = buf.raw.decode("utf-16-le", "replace")
    parts = [p for p in text.split("\0") if p]
    return ";".join(parts)


def describe(instance_id):
    info = {"id": instance_id, "name": "", "class": "", "hwid": "", "vidpid": ""}
    devinst = wintypes.DWORD()
    if cm.CM_Locate_DevNodeW(ctypes.byref(devinst), instance_id, 0) == CR_SUCCESS:
        info["name"] = _prop(devinst, CM_DRP_FRIENDLYNAME) or _prop(devinst, CM_DRP_DEVICEDESC)
        info["class"] = _prop(devinst, CM_DRP_CLASS)
        info["hwid"] = _prop(devinst, CM_DRP_HARDWAREID)
    m = re.search(r"VID_([0-9A-F]{4})&PID_([0-9A-F]{4})", instance_id + " " + info["hwid"], re.I)
    if m:
        info["vidpid"] = f"{m.group(1)}:{m.group(2)}".upper()
    return info


def tag(info):
    blob = " ".join(info.values())
    if JIELI.search(blob):
        return "*** POSSIBLE JIELI / BR25 ***"
    return KNOWN.get(info["vidpid"], "")


# ----------------------------------------------------------------------------- watching
class Watcher:
    def __init__(self, log_path):
        self.cache = {}
        self.current = present_ids()
        for i in self.current:
            self.cache[i] = describe(i)
        self.t0 = time.monotonic()
        self.log = open(log_path, "a", encoding="utf-8")
        self.write({"event": "baseline", "count": len(self.current)})

    def write(self, rec):
        rec = {"time": datetime.datetime.now().isoformat(timespec="milliseconds"), **rec}
        self.log.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self.log.flush()

    def poll(self, step):
        """Print and log changes since the last poll; return the arrivals."""
        now = present_ids()
        added, removed = now - self.current, self.current - now
        self.current = now
        arrivals = []
        for i in sorted(added):
            info = self.cache[i] = describe(i)
            arrivals.append(info)
            self.show("+", info, step)
        for i in sorted(removed):
            self.show("-", self.cache.get(i) or {"id": i, "name": "", "class": "", "hwid": "", "vidpid": ""}, step)
        return arrivals

    def show(self, sign, info, step):
        t = time.monotonic() - self.t0
        label = tag(info)
        vp = info["vidpid"] or "----:----"
        line = f"  {t:8.2f}s {sign} {vp}  {info['class'] or '?':<14} {info['name'] or info['id']}"
        if label:
            line += f"   <- {label}"
        print(line, flush=True)
        if "JIELI" in label:
            print("\a" + "!" * 70 + f"\n  {info['id']}\n  hwid: {info['hwid']}\n" + "!" * 70, flush=True)
        self.write({"event": "arrive" if sign == "+" else "remove", "step": step, **info})


def read_key():
    if not msvcrt.kbhit():
        return None
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        msvcrt.getwch()
        return None
    return "enter" if ch in ("\r", "\n") else ch.lower()


def run_step(w, name, interval):
    print(f"\n=== {name} ===")
    if name == "(nothing held)":
        print("  Controller off and unplugged. Plug it in, wait 10 s on the charging screen.")
    else:
        print(f"  Controller off and unplugged. Hold {name}, plug it in, and keep holding")
        print("  for at least 10 s on the charging screen (covers the 4 s 'mode' hold).")
    print("  Enter = done   r = redo   s = skip   n = new step   q = quit")
    w.write({"event": "step", "step": name})
    arrivals = []
    while True:
        arrivals += w.poll(name)
        key = read_key()
        if key in ("enter", "r", "s", "n", "q"):
            return key, arrivals
        time.sleep(interval)


def summary(results):
    print("\n" + "=" * 70 + "\nSummary (devices that appeared during each step)\n" + "=" * 70)
    for name, arrivals in results:
        if arrivals is None:
            print(f"{name:<18} skipped")
            continue
        seen = {}
        for a in arrivals:
            key = a["vidpid"] or a["class"] or "?"
            seen.setdefault(key, a)
        if not seen:
            print(f"{name:<18} nothing appeared")
            continue
        first = True
        for key, a in seen.items():
            label = tag(a)
            print(f"{name if first else '':<18} {key:<10} {a['name'] or a['class']}" + (f"  <- {label}" if label else ""))
            first = False


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--buttons", help="comma-separated steps (default: every Manba button)")
    p.add_argument("--log", default=None, help="log file (default usb_watch_<date>.jsonl)")
    p.add_argument("--interval", type=float, default=0.2, help="seconds between polls (default 0.2)")
    p.add_argument("--watch", action="store_true", help="just print changes until q")
    args = p.parse_args(argv)
    if sys.platform != "win32":
        sys.exit("Windows only.")

    log = Path(args.log or f"usb_watch_{datetime.datetime.now():%Y%m%d_%H%M%S}.jsonl")
    w = Watcher(log)
    print(f"Baseline: {len(w.current)} devices present. Logging to {log}")

    if args.watch:
        print("Watching. q = quit")
        while read_key() != "q":
            w.poll("watch")
            time.sleep(args.interval)
        return

    steps = [s.strip() for s in args.buttons.split(",")] if args.buttons else list(DEFAULT_BUTTONS)
    results, i = [], 0
    try:
        while i < len(steps):
            key, arrivals = run_step(w, steps[i], args.interval)
            if key == "q":
                results.append((steps[i], arrivals))
                break
            if key == "r":
                continue
            if key == "n":
                results.append((steps[i], arrivals))
                steps.insert(i + 1, input("\n  Name of the new step (e.g. 'Home+LS'): ").strip() or "custom")
            else:
                results.append((steps[i], None if key == "s" else arrivals))
            i += 1
    except KeyboardInterrupt:
        pass
    summary(results)
    print(f"\nFull log: {log.resolve()}")


if __name__ == "__main__":
    main()
