"""The motion sensor on the bit-banged I2C bus: SDA PA2, SCL PA4 (shared with LB / RB).

The firmware probes at boot (0x1001838e): 0x6A reg 0x0f = 0x69/0x6a (LSM6DS3 family), then 0x6B
reg 0x00 = 0x05 (QMI8658), then 0x68 reg 0x75 = 0x32/0x38. This models an LSM6DS3 at 0x6A: the
firmware sets CTRL1_XL = CTRL2_G = 0x6c (416 Hz, accel +-8 g, gyro 2000 dps) and reads 12 bytes
from 0x22 (gyro X Y Z, then accel X Y Z, little-endian).

Lines are open drain: a line is low if the master drives it low (output, latch 0) or the sensor
does; otherwise the pull-up holds it high.
"""

ADDR = 0x6A
WHO_AM_I = 0x69
ACCEL_LSB_G = 0.244e-3        # +-8 g
GYRO_LSB_DPS = 70e-3          # 2000 dps


class Lsm6:
    def __init__(self):
        self.regs = bytearray(0x80)
        self.regs[0x0F] = WHO_AM_I
        self.accel = (0.0, 0.0, 1.0)     # g; flat on a table: +1 g on Z
        self.gyro = (0.0, 0.0, 0.0)      # degrees per second
        self.reads = 0

    def read(self, reg):
        self.reads += 1
        if 0x22 <= reg <= 0x2D:
            values = [*self.gyro, *self.accel]
            lsb = [GYRO_LSB_DPS] * 3 + [ACCEL_LSB_G] * 3
            k = (reg - 0x22) // 2
            raw = max(-32768, min(32767, round(values[k] / lsb[k]))) & 0xFFFF
            return raw >> 8 if reg & 1 else raw & 0xFF
        return self.regs[reg & 0x7F]

    def write(self, reg, value):
        self.regs[reg & 0x7F] = value


class I2cBus:
    """Watches the master's SCL / SDA and plays the slave, one 9-bit frame (8 data + ACK) at a time."""

    def __init__(self, device, addr=ADDR):
        self.dev = device
        self.addr = addr
        self.scl = self.sda = 1
        self.out = 1                 # the sensor's SDA (1 = released)
        self.active = False          # addressed in this transaction
        self.phase = "idle"          # idle, addr, reg, data (master writes), read (we send)
        self.bit = 0                 # bit within the frame, 0..8 (8 = the ACK bit)
        self.shift = 0
        self.tx = 0
        self.master_ack = False
        self.transactions = 0

    def update(self, master_scl, master_sda):
        sda = master_sda & self.out
        if master_scl and self.scl and sda != self.sda:          # SDA changed with SCL high
            if sda == 0:                                         # START / repeated START
                self.phase, self.bit, self.shift, self.out = "addr", 0, 0, 1
            else:                                                # STOP
                self.phase, self.out, self.active = "idle", 1, False
        elif master_scl and not self.scl:                        # rising: sample, count the bit
            if self.phase in ("addr", "reg", "data"):
                if self.bit < 8:
                    self.shift = (self.shift << 1) | sda
                self.bit += 1
            elif self.phase == "read":
                if self.bit == 8:
                    self.master_ack = sda == 0
                self.bit += 1
        elif not master_scl and self.scl:                        # falling: drive what comes next
            self.falling()
        self.scl = master_scl
        self.sda = master_sda & self.out

    def falling(self):
        if self.phase == "idle":
            self.out = 1
            return
        if self.bit == 8:                                        # 8 data bits done
            if self.phase == "read":
                self.out = 1                                     # the master ACKs or NACKs
                return
            b = self.shift & 0xFF
            self.shift = 0
            if self.phase == "addr":
                if b >> 1 != self.addr:
                    self.phase, self.out = "idle", 1
                    return
                self.transactions += 1
                self.active = True
                self.next_phase = "read" if b & 1 else "reg"
            elif self.phase == "reg":
                self.reg = b
                self.next_phase = "data"
            else:
                self.dev.write(self.reg, b)
                self.reg = (self.reg + 1) & 0x7F
                self.next_phase = "data"
            self.out = 0                                         # ACK
        elif self.bit == 9:                                      # ACK clock done
            self.bit = 0
            if self.phase == "read":
                if self.master_ack:
                    self.load()
                else:                                            # NACK: the master is done
                    self.phase, self.out = "idle", 1
                return
            self.phase = self.next_phase
            if self.phase == "read":
                self.load()
            else:
                self.out = 1
        elif self.phase == "read" and 0 < self.bit < 8:          # next data bit
            self.out = (self.tx >> (7 - self.bit)) & 1

    def load(self):
        self.tx = self.dev.read(self.reg)
        self.reg = (self.reg + 1) & 0x7F
        self.out = (self.tx >> 7) & 1
