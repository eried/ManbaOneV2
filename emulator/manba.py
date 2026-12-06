"""The emulated controller: the main chip running its firmware, plus the board around it.

    m = Manba()                 # stock V2.21, or Manba("my_updater.exe")
    m.boot()                    # from reset to the main loop
    m.press("a"); m.run_ms(20)  # hold A for 20 ms
    m.leds                      # the 10 LED colors last sent (as the player holds it: LED 1..10)
    m.screen_frames             # status frames the main chip sent to the screen

What is real and what stands in:
* real: all firmware code from reset on (startup, settings, input, turbo, macros, LEDs, the
  screen link, rumble, the main loop), run instruction by instruction;
* stand-ins: the mask ROM routines (memset, memcpy, printf, the RTOS), the flash driver (a Python
  flash image), the chip check at boot (passes, as on a real chip), Bluetooth (its threads do not
  run; its state reads "started"), the audio codec's busy flags, and the custom Bluetrum
  instructions. Interrupts are delivered between slices of execution.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import core  # noqa: E402
from board import Board  # noqa: E402
from core import FLASH, Halt, Machine, load_xcod  # noqa: E402
from flash import Flash  # noqa: E402
from peripherals import Sfr  # noqa: E402
from monitor import Monitor
from fastpath import FastPath  # noqa: E402
from rtos import Rtos  # noqa: E402

APP_LOOP = 0x54B24
TICK_MS = 0x11800
IRQ_TABLE = 0x11DB0              # handlers[irq], then the registered mask at +0x64
IRQ_ENABLE = 0x544               # SFR: enabled interrupt lines
IRQ_GLOBAL = 0x540               # SFR bit 0: interrupts on
IRQ_TIMER = 3
WS2812_SEND = 0x50E64            # (buf GRB x 10, nbytes)
SCREEN_TX = 0x14B54              # (buf, len): status frame to the screen chip
SCREEN_RX = 0x113E4              # UART1 receive DMA buffer (0x200 bytes)
IRQ_SCREEN_RX = 15
IRQ_ADC = 19
ADC_START = 0x16626               # adc_start(channels): the firmware asks for a conversion
USB_MODE = 0x11026               # 0x59 Switch, 0x5A HID, 0x5B XInput
LINK_STATE = 0x1101B             # 4 = USB configured
ENGINE_TICK_READ = 0x1002B03C + 24   # in the engine's part one, right after "lw a0, tick_ms"
REPORT = 0x112C4                 # the internal input report the LED engine reads
BATTERY, STATUS_FLAGS = 0x17E56, 0x113AB
LED_MODE, LED_COLOR, LED_BRIGHTNESS = 0x115F9, 0x1136D, 0x11372
MACRO_PLAYING, MACRO_STEP, MACRO_COUNT = 0x10FDD, 0x11AB4, 0x11AD8
MACRO_ELAPSED, MACRO_DURATION = 0x11AA8, 0x11A98
CHARGE_STATE = 0x11335           # 2 charging, 4 full, 0x0c on battery
M_BUTTONS_RAW = 0x11629          # M1-M4 from the shift register, bits 0-3, 0 = held
IMU_RAW = 0x11790                # 12 bytes read from the motion sensor
IMU_ADDR = 0x11759               # its I2C address byte once found (0xd4 = LSM6DS3 at 0x6A)
XINPUT_REPORT = 0x11308          # 20 bytes, built by usb_xinput_report 0x1000ccac
XINPUT_BUILD = 0x1000CCAC        # on entry the buffer still holds the last complete report
SYS_TICK_HOOK = 0x16000
CHIP_CHECK = 0x1004CFA2          # after the chip ID mix: expected value at 0x17edc, ours at 0x17ee0
BT_WAIT = 0x1003C944             # boot waits for the Bluetooth state at 0x119b8 to pass 1


class Manba:
    def __init__(self, updater=None, log=None, slice_instr=20000, xcod=None, fast=True):
        self.messages = []
        self.log = log or self.messages.append
        self.sfr = Sfr(self.log)
        self.m = Machine(xcod if xcod is not None else load_xcod(updater), self.sfr, self.log)
        Rtos(self.m).install()
        self.flash = Flash(self.m)
        self.board = Board(self.sfr)
        self.slice = slice_instr
        self.leds = ["#000000"] * 10
        self.led_frames = 0
        self.screen_frames = []
        self._recording = None       # a list to collect every LED frame with its inputs (see recording)
        self._tick_watch = None
        self._booted = False
        self._stock_registers()
        self.crashed = None
        self.off = False             # the firmware switched the controller off (power switch, idle, menu)
        self.monitor = Monitor(self)
        m = self.m
        self.fast = FastPath(m, self.sfr, self.board) if fast else None    # Python for the I2C bit-banging
        m.watch(CHIP_CHECK, lambda m: m.w32(0x17EE0, m.u32(0x17EDC)))     # return points
        m.watch(BT_WAIT, lambda m: m.w8(0x119B8, 2))
        self._loop_watch = m.watch(APP_LOOP, self._at_loop)              # until boot is done
        m.watch(WS2812_SEND, self._leds_sent)
        self._engine_tick = None
        m.watch(SCREEN_TX, self._screen_sent)
        self._xinput = bytes(20)
        self._adc = None             # a conversion was asked for: "main" (by the main loop) or "irq"
        self._in_main = False
        m.watch(ADC_START, self._adc_start)
        m.watch(XINPUT_BUILD, lambda m: setattr(self, "_xinput", m.read(XINPUT_REPORT, 20)))
        m.rom_funcs[0x84114] = lambda m: None          # delay(ms): time passes through the timer
        # the ROM's RTOS tick (every 5 ms, from the timer interrupt) goes on into the firmware's
        # 0x16000, which runs the screen link tick 0x14958 while 0x11824 bit 1 is set [I: the only
        # way into 0x16000 is not in the image, and 120000 of these ticks is the 10 min idle off]
        m.rom_funcs[0x8410c] = lambda m: m.uc.reg_write(core.REG["pc"], SYS_TICK_HOOK)

    def _stock_registers(self):
        r = self.sfr.readers
        r[0x884] = lambda s, pc: 0x100                           # reset cause: power-on [I]
        r[0x5C4] = lambda s, pc: s.regs.get(0x5C4, 0) | 0x10000   # ADC: conversion done
        r[0x8000] = lambda s, pc: s.regs.get(0x8000, 0) & 0x3FFFFFFF  # audio codec busy flags
        r[0x244] = lambda s, pc: s.regs.get(0x244, 0) & ~1           # USB endpoint: never busy

    # ------------------------------------------------------------------ observers
    @property
    def recording(self):
        return self._recording

    @recording.setter
    def recording(self, frames):
        """A list to collect every LED frame with its inputs, or None."""
        self._recording = frames
        if frames is not None and self._tick_watch is None:
            # the modder's LED engine reads the clock once per frame; keep that value for the record
            # (the timer can tick between the engine and the send). Mid-block, so a code hook, added
            # only while recording. Never reached in stock firmware.
            self._tick_watch = self.m.watch(ENGINE_TICK_READ, lambda m: setattr(self, "_engine_tick", m.reg("a0")),
                                            mid_block=True)

    def _at_loop(self, m):
        if not self._booted:
            self._booted = True
            m.uc.emu_stop()

    def _leds_sent(self, m):
        buf, n = m.reg("a0"), m.reg("a1")
        data = m.read(buf, min(n, 30))
        self.leds = ["#%02x%02x%02x" % (data[3 * i + 1], data[3 * i], data[3 * i + 2])
                     for i in range(len(data) // 3)]
        self.led_frames += 1
        if self.recording is not None:                 # what the LED engine saw for this frame
            t = self._engine_tick if self._engine_tick is not None else m.u32(TICK_MS)
            self._engine_tick = None
            self.recording.append({
                "t": t, "leds": list(self.leds), "report": m.read(REPORT, 11),
                "battery": m.u8(BATTERY), "flags": m.u8(STATUS_FLAGS), "mode": m.u8(LED_MODE),
                "color": m.read(LED_COLOR, 3), "brightness": m.u8(LED_BRIGHTNESS), "m_raw": m.u8(M_BUTTONS_RAW),
                "charge": m.u8(CHARGE_STATE),
                "macro": (m.u8(MACRO_PLAYING), m.read(MACRO_STEP, 4), m.read(MACRO_COUNT, 4),
                          [m.u16(MACRO_ELAPSED + 2 * k) for k in range(4)],
                          [m.u16(MACRO_DURATION + 2 * k) for k in range(4)])})

    def _screen_sent(self, m):
        buf, n = m.reg("a0"), m.reg("a1")
        self.screen_frames.append(m.read(buf, min(n, 64)))
        del self.screen_frames[:-50]

    # ------------------------------------------------------------------ running
    def boot(self, limit=60_000_000):
        """From reset to the first pass of the main loop."""
        self.m.run(FLASH, count=limit)
        if not self._booted:
            raise Halt(f"did not reach the main loop (pc {self.m.reg('pc'):#x})")
        self._pc = self.m.reg("pc")
        self.m.unwatch(self._loop_watch)
        self.sfr.regs[IRQ_GLOBAL] = self.sfr.regs.get(IRQ_GLOBAL, 0) | 1   # the ROM scheduler turns them on

    def irq(self, n):
        """Deliver interrupt ``n`` if it is registered and enabled, as the CPU would."""
        m = self.m
        if not (self.sfr.regs.get(IRQ_GLOBAL, 0) & 1):
            return False
        if not (self.sfr.regs.get(IRQ_ENABLE, 0) >> n & 1):
            return False
        handler = m.u32(IRQ_TABLE + 4 * n)
        if not handler:
            return False
        m.call(handler)
        return True

    def _adc_start(self, m):
        """The firmware starts a conversion; its interrupt follows. The ADC handler asks for the
        next of its 15 samples: that one comes with the next millisecond. The main loop asks after
        it took a result: on the chip that conversion is done long before the loop comes around
        again, so the main thread stops here and gets the interrupt now. (Left to the next
        millisecond it could land between the loop's test and its clear of the sample counter,
        and that result would be the sum of 16 samples.)"""
        self._adc = "main" if self._in_main else "irq"
        if self._in_main:
            m.uc.emu_stop()

    def run_ms(self, ms=1):
        """Let ``ms`` milliseconds pass: the main thread runs a slice, then the 1 ms timer fires."""
        m = self.m
        for _ in range(ms):
            if self.crashed or self.off:     # a crashed or switched-off CPU stays stopped; time does not move
                return
            if not self.board.power_on and not self.board.vbus:
                self.switch_cut()
                return
            try:
                self._in_main = True
                m.run(self._pc, count=self.slice)
                self._in_main = False
                if self._adc == "main":     # the main loop asked: the conversion is ready at once
                    self._adc = None
                    self.irq(IRQ_ADC)
                    m.run(m.reg("pc"), count=self.slice)    # the rest of this millisecond
                self._pc = m.reg("pc")
                self.irq(IRQ_TIMER)
                if self._adc:               # the conversion asked for in the last millisecond
                    self._adc = None
                    self.irq(IRQ_ADC)
            except Halt as error:
                self._halted(error)
                return
            self.monitor.tick()

    def power_off(self):
        """The firmware wrote the hard power-off: the real controller loses power here (the firmware
        then waits in a loop for that). The emulator stops; a restart is switching it on again."""
        if not self.off:
            self.off = True
            self.m.uc.emu_stop()

    def switch_cut(self):
        """The power switch OFF without USB power: on the real controller the switch cuts the battery,
        so it goes dark at once (seen on the controller). The firmware never gets to run its own
        power-off (the status bit, the screen's F0, the forced power-off timer), so neither does this."""
        if not self.off:
            self.off = True
            self.monitor.add("power", "the power switch cut the battery (restart to switch it on)")

    def _halted(self, error):
        if self.off:                         # stopped at the power-off, inside an interrupt: not a crash
            return
        self.crashed = str(error)
        self.monitor.add("crash", f"the CPU stopped: {error}")

    @property
    def events(self):
        """The event log: (ms, kind, text, sequence number), oldest first (monitor.py)."""
        return self.monitor.events

    @property
    def now(self):
        return self.m.u32(TICK_MS)

    # ------------------------------------------------------------------ the screen link
    def send_screen(self, cmd, payload=b"", seq=0):
        """What the screen chip sends: ``A5 5A seq cmd len payload sum`` lands in the UART1 receive
        DMA buffer, then the receive interrupt fires (firmware/MAP.md 2)."""
        body = bytes((0xA5, 0x5A, seq & 0xFF, cmd & 0xFF, len(payload))) + bytes(payload)
        frame = body + bytes((sum(body) & 0xFF,))
        if self.crashed or self.off:
            return frame
        self.m.write(SCREEN_RX, frame)
        self.monitor.screen_command(cmd, bytes(payload))
        try:
            if not self.irq(IRQ_SCREEN_RX):
                self.monitor.add("screen", "the main chip is not listening: frame dropped")
        except Halt as error:                # the receive handler crashed
            self._halted(error)
        return frame

    # ------------------------------------------------------------------ inputs
    BUTTONS = ("a", "b", "x", "y", "lb", "rb", "back", "start", "ls", "rs", "home", "capture",
               "up", "down", "left", "right", "m1", "m2", "m3", "m4", "lt_stop", "rt_stop")
    DPAD = {"down": "dpad_0lo", "up": "dpad_0hi", "right": "dpad_5lo", "left": "dpad_5hi"}
    DPAD_NAME = {v: k for k, v in DPAD.items()}

    def press(self, *names):
        for n in names:
            if n not in self.BUTTONS:
                raise ValueError(f"unknown button {n!r}; one of {', '.join(self.BUTTONS)}")
            self.board.pressed.add(self.DPAD.get(n, n))

    def release(self, *names):
        if not names:
            self.board.pressed.clear()
        for n in names:
            self.board.pressed.discard(self.DPAD.get(n, n))

    def set_axes(self, **values):
        """lx, ly, rx, ry -1..1 (+x right, +y up); lt, rt 0..1."""
        for k, v in values.items():
            if k not in self.board.analog:
                raise ValueError(f"unknown axis {k!r}")
            self.board.analog[k] = float(v)

    def set_motion(self, accel=None, gyro=None):
        """The motion sensor: accel in g (x, y, z), gyro in degrees per second (x, y, z)."""
        if accel is not None:
            self.board.imu.accel = tuple(float(v) for v in accel)
        if gyro is not None:
            self.board.imu.gyro = tuple(float(v) for v in gyro)

    @property
    def motion_raw(self):
        """The 12 bytes the firmware last read from the sensor (0x11790)."""
        return self.m.read(IMU_RAW, 12)

    # ------------------------------------------------------------------ outputs to a host
    def usb_connect(self, mode="xinput"):
        """As if a PC had configured the controller over USB (no USB traffic is emulated)."""
        self.m.w8(USB_MODE, {"switch": 0x59, "hid": 0x5A, "xinput": 0x5B}[mode])
        self.m.w8(LINK_STATE, 4)

    def usb_view(self):
        """What a PC or phone is told about the controller, from the firmware this runs (its USB
        descriptors and Bluetooth name, no USB traffic): names, and how often the PC asks for input
        (bInterval, ms) in DInput and Switch Pro mode. None for a field not found."""
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
        import mods
        image = self.m.read(FLASH, self.m.flash_size)

        def slot(key):
            try:
                return mods.SITES[key].read(image)
            except Exception:  # noqa: BLE001 - not this firmware's layout
                return None

        def usb_text(b):
            return b[2:b[0]].decode("utf-16-le", "replace") if b and 2 <= b[0] <= len(b) else None
        bt = slot("name_bt_android")
        poll = {k: (slot(k) or [None])[0] for k in ("poll_hid", "poll_switch")}
        return {"maker": usb_text(slot("name_xinput_maker")), "product_xinput": usb_text(slot("name_xinput_product")),
                "product_dinput": usb_text(slot("name_hid_product")),
                "bt_android": bt.split(b"\0")[0].decode("ascii", "replace").rstrip() if bt else None,
                "poll_ms_dinput": poll["poll_hid"], "poll_ms_switch": poll["poll_switch"]}

    def xinput(self):
        """The last XInput report: dict of buttons (set of names), lt, rt, lx, ly, rx, ry."""
        import struct
        r = self._xinput
        names = {0: "up", 1: "down", 2: "left", 3: "right", 4: "start", 5: "back", 6: "ls", 7: "rs",
                 8: "lb", 9: "rb", 10: "home", 12: "a", 13: "b", 14: "x", 15: "y"}
        bits = r[2] | r[3] << 8
        lx, ly, rx, ry = struct.unpack("<hhhh", r[6:14])
        return {"buttons": {n for b, n in names.items() if bits >> b & 1}, "lt": r[4], "rt": r[5],
                "lx": lx, "ly": ly, "rx": rx, "ry": ry}
