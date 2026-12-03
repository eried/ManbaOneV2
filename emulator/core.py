"""Manba One V2 main chip emulator: the real V2.21 firmware (or a modded one) on Unicorn.

The CPU runs the firmware unchanged. Around it:
* the mask ROM (not in the image) is replaced by Python stand-ins for the routines the firmware
  calls (memset, memcpy, printf, ...); every ROM address holds `c.jr ra` and a hook does the work;
* hardware registers (SFRs, 0x000-0xfff) are Python models (peripherals.py); unknown ones are
  logged and read as 0 so the firmware's needs show up;
* interrupts are delivered as calls into their handlers between slices of execution.

Hooks: time is sliced by instruction count, and with the count on Unicorn checks every instruction
against every code hook (about 3 ns per hook per instruction). So the emulator's own hooks are block
hooks wherever they can be: they run when a translated block starts at their address and cost nothing
anywhere else. That holds for addresses only reached by a jump, a call or a return (function entries,
return points); an address code can run into from the instruction before needs a code hook.

Nothing here talks to a controller.
"""

import struct
import sys
from pathlib import Path

from unicorn import (UC_ARCH_RISCV, UC_HOOK_BLOCK, UC_HOOK_CODE, UC_HOOK_INTR, UC_HOOK_MEM_INVALID,
                     UC_MODE_RISCV32, Uc, UcError)
from unicorn import riscv_const as R
from unicorn.unicorn_py3.unicorn import MMIO_READ_CFUNC, MMIO_WRITE_CFUNC, uclib

ROOT = Path(__file__).resolve().parent.parent
FROZEN = getattr(sys, "frozen", False)           # the emulator .exe (PyInstaller)
sys.path.insert(0, str(ROOT / "tools"))
STOCK = Path(sys._MEIPASS) / "ManbaOne_V2.21.exe" if FROZEN else ROOT / "updater" / "ManbaOne_V2.21.exe"

FLASH = 0x10000000
SFR_END = 0x10000                # hardware registers up to the start of RAM
RAM, RAM_END = 0x10000, 0x80000
ROM, ROM_END = 0x80000, 0x90000
XRAM, XRAM_SIZE = 0x11000000, 0x10000
STOP = ROM_END - 0x10            # return address that ends a call() (a `c.jr ra` that is never reached)

REG = {name: getattr(R, f"UC_RISCV_REG_{name.upper()}") for name in
       ("zero ra sp gp tp t0 t1 t2 s0 s1 a0 a1 a2 a3 a4 a5 a6 a7 s2 s3 s4 s5 s6 s7 s8 s9 s10 s11 "
        "t3 t4 t5 t6 pc").split()}


def load_xcod(path=None):
    """The decoded XCOD of an updater .exe or FOT image (the stock V2.21 updater by default)."""
    import firmware_tool
    from bluetrum import unpack_fot
    path = Path(path) if path else STOCK
    return bytes(unpack_fot(firmware_tool.load_fot(path.read_bytes()))["sections"]["XCOD"]["data"])


class Halt(Exception):
    pass


class Machine:
    def __init__(self, xcod, sfr=None, log=print):
        self.log = log
        self.uc = uc = Uc(UC_ARCH_RISCV, UC_MODE_RISCV32)
        size = (len(xcod) + 0xFFF) & ~0xFFF
        self.flash_size = len(xcod)
        uc.mem_map(FLASH, size)
        uc.mem_write(FLASH, xcod)
        uc.mem_map(RAM, RAM_END - RAM)
        uc.mem_map(XRAM, XRAM_SIZE)       # a second RAM block the firmware points into [I: BT/USB buffers]
        uc.mem_map(ROM, ROM_END - ROM)
        uc.mem_write(ROM, b"\x82\x80" * ((ROM_END - ROM) // 2))        # c.jr ra everywhere
        self.sfr = sfr
        self._map_sfrs()
        uc.hook_add(UC_HOOK_BLOCK, self._rom_hook, begin=ROM, end=ROM_END - 1)   # every ROM call is a jump in
        uc.hook_add(UC_HOOK_MEM_INVALID, self._bad_access)
        uc.hook_add(UC_HOOK_INTR, self._trap)
        self.custom_ops = {}
        self.fault = None
        self.rom_funcs = dict(ROM_FUNCS)   # this machine's ROM stand-ins (address -> fn(machine))
        self.rom_calls = {}
        self.rom_trace = None      # a list to record every ROM call (addr, ra, a0-a5)
        self.unknown_rom = {}
        self.hooks = {}          # flash/RAM address -> fn(machine) run when the CPU gets there
        self.steps = 0
        self._fired_at, self._fired = None, set()   # the last block-hook address and its hooks that fired
        self._skip = set()                          # hooks that already had the visit the run stopped in

    # ------------------------------------------------------------------ registers and memory
    def reg(self, name, value=None):
        if value is None:
            return self.uc.reg_read(REG[name])
        self.uc.reg_write(REG[name], value & 0xFFFFFFFF)

    def read(self, addr, n):
        return bytes(self.uc.mem_read(addr, n))

    def write(self, addr, data):
        data = bytes(data)
        self.uc.mem_write(addr, data)
        if data:                                 # code already translated there must be redone
            self.uc.ctl_remove_cache(addr, addr + len(data))

    def u8(self, addr):
        return self.read(addr, 1)[0]

    def u16(self, addr):
        return struct.unpack("<H", self.read(addr, 2))[0]

    def u32(self, addr):
        return struct.unpack("<I", self.read(addr, 4))[0]

    def w8(self, addr, v):
        self.write(addr, bytes((v & 0xFF,)))

    def w16(self, addr, v):
        self.write(addr, struct.pack("<H", v & 0xFFFF))

    def w32(self, addr, v):
        self.write(addr, struct.pack("<I", v & 0xFFFFFFFF))

    def cstr(self, addr, limit=200):
        out = b""
        while len(out) < limit:
            c = self.read(addr + len(out), 1)
            if c == b"\0":
                break
            out += c
        return out.decode("latin-1")

    # ------------------------------------------------------------------ SFRs
    def _map_sfrs(self):
        """Hardware register accesses straight into the register models: a few hundred thousand a
        second, so one Python call each instead of Unicorn's wrappers. An error stops the run and
        comes out of emu_start, as with Unicorn's own hooks."""
        uc, sfr = self.uc, self.sfr

        def failed(e):
            if uc._hook_exception is None:
                uc._hook_exception = e
            uc.emu_stop()

        def read(handle, offset, size, user):
            try:
                if sfr is None:
                    return 0
                return sfr.read(offset, size, uc.reg_read(REG["pc"]) if sfr.trace else 0)
            except BaseException as e:
                failed(e)
                return 0

        def write(handle, offset, size, value, user):
            try:
                if sfr is not None:
                    sfr.write(offset, size, value, uc.reg_read(REG["pc"]) if sfr.trace else 0)
            except BaseException as e:
                failed(e)

        self._sfr_cbs = (MMIO_READ_CFUNC(read), MMIO_WRITE_CFUNC(write))     # kept alive with the machine
        status = uclib.uc_mmio_map(uc._uch, 0, SFR_END, self._sfr_cbs[0], None, self._sfr_cbs[1], None)
        if status:
            raise UcError(status)

    # ------------------------------------------------------------------ the mask ROM
    def _rom_hook(self, uc, addr, size, user):
        if addr == STOP:
            uc.emu_stop()
            return
        if not self._first_visit(addr, "rom"):
            return
        fn = self.rom_funcs.get(addr)
        self.rom_calls[addr] = self.rom_calls.get(addr, 0) + 1
        if self.rom_trace is not None:
            self.rom_trace.append((addr, self.reg("ra"), tuple(self.reg(r) for r in ("a0", "a1", "a2", "a3", "a4", "a5"))))
        if fn is None:
            if addr not in self.unknown_rom:
                self.log(f"rom: unknown routine {addr:#x} called from {self.reg('ra'):#x} "
                         f"(a0={self.reg('a0'):#x} a1={self.reg('a1'):#x} a2={self.reg('a2'):#x})")
            self.unknown_rom[addr] = self.unknown_rom.get(addr, 0) + 1
            self.reg("a0", 0)
            return
        fn(self)

    def _trap(self, uc, intno, user):
        """Bluetrum's own instructions (not standard RISC-V) trap as illegal: do them here."""
        pc = self.reg("pc") - 4          # Unicorn reports the PC after the faulting instruction
        w = self.u32(pc)
        op, rd, f3, rs1, rs2, f7 = w & 0x7F, (w >> 7) & 31, (w >> 12) & 7, (w >> 15) & 31, (w >> 20) & 31, w >> 25
        names = [k for k in REG if k not in ("pc",)]
        a = self.uc.reg_read(REG[names[rs1]]) if rs1 else 0
        b = self.uc.reg_read(REG[names[rs2]]) if rs2 else 0
        key = (op, f3, f7)
        fn = CUSTOM_OPS.get(key)
        custom = op == 0x57 or (op == 0x33 and f7 not in (0x00, 0x01, 0x20))   # Bluetrum's own encodings
        if fn is None and not custom:            # a real illegal instruction: the firmware crashed
            self.fault = f"illegal instruction {w:08x} at {pc:#x}"
            uc.emu_stop()
            return
        self.custom_ops[key] = self.custom_ops.get(key, 0) + 1
        if fn is None:
            if self.custom_ops[key] == 1:
                self.log(f"custom op {w:08x} (op {op:#x} f3 {f3} f7 {f7:#x}) at {pc:#x}: not known, gives 0")
            v = 0
        else:
            v = fn(a, b)
        if rd:
            self.uc.reg_write(REG[names[rd]], v & 0xFFFFFFFF)

    def _bad_access(self, uc, access, addr, size, value, user):
        self.log(f"bad access {access} at {addr:#x} size {size} pc {self.reg('pc'):#x} ra {self.reg('ra'):#x}")
        return False

    # ------------------------------------------------------------------ replacing firmware functions
    def replace(self, addr, fn):
        """Run fn(machine) instead of the firmware function at ``addr`` (an entry point, reached by a
        call); it returns to ra (set a0 for a result)."""
        def hook(uc, address, size, user):
            fn(self)
            uc.reg_write(REG["pc"], self.reg("ra"))
        return self.uc.hook_add(UC_HOOK_BLOCK, hook, begin=addr, end=addr)

    def watch(self, addr, fn, mid_block=False):
        """Call fn(machine) each time the CPU reaches ``addr`` (the firmware code still runs). The
        address must only be reached by a jump, a call or a return, unless ``mid_block`` (slower:
        a code hook). Returns a handle for unwatch()."""
        if mid_block:
            return self.uc.hook_add(UC_HOOK_CODE, lambda uc, a, s, u: fn(self), begin=addr, end=addr)

        token = object()

        def hook(uc, a, s, u):
            if self._first_visit(addr, token):
                fn(self)
        return self.uc.hook_add(UC_HOOK_BLOCK, hook, begin=addr, end=addr)

    def _first_visit(self, addr, token):
        """False when a block hook fires again for the same visit. A block hook runs as its block
        starts; if the slice's instruction count runs out right there, the first instruction has not
        run, and the next slice starts the block (and the hook) again. (A replace() hook moves the
        PC on, so it cannot repeat.)"""
        if token in self._skip:
            self._skip.discard(token)
            return False
        if addr != self._fired_at:
            self._fired_at, self._fired = addr, set()
        self._fired.add(token)
        return True

    def unwatch(self, handle):
        self.uc.hook_del(handle)

    # ------------------------------------------------------------------ running
    def run(self, start, until=None, count=0):
        """Run from ``start`` until ``until`` (or ``count`` instructions)."""
        self._fired_at, self._fired = None, set()
        try:
            self.uc.emu_start(start, until if until is not None else 0xFFFFFFFF, count=count)
        except UcError as e:
            raise Halt(f"{e} at pc {self.reg('pc'):#x} ra {self.reg('ra'):#x}") from None
        pc = self.reg("pc")                      # stopped where a hook just fired: it has had this visit
        self._skip = self._fired if pc == self._fired_at else set()
        if self.fault:
            raise Halt(self.fault)

    def call(self, addr, *args, count=5_000_000):
        """Call a firmware function as the CPU would and return a0 (registers other than a0-a7,
        t0-t6 and ra are saved by the callee per the ABI)."""
        saved = self.uc.context_save()           # the whole CPU state in one native call
        skip, self._skip = self._skip, set()     # the interrupted code's pending visit
        for name, v in zip(("a0", "a1", "a2", "a3", "a4", "a5"), args):
            self.reg(name, v)
        self.reg("ra", STOP)
        # The ROM hook stops at STOP. Not passed as emu_start's `until`: unicorn 2.1 leaks about
        # 360 bytes each time it stops there (two calls a millisecond, 44 MB per emulated minute).
        self.run(addr, None, count)
        if self.reg("pc") != STOP:
            raise Halt(f"call {addr:#x} did not return (pc {self.reg('pc'):#x})")
        out = self.reg("a0")
        self.uc.context_restore(saved)
        self._skip = skip
        return out


# ---------------------------------------------------------------------- ROM stand-ins
def _memset(m):
    dst, val, n = m.reg("a0"), m.reg("a1"), m.reg("a2")
    if n:
        m.write(dst, bytes((val & 0xFF,)) * n)


def _memcpy(m):
    dst, src, n = m.reg("a0"), m.reg("a1"), m.reg("a2")
    if n:
        m.write(dst, m.read(src, n))


def _printf(m):
    fmt = m.cstr(m.reg("a0"))
    args = [m.reg(r) for r in ("a1", "a2", "a3", "a4", "a5", "a6", "a7")]
    try:
        out, k = "", 0
        i = 0
        while i < len(fmt):
            if fmt[i] == "%" and i + 1 < len(fmt):
                j = i + 1
                while j < len(fmt) and fmt[j] in "0123456789-l.":
                    j += 1
                spec = fmt[i:j + 1]
                v = args[k] if k < len(args) else 0
                k += 1
                c = fmt[j]
                if c == "s":
                    out += m.cstr(v)
                elif c in "xX":
                    out += format(v, "x")
                elif c in "di":
                    out += str(v - (1 << 32) if v & 0x80000000 else v)
                elif c == "u":
                    out += str(v)
                elif c == "c":
                    out += chr(v & 0xFF)
                elif c == "%":
                    out += "%"
                    k -= 1
                else:
                    out += spec
                i = j + 1
            else:
                out += fmt[i]
                i += 1
        m.log("fw: " + out.rstrip("\n"))
    except Exception:  # a bad format string must not stop the machine
        m.log(f"fw: {fmt!r}")


ROM_FUNCS = {0x84040: _memset, 0x84044: _memcpy, 0x84004: _printf}


def _clz(a):
    return 32 - a.bit_length()


def _bitrev(a):
    return int(f"{a:032b}"[::-1], 2)


# Bluetrum custom instructions: (opcode, funct3, funct7) -> fn(rs1, rs2). Only clz is shown by the
# code (0x165da: 31 - clz = log2); the others are guesses that only feed Bluetooth key/ID mixing.
CUSTOM_OPS = {(0x33, 1, 0x08): lambda a, b: _clz(a),
              (0x57, 2, 0x58): lambda a, b: _bitrev(a)}       # [I]
