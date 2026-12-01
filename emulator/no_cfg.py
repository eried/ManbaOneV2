"""Clear Control Flow Guard in a built .exe's header: python emulator\\no_cfg.py the.exe

PyInstaller's launcher is built with CFG, and Windows then stops any call into code Unicorn writes at
run time (its JIT), so the frozen emulator dies at once (0xC0000409). python.exe itself has no CFG,
which is why the emulator works from source. This clears IMAGE_DLLCHARACTERISTICS_GUARD_CF (0x4000)
in the optional header; nothing else changes.
"""

import struct
import sys
from pathlib import Path

GUARD_CF = 0x4000


def clear_cfg(path):
    data = bytearray(Path(path).read_bytes())
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise ValueError(f"{path}: not a PE file")
    at = pe + 24 + 70                        # DllCharacteristics in the optional header (PE32 and PE32+)
    flags = struct.unpack_from("<H", data, at)[0]
    if flags & GUARD_CF:
        struct.pack_into("<H", data, at, flags & ~GUARD_CF)
        Path(path).write_bytes(data)
        return True
    return False


if __name__ == "__main__":
    for p in sys.argv[1:]:
        print(p, "CFG cleared" if clear_cfg(p) else "had no CFG")
