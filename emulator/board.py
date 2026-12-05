"""The controller board around the main chip: GPIO pins, the button shift register, buttons.

GPIO (from the firmware's own accesses): port A 0x600, B 0x640, E 0x680, F 0x6c0; per port
+0x08 data (read: pin levels, write: output latch), +0x0c direction (1 = input), +0x10 digital
enable, +0x14 function enable, +0x1c pull-up, +0x20 pull-down, +0x24 weak pull-up [I for
everything but data, direction and the pulls].

Wiring (firmware/MAP.md 1.3):
* A, B, X, Y and M1-M4 go through a 74HC165-style shift register: PE3 low loads, PA1 rising
  edges shift, PE1 is the serial output. Active low.
* LB PA2 and RB PA4 pull the pin high (the firmware reads them with the pull-down on).
* Back(-) PA1 and Start(+) PE3 pull low (read with pull-ups after the shift-register clocking).
* LS PB0, RS PA3, Capture PE4: pull low.
* D-pad: PF0 low = down, PF0 high = up, PF5 low = right, PF5 high = left (checked against the
  XInput report).
* Trigger stops PF2 / PF3: pull low. Charger status PF4: low while charging (USB power in and the
  battery under 100%, as the screen reports it), else released (high: full, or on battery) [I].
* Power switch PA0 [I]: high when off; 2 s off without USB power turns the controller off.
* Home: analog, ADC channel 12 (8-bit value 22..79 = released, outside = held).
* USB power (VBUS): SFR 0x6c bit 20.
* Motion sensor: I2C on PA2 (SDA) and PA4 (SCL), the same pins as LB and RB (i2c.py).
"""

from i2c import I2cBus, Lsm6  # noqa: E402

PORTS = {"A": 0x600, "B": 0x640, "E": 0x680, "F": 0x6C0}
I2C_SDA, I2C_SCL = 2, 4          # PA2 / PA4: the motion sensor's I2C bus (shared with LB / RB)
DATA, DIR, PU, PD, PU_WEAK = 0x08, 0x0C, 0x1C, 0x20, 0x24

ADC_RESULT = 0x580               # SFR: 10-bit result of ADC channel n at 0x580 + 4n
# ADC channels (list at RAM 0x17e08: 0 1 2 7 8 9 -> adc_raw[0..5]); sticks read adc_raw 3 (LX,
# inverted), 2 (LY), 0 (RX), 1 (RY) [I: which axis is which is checked in the tests]
STICK_CH = {"lx": 7, "ly": 2, "rx": 0, "ry": 1}
STICK_SIGN = {"lx": -1, "ly": -1, "rx": 1, "ry": -1}   # so +x is right and +y is up, as in XInput
TRIGGER_CH = {"lt": 8, "rt": 9}
STICK_MID, STICK_SPAN = 546, 205     # default calibration 0x5000..0x8000..0xb000 = 60 x these
TRIGGER_REST, TRIGGER_SPAN = 40, 600 # [I] a released trigger reads low
HOME_CH, HOME_UP, HOME_DOWN = 12, 200, 400   # 10-bit; the firmware looks at value >> 2

# shift-register bit -> button; the order is checked against the firmware (tests)
SHIFT_BITS = ["m1", "m2", "m3", "m4", "a", "b", "x", "y"]


class _Inputs(set):
    """The held buttons; any change tells the board to recompute which pins are driven."""

    def __init__(self, changed):
        super().__init__()
        self._changed = changed

    def _wrap(name):
        def f(self, *a):
            r = getattr(set, name)(self, *a)
            self._changed()
            return self if name.startswith("__i") else r
        return f

    for _n in ("add", "discard", "remove", "clear", "pop", "update", "difference_update",
               "intersection_update", "symmetric_difference_update", "__ior__", "__isub__", "__iand__", "__ixor__"):
        locals()[_n] = _wrap(_n)
    del _n, _wrap


class Board:
    def __init__(self, sfr):
        self.sfr = sfr
        self._regs = sfr.regs       # read_port runs about 100 000 times a second: no lookups it can do without
        self._port_regs = {p: tuple(base + r for r in (DATA, DIR, PU, PU_WEAK, PD)) for p, base in PORTS.items()}
        self._ext = {}              # port -> (mask, levels) of the pins the board drives; see changed()
        self.pressed = _Inputs(self.changed)   # names of held buttons
        # pins pulled by something outside: (port, bit) -> 0 / 1 (driven) ; computed each read
        self.shift = 0xFF           # 74HC165 contents (active low), Q7 first
        self.loaded = 0xFF
        self.last_clk = 1
        self.last_load = 1
        self._vbus = True           # USB power present (plugged in)
        self._charge_done = False   # the charger has filled the battery (set from the battery level)
        self._power_on = True       # the power switch
        self.imu = Lsm6()
        self.i2c = I2cBus(self.imu)
        # analog: sticks -1..1 (+x right, +y up), triggers 0..1
        self.analog = {"lx": 0.0, "ly": 0.0, "rx": 0.0, "ry": 0.0, "lt": 0.0, "rt": 0.0}
        for ch in range(16):
            sfr.readers[ADC_RESULT + 4 * ch] = (lambda s, pc, ch=ch: self.adc(ch))
        sfr.readers[0x6C] = lambda s, pc: (s.regs.get(0x6C, 0) & ~(1 << 20)) | (int(self.vbus) << 20)
        for port, base in PORTS.items():
            sfr.readers[base + DATA] = (lambda s, pc, port=port: self.read_port(port))
            sfr.writers[base + DATA] = (lambda s, v, pc, port=port: self.wrote(port))
            for reg in (DIR, PU, PD):
                sfr.writers[base + reg] = (lambda s, v, pc, port=port: self.wrote(port))

    @property
    def power_on(self):
        return self._power_on

    @power_on.setter
    def power_on(self, on):
        self._power_on = bool(on)
        self.changed()

    def changed(self):
        self._ext.clear()

    @property
    def vbus(self):
        return self._vbus

    @vbus.setter
    def vbus(self, on):
        self._vbus = bool(on)
        self.changed()

    @property
    def charge_done(self):
        return self._charge_done

    @charge_done.setter
    def charge_done(self, done):
        if bool(done) != self._charge_done:
            self._charge_done = bool(done)
            self.changed()

    def _driven(self, port):
        """(mask, levels): the pins of a port the board drives now (not PE1, which changes as it shifts)."""
        mask = levels = 0
        for bit in self.EXTERNAL_PINS[port]:
            if port == "E" and bit == 1:
                continue
            ext = self.external(port, bit)
            if ext is not None:
                mask |= 1 << bit
                levels |= ext << bit
        self._ext[port] = (mask, levels)
        return mask, levels

    # ------------------------------------------------------------------ helpers
    def reg(self, port, off):
        return self.sfr.regs.get(PORTS[port] + off, 0)

    def is_input(self, port, bit):
        return bool(self.reg(port, DIR) >> bit & 1)

    def external(self, port, bit):
        """What the board drives on a pin: 0, 1, or None (nothing; the pulls decide)."""
        p = self.pressed
        pin = f"P{port}{bit}"
        if pin == "PA2":
            return 1 if "lb" in p else None
        if pin == "PA4":
            return 1 if "rb" in p else None
        if pin == "PA1":
            return 0 if "back" in p else None
        if pin == "PE3":
            return 0 if "start" in p else None
        if pin == "PB0":
            return 0 if "ls" in p else None
        if pin == "PA3":
            return 0 if "rs" in p else None
        if pin == "PE4":
            return 0 if "capture" in p else None
        if pin == "PA0":                       # power switch: high when switched off
            return 0 if self._power_on else 1
        if pin == "PE1":                       # shift register output (Q7)
            return self.shift >> 7 & 1
        if pin == "PF0":
            return 0 if "dpad_0lo" in p else 1 if "dpad_0hi" in p else None
        if pin == "PF5":
            return 0 if "dpad_5lo" in p else 1 if "dpad_5hi" in p else None
        if pin == "PF2":
            return 0 if "lt_stop" in p else None
        if pin == "PF3":
            return 0 if "rt_stop" in p else None
        if pin == "PF4":                       # charger status: low while it charges
            return 0 if self._vbus and not self._charge_done else None
        return None

    def master_level(self, port, bit):
        """The pin as the chip and the board drive it, without the motion sensor."""
        if not self.is_input(port, bit):
            return self.reg(port, DATA) >> bit & 1
        ext = self.external(port, bit)
        if ext is not None:
            return ext
        if self.reg(port, PU) >> bit & 1 or self.reg(port, PU_WEAK) >> bit & 1:
            return 1
        return 0 if self.reg(port, PD) >> bit & 1 else 1     # floating: read high [I]

    def level(self, port, bit):
        v = self.master_level(port, bit)
        if port == "A" and bit == I2C_SDA:                   # open drain: the sensor can pull it low
            v &= self.i2c.out
        return v

    EXTERNAL_PINS = {"A": (0, 1, 2, 3, 4), "B": (0,), "E": (1, 3, 4), "F": (0, 2, 3, 4, 5)}

    def read_port(self, port, sensor=True):
        """All pins of a port at once (outputs from the latch, inputs from the board or the pulls)."""
        get = self._regs.get
        data, direction, pu, pu_weak, pd = self._port_regs[port]
        dirs = get(direction, 0)
        v = (get(data, 0) & ~dirs | (get(pu, 0) | get(pu_weak, 0) | ~get(pd, 0)) & dirs) & 0xFFFF
        mask, levels = self._ext.get(port) or self._driven(port)
        mask &= dirs
        if mask:
            v = (v & ~mask) | (levels & mask)
        if port == "E" and dirs >> 1 & 1:                   # the shift register's output
            v = (v & ~2) | (self.shift >> 7 & 1) << 1
        if sensor and port == "A" and not self.i2c.out:
            v &= ~(1 << I2C_SDA)
        return v

    # ------------------------------------------------------------------ analog
    def adc(self, ch):
        for name, c in STICK_CH.items():
            if c == ch:
                v = STICK_MID + self.analog[name] * STICK_SPAN * STICK_SIGN[name]
                return max(0, min(1023, round(v)))
        for name, c in TRIGGER_CH.items():
            if c == ch:
                return max(0, min(1023, round(TRIGGER_REST + self.analog[name] * TRIGGER_SPAN)))
        if ch == HOME_CH:
            return HOME_DOWN if "home" in self.pressed else HOME_UP
        return 512

    # ------------------------------------------------------------------ the shift register
    def parallel(self):
        v = 0
        for k, name in enumerate(SHIFT_BITS):
            if name not in self.pressed:
                v |= 1 << k
        return v

    def wrote(self, port):
        a = self.read_port("A", sensor=False)
        if port == "A":
            self.i2c.update(a >> I2C_SCL & 1, a >> I2C_SDA & 1)
        load = self.read_port("E") >> 3 & 1 if port == "E" else self.last_load
        clk = a >> 1 & 1
        if load == 0:
            self.shift = self.parallel()
        elif clk == 1 and self.last_clk == 0:
            self.shift = (self.shift << 1 | 1) & 0xFF
        self.last_clk, self.last_load = clk, load
