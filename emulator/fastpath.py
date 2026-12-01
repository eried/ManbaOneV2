"""Python stand-ins for hot firmware routines that only wiggle pins, so the emulator runs near real time.

The motion sensor is read over a bit-banged I2C bus (SDA PA2, SCL PA4): about 100 000 register
accesses a second, each a trip from the emulated CPU into Python, plus the routines' delay loops.
These stand-ins set the port registers the same way, in the same order, without the delays, and hand
each change of the lines to the I2C model (i2c.py), so it sees the same bus. START, STOP and the
transaction logic still run as firmware.

The input routine also switches LB / RB (the same two pins) between reading the buttons and the bus
on every pass of the main loop, through two small helpers: 16 register accesses a pass. Their
stand-ins make the same accesses through the register models directly.

Each stand-in checks on its first call that the code at its address is the stock routine (a hash of
its bytes, in RAM once the firmware has booted); if not, the firmware's own code runs.
"""

import hashlib

from unicorn import UC_HOOK_BLOCK

import core

PA_DATA, PA_DIR = 0x608, 0x60C
SDA, SCL = 1 << 2, 1 << 4
ACK_RESULT = 0x1175A             # the write routine leaves the sensor's ACK bit here (0 = ACK)

# address -> (bytes hashed, sha1 prefix)
READ_BYTE = 0x14E7E              # i2c_read_byte(nack): 8 bits in, then ACK (0) or NACK (1); returns the byte
WRITE_BYTE = 0x14FB2             # i2c_write_byte(b): 8 bits out, then samples the ACK into ACK_RESULT
PINS_READ = 0x10016C1A           # LB / RB pins as inputs with the pull-downs on, to read the buttons
PINS_BUS = 0x10016C48            # back to outputs, high, with the pull-ups: an idle I2C bus
STOCK = {READ_BYTE: (0x112, "59611a573e2b838d"), WRITE_BYTE: (0xF4, "b644dd4ece5c8e2c"),
         PINS_READ: (0x2E, "92b74303fa08ea2a"), PINS_BUS: (0x2E, "d3d7bb86f6db3e6e")}
PA_PU, PA_PD = 0x61C, 0x620


class FastPath:
    def __init__(self, machine, sfr, board):
        self.m, self.sfr, self.board = machine, sfr, board
        self.regs = sfr.regs
        self.lines = None                # (SCL, SDA) as last handed to the I2C model
        self.ok = {}                     # address -> True (stand-in) / False (firmware code)
        self.calls = 0
        for addr, fn in ((READ_BYTE, self.read_byte), (WRITE_BYTE, self.write_byte),
                         (PINS_READ, self.pins_read), (PINS_BUS, self.pins_bus)):
            self._install(addr, fn)

    def _install(self, addr, fn):
        def hook(uc, address, size, user):
            ok = self.ok.get(addr)
            if ok is None:
                n, want = STOCK[addr]
                ok = self.ok[addr] = hashlib.sha1(self.m.read(addr, n)).hexdigest()[:16] == want
            if ok:
                self.calls += 1
                fn()
                uc.reg_write(core.REG["pc"], self.m.reg("ra"))
        self.m.uc.hook_add(UC_HOOK_BLOCK, hook, begin=addr, end=addr)     # function entries

    # a read-modify-write of a port A register as the firmware does it; the I2C model sees the lines
    def _set(self, reg, bits):
        self.regs[reg] = self.regs.get(reg, 0) | bits
        self._bus()

    def _clear(self, reg, bits):
        self.regs[reg] = self.regs.get(reg, 0) & ~bits
        self._bus()

    def _bus(self):
        lines = (self._level(4), self._level(2))
        if lines != self.lines:          # the model only reacts to a change of the lines
            self.lines = lines
            self.board.i2c.update(*lines)

    def _level(self, bit):
        """Board.master_level("A", bit), from the registers directly."""
        r = self.regs
        if not r.get(PA_DIR, 0) >> bit & 1:                     # output: the latch
            return r.get(PA_DATA, 0) >> bit & 1
        b = self.board
        mask, levels = b._ext.get("A") or b._driven("A")
        if mask >> bit & 1:                                    # LB / RB share these pins
            return levels >> bit & 1
        if (r.get(0x61C, 0) | r.get(0x624, 0)) >> bit & 1:     # pull-up
            return 1
        return 0 if r.get(0x620, 0) >> bit & 1 else 1

    def _sda(self):
        return self.board.level("A", 2)

    def read_byte(self):
        self.lines = None                # the firmware may have moved the lines since the last call
        nack = self.m.reg("a0") & 0xFF
        self.regs[0x530] = 1
        self._set(PA_DIR, SDA)           # release SDA
        self._set(PA_DIR, SCL)           # SCL high (the firmware waits here for clock stretching)
        self._set(PA_DATA, SCL)
        self._clear(PA_DIR, SCL)
        b = self._sda()
        self._clear(PA_DATA, SCL)
        for _ in range(7):
            self._set(PA_DATA, SCL)
            b = b << 1 | self._sda()
            self._clear(PA_DATA, SCL)
        (self._set if nack else self._clear)(PA_DATA, SDA)
        self._clear(PA_DIR, SDA)         # drive the ACK / NACK
        self._set(PA_DATA, SCL)
        self._clear(PA_DATA, SCL)
        self.m.reg("a0", b & 0xFF)

    def write_byte(self):
        self.lines = None
        b = self.m.reg("a0") & 0xFF
        self.regs[0x530] = 1
        for k in range(8):
            (self._set if b >> (7 - k) & 1 else self._clear)(PA_DATA, SDA)
            self._set(PA_DATA, SCL)
            self._clear(PA_DATA, SCL)
        self._set(PA_DIR, SDA)           # release SDA for the ACK
        self._set(PA_DIR, SCL)
        self._set(PA_DATA, SCL)
        self._clear(PA_DIR, SCL)
        self.m.w8(ACK_RESULT, self._sda())
        self._clear(PA_DATA, SCL)
        self._set(PA_DATA, SDA)
        self._clear(PA_DIR, SDA)
        self.m.reg("a0", 0)

    # lw / andi or ori / sw on each register, as the firmware does: through the register models, so
    # a read of the data register gives the pin levels and every write reaches the board
    def _rmw(self, reg, set_=0, clear=0):
        sfr = self.sfr
        sfr.write(reg, 4, (sfr.read(reg, 4, 0) | set_) & ~clear, 0)

    def pins_read(self):
        both = SDA | SCL
        self._rmw(PA_DATA, clear=both)
        self._rmw(PA_PU, clear=both)
        self._rmw(PA_PD, set_=both)
        self._rmw(PA_DIR, set_=both)

    def pins_bus(self):
        both = SDA | SCL
        self._rmw(PA_DATA, set_=both)
        self._rmw(PA_PU, set_=both)
        self._rmw(PA_PD, clear=both)
        self._rmw(PA_DIR, clear=both)
