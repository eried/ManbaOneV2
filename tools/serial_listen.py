#!/usr/bin/env python3
"""Listen to the Manba screen link (or any 3.3 V serial line) with a USB-serial adapter. Read only.

The port is opened for reading only, so nothing is ever sent. Every byte is logged with its time;
main -> screen status frames (55 AA, 21 bytes) and screen -> main commands (A5 5A) are decoded,
and runs of printable text (a boot log, for example) are shown as text.

Wiring (controller on its own battery): adapter GND to the GND pad, adapter RX to TX1 (later
RX1). Leave the adapter's TX and VCC unconnected.

  python tools/serial_listen.py --list                 # which COM ports exist
  python tools/serial_listen.py COM5                   # 115200 baud, Ctrl+C to stop
  python tools/serial_listen.py COM5 --baud 1000000    # JieLi debug logs often use 1 Mbaud
Windows only. Standard library only.
"""

import argparse
import ctypes
import datetime
import sys
from ctypes import wintypes
from pathlib import Path

COMMANDS = {0x01: "LED settings", 0x02: "rumble", 0x04: "turbo", 0x05: "button mapping", 0x06: "stick response",
            0x07: "deadzone record", 0x08: "macro", 0x09: "USB mode", 0x0A: "controller mode",
            0x0B: "calibration", 0x0C: "battery level", 0x0D: "menu open", 0x0E: "motion settings",
            0xF0: "power off", 0xFF: "factory reset"}


def list_ports():
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM")
    except OSError:
        return []
    ports, i = [], 0
    while True:
        try:
            name, value, _ = winreg.EnumValue(key, i)
        except OSError:
            break
        ports.append((value, name))
        i += 1
    return sorted(ports)


class DCB(ctypes.Structure):
    _fields_ = [("DCBlength", wintypes.DWORD), ("BaudRate", wintypes.DWORD), ("fBits", wintypes.DWORD),
                ("wReserved", wintypes.WORD), ("XonLim", wintypes.WORD), ("XoffLim", wintypes.WORD),
                ("ByteSize", ctypes.c_ubyte), ("Parity", ctypes.c_ubyte), ("StopBits", ctypes.c_ubyte),
                ("XonChar", ctypes.c_char), ("XoffChar", ctypes.c_char), ("ErrorChar", ctypes.c_char),
                ("EofChar", ctypes.c_char), ("EvtChar", ctypes.c_char), ("wReserved1", wintypes.WORD)]


class COMMTIMEOUTS(ctypes.Structure):
    _fields_ = [(n, wintypes.DWORD) for n in ("ReadIntervalTimeout", "ReadTotalTimeoutMultiplier",
                                              "ReadTotalTimeoutConstant", "WriteTotalTimeoutMultiplier",
                                              "WriteTotalTimeoutConstant")]


def open_port(port, baud):
    """A read-only handle to ``port`` at ``baud`` 8N1."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    GENERIC_READ, OPEN_EXISTING = 0x80000000, 3
    h = k32.CreateFileW(rf"\\.\{port}", GENERIC_READ, 0, None, OPEN_EXISTING, 0, None)
    if h in (None, wintypes.HANDLE(-1).value):
        raise OSError(f"cannot open {port}: {ctypes.FormatError(ctypes.get_last_error())}")
    dcb = DCB()
    dcb.DCBlength = ctypes.sizeof(DCB)
    if not k32.GetCommState(wintypes.HANDLE(h), ctypes.byref(dcb)):
        raise OSError(f"{port}: GetCommState failed")
    if not k32.BuildCommDCBW(f"baud={baud} parity=N data=8 stop=1", ctypes.byref(dcb)):
        raise OSError(f"{port}: unsupported baud rate {baud}")
    if not k32.SetCommState(wintypes.HANDLE(h), ctypes.byref(dcb)):
        raise OSError(f"{port}: SetCommState failed")
    timeouts = COMMTIMEOUTS(50, 0, 200, 0, 0)
    k32.SetCommTimeouts(wintypes.HANDLE(h), ctypes.byref(timeouts))
    return k32, h


def read_chunks(k32, h):
    buf = ctypes.create_string_buffer(4096)
    got = wintypes.DWORD()
    while True:
        if not k32.ReadFile(wintypes.HANDLE(h), buf, len(buf), ctypes.byref(got), None):
            raise OSError(ctypes.FormatError(ctypes.get_last_error()))
        yield buf.raw[:got.value]


def decode_status(f):
    """A 21-byte 55 AA frame from the main chip."""
    if len(f) != 21 or sum(f[:20]) & 0xFF != f[20]:
        return None
    return (f"status: battery {f[2]}%, charge {f[3]}, usb mode {f[4]:#x}, link {f[5]}, mode {f[6]}, "
            f"sticks {f[8]} {f[9]} {f[10]} {f[11]}, buttons {f[12:16].hex()}, LT {f[16]}%, RT {f[17]}%")


class Parser:
    """Split the byte stream into known frames and text; everything else is shown as hex."""

    def __init__(self):
        self.buf = b""

    def feed(self, data):
        self.buf += data
        out = []
        while self.buf:
            b = self.buf
            if b[:2] == b"\x55\xaa":
                if len(b) < 21:
                    break
                text = decode_status(b[:21])
                if text:
                    out.append(("55AA", b[:21], text))
                    self.buf = b[21:]
                    continue
            if b[:2] == b"\xa5\x5a":
                if len(b) < 5:
                    break
                n = b[4]
                if len(b) < 6 + n:
                    break
                frame = b[:6 + n]
                name = COMMANDS.get(frame[3], "unknown command")
                out.append(("A55A", frame, f"command {frame[3]:#04x} {name}, payload {frame[5:5 + n].hex(' ')}"))
                self.buf = b[6 + n:]
                continue
            # printable text up to a newline
            k = 0
            while k < len(b) and (32 <= b[k] < 127 or b[k] in (9, 10, 13)):
                k += 1
            if k >= 4 and (k < len(b) or b[k - 1:k] == b"\n"):
                out.append(("TEXT", b[:k], b[:k].decode("ascii").rstrip()))
                self.buf = b[k:]
                continue
            if k == len(b):
                break                                     # text still arriving
            nxt = min([i for i in (b.find(b"\x55\xaa", 1), b.find(b"\xa5\x5a", 1)) if i > 0] or [len(b)])
            out.append(("RAW", b[:nxt], b[:nxt].hex(" ")))
            self.buf = b[nxt:]
        return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("port", nargs="?", help="COM port, for example COM5")
    p.add_argument("--baud", type=int, default=115200)
    p.add_argument("--list", action="store_true", help="list the COM ports and exit")
    p.add_argument("--log", default=None, help="raw log file (default serial_<port>_<time>.log)")
    p.add_argument("--all", action="store_true", help="also print every repeated status frame")
    args = p.parse_args(argv)
    if sys.platform != "win32":
        sys.exit("Windows only.")
    if args.list or not args.port:
        ports = list_ports()
        print("\n".join(f"{port}  ({dev})" for port, dev in ports) or "No COM ports found.")
        return
    k32, h = open_port(args.port, args.baud)
    log = Path(args.log or f"serial_{args.port}_{datetime.datetime.now():%Y%m%d_%H%M%S}.log")
    print(f"Listening on {args.port} at {args.baud} baud (read only). Raw log: {log}. Ctrl+C to stop.")
    parser, last_status, seen = Parser(), None, 0
    with open(log, "w", encoding="utf-8") as f:
        try:
            for chunk in read_chunks(k32, h):
                if not chunk:
                    continue
                now = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
                f.write(f"{now} {chunk.hex(' ')}\n")
                f.flush()
                for kind, raw, text in parser.feed(chunk):
                    if kind == "55AA" and not args.all and text == last_status:
                        seen += 1
                        continue
                    if kind == "55AA":
                        last_status = text
                    print(f"{now} {kind:4} {text}" + (f"  (+{seen} same)" if seen else ""), flush=True)
                    seen = 0
        except KeyboardInterrupt:
            pass
        finally:
            k32.CloseHandle(wintypes.HANDLE(h))
    print(f"Stopped. Raw log: {log.resolve()}")


if __name__ == "__main__":
    main()
