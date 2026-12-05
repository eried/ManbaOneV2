"""Python stand-ins for hot firmware routines that only wiggle pins, so the emulator runs near real time.

The motion sensor is read over a bit-banged I2C bus (SDA PA2, SCL PA4): about 100 000 register
accesses a second, each a trip from the emulated CPU into Python, plus the routines' delay loops.
These stand-ins leave the port registers as the routines do, without the delays, and hand each
change of the lines to the I2C model (i2c.py) in the same order, so it sees the same bus. START,
STOP and the transaction logic still run as firmware.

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

    # The byte routines only change PA_DIR and PA_DATA, so both are kept in local variables and
    # written back at the end. After each change the I2C model is handed the two lines if they moved,
    # as it would be through the register models.
    def _inputs(self):
        """(SCL, SDA) as they read while the pin is an input: LB / RB if held (they share the pins),
        else the pulls (Board.master_level, from the registers directly)."""
        r, b = self.regs, self.board
        mask, levels = b._ext.get("A") or b._driven("A")
        up, down = r.get(PA_PU, 0) | r.get(0x624, 0), r.get(PA_PD, 0)

        def level(bit):
            if mask >> bit & 1:
                return levels >> bit & 1
            return 1 if up >> bit & 1 or not down >> bit & 1 else 0
        return level(4), level(2)

    def read_byte(self):
        regs, i2c = self.regs, self.board.i2c
        update = i2c.update
        in_scl, in_sda = self._inputs()
        nack = self.m.reg("a0") & 0xFF
        regs[0x530] = 1
        d, data = regs.get(PA_DIR, 0), regs.get(PA_DATA, 0)
        d |= SDA                         # release SDA
        lines = (in_scl if d & SCL else data >> 4 & 1, in_sda)
        update(*lines)
        d |= SCL                         # SCL high (the firmware waits here for clock stretching)
        if lines[0] != in_scl:
            update(in_scl, in_sda)
        data |= SCL
        d &= ~SCL
        if in_scl != 1:
            update(1, in_sda)
        b = in_sda & i2c.out
        data &= ~SCL
        update(0, in_sda)
        for _ in range(7):               # SDA stays released: only the clock moves
            update(1, in_sda)
            b = b << 1 | in_sda & i2c.out
            update(0, in_sda)
        data = data | SDA if nack else data & ~SDA
        d &= ~SDA                        # drive the ACK / NACK
        sda = data >> 2 & 1
        if sda != in_sda:
            update(0, sda)
        update(1, sda)
        update(0, sda)
        regs[PA_DIR], regs[PA_DATA] = d, data & ~SCL
        self.m.reg("a0", b & 0xFF)

    def write_byte(self):
        regs, i2c = self.regs, self.board.i2c
        update = i2c.update
        in_scl, in_sda = self._inputs()
        b = self.m.reg("a0") & 0xFF
        regs[0x530] = 1
        d, data = regs.get(PA_DIR, 0), regs.get(PA_DATA, 0)
        lines = None

        def bus():
            nonlocal lines
            new = (in_scl if d & SCL else data >> 4 & 1, in_sda if d & SDA else data >> 2 & 1)
            if new != lines:
                lines = new
                update(*new)
        for k in range(8):
            data = data | SDA if b >> (7 - k) & 1 else data & ~SDA
            bus()
            data |= SCL
            bus()
            data &= ~SCL
            bus()
        d |= SDA                         # release SDA for the ACK
        bus()
        d |= SCL
        bus()
        data |= SCL
        bus()
        d &= ~SCL
        bus()
        self.m.w8(ACK_RESULT, in_sda & i2c.out)
        data &= ~SCL
        bus()
        data |= SDA
        bus()
        d &= ~SDA
        bus()
        regs[PA_DIR], regs[PA_DATA] = d, data
        self.m.reg("a0", 0)

    # lw / andi or ori / sw on each register, as the firmware does. A read of the data register gives
    # the pin levels and every write reaches the board (what the register models do for these four).
    def pins_read(self):
        regs, board = self.regs, self.board
        both = SDA | SCL
        regs[PA_DATA] = board.read_port("A") & ~both
        board.wrote("A")
        regs[PA_PU] = regs.get(PA_PU, 0) & ~both
        board.wrote("A")
        regs[PA_PD] = regs.get(PA_PD, 0) | both
        board.wrote("A")
        regs[PA_DIR] = regs.get(PA_DIR, 0) | both
        board.wrote("A")

    def pins_bus(self):
        regs, board = self.regs, self.board
        both = SDA | SCL
        regs[PA_DATA] = board.read_port("A") | both
        board.wrote("A")
        regs[PA_PU] = regs.get(PA_PU, 0) | both
        board.wrote("A")
        regs[PA_PD] = regs.get(PA_PD, 0) & ~both
        board.wrote("A")
        regs[PA_DIR] = regs.get(PA_DIR, 0) & ~both
        board.wrote("A")
