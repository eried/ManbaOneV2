"""Tunable mods for the descrambled Manba One V2.21 main firmware (XCOD).

Every change is found by a byte pattern that must occur exactly once, and the
bytes it replaces are checked first, so a mod is refused on any firmware it
was not written for. Values are range-checked; nothing can produce an
instruction other than the ones listed here.

Auto-off counts 5 ms ticks: 120000 = the manual's 10 min. The forced power-off
counter runs in the 1 ms timer interrupt, so its tick is not settled yet (option
hidden). Addresses are V2.21 run-time addresses; see firmware/MAP.md.
"""

from dataclasses import dataclass, field

# ----------------------------------------------------------------------------- RISC-V encoders
REG = {"zero": 0, "ra": 1, "sp": 2, "t0": 5, "t1": 6, "t2": 7, "s0": 8, "s1": 9, "a0": 10, "a1": 11,
       "a2": 12, "a3": 13, "a4": 14, "a5": 15, "a6": 16, "a7": 17, "s2": 18, "s3": 19, "s4": 20,
       "s5": 21, "s6": 22, "s7": 23, "s8": 24, "s9": 25, "s10": 26, "s11": 27}


def _u32(v):
    return (v & 0xFFFFFFFF).to_bytes(4, "little")


def _i(op, f3, rd, rs1, imm):
    assert -2048 <= imm <= 2047, imm
    return _u32(((imm & 0xFFF) << 20) | (REG[rs1] << 15) | (f3 << 12) | (REG[rd] << 7) | op)


def addi(rd, rs1, imm):
    return _i(0x13, 0, rd, rs1, imm)


def lbu(rd, imm, rs1):
    return _i(0x03, 4, rd, rs1, imm)


def ori(rd, rs1, imm):
    return _i(0x13, 6, rd, rs1, imm)


def lui(rd, imm20):
    assert 0 <= imm20 < (1 << 20)
    return _u32((imm20 << 12) | (REG[rd] << 7) | 0x37)


def auipc(rd, imm20):
    return _u32((imm20 << 12) | (REG[rd] << 7) | 0x17)


def _r(f7, f3, rd, rs1, rs2):
    return _u32((f7 << 25) | (REG[rs2] << 20) | (REG[rs1] << 15) | (f3 << 12) | (REG[rd] << 7) | 0x33)


def add(rd, rs1, rs2):
    return _r(0, 0, rd, rs1, rs2)


def mul(rd, rs1, rs2):
    return _r(1, 0, rd, rs1, rs2)


def divu(rd, rs1, rs2):
    return _r(1, 5, rd, rs1, rs2)


def remu(rd, rs1, rs2):
    return _r(1, 7, rd, rs1, rs2)


def lw(rd, imm, rs1):
    return _i(0x03, 2, rd, rs1, imm)


def sb(rs2, imm, rs1):
    assert -2048 <= imm <= 2047
    return _u32((((imm >> 5) & 0x7F) << 25) | (REG[rs2] << 20) | (REG[rs1] << 15)
                | ((imm & 0x1F) << 7) | 0x23)


def bne(rs1, rs2, off):
    assert off % 2 == 0 and -4096 <= off < 4096
    o = off & 0x1FFF
    return _u32((((o >> 12) & 1) << 31) | (((o >> 5) & 0x3F) << 25) | (REG[rs2] << 20)
                | (REG[rs1] << 15) | (1 << 12) | (((o >> 1) & 0xF) << 8) | (((o >> 11) & 1) << 7) | 0x63)


def jal(rd, off):
    assert off % 2 == 0 and -(1 << 20) <= off < (1 << 20)
    o = off & 0x1FFFFF
    return _u32((((o >> 20) & 1) << 31) | (((o >> 1) & 0x3FF) << 21) | (((o >> 11) & 1) << 20)
                | (((o >> 12) & 0xFF) << 12) | (REG[rd] << 7) | 0x6F)


def sub(rd, rs1, rs2):
    return _r(0x20, 0, rd, rs1, rs2)


def or_(rd, rs1, rs2):
    return _r(0, 6, rd, rs1, rs2)


def xor(rd, rs1, rs2):
    return _r(0, 4, rd, rs1, rs2)


def and_(rd, rs1, rs2):
    return _r(0, 7, rd, rs1, rs2)


def andi(rd, rs1, imm):
    return _i(0x13, 7, rd, rs1, imm)


def xori(rd, rs1, imm):
    return _i(0x13, 4, rd, rs1, imm)


def sltu(rd, rs1, rs2):
    return _r(0, 3, rd, rs1, rs2)


def sltiu(rd, rs1, imm):
    return _i(0x13, 3, rd, rs1, imm)


def slli(rd, rs1, shamt):
    assert 0 <= shamt < 32
    return _i(0x13, 1, rd, rs1, shamt)


def srai(rd, rs1, shamt):
    assert 0 <= shamt < 32
    return _i(0x13, 5, rd, rs1, 0x400 | shamt)


def srli(rd, rs1, shamt):
    assert 0 <= shamt < 32
    return _i(0x13, 5, rd, rs1, shamt)


def srl(rd, rs1, rs2):
    return _r(0, 5, rd, rs1, rs2)


def lhu(rd, imm, rs1):
    return _i(0x03, 5, rd, rs1, imm)


def sh(rs2, imm, rs1):
    return _u32(int.from_bytes(sb(rs2, imm, rs1), "little") | (1 << 12))


def slt(rd, rs1, rs2):
    return _r(0, 2, rd, rs1, rs2)


def jalr(rd, rs1, imm):
    return _i(0x67, 0, rd, rs1, imm)


BRANCH = {"beq": 0, "bne": 1, "blt": 4, "bge": 5, "bltu": 6, "bgeu": 7}


def branch(kind, rs1, rs2, off):
    assert off % 2 == 0 and -4096 <= off < 4096
    o = off & 0x1FFF
    return _u32((((o >> 12) & 1) << 31) | (((o >> 5) & 0x3F) << 25) | (REG[rs2] << 20)
                | (REG[rs1] << 15) | (BRANCH[kind] << 12) | (((o >> 1) & 0xF) << 8)
                | (((o >> 11) & 1) << 7) | 0x63)


def c_li(rd, imm):
    assert -32 <= imm <= 31
    v = (0b010 << 13) | (((imm >> 5) & 1) << 12) | (REG[rd] << 7) | ((imm & 0x1F) << 2) | 0b01
    return v.to_bytes(2, "little")


C_NOP = b"\x01\x00"



def imm_i(word):
    """Immediate of an I-type instruction (addi, ori, lbu)."""
    v = int.from_bytes(word[:4], "little") >> 20
    return v - 4096 if v & 0x800 else v


def imm_ci(half):
    """Immediate of c.li."""
    v = int.from_bytes(half[:2], "little")
    imm = (((v >> 12) & 1) << 5) | ((v >> 2) & 0x1F)
    return imm - 64 if imm & 0x20 else imm


def imm_u(word):
    return int.from_bytes(word[:4], "little") >> 12


# ----------------------------------------------------------------------------- patch sites
class ModError(ValueError):
    pass


@dataclass(frozen=True)
class Site:
    """``before`` + slot + ``after`` must occur exactly once; the slot is what changes.

    Because the slot itself is not part of the pattern, the same site is found
    in stock firmware (to change it) and in a modded build (to read it back).
    """
    before: str
    stock: str
    after: str

    def find(self, data):
        import re
        pattern = (re.escape(bytes.fromhex(self.before)) + b"(.{%d})" % (len(self.stock) // 2)
                   + re.escape(bytes.fromhex(self.after)))
        hits = [m.start(1) for m in re.finditer(pattern, bytes(data), re.DOTALL)]
        if len(hits) != 1:
            raise ModError(f"code pattern found {len(hits)} times (need exactly 1): not Manba One "
                           "V2.21 firmware")
        return hits[0]

    def read(self, data):
        at = self.find(data)
        return bytes(data[at:at + len(self.stock) // 2])

    def is_stock(self, data):
        return self.read(data).hex() == self.stock


def _usb_string(text):
    return bytes((len(text) * 2 + 2, 3)) + text.encode("utf-16-le")


def _usb_name(text, limit):
    """String descriptor of the real length, zero-filled to the slot (the firmware sends bLength bytes)."""
    return _usb_string(text) + b"\x00" * (2 * (limit - len(text)))


SITES = {
    # 0x100176fa: the call that blanks the report while the screen menu is open (patches.py)
    "passthrough": Site("c96783c7b733d5cbcdea", "eff00ff4", "9640"),
    # input_process: the triggers are read (LT stored, RT in a0) / the mapped sticks are final
    "snap_trigger": Site("89451545efe06fc6", "03478400", "a304a400"),
    "snap_stick": Site("23139901", "83d78d05", "a1832302f400"),
    # macro_play: the length of a step is stored, for the next step (0x10015da2) and the first (0x10015f90)
    # macro_play: the store of the back buttons' flag byte, right after the registers are saved (0x10015b88)
    "macro_edge": Site("86cca2cab98f", "a38ff900", "c567838767fd"),
    # macro_play: the flag byte is read to see if a back button changed (0x10015cca)
    "macro_changed": Site("e39efbf2", "83c7f901", "c56d91cb"),
    "macro_dur_next": Site("83c73747a206d58f", "2390f900", "8946631dd602"),
    "macro_dur_first": Site("b386ec00d18f", "2390f600", "4243b2482248"),
    # bInterval of the HID and Switch Pro IN endpoints
    "poll_hid": Site("070581034000", "05", "0705010340000a"),
    "poll_switch": Site("070581034000", "08", "07050103400008"),
    # motor = start + gain * level * strength: addi a4,zero,gain / addi a1,a1,start
    "rumble_gain": Site("c56783c7f732a1c3", "1307700d", "b385e502"),
    "rumble_start": Site("938717e0b3c5f502", "93858502", "93f5f50f"),
    # 0x100139c8: the same gain again, for the other motor (rumble_scale with a0 = 0)
    "rumble_gain0": Site("c5679387c73203c7270001cb", "1307700d", "b385e502"),
    # turbo period = menu speed * factor ticks; press half of it (three c.li)
    "turbo_press": Site("e6fc45678356671e", "1547", "4565"),
    "turbo_period": Site("01c77d57a384e700", "a947", "b386"),
    "turbo_timer": Site("9dc3c56683d6661e", "2946", "4567"),
    # 0x10016290: c.li a4,10 once more in turbo(), for the latched ("auto") turbo buttons
    "turbo_auto": Site("1377f7fb05b7", "2947", "3387e602"),
    # c.li a3,16: trigger travel for the digital bit
    "trigger": Site("a304a400", "c146", "63f8"),     # not the instruction in front: site snap_trigger
    # 0x10015a64/7a/e8/fe: the button remap pass rebuilds the LT/RT bits with its own c.li a4,16
    "trigger_remap1": Site("970061c32384070083c68700", "4147", "6378d700"),
    "trigger_remap2": Site("a380e70083c69700", "4147", "6378d700"),
    "trigger_remap3": Site("970039cb2384070083c68700", "4147", "6378d700"),
    "trigger_remap4": Site("a380e70083c69700", "4147", "e37ad7f8"),
    # li a4,120000 (10 min of 5 ms ticks) and the shutdown request (power_flags |= 0x80) the idle
    # timer makes when its counter passes that
    "idle_ticks": Site("23a4070683a68706", "75671307074c", "c564"),
    "idle_enable": Site("070683c7c434", "93e707f8", "2386"),
    # addi a4,zero,1999: forced power-off hold (10 s)
    "force_off": Site("c207c1832315f730", "1307f07c", "6375"),
    # center snap, left and right stick: addi ...,k ... c.li ...,2k-1
    "snap_left": Site("83d68d056176", "13052600aa96c206c1828d45", "63ee"),
    "snap_right": Site("03574900e176", "938526002e97420741830d46", "636e"),
    # 0x10017288 / 0x1001738c + 0x10017392: stick_map's outer dead zone, 0x1400 of 0x7fff, for the
    # left and right stick (c.lui 1 + addi 0x400; the other stick_map callers pass 0)
    "outer_left": Site("03c8570093178700", "056713070740", "3e9793078eda83d6"),
    "outer_right": Site("0348dc00b3ecec00", "856603478c0093860640", "220e03d6670283d5"),
    # 0x10017760 / 0x10017768: the default response curve word 0x506ea0c8 (knots 80->110,
    # 160->200), used while the menu's stick flag bit 3 is clear (the factory setting)
    "curve": Site("154321691a99d1bc", "b7ab6e5013090010938b8b0c", "f9b4239c0d0461b6"),
    # 0x1004e54c: D-pad cleanup table (index: bits down, up, right, left), used before every report
    "dpad_table": Site("1415161700000000", "000102020405060608090a0a08090a0a", "0a0d000b0c000e10"),
    # 0x10018024: c.li a4,5, the battery percent at or below which the controller turns off
    "battery_off": Site("043423800732f9b5", "1547", "c5666376f70483c7"),
    # 0x10015642 / 0x100156fe: full-press point of LT / RT while their trigger stop is switched on
    "stop_lt": Site("894701476380f50c", "93070012", "9376f500c5658606"),
    "stop_rt": Site("0708c207c18331bf", "93070023", "91b705052304ae32"),
    # 0x1001353e: sb zero,-0x23(a5), the last thing the settings loader does (it has just read the
    # four macro tables from flash 0x7b000 into RAM); built-in macros jump out from here
    "macro_load": Site("425ab25a225b925b025cf24c624dd24d", "a38e07fc", "130181048280a685"),
    # a macro table has been written: by the screen's cmd 08 (0x10014c2c), by the PC command
    # (0x1004cdf4), or cleared by the factory reset (0x10014ff8). Built-in macros are put back there.
    "macro_cmd08": Site("63cad7004567", "8347b7f3", "93e70701a30df7f2f5b9"),
    "macro_pc": Site("e700a3254567", "8347b7f3", "93e70701a30df7f285bb"),
    "macro_reset": Site("a387076ec567", "a38e07fc", "c567a38d075e"),
    # USB string descriptors and the Android-mode Bluetooth name
    "name_xinput_maker": Site("", _usb_string("Manba One").hex(), "040309041a0330003000"),
    "name_xinput_product": Site("10033100310038003700410038003900", _usb_string("Controller").hex(),
                                "00000902310001010080"),
    "name_hid_product": Site("0e035500700064006100740065000000", _usb_string("Gamepad").hex(), ""),
    "name_bt_android": Site("", b"Manba One BFM".hex(), b"\0\0\0Gamepad_Touch".hex()),
    # 0x10013b8e in the flowing rainbow (Breathing + Multicolor): addi a2,zero,99, the number of
    # led_task passes each color step lasts
    "rainbow_hold": Site("adbfc56683d766fc", "13063006", "45678507c207c183"),
    # the per-LED brightness (percent) applied after every light effect, LED 1 first; copied to
    # RAM 0x17da8 at startup and only read (0x10013eb4): stock dims all but LEDs 5 and 6 to 20%
    "led_scale": Site("000a00270007010f53010000", "14141414646414141414", "00003232"),
    # 0x10013f4c-0x10014070 in led_task: the four lit LED paths of the controller menu
    #   +0x00 three 'color is black' c.bnez, +0x0e Always on + Multicolor (still rainbow),
    #   +0x96 Always on + a color, +0x11a jal Breathing + Multicolor (flowing rainbow),
    #   +0x120 jal Breathing + a color (fading)
    "ledtask": Site("03c716009385c536",
                    "59eb03c6260041ea83c63600c9e64147fd57a301e400b7e60410154723840438a300f400230104002302f400a302"
                    "04002303f400a303f40023040400a304f40023050400a30504002306f400a30604002307f400938484383a860d48"
                    "9386c62aa945b377c70205071377f70f8d04b307f640b3870703b69703c557152386a40003c5471583c76715a386"
                    "a4002387f400e319b7fcd1bdc56683c8650003c8966403c6250083c63500330717034165130515e0a28533061603"
                    "b38616033306060333070703b38606033346a6023347a7021376f60fb3c6a6021377f70f294593f6f60f85072380"
                    "c500a380e5002381d50093f7f70f8d05e396a7febdb58947e315f7e6c5679387c73603c7170011eb03c7270019e7"
                    "83c7370081e7eff03fb2a9b5eff0bfa7",
                    "91b5c56703c73764"),
}

# Alignment padding between functions: zero bytes that no instruction, jump or pointer in V2.21
# refers to (full reference scan). (address, size, bytes before, bytes after). Gap 0 holds the
# LED engine, the others the animations. Builds up to v0.3.1 used 0x10010a10 (frames) and
# 0x10010ca0 (player), inside gaps 1 and 2.
GAPS = [
    (0x10019468, 0x198, "03c587cb0981058982800000", "411122c426c24ac0"),
    (0x10010A10, 0x1F0, "014582808280000000000000", "61112ac006c2ef10"),
    (0x10010C98, 0x168, "a5472324f008c1bf00000000", "8280511122c226c0"),
    (0x1000FF54, 0x0AC, "a40012448244310182800000", "6d6e93078ebf83c7"),
    (0x1002B03C, 0x1C4, "200231016ff06fce00000000", "0327005483270054"),
    (0x1002B24C, 0x1B4, "d58f2320f054828000000000", "0327005483260054"),
    (0x1002B454, 0x1AC, "2320f0548280000000000000", "1301c1fd4ec88329"),
    (0x1002B724, 0x0DC, "130141028280000000000000", "ed67931625009387"),
    (0x1002B914, 0x0EC, "03c597018280000000000000", "51e921114ec28329"),
    (0x1002BA9C, 0x164, "610182803145828000000000", "0327005483270054"),
    (0x1002BE50, 0x1B0, "a2501301c102828000000000", "ed671386879f8346"),
    (0x1002C098, 0x168, "e31bb7fe8280000000000000", "011126caed641306"),
]
for _n, (_a, _size, _before, _after) in enumerate(GAPS):
    SITES[f"gap{_n}"] = Site(_before, "00" * _size, _after)

# ----------------------------------------------------------------------------- the options
TICK_MS = 5


@dataclass
class Mod:
    key: str
    group: str
    title: str
    help: str
    kind: str                 # bool | int | choice | text | anim | remap | macros
    default: object           # the stock value
    lo: int = 0
    hi: int = 0
    choices: list = field(default_factory=list)
    labels: list = field(default_factory=list)   # shown instead of ``choices``
    unit: str = ""
    advanced: bool = False    # shown only with "Show advanced options"
    hidden: bool = False      # not shown: unproven; still read from files and builds
    danger: str = ""          # a link: changing this has broken a controller; the tool asks first

    def label(self, value):
        if self.labels and value in self.choices:
            return self.labels[self.choices.index(value)]
        if self.kind == "bool":
            return "on" if value else "off"
        if self.key == "trigger_point":
            return f"{value} ({value * 100 / 255:.0f}%)"
        if self.kind == "macros":
            return ", ".join(f"{k.upper()} ({len(v)} step{'s' if len(v) != 1 else ''})"
                             for k, v in value.items()) or "none"
        return f"{value}{self.unit}"


TURBO = [4, 6, 8, 10, 12, 14, 16, 20, 24, 30]   # 2 never presses at the lowest menu speed
STOCK_PATTERN = ("#ff0000", "#ff8000", "#ffff00", "#00ff00", "#00ffff",
                 "#0000ff", "#8000ff", "#ff00ff", "#ff2040", "#ffffff")
IDLE = [0, 3, 5, 10, 15, 20, 30, 45, 60, 120]
OUTER = [0x1400, 0x1000, 0xA00, 0x500]
DPAD = {"stock": "000102020405060608090a0a08090a0a",
        "vertical": "00010202040102020801020208010202",
        "horizontal": "00010202040404040808080808080808"}
DUTY = [0.25, 0.5, 0.75]
STOP = [0.5, 0.75, 1.0, 1.5, 2.0]


RAINBOW_SPEEDS = [1.0, 0.75, 0.5, 0.25]
# Faster values only made the rainbow paler (each pass moves a color by 1 step, whatever the hold).
# v0.3.0 offered them; read() names them instead of failing.
RAINBOW_OLD = [4.0, 2.0, 1.5]


def _speed_label(v):
    if v == 1.0:
        return "stock speed"
    return f"{v:g}x faster" if v > 1 else f"{round(1 / v, 2):g}x slower"


def _turbo_label(f):
    if f == 10:
        return "stock speed"
    ratio = 10 / f if f < 10 else f / 10
    return f"{ratio:.3g}x {'faster' if f < 10 else 'slower'}"


STRETCH = [0, 3, 4, 5, 6, 7, 8]       # 0: stock; else the units of 5 ms added to a step played 1.5 x as long

MODS = [
    Mod("macro_passthrough", "Buttons", "Macro pass-through",
        "Buttons and sticks keep reaching the PC or console while the screen menu is open, so a macro "
        "you record also plays in the game as you record it. Stock: nothing is sent while the menu "
        "is open.", "bool", False),
    Mod("macro_exact", "Buttons", "Record as played",
        "While the screen menu is open, sticks and triggers are all or nothing: fully tilted past "
        "38%, fully pressed past half, like a macro plays them. With Macro pass-through the game "
        "gets exactly what the macro will replay. The menu's own stick and trigger pages show "
        "them that way too.", "bool", False),
    Mod("macro_stretch", "Buttons", "Macro replay speed",
        "A macro recorded on the controller replays faster than it was pressed: the screen stores each "
        "step at about two thirds of its length, and about 15 ms short (measured on a controller). "
        "\"As recorded\" plays every step 1.5 times as long plus the time picked. "
        "Steps shorter than about 50 ms may not be stored at all, and nothing brings those back.",
        "choice", 0, choices=STRETCH,
        labels=["a third faster"] + [f"as recorded: 1.5 x + {n * 5} ms a step" for n in STRETCH[1:]]),
    Mod("macro_toggle", "Buttons", "Macro toggle",
        "Pressing the back button of a playing macro again stops it. A macro starts when its button "
        "is pressed and does not start over while the button stays held. Stock: a second press does "
        "nothing and a held button plays its macro over and over.", "bool", False),
    Mod("turbo_factor", "Buttons", "Turbo speed",
        "Scales every turbo speed you pick in the controller menu. Press and release time stay equal.",
        "choice", 10, choices=TURBO, labels=[_turbo_label(f) for f in TURBO]),
    Mod("turbo_duty", "Buttons", "Turbo press time",
        "How much of each turbo cycle the button stays pressed. A cycle has a whole number of steps, so "
        "at some turbo speeds 25% and 75% come out as about 20% and 80% (the default speed has 10). "
        "At the fastest turbo speed 25% is the same as 50%, so the button always presses.",
        "choice", 0.5, choices=DUTY,
        labels=["25% of the cycle", "50% of the cycle", "75% of the cycle"]),
    Mod("trigger_point", "Buttons", "Trigger press point",
        "How far LT/RT must travel before they count as a digital press (ZL/ZR on Switch). Lower "
        "presses earlier. The analog trigger value does not change.", "int", 16, 1, 31),
    Mod("stick_outer", "Sticks", "Full stick at",
        "How far the sticks travel before they report 100%. Stock reaches it at about 84% of the "
        "calibrated range; the menu's dead zone works on top of this.", "choice", 0x1400, choices=OUTER,
        labels=["84% of the travel", "87% of the travel", "91% of the travel", "95% of the travel"]),
    Mod("stick_curve", "Sticks", "Stick response",
        "Stock boosts small movements: 10% of the travel gives 15%, half gives 74%. Linear gives about 10% "
        "and 58%. The curve set in the controller menu still applies on top.", "choice", "boosted",
        choices=["boosted", "linear"], labels=["Boosted", "Linear"]),
    Mod("dpad", "Sticks", "D-pad diagonals",
        "4-way removes diagonals: when two directions are held, one of them wins.", "choice", "stock",
        choices=list(DPAD), labels=["Allowed", "4-way, up and down win", "4-way, left and right win"]),
    Mod("rumble_min", "Rumble", "Weakest rumble",
        "Motor power at the lowest level, out of 255. Raise it if light rumble is too faint. The "
        "strength you pick in the controller menu then only goes from here up to the strongest.",
        "int", 40, 0, 200),
    Mod("rumble_max", "Rumble", "Strongest rumble",
        "Motor power at full level and full strength. 255 is the maximum; lower it for a softer "
        "controller.", "int", 255, 60, 255),
    Mod("idle_off_min", "Power", "Turn off when idle",
        "Time without any input before the controller turns itself off.",
        "choice", 10, choices=IDLE, labels=["never" if m == 0 else f"after {m} min" for m in IDLE]),
    Mod("force_off_s", "Power", "Forced power-off wait",
        "How long the firmware waits after asking to be off before it cuts the power itself. "
        "The power switch already cuts the battery, so on the controller this has no visible effect.",
        "int", 10, 4, 10, unit=" s",
        hidden=True),
    Mod("battery_off", "Power", "Turn off at battery level",
        "Without a cable, the controller turns itself off when the battery reaches this level.",
        "int", 5, 2, 10, unit="%"),
    Mod("poll_hid_1ms", "Connection", "1 ms polling in DInput mode",
        "The PC reads the controller every 1 ms instead of every 5 ms in DInput mode (BACK+START "
        "5 s). XInput mode already uses 1 ms.", "bool", False),
    Mod("poll_switch_1ms", "Advanced", "1 ms polling in Switch Pro mode (cable)",
        "Same for the wired Switch Pro mode, which uses 8 ms like a real Pro Controller. Useful on a "
        "PC; a Switch console may expect 8 ms.", "bool", False, advanced=True),
    Mod("trigger_stop", "Advanced", "Trigger stop press point",
        "With the trigger stops switched on, how far LT and RT move before they count as fully pressed, "
        "compared with stock. Too high and they never press in that mode.", "choice", 1.0, choices=STOP,
        labels=["0.5x (earlier)", "0.75x", "1x", "1.5x", "2x (later)"], advanced=True),
    Mod("snap_window", "Advanced", "Stick center snap",
        "Window around the stick center (out of 65536) where the stock code adjusts Y. Smaller than "
        "one step of an 8-bit report; off when the menu dead zone is set.", "int", 2, 2, 16,
        advanced=True, hidden=True),
    Mod("name_xinput_maker", "Names", "Manufacturer",
        "USB manufacturer name, XInput and DInput. Windows mostly shows its own 'Xbox 360 "
        "Controller for Windows'.",
        "text", "Manba One", hi=9),
    Mod("name_xinput_product", "Names", "Product (XInput)", "USB product name.",
        "text", "Controller", hi=10),
    Mod("name_hid_product", "Names", "Product (DInput)",
        "Only shows after a factory reset. Read the Bluetooth name warning first.", "text", "Gamepad", hi=7),
    Mod("name_bt_android", "Names", "Bluetooth name (Android mode)",
        "DANGER, do not change: a controller lost Bluetooth after a new name and a factory reset, "
        "and going back to stock did not fix it.",
        "text", "Manba One BFM", hi=13, danger="https://github.com/eried/ManbaOneV2/issues/106"),
    Mod("led_on_multi", "Light Show", "Always on + Multicolor",
        "Stock: a still rainbow.", "bool", False, advanced=True),
    Mod("led_on_color", "Light Show", "Always on + any other color",
        "Stock: that color.", "bool", False, advanced=True),
    Mod("led_breathe_multi", "Light Show", "Breathing + Multicolor",
        "Stock: a flowing rainbow.", "bool", False, advanced=True),
    Mod("led_breathe_color", "Light Show", "Breathing + any other color",
        "Stock: that color fading in and out.", "bool", False, advanced=True),
    Mod("rainbow_speed", "Light Show", "Flowing rainbow speed",
        "Breathing + Multicolor, when it is not replaced above.", "choice", 1.0,
        choices=RAINBOW_SPEEDS, labels=[_speed_label(v) for v in RAINBOW_SPEEDS], advanced=True),
    Mod("led_even", "Light Show", "Same brightness on all LEDs",
        "Stock dims LEDs 1-4 and 7-10 to 20% after every light effect, so only the two LEDs by the "
        "shoulders shine at full. On: all ten at full, as the preview shows.", "bool", False),
    Mod("anim_on_multi", "Light Show", "Custom animation: Always on + Multicolor", "", "anim", None),
    Mod("anim_on_color", "Light Show", "Custom animation: Always on + any other color", "", "anim", None),
    Mod("anim_breathe_multi", "Light Show", "Custom animation: Breathing + Multicolor", "", "anim", None),
    Mod("anim_breathe_color", "Light Show", "Custom animation: Breathing + any other color", "", "anim", None),
    Mod("menu_colors", "Light Show", "Menu colors",
        "The color each menu color shows as, e.g. {\"red\": \"#8000ff\"}.", "remap", {}),
    Mod("macros", "Macros", "Built-in macros",
        "Macros for the back buttons M1 to M4, made on the PC. A button set here always plays its "
        "macro: one recorded on the controller for that button is listed on its screen but does not "
        "play. The controller's screen cannot show the ones made here. Buttons left empty keep what "
        "the controller recorded.", "macros", {}),
]
for _m in MODS:
    if _m.kind == "anim":
        _m.default = {"frames": [list(STOCK_PATTERN)], "ms": 200, "fade": False, "menu_color": False,
                      "react": "none"}
BY_KEY = {m.key: m for m in MODS}
GROUPS = ["Buttons", "Macros", "Light Show", "Sticks", "Rumble", "Power", "Connection", "Names", "Advanced"]

# ----------------------------------------------------------------------------- built-in macros
# A macro table (firmware/MAP.md 1.7): length, 0, 0, then steps of 5 bytes: sticks (low nibble
# left, high nibble right: 0 up, then every 45 degrees counter-clockwise, 8 centered), D-pad and
# face buttons, shoulders/triggers/stick clicks, duration in units of 5 ms (low byte first).
MACRO_TABLES = 0x56870       # RAM: four tables, 0xd5 bytes apart, for M1 to M4
MACRO_TABLE_LEN = 0xD5
MACRO_KEYS = ("m1", "m2", "m3", "m4")
MACRO_MAX_STEPS = 40         # what the screen records (the table has room for 42)
MACRO_UNIT_MS = 5
MACRO_MAX_MS = 0xFFFF * MACRO_UNIT_MS
MACRO_DIRS = ("up", "up-left", "left", "down-left", "down", "down-right", "right", "up-right")
MACRO_BUTTONS = {"a": (1, 0x10), "b": (1, 0x20), "x": (1, 0x40), "y": (1, 0x80),
                 "lb": (2, 0x01), "rb": (2, 0x02), "lt": (2, 0x04), "rt": (2, 0x08),
                 "ls": (2, 0x10), "rs": (2, 0x20),
                 "up": (1, 0x02), "down": (1, 0x01), "left": (1, 0x08), "right": (1, 0x04)}
MACRO_HOOK = 0x1001353E      # site "macro_load"
MACRO_GAPS = 5               # the stub and the tables go in GAPS[5:], from the end of the last one


def macro_table(steps):
    """The table the firmware plays for ``steps`` (checked ones, see _check)."""
    body = b""
    for st in steps:
        b = [8 | 8 << 4, 0, 0]
        for k, shift in (("left_stick", 0), ("right_stick", 4)):
            if st.get(k):
                b[0] = b[0] & ~(15 << shift) | MACRO_DIRS.index(st[k]) << shift
        for name in st["hold"]:
            at, bit = MACRO_BUTTONS[name]
            b[at] |= bit
        body += bytes(b) + (st["ms"] // MACRO_UNIT_MS).to_bytes(2, "little")
    return bytes((2 + len(body), 0, 0)) + body


def macro_steps(table):
    """The steps of a table this tool wrote; ValueError for anything else."""
    n, rest = divmod(len(table) - 3, 5)
    if len(table) < 8 or rest or table[0] != len(table) - 1 or table[1] or table[2]:
        raise ValueError("not a macro table")
    steps = []
    for k in range(n):
        sticks, b1, b2, lo, hi = table[3 + 5 * k:8 + 5 * k]
        left, right = sticks & 15, sticks >> 4
        if left > 8 or right > 8 or b2 & 0xC0 or not lo | hi << 8:
            raise ValueError("not a macro step")
        st = {"hold": [name for name, (at, bit) in MACRO_BUTTONS.items() if (b1, b2)[at - 1] & bit]}
        if left < 8:
            st["left_stick"] = MACRO_DIRS[left]
        if right < 8:
            st["right_stick"] = MACRO_DIRS[right]
        st["ms"] = (lo | hi << 8) * MACRO_UNIT_MS
        steps.append(st)
    return steps


def macro_ms(steps):
    """How long the firmware takes to play ``steps``: each one lasts about 5 ms more than it says
    (seen in the emulator, not timed on a controller)."""
    return sum(st["ms"] + MACRO_UNIT_MS for st in steps)


MACRO_WORDS = {"a": "A", "b": "B", "x": "X", "y": "Y", "lb": "LB", "rb": "RB", "lt": "LT", "rt": "RT",
               "ls": "LS", "rs": "RS", "up": "dpad up", "down": "dpad down", "left": "dpad left",
               "right": "dpad right"}
MACRO_HELP = ("A, B, X, Y, LB, RB, LT, RT, LS, RS, dpad up, dpad down-left, left stick up, "
              "right stick down-right, or wait")


def macro_text(steps):
    """Steps as the text of a macro file: one step per line, what is held and then the ms. The d-pad
    reads like the sticks (dpad down-right); directions no d-pad can hold together stay apart."""
    lines = []
    for st in steps:
        pad = [b for b in ("up", "down", "left", "right") if b in st["hold"]]
        held = [MACRO_WORDS[b] for b in st["hold"] if b not in pad]
        held += [f"dpad {'-'.join(pad)}"] if "-".join(pad) in MACRO_DIRS else [MACRO_WORDS[b] for b in pad]
        held += [f"{side} stick {st[key]}" for side, key in (("left", "left_stick"), ("right", "right_stick"))
                 if key in st]
        lines.append(f"{' + '.join(held) or 'wait'} {st['ms']}")
    return "".join(line + "\n" for line in lines)


def _macro_way(words):
    """'down right', 'down-right' or 'right-down' as 'down-right'; None when it is no direction."""
    parts = words.replace("-", " ").split()
    way = "-".join(p for p in ("up", "down", "left", "right") if p in parts)
    return way if way in MACRO_DIRS and len(parts) == len(set(parts)) == len(way.split("-")) else None


def _macro_guess(token):
    """The nearest thing a macro can hold, as it is written, or None."""
    import difflib
    known = {v.lower(): v for k, v in MACRO_WORDS.items() if k not in ("up", "down", "left", "right")}
    known["wait"] = "wait"
    for what in ("dpad", "left stick", "right stick"):
        known.update({f"{what} {way}": f"{what} {way}" for way in MACRO_DIRS})
    near = difflib.get_close_matches(token, list(known), 1, 0.6)
    return known[near[0]] if near else None


def macro_from_text(text):
    """The checked steps of a macro file's text (none for an empty one). One step per line: what is
    held, joined with +, then the ms. # starts a note. Loose spellings pass (leftstick down right,
    d-pad up, 100ms). ModError names the line that is wrong, and the part of it in quotes."""
    import re
    words = {v.lower(): k for k, v in MACRO_WORDS.items() if k not in ("up", "down", "left", "right")}
    steps = []
    for n, line in enumerate(text.splitlines(), 1):
        parts = line.split("#", 1)[0].lower().split()
        if not parts:
            continue
        if parts[-1] == "ms":
            parts.pop()
        elif re.fullmatch(r"\d+ms", parts[-1]):
            parts[-1] = parts[-1][:-2]
        if len(parts) < 2 or not parts[-1].isdigit():
            raise ModError(f"line {n}: write what is held and then the ms, like 'A 500' or 'wait 100'")
        st = {"hold": [], "ms": int(parts.pop())}
        what = " ".join(parts)
        for token in ([] if what in ("wait", "nothing", "-") else what.split("+")):
            token = " ".join(token.split())
            if not token:
                raise ModError(f"line {n}: a + needs something held on both sides")
            stick = re.fullmatch(r"(left|right)[ -]?stick (.+)", token)
            pad = _macro_way(re.fullmatch(r"(?:d[ -]?pad )?(.*)", token).group(1))
            if stick:
                key, way = stick.group(1) + "_stick", _macro_way(stick.group(2))
                if way is None or key in st:
                    raise ModError(f"line {n}: '{token}': one direction per stick, of {', '.join(MACRO_DIRS)}")
                st[key] = way
            elif token in words:
                st["hold"].append(words[token])
            elif pad:
                st["hold"] += pad.split("-")
            else:
                guess = _macro_guess(token)
                raise ModError(f"line {n}: '{token}' is not something a macro can hold. "
                               + (f"Did you mean '{guess}'?" if guess else f"Use {MACRO_HELP}"))
        steps.append(_macro_step(f"line {n}", st))
    if len(steps) > MACRO_MAX_STEPS:
        raise ModError(f"{len(steps)} steps: a macro holds {MACRO_MAX_STEPS}")
    return steps


MACRO_STUB_LEN = 68            # of the stub, without its 24 bytes per table
MACRO_KEEP, MACRO_RESET = 12, 24   # entries in the stub, from its start
MACRO_CMD08_AT, MACRO_PC_AT, MACRO_RESET_AT = 0x10014C2C, 0x1004CDF4, 0x10014FF8   # the sites of those names


def _macro_stub(at, tables):
    """Code at ``at`` that copies each (button, address, length) table into RAM, with three ways in,
    each doing the instruction its hook replaced:

    * at + 0, from the loader (MACRO_HOOK): tables read from flash, about to return. Jumps back.
    * at + MACRO_KEEP, called (jal ra) where the screen's cmd 08 and the PC command have stored a
      table: the controller's screen sends its own macro list at every start, which would
      otherwise replace the built-in ones [seen on a controller].
    * at + MACRO_RESET, called where the factory reset has cleared the tables.

    Uses a0-a3, t0 and t1. The loader has restored its registers and uses t1 itself for its far
    calls; the command handlers saved ra and set a0-a5 again before they read them."""
    way_in = (sb("zero", -0x23, "a5") + jal("t1", 36 - 4) + jal("zero", MACRO_HOOK + 4 - (at + 8))
              + jal("t1", 36 - 12) + bytes.fromhex(SITES["macro_cmd08"].stock) + jalr("zero", "ra", 0)
              + bytes.fromhex(SITES["macro_reset"].stock) + jal("t1", 36 - 28) + jalr("zero", "ra", 0))
    out = b""
    copy = 24 * len(tables) + 4                    # the copy loop, after the return of this part
    for k, src, n in tables:
        d_hi, d_lo = _hi_lo(MACRO_TABLES + k * MACRO_TABLE_LEN)
        s_hi, s_lo = _hi_lo(src)
        out += (lui("a0", d_hi) + addi("a0", "a0", d_lo) + lui("a1", s_hi) + addi("a1", "a1", s_lo)
                + addi("a2", "zero", n))
        out += jal("t0", copy - len(out))
    out += jalr("zero", "t1", 0)
    out += (lbu("a3", 0, "a1") + sb("a3", 0, "a0") + addi("a1", "a1", 1) + addi("a0", "a0", 1)
            + addi("a2", "a2", -1) + bne("a2", "zero", -20) + jalr("zero", "t0", 0))
    assert len(way_in) == 36 and len(way_in + out) == MACRO_STUB_LEN + 24 * len(tables)
    return way_in + out


def _macro_plan(macros, snap=None):
    """(stub address, {address: bytes}) for checked ``macros``; (None, {}) when there are none.
    Everything is packed against the end of the last free gaps, so the light show keeps the front.
    ``snap``: the code of _snap_of, which then sits at the very end with the macros in front of it."""
    room = [[a, a + size] for a, size, _, _ in reversed(GAPS[MACRO_GAPS:])]
    fixed = dict(snap or {})
    for at in fixed:                               # each sits at the end of its gap: the room ends there
        for f in room:
            if f[0] <= at < f[1]:
                f[1] = at
    if not macros:
        return None, fixed

    def take(size):
        for f in room:
            if f[1] - f[0] >= size:
                f[1] -= size
                return f[1]
        raise ModError("the macros don't fit in the free space")
    stub_at = take(MACRO_STUB_LEN + 24 * len(macros))          # first: code needs an even address
    out, tables = dict(fixed), []
    for key, steps in macros.items():
        data = macro_table(steps)
        at = take(len(data))
        out[at] = data
        tables.append((MACRO_KEYS.index(key), at, len(data)))
    out[stub_at] = _macro_stub(stub_at, tables)
    return stub_at, out


def macro_used(s):
    """Bytes the built-in macros in ``s`` (and Record as played) take from the free space the light
    show also uses."""
    return sum(len(d) for d in _macro_plan(_check(BY_KEY["macros"], s.get("macros") or {}),
                                           _snap_of(s))[1].values())

LED_SCALE_STOCK = (20, 20, 20, 20, 100, 100, 20, 20, 20, 20)   # % per LED after the effect, LED 1 first
LED_ENTRY = 0x10013F5A       # start of the stock multicolor block (134 bytes)
LED_BLOCK_LEN = 134
LED_BRANCHES = 14            # the three c.bnez in front of it
LED_RETURN = 0x10013EB4      # per-LED scaling and send
LED_CODE_LEN = 76            # code bytes in front of the 30 color bytes
FRAMES_ADDR = 0x10010A10     # v0.3.1 and older: animation frames
LEGACY_MAX_FRAMES = 16
MAX_FRAMES = 48              # per animation
TICK_MS_ADDR = 0x11800       # incremented by the 1 ms timer interrupt (0x15e38)
CODE_ADDR = 0x10010CA0       # v0.3.1 and older: the animation player
LEDTASK_AT = 0x10013F4C      # start of site "ledtask"
LED_SLOTS = {"led_on_multi": 0x0E, "led_on_color": 0x96,            # offsets in "ledtask" of the
             "led_breathe_multi": 0x11A, "led_breathe_color": 0x120}  # first instruction of each path
OLD_LEDS_LEN = 148           # builds before 2026-11-30 patched only ledtask[0:148]
ANIM_OF = {"led_on_multi": "anim_on_multi", "led_on_color": "anim_on_color",
           "led_breathe_multi": "anim_breathe_multi", "led_breathe_color": "anim_breathe_color"}
SLOT_OF = {v: k for k, v in ANIM_OF.items()}
MENU_COLOR_OK = ("anim_on_color", "anim_breathe_color")   # Multicolor modes have no menu color
# what an animation reacts to; the number is what the engine sees (header flags >> 4)
# v3: a button reaction holds a mask for report bytes 0, 1, 2 and 10, kept in front of the frame table
BUTTON_MASK = {"buttons": (0xFF, 0xFF, 0x1F, 0x00), "button_a": (0x01, 0, 0, 0), "button_b": (0x02, 0, 0, 0),
               "button_x": (0x08, 0, 0, 0), "button_y": (0x10, 0, 0, 0), "button_lb": (0x40, 0, 0, 0),
               "button_rb": (0x80, 0, 0, 0), "button_back": (0, 0x04, 0, 0), "button_start": (0, 0x08, 0, 0),
               "button_ls": (0, 0x20, 0, 0), "button_rs": (0, 0x40, 0, 0), "button_dpad": (0, 0, 0x0F, 0),
               "button_home": (0, 0, 0x10, 0), "button_capture": (0, 0, 0x20, 0),
               "button_paddles": (0, 0, 0, 0x1E)}
# v5: "buttons_sides" lights each grip for the buttons on its side (paddles light both)
BUTTON_SIDES = ((0x40, 0x24, 0x2F, 0x1E),       # left: LB, Back, LS, D-pad, Capture
                (0x9B, 0x48, 0x10, 0x1E))       # right: A, B, X, Y, RB, Start, RS, Home
REACT_ID = {"none": 0, "triggers": 1, "triggers_glow": 3, "sticks": 4, "buttons": 2, "buttons_sides": 2,
            **{k: 2 for k in BUTTON_MASK}, "battery": 5, "turbo": 6, "macro": 7, "macro_progress": 8,
            "charging": 9, "charging_glow": 10}
CHARGE_STATE = 0x11335       # battery_task: 2 charging, 4 full (both with USB power), 0x0c on battery
BUTTON_REACTS = ("buttons_sides", *BUTTON_MASK)
STATUS_FLAGS = 0x113AB       # screen_buttons[3]: bit 2 turbo active, bit 4 macro playing (v4 reactions)
REACT = list(REACT_ID)
BUTTONS_AT = GAPS[3][0]      # v5: the button reaction (both grips), out of the first part
# the macro player (macro_play 0x10015b6e), one entry per back button M1-M4: playing bits, the step
# it is on and how many it has (bytes), the ms into this step and the step's length (u16)
MACRO_PLAYING = 0x10FDD
MACRO_STEP, MACRO_COUNT = 0x11AB4, 0x11AD8
MACRO_ELAPSED, MACRO_DURATION = 0x11AA8, 0x11A98
PROGRESS_AT = GAPS[2][0] + 24  # v6: macro progress, after the stubs, when an animation uses it
# v7: M1-M4 as the shift register gives them (bits 0-3, 0 = held), read every pass. Report byte 10,
# which v5 and v6 read for them, only gets the M bits while 0x1103b is set (a host command, 0xc9),
# so the paddles reaction never lit in normal use.
M_BUTTONS_RAW = 0x11629


def paddle_bits(raw):
    """M1-M4 held, in report byte 10's positions (bits 1-4), from the shift register byte (v7)."""
    return (~raw & 0x0F) << 1


def _mask_out(mask, version):
    """A button mask as the engine stores it: from v7 its 4th byte is for the shift register bits."""
    return (*mask[:3], (mask[3] >> 1) & 0x0F) if version >= 7 else tuple(mask)


def _mask_in(mask, version):
    return (*mask[:3], (mask[3] & 0x0F) << 1) if version >= 7 else tuple(mask)


def macro_progress(playing, step, count, elapsed, duration):
    """0..255: how far the first playing macro is (step + part of the step) / steps; 0 when none
    plays. step, count, elapsed, duration: one entry per macro M1-M4 (what the engine reads)."""
    bits = playing & 15
    if not bits:
        return 0
    k = (bits & -bits).bit_length() - 1
    part = min(elapsed[k] * 256 // (duration[k] + 1), 255)
    d = count[k] * 256
    return min((step[k] * 256 + part) * 255 // d if d else 255, 255)


def react_range(a):
    """(level when idle, level when fully on) of a reaction, 0..255 (v5; v4 had 48/0 and 255)."""
    low = 48 if a["react"] in BUTTON_REACTS or a["react"] in ("turbo", "macro") else 0
    return a.get("low", low), a.get("high", 255)


def react_masks(a):
    """(left grip mask, right grip mask) for report bytes 0, 1, 2 and 10."""
    if a["react"] == "buttons_sides":
        return BUTTON_SIDES
    if a["react"] in BUTTON_MASK:
        return BUTTON_MASK[a["react"]], BUTTON_MASK[a.get("react_right", a["react"])]
    return (0, 0, 0, 0), (0, 0, 0, 0)


def charge_level(charge, battery):
    """0..255 for the charging reactions (v8): full 255, charging the battery level, else 0."""
    return 255 if charge == 4 else min(battery, 100) * 255 // 100 if charge == 2 else 0


def react_levels(a, report, battery=60, flags=0, progress=0, paddles=None, charge=0x0C):
    """(left level, right level, fill) the engine computes: report = the 11 input report bytes,
    progress = macro_progress() 0..255, paddles = paddle_bits() for v7 (None: report byte 10),
    charge = the charge state (CHARGE_STATE)."""
    react = a["react"]
    raw_l = raw_r = 255
    fill = react in ("triggers", "battery", "macro_progress", "charging")
    if react in ("triggers", "triggers_glow"):
        raw_l, raw_r = report[8], report[9]
    elif react in BUTTON_REACTS:
        def hit(m):
            r10 = report[10] if paddles is None else paddles
            return 255 if (report[0] & m[0]) | (report[1] & m[1]) | (report[2] & m[2]) | (r10 & m[3]) else 0
        ml, mr = react_masks(a)
        raw_l, raw_r = hit(ml), hit(mr)
    elif react == "sticks":
        def dev(x, y):
            return min(255, 2 * max(abs(report[x] - 128), abs(report[y] - 128)))
        raw_l, raw_r = dev(4, 5), dev(6, 7)
    elif react in ("turbo", "macro"):
        raw_l = raw_r = 255 if flags & (4 if react == "turbo" else 16) else 0
    elif react == "battery":
        raw_l = raw_r = min(battery, 100) * 255 // 100
    elif react == "macro_progress":
        raw_l = raw_r = progress
    elif react in ("charging", "charging_glow"):
        raw_l = raw_r = charge_level(charge, battery)
    low, high = react_range(a)

    def level(r):
        return low + ((r + (r >> 7)) * (high - low) >> 8)
    return level(raw_l), level(raw_r), fill


# The seven colors of the controller menu, as the firmware's own color table holds them (0x1004e403).
# With menu colors set, the engine first finds the nearest of these to the color the screen sent
# and, if it is one the user changed, uses the new color instead.
MENU_COLORS = {"red": "#ff0000", "orange": "#ff1000", "yellow": "#ffff00", "green": "#00ff00",
               "cyan": "#00ffff", "blue": "#0001ff", "purple": "#ff00ff"}
MENU_TABLE = 0x1004E403
REMAP_LIMIT = 128 * 128      # squared distance: farther than this from all seven, nothing changes
REMAP_KEEP = 0x80000000      # table word of a menu color left as it is
# what the color light modes show when menu colors are set and they are not customized (the stock
# paths read the menu color directly, so the engine stands in for them)
STOCK_LIKE = {"led_on_color": {"frames": [["#ffffff"] * 10], "ms": 200, "fade": False, "menu_color": True,
                               "react": "none"},
              "led_breathe_color": {"frames": [["#ffffff"] * 10, ["#000000"] * 10], "ms": 1000, "fade": True,
                                    "menu_color": True, "react": "none"}}


def _rgb3(c):
    return tuple(int(c[k:k + 2], 16) for k in (1, 3, 5))


def menu_remap(rgb, colors):
    """The (r, g, b) the engine uses for menu color ``rgb`` with ``colors`` {menu color: "#rrggbb"}."""
    if not colors:
        return tuple(rgb)
    best, pick = REMAP_LIMIT, None
    for name, ref in MENU_COLORS.items():
        d = sum((a - b) ** 2 for a, b in zip(_rgb3(ref), rgb))
        if d < best:
            best, pick = d, name
    return _rgb3(colors[pick]) if pick in colors else tuple(rgb)


def _effective(s):
    """``s`` plus the stand-ins for uncustomized color light modes when menu colors are set."""
    if not s.get("menu_colors"):
        return s
    s = dict(s)
    for slot, a in STOCK_LIKE.items():
        if not s[slot]:
            s[slot], s[ANIM_OF[slot]] = True, a
    return s


def engine_frame(anim, t, report, color, brightness, battery=60, flags=0, menu_colors=None, progress=0,
                 paddles=None, charge=0x0C):
    """The 30 bytes (G R B per LED, LED 1 first) the LED engine writes for ``anim`` at ``t`` ms, from
    the inputs it reads: the 11-byte input report, the menu color and brightness, the battery, the
    turbo / macro flags and macro progress. The stock per-LED scaling comes after this."""
    color = menu_remap(color, menu_colors)
    frames = [_frame_bytes(f, anim["menu_color"]) for f in anim["frames"]]
    n, ms = len(frames), anim["ms"]
    idx = (t // ms) % n
    frac = ((t % ms) << 8) // ms if anim["fade"] else 0
    cur, nxt = frames[idx], frames[(idx + 1) % n]
    left, right, fill = react_levels(anim, report, battery, flags, progress, paddles, charge)
    out = []
    for k in range(30):
        j = k // 3 if anim["menu_color"] else k
        v = cur[j] + ((nxt[j] - cur[j]) * frac >> 8)
        if anim["menu_color"]:
            v = v * color[{0: 1, 1: 0, 2: 2}[k % 3]] // 255
        i = k // 3
        level, height = (right, i) if i < 5 else (left, 9 - i)
        f = max(0, min(255, level * 5 - height * 255)) if fill else level
        v = v * f // 255
        out.append(v * brightness // 255)
    return bytes(out)


BATTERY = 0x17E56            # battery percent from the screen chip (cmd 0C)
REPORT = 0x112C4             # internal input report: [0] [1] buttons, [2] d-pad + Home, [8] LT, [9] RT
LED_COLOR = 0x1136D          # menu color R, G, B (cmd 01)
LED_BRIGHTNESS = 0x11372     # menu brightness
ENGINE_AT = GAPS[0][0]       # the LED engine (v2: its per-LED loop)
FIRST_GAP = 4                # v2: the engine's first part sits in this gap
STUBS_AT = GAPS[2][0]        # 4 entry stubs, 6 bytes each: a2 = light mode, jump to the engine
HEADERS_AT = GAPS[1][0]      # 4 x 8 bytes: frame table, ms (u16), frames, flags
F_FADE, F_MENU, F_TRIGGERS, F_BUTTONS = 1, 2, 4, 8   # v1 (v0.4.0) used bits 2 and 3 for reactions


def _led_code(colors):
    """Copy loop: frame[i] = data[i] * brightness * fade / 65025, then continue the stock path."""
    code = b"".join([
        lui("a1", 0x11),
        lbu("a7", 0x372, "a1"),          # brightness byte of the LED settings (0x1136c + 6)
        lbu("a6", 0x649, "a1"),          # fade level used by the stock color path
        auipc("a3", 0),                  # a3 = address of this instruction
        addi("a4", "zero", 0),
        lui("t0", 0x10),
        addi("t0", "t0", -0x1FF),        # 0xfe01 = 255 * 255
        addi("t1", "zero", 30),
    ])
    loop = b"".join([
        add("a5", "a3", "a4"),
        lbu("a0", 0, "a5"),
        mul("a0", "a0", "a7"),
        mul("a0", "a0", "a6"),
        divu("a0", "a0", "t0"),
        add("a5", "s0", "a4"),           # s0 = LED frame buffer (0x11388)
        sb("a0", 0, "a5"),
        addi("a4", "a4", 1),
    ])
    head_len = len(code) + 4             # + the addi a3 below
    branch_at = head_len + len(loop)
    jal_at = branch_at + 4
    data_at = jal_at + 4
    auipc_at = 12
    blob = (code[:16] + addi("a3", "a3", data_at - auipc_at) + code[16:] + loop
            + bne("a4", "t1", head_len - branch_at) + jal("zero", LED_RETURN - (LED_ENTRY + jal_at)))
    assert len(blob) == data_at == LED_CODE_LEN
    for c in colors:
        r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
        blob += bytes((g, r, b))
    assert len(blob) <= LED_BLOCK_LEN, len(blob)
    return blob + b"\x00" * (LED_BLOCK_LEN - len(blob))


def _anim_code(nframes, frame_ms):
    """frame = tick_ms / frame_ms % nframes; copy it from FRAMES_ADDR, scaled like the stock path."""
    hi = (FRAMES_ADDR + 0x800) >> 12
    lo = FRAMES_ADDR - (hi << 12)
    head = b"".join([
        lui("a1", 0x11),
        lbu("a7", 0x372, "a1"),          # brightness
        lbu("a6", 0x649, "a1"),          # fade
        lui("a5", (TICK_MS_ADDR + 0x800) >> 12),
        lw("a4", TICK_MS_ADDR - (((TICK_MS_ADDR + 0x800) >> 12) << 12), "a5"),
        addi("a5", "zero", frame_ms),
        divu("a4", "a4", "a5"),
        addi("a5", "zero", nframes),
        remu("a4", "a4", "a5"),
        addi("a5", "zero", 30),
        mul("a4", "a4", "a5"),
        lui("a3", hi),
        addi("a3", "a3", lo),
        add("a3", "a3", "a4"),           # a3 = this frame
        addi("a4", "zero", 0),
        lui("t0", 0x10),
        addi("t0", "t0", -0x1FF),        # 255 * 255
        addi("t1", "zero", 30),
    ])
    loop = b"".join([
        add("a5", "a3", "a4"),
        lbu("a0", 0, "a5"),
        mul("a0", "a0", "a7"),
        mul("a0", "a0", "a6"),
        divu("a0", "a0", "t0"),
        add("a5", "s0", "a4"),           # s0 = LED frame buffer (0x11388)
        sb("a0", 0, "a5"),
        addi("a4", "a4", 1),
    ])
    branch_at = len(head) + len(loop)
    blob = head + loop + bne("a4", "t1", len(head) - branch_at)
    blob += jal("zero", LED_RETURN - (LED_ENTRY + len(blob)))
    assert len(blob) <= LED_BLOCK_LEN
    return blob + b"\x00" * (LED_BLOCK_LEN - len(blob))


ANIM_NFRAMES_AT, ANIM_MS_AT = 28, 20     # offsets of the two immediates in _anim_code


def _player_code(nframes, frame_ms):
    """LEDs = frame[tick_ms / frame_ms % nframes] x menu brightness / 255, then the stock send.

    Runs at CODE_ADDR; any of the four lit menu paths can jump here. The fade level is not
    used: Breathing does not reset it, so it could leave the animation dim.
    """
    hi = (FRAMES_ADDR + 0x800) >> 12
    tick_hi = (TICK_MS_ADDR + 0x800) >> 12
    head = b"".join([
        lui("a1", 0x11),
        lbu("a7", 0x372, "a1"),          # menu brightness
        lui("a5", tick_hi),
        lw("a4", TICK_MS_ADDR - (tick_hi << 12), "a5"),
        addi("a5", "zero", frame_ms),    # +16
        divu("a4", "a4", "a5"),
        addi("a5", "zero", nframes),     # +24
        remu("a4", "a4", "a5"),
        addi("a5", "zero", 30),
        mul("a4", "a4", "a5"),
        lui("a3", hi),
        addi("a3", "a3", FRAMES_ADDR - (hi << 12)),
        add("a3", "a3", "a4"),           # a3 = this frame
        addi("a4", "zero", 0),
        addi("t0", "zero", 255),
        addi("t1", "zero", 30),
    ])
    loop = b"".join([
        add("a5", "a3", "a4"),
        lbu("a0", 0, "a5"),
        mul("a0", "a0", "a7"),
        divu("a0", "a0", "t0"),
        add("a5", "s0", "a4"),           # s0 = LED frame buffer (0x11388), set by led_task
        sb("a0", 0, "a5"),
        addi("a4", "a4", 1),
    ])
    branch_at = len(head) + len(loop)
    blob = head + loop + bne("a4", "t1", len(head) - branch_at)
    blob += jal("zero", LED_RETURN - (CODE_ADDR + len(blob)))
    assert len(blob) <= 112
    return blob + b"\x00" * (112 - len(blob))


PLAYER_MS_AT, PLAYER_NFRAMES_AT = 16, 24


def _grb(frame):
    out = b""
    for c in frame:
        out += bytes((int(c[3:5], 16), int(c[1:3], 16), int(c[5:7], 16)))
    return out


def _rgb_list(grb):
    return [f"#{grb[i + 1]:02x}{grb[i]:02x}{grb[i + 2]:02x}" for i in range(0, len(grb), 3)]


def _asm(items, at, labels_out=None):
    """Assemble 4-byte instructions with labels: bytes, "label:", ("b", kind, rs1, rs2, label),
    ("j", label). A label may also be an absolute address (int). ``labels_out`` gets
    {label: address}."""
    pos, labels = 0, {}
    for it in items:
        if isinstance(it, str):
            labels[it.rstrip(":")] = pos
        else:
            pos += len(it) if isinstance(it, bytes) else 4
    out = b""
    for it in items:
        if isinstance(it, str):
            continue
        if isinstance(it, bytes):
            out += it
        elif it[0] == "b":
            to = it[4] - at if isinstance(it[4], int) else labels[it[4]]
            out += branch(it[1], it[2], it[3], to - len(out))
        else:
            to = it[1] - at if isinstance(it[1], int) else labels[it[1]]
            out += jal("zero", to - len(out))
    if labels_out is not None:
        labels_out.update({k: at + v for k, v in labels.items()})
    return out


def _hi_lo(addr):
    hi = (addr + 0x800) >> 12
    return hi & 0xFFFFF, addr - (hi << 12)


# ----------------------------------------------------------------------------- all or nothing in the menu
SNAP_TRIGGER_AT = 0x10017162  # site "snap_trigger": LT is stored, RT is in a0, nothing is derived yet
SNAP_STICK_AT = 0x1001743E    # site "snap_stick": the mapped sticks are final, nothing is derived yet
MENU_OPEN = 0x1233B           # set by the screen (cmd 0D AA) while its menu is open
MENU_KEEP = 0x1103B           # set: the stock firmware does not blank the report in the menu
SNAP_TILT = 0x3100            # a stick counts as tilted past this, of 0x8000 (38%: eight equal parts at full tilt)
SNAP_PRESS = 0x80             # a trigger counts as pressed from this, of 0xff
# what a macro plays for each direction (x, y of 0xffff, 0x8000 centered; read from the emulator)
SNAP_AXES = ((0x257E, 0x257D), (0x8000, 0x0000), (0xDA82, 0x257E),     # up-left, up, up-right
             (0x0000, 0x8000), (0x8000, 0x8000), (0xFFFF, 0x8000),     # left, centered, right
             (0x257E, 0xDA82), (0x8000, 0xFFFF), (0xDA82, 0xDA81))     # down-left, down, down-right


def _snap_code(at, entries=None):
    """Code at ``at`` for "Record as played": two routines called from input_process (0x10016f4e)
    in place of one instruction each, which they run before they return. While the screen menu is
    open (and the stock firmware would blank the report), sticks and triggers become what a macro
    plays: fully tilted or pressed, or nothing.

    * Triggers, at SNAP_TRIGGER_AT: LT is in the report (8(s0)) and RT in a0. The LT and RT bits
      and the percents for the screen are worked out after it, from these.
    * Sticks, at SNAP_STICK_AT: the 16-bit axes (s2) are final. The report bytes and the percents
      for the screen are worked out after it, from these.

    Uses a1 to a5 (and a0 as the stock code leaves it), which the stock code sets again before it
    reads them. ``entries`` gets the two entry addresses."""
    def menu_open(reg, skip):
        hi, lo = _hi_lo(MENU_OPEN)
        hi2, lo2 = _hi_lo(MENU_KEEP)
        return [lui(reg, hi), lbu(reg, lo, reg), ("b", "beq", reg, "zero", skip),
                lui(reg, hi2), lbu(reg, lo2, reg), ("b", "bne", reg, "zero", skip)]
    tilt_hi = (SNAP_TILT + 0x800) >> 12
    items = ["triggers:"] + menu_open("a1", "t_done") + [
        lbu("a1", 8, "s0"), sltiu("a1", "a1", SNAP_PRESS), addi("a1", "a1", -1), sb("a1", 8, "s0"),   # LT 0 or ff
        sltiu("a0", "a0", SNAP_PRESS), addi("a0", "a0", -1), andi("a0", "a0", 0xFF),                 # RT 0 or ff
        "t_done:",
        bytes.fromhex(SITES["snap_trigger"].stock),            # lbu a4, 8(s0)
        jalr("zero", "ra", 0),
        "sticks:"] + menu_open("a1", "s_done") + [
        lui("a5", tilt_hi), addi("a5", "a5", SNAP_TILT - (tilt_hi << 12)),
        addi("a1", "s2", 0),
        "stick:",
        lhu("a2", 0, "a1"), lhu("a3", 2, "a1"),
        lui("a4", 0xFFFF8), add("a2", "a2", "a4"), add("a3", "a3", "a4"),       # from the center
        slt("a4", "a5", "a2"), add("a2", "a2", "a5"), srli("a2", "a2", 31),
        sub("a4", "a4", "a2"), addi("a4", "a4", 1),                             # a4: 0 left, 1, 2 right
        slt("a2", "a5", "a3"), add("a3", "a3", "a5"), srli("a3", "a3", 31),
        sub("a2", "a2", "a3"), addi("a2", "a2", 1),                             # a2: 0 up, 1, 2 down
        slli("a3", "a2", 1), add("a3", "a3", "a2"), add("a3", "a3", "a4"), slli("a3", "a3", 2),
        ("la", "a2", "table"), add("a3", "a3", "a2"),
        lhu("a2", 0, "a3"), lhu("a4", 2, "a3"),
        sh("a2", 0, "a1"), sh("a4", 2, "a1"),
        addi("a1", "a1", 4), addi("a2", "s2", 8),
        ("b", "bne", "a1", "a2", "stick"),
        "s_done:",
        bytes.fromhex(SITES["snap_stick"].stock),              # lhu a5, 0x58(s11)
        jalr("zero", "ra", 0),
        "table:",
        b"".join(x.to_bytes(2, "little") + y.to_bytes(2, "little") for x, y in SNAP_AXES)]
    pos, where = 0, {}                                # ("la", rd, label): lui + addi of the label's address
    for it in items:
        if isinstance(it, str):
            where[it.rstrip(":")] = at + pos
        else:
            pos += 8 if it[0] == "la" else len(it) if isinstance(it, bytes) else 4
    hi, lo = _hi_lo(where["table"])
    flat = []
    for it in items:
        flat += [lui(it[1], hi), addi(it[1], it[1], lo)] if not isinstance(it, (str, bytes)) and it[0] == "la" else [it]
    if entries is not None:
        entries.update(triggers=where["triggers"], sticks=where["sticks"])
    return _asm(flat, at)


SNAP_LEN = len(_snap_code(0x10000000))
SNAP_AT = GAPS[-1][0] + GAPS[-1][1] - SNAP_LEN         # the very end of the free space
SNAP_ENTRIES = {}
_snap_code(SNAP_AT, SNAP_ENTRIES)


STRETCH_NEXT_AT, STRETCH_FIRST_AT = 0x10015DA2, 0x10015F90     # sites "macro_dur_next" and "macro_dur_first"


def _stretch_code(at, extra, builtin=0):
    """Code at ``at`` for "Macro replay speed": two routines called from macro_play (0x10015b6e) in
    place of the instruction that stores the length of a step, which they do before they return.
    The length a5, in units of 5 ms, becomes a5 x 97 / 64 + ``extra`` (1.516 x: the screen stores
    0.66 of the real length). ``builtin``: a mask of back buttons whose macro is left as it is,
    bit 0 for the first table.

    * Next step, at STRETCH_NEXT_AT: the button's bit is in s10, the store is sh a5, 0(s3); a3 is
      free (set right after).
    * First step, at STRETCH_FIRST_AT: the button's bit is in s8, the store is sh a5, 0(a3); a2 is
      free (the loop sets it again).
    ra is free in macro_play: it was saved at entry and a call was made just before each site."""
    def longer(tmp, bit, done):
        return [andi(tmp, bit, builtin), ("b", "bne", tmp, "zero", done),
                srli(tmp, "a5", 1), add("a5", "a5", tmp),             # x 1.5
                srli(tmp, tmp, 5), add("a5", "a5", tmp),              # + 1/64
                addi("a5", "a5", extra)]
    return _asm(longer("a3", "s10", "n_done") + [
        "n_done:", bytes.fromhex(SITES["macro_dur_next"].stock), jalr("zero", "ra", 0)]
        + longer("a2", "s8", "f_done") + [
        "f_done:", bytes.fromhex(SITES["macro_dur_first"].stock), jalr("zero", "ra", 0)], at)


STRETCH_LEN = len(_stretch_code(0x10000000, 0))
STRETCH_AT = SNAP_AT - STRETCH_LEN                     # in front of "Record as played"
STRETCH_ENTRIES = {"next": STRETCH_AT, "first": STRETCH_AT + STRETCH_LEN // 2}
STRETCH_EXTRA_AT = STRETCH_AT + 6 * 4                  # the addi of the first routine: it holds ``extra``


TOGGLE_AT_SITE = 0x10015B88                            # site "macro_edge"
MACRO_FLAGS = 0x1101F                                  # macro_play's flag byte of the back buttons


def _toggle_code(at):
    """Code at ``at`` for "Macro toggle", called from macro_play (0x10015b6e) in place of the store
    of its flag byte, which it does with another value before it returns.

    Stock keeps in the low four bits of MACRO_FLAGS a bit per back button that flips on every pass
    while the button is held; a macro starts when its bit and its button are both set and nothing
    plays. Here the low bits are the buttons pressed since the last pass, and the high four bits
    (zero in stock) the buttons held at the last pass. A new press of the button whose macro plays
    clears its bit in MACRO_PLAYING and is not passed on, so the macro stops and does not start
    again; any other new press goes through as in stock.

    At the site a4 holds the buttons held now and s3 is 0x11000; a1-a3 and a5 are free (a5 is set
    right after, the function takes no arguments), ra was saved four instructions before.

    A second routine, at ``at`` + TOGGLE_CHANGED, replaces the read of the flag byte that asks
    "did a back button change?" (TOGGLE_CHANGED_SITE) and leaves the high bits out of the answer:
    stock then stops every macro that is not the held button's, on every pass a button is held."""
    hi, lo = _hi_lo(MACRO_PLAYING)
    flag = MACRO_FLAGS - 0x11000
    return _asm([
        lbu("a1", flag, "s3"), srli("a1", "a1", 4), xori("a1", "a1", -1), and_("a1", "a1", "a4"),   # newly pressed
        lui("a2", hi), lbu("a3", lo, "a2"),
        and_("a5", "a1", "a3"),                        # a new press of a button whose macro plays
        ("b", "beq", "a5", "zero", "keep"),
        xor("a3", "a3", "a5"), sb("a3", lo, "a2"),     # stop it
        xor("a1", "a1", "a5"),                         # and do not start it again
        "keep:",
        slli("a5", "a4", 4), or_("a5", "a5", "a1"),
        bytes.fromhex(SITES["macro_edge"].stock),      # sb a5, 0x1f(s3)
        jalr("zero", "ra", 0),
        bytes.fromhex(SITES["macro_changed"].stock),   # lbu a5, 0x1f(s3)
        andi("a5", "a5", 15),
        jalr("zero", "ra", 0)], at)


TOGGLE_LEN = len(_toggle_code(0x10000000))
TOGGLE_CHANGED, TOGGLE_CHANGED_SITE = TOGGLE_LEN - 12, 0x10015CCA      # the second routine and its site
TOGGLE_AT = GAPS[-2][0] + GAPS[-2][1] - TOGGLE_LEN     # the end of the free gap before the last one


def _snap_of(s):
    """The code at the end of the free space that ``s`` needs, for "Record as played", "Macro
    replay speed" and "Macro toggle": {address: code}, or None."""
    out = {}
    if s.get("macro_toggle"):
        out[TOGGLE_AT] = _toggle_code(TOGGLE_AT)
    if s.get("macro_exact"):
        out[SNAP_AT] = _snap_code(SNAP_AT)
    if s.get("macro_stretch"):
        built_in = sum(1 << MACRO_KEYS.index(k) for k in s.get("macros") or {})
        out[STRETCH_AT] = _stretch_code(STRETCH_AT, s["macro_stretch"], built_in)
    return out or None


def _engine_v1():
    """The v0.4.0 LED engine at ENGINE_AT, kept to read its builds; a2 = light mode 0..3.

    For each of the 30 LED bytes: the current frame, blended into the next one when fading
    (frac = time into the frame / frame time), times the menu color when the frames are brightness
    only, times the trigger fill or the button glow, times the menu brightness; then the stock
    per-LED scaling and send at LED_RETURN. Uses a0-a7, t0, t1 like the stock paths; s0 = the
    LED frame buffer.
    """
    engine = ENGINE_AT
    hdr_hi, hdr_lo = _hi_lo(HEADERS_AT)
    tick_hi, tick_lo = _hi_lo(TICK_MS_ADDR)
    r_hi, _ = _hi_lo(REPORT)
    lt, rt, b0 = REPORT - (r_hi << 12) + 8, REPORT - (r_hi << 12) + 9, REPORT - (r_hi << 12)
    c_hi, c_lo = _hi_lo(LED_COLOR)
    br_lo = LED_BRIGHTNESS - (c_hi << 12)
    code = _asm([
        slli("a2", "a2", 3),
        lui("a5", hdr_hi), addi("a5", "a5", hdr_lo), add("a2", "a2", "a5"),     # a2 = header
        lui("a5", tick_hi), lw("a0", tick_lo, "a5"),                             # a0 = ms since boot
        lhu("a5", 4, "a2"),
        divu("a4", "a0", "a5"),                                                  # a4 = frame count
        remu("a6", "a0", "a5"), slli("a6", "a6", 8), divu("a6", "a6", "a5"),    # a6 = frac 0..255
        lbu("t1", 7, "a2"),                                                      # t1 = flags
        andi("a5", "t1", F_FADE), ("b", "bne", "a5", "zero", "fade"),
        addi("a6", "zero", 0),
        "fade:",
        lbu("a5", 6, "a2"),
        remu("a4", "a4", "a5"),                                                  # this frame
        addi("a1", "a4", 1), ("b", "bltu", "a1", "a5", "next"),
        addi("a1", "zero", 0),                                                   # next frame
        "next:",
        lw("a5", 0, "a2"),                                                       # frame table
        slli("a4", "a4", 2), add("a4", "a4", "a5"), lw("a3", 0, "a4"),           # a3 = this frame
        slli("a1", "a1", 2), add("a1", "a1", "a5"), lw("a2", 0, "a1"),           # a2 = next frame
        lui("a1", c_hi), lbu("a7", br_lo, "a1"),                                 # a7 = brightness
        addi("a4", "zero", 0),                                                   # a4 = byte 0..29
        "loop:",
        addi("a1", "a4", 0),
        andi("a5", "t1", F_MENU), ("b", "beq", "a5", "zero", "own"),
        addi("a5", "zero", 3), divu("a1", "a4", "a5"),                           # brightness frames: LED
        "own:",
        add("a5", "a3", "a1"), lbu("a0", 0, "a5"),
        add("a5", "a2", "a1"), lbu("a5", 0, "a5"),
        sub("a5", "a5", "a0"), mul("a5", "a5", "a6"), srai("a5", "a5", 8),
        add("a0", "a0", "a5"),                                                   # a0 = value 0..255
        andi("a5", "t1", F_MENU), ("b", "beq", "a5", "zero", "colored"),
        addi("a5", "zero", 3), remu("t0", "a4", "a5"),                           # 0 G, 1 R, 2 B
        sltiu("a5", "t0", 2), xor("t0", "t0", "a5"),                             # -> R G B offset 1 0 2
        lui("a5", c_hi), add("a5", "a5", "t0"), lbu("a5", c_lo, "a5"),
        mul("a0", "a0", "a5"), addi("a5", "zero", 255), divu("a0", "a0", "a5"),
        "colored:",
        andi("a5", "t1", F_TRIGGERS), ("b", "beq", "a5", "zero", "triggers_done"),
        addi("a5", "zero", 3), divu("a1", "a4", "a5"),                           # a1 = LED 0..9
        lui("t0", r_hi),
        addi("a5", "zero", 5), ("b", "bltu", "a1", "a5", "left"),
        addi("a1", "a1", -9), sub("a1", "zero", "a1"),                           # right: height 9-i
        lbu("t0", rt, "t0"), ("j", "level"),
        "left:",
        lbu("t0", lt, "t0"),                                                     # left: height i
        "level:",
        mul("t0", "t0", "a5"), addi("a5", "zero", 255), mul("a1", "a1", "a5"),
        sub("t0", "t0", "a1"),                                                   # trigger x 5 - height x 255
        ("b", "bge", "t0", "zero", "not_neg"), addi("t0", "zero", 0),
        "not_neg:",
        ("b", "bge", "a5", "t0", "not_big"), addi("t0", "a5", 0),
        "not_big:",
        mul("a0", "a0", "t0"), divu("a0", "a0", "a5"),
        "triggers_done:",
        andi("a5", "t1", F_BUTTONS), ("b", "beq", "a5", "zero", "buttons_done"),
        lui("t0", r_hi),
        lbu("a1", b0, "t0"), lbu("a5", b0 + 1, "t0"), or_("a1", "a1", "a5"),
        lbu("a5", b0 + 2, "t0"), andi("a5", "a5", 0x1F), or_("a1", "a1", "a5"),  # any button held
        addi("a5", "zero", 255), ("b", "bne", "a1", "zero", "held"),
        addi("a5", "zero", 48),
        "held:",
        mul("a0", "a0", "a5"), addi("a5", "zero", 255), divu("a0", "a0", "a5"),
        "buttons_done:",
        mul("a0", "a0", "a7"), addi("a5", "zero", 255), divu("a0", "a0", "a5"),  # menu brightness
        add("a5", "s0", "a4"), sb("a0", 0, "a5"),
        addi("a4", "a4", 1), addi("a5", "zero", 30), ("b", "bne", "a4", "a5", "loop"),
    ], engine)
    code += jal("zero", LED_RETURN - (engine + len(code)))
    assert len(code) <= GAPS[0][1], len(code)
    return code


def _engine_v2(remap=False):
    """The v0.4.1 engine, kept to read its builds: part one in gap FIRST_GAP, loop at ENGINE_AT.

    Before the loop: this frame and the next (blend 0..255 when fading), then the reaction as a
    level per grip and fill or glow, packed with the menu brightness into a7:
    brightness | left << 8 | right << 16 | fill << 24. LEDs 1-5 are the right grip (bottom to
    top), 6-10 the left grip (top to bottom), seen as the player holds it.
    For each of the 30 LED bytes: blend, times the menu color when the frames are brightness only,
    times the grip level (or, for fill, how far that height is under the level), times the menu
    brightness; then the stock per-LED scaling and send at LED_RETURN.
    """
    hdr_hi, hdr_lo = _hi_lo(HEADERS_AT)
    tick_hi, tick_lo = _hi_lo(TICK_MS_ADDR)
    r_hi, _ = _hi_lo(REPORT)
    r0 = REPORT - (r_hi << 12)
    c_hi, c_lo = _hi_lo(LED_COLOR)
    br_lo = LED_BRIGHTNESS - (c_hi << 12)
    b_hi, b_lo = _hi_lo(BATTERY)
    first_at, loop_at = GAPS[FIRST_GAP][0], ENGINE_AT

    def stick(x, y, rd):
        """rd = max(|x - 128|, |y - 128|) x 2, at most 255 (uses a0)."""
        return [lbu(rd, r0 + x, "a4"), addi(rd, rd, -128), ("b", "bge", rd, "zero", f"ax{x}"),
                sub(rd, "zero", rd), f"ax{x}:",
                lbu("a0", r0 + y, "a4"), addi("a0", "a0", -128), ("b", "bge", "a0", "zero", f"ay{y}"),
                sub("a0", "zero", "a0"), f"ay{y}:",
                ("b", "bge", rd, "a0", f"mx{x}"), addi(rd, "a0", 0), f"mx{x}:",
                slli(rd, rd, 1), addi("a0", "zero", 255), ("b", "bge", "a0", rd, f"cl{x}"),
                addi(rd, "a0", 0), f"cl{x}:"]

    first = _asm([
        slli("a2", "a2", 3),
        lui("a5", hdr_hi), addi("a5", "a5", hdr_lo), add("a2", "a2", "a5"),     # a2 = header
        lui("a5", tick_hi), lw("a0", tick_lo, "a5"),                             # a0 = ms since boot
        lhu("a5", 4, "a2"),
        divu("a4", "a0", "a5"),
        remu("a6", "a0", "a5"), slli("a6", "a6", 8), divu("a6", "a6", "a5"),    # a6 = blend 0..255
        lbu("t1", 7, "a2"),                                                      # t1 = flags
        andi("a5", "t1", F_FADE), ("b", "bne", "a5", "zero", "fade"),
        addi("a6", "zero", 0),
        "fade:",
        lbu("a5", 6, "a2"),
        remu("a4", "a4", "a5"),
        addi("a1", "a4", 1), ("b", "bltu", "a1", "a5", "next"),
        addi("a1", "zero", 0),
        "next:",
        lw("a5", 0, "a2"),
        slli("a4", "a4", 2), add("a4", "a4", "a5"), lw("a3", 0, "a4"),           # a3 = this frame
        slli("a1", "a1", 2), add("a1", "a1", "a5"), lw("a2", 0, "a1"),           # a2 = next frame
        # reaction: a1 = left grip level, a5 = right grip level, t0 = fill
        lui("a4", r_hi),
        addi("a1", "zero", 255), addi("a5", "zero", 255), addi("t0", "zero", 0),
        srli("a0", "t1", 4),
        addi("a7", "zero", REACT_ID["triggers"]), ("b", "bne", "a0", "a7", "not_fill"),
        addi("t0", "zero", 1), ("j", "triggers"),
        "not_fill:",
        addi("a7", "zero", REACT_ID["triggers_glow"]), ("b", "bne", "a0", "a7", "not_glow"),
        "triggers:",
        lbu("a1", r0 + 8, "a4"), lbu("a5", r0 + 9, "a4"), ("j", "levels"),       # LT left, RT right
        "not_glow:",
        addi("a7", "zero", REACT_ID["buttons"]), ("b", "bne", "a0", "a7", "not_buttons"),
        lbu("a1", r0, "a4"), lbu("a5", r0 + 1, "a4"), or_("a1", "a1", "a5"),
        lbu("a5", r0 + 2, "a4"), andi("a5", "a5", 0x1F), or_("a1", "a1", "a5"),  # any button held
        addi("a5", "zero", 255), ("b", "bne", "a1", "zero", "held"),
        addi("a5", "zero", 48),
        "held:",
        addi("a1", "a5", 0), ("j", "levels"),
        "not_buttons:",
        addi("a7", "zero", REACT_ID["sticks"]), ("b", "bne", "a0", "a7", "not_sticks"),
        *stick(4, 5, "a1"), *stick(6, 7, "a5"), ("j", "levels"),
        "not_sticks:",
        addi("a7", "zero", REACT_ID["battery"]), ("b", "bne", "a0", "a7", "levels"),
        lui("a0", b_hi), lbu("a1", b_lo, "a0"),
        addi("a0", "zero", 100), ("b", "bgeu", "a0", "a1", "pct"), addi("a1", "a0", 0),
        "pct:",
        addi("a0", "zero", 255), mul("a1", "a1", "a0"), addi("a0", "zero", 100), divu("a1", "a1", "a0"),
        addi("a5", "a1", 0), addi("t0", "zero", 1),
        "levels:",
        slli("a1", "a1", 8), slli("a5", "a5", 16), or_("a1", "a1", "a5"),
        slli("t0", "t0", 24), or_("a1", "a1", "t0"),
        lui("a5", c_hi), lbu("a7", br_lo, "a5"), or_("a7", "a7", "a1"),         # a7 = packed levels
        addi("a4", "zero", 0),                                                   # a4 = byte 0..29
    ], first_at)
    first += jal("zero", loop_at - (first_at + len(first)))
    loop = _asm([
        "loop:",
        addi("a1", "a4", 0),
        andi("a5", "t1", F_MENU), ("b", "beq", "a5", "zero", "own"),
        addi("a5", "zero", 3), divu("a1", "a4", "a5"),                           # brightness frames: LED
        "own:",
        add("a5", "a3", "a1"), lbu("a0", 0, "a5"),
        add("a5", "a2", "a1"), lbu("a5", 0, "a5"),
        sub("a5", "a5", "a0"), mul("a5", "a5", "a6"), srai("a5", "a5", 8),
        add("a0", "a0", "a5"),                                                   # a0 = value 0..255
        andi("a5", "t1", F_MENU), ("b", "beq", "a5", "zero", "colored"),
        addi("a5", "zero", 3), remu("t0", "a4", "a5"),                           # 0 G, 1 R, 2 B
        sltiu("a5", "t0", 2), xor("t0", "t0", "a5"),                             # -> R G B offset 1 0 2
        *([lui("a5", c_hi), add("a5", "a5", "t0"), lbu("a5", c_lo, "a5")] if not remap else [
            addi("a5", "t0", 1), slli("a5", "a5", 3), srl("a5", "t1", "a5"),     # menu colors: t1 holds
            andi("a5", "a5", 255)]),                                             # the color R G B << 8
        mul("a0", "a0", "a5"), addi("a5", "zero", 255), divu("a0", "a0", "a5"),
        "colored:",
        addi("a5", "zero", 3), divu("a1", "a4", "a5"),                           # a1 = LED 0..9
        addi("a5", "zero", 5), ("b", "bltu", "a1", "a5", "right"),
        addi("a1", "a1", -9), sub("a1", "zero", "a1"),                           # left grip: height 9 - i
        srli("t0", "a7", 8), ("j", "grip"),
        "right:",
        srli("t0", "a7", 16),                                                    # right grip: height i
        "grip:",
        andi("t0", "t0", 255),
        srli("a5", "a7", 24), ("b", "beq", "a5", "zero", "scale"),
        addi("a5", "zero", 5), mul("t0", "t0", "a5"), addi("a5", "zero", 255), mul("a1", "a1", "a5"),
        sub("t0", "t0", "a1"),                                                   # level x 5 - height x 255
        ("b", "bge", "t0", "zero", "not_neg"), addi("t0", "zero", 0),
        "not_neg:",
        ("b", "bge", "a5", "t0", "scale"), addi("t0", "a5", 0),
        "scale:",
        mul("a0", "a0", "t0"), addi("a5", "zero", 255), divu("a0", "a0", "a5"),
        andi("a5", "a7", 255), mul("a0", "a0", "a5"), addi("a5", "zero", 255), divu("a0", "a0", "a5"),
        add("a5", "s0", "a4"), sb("a0", 0, "a5"),
        addi("a4", "a4", 1), addi("a5", "zero", 30), ("b", "bne", "a4", "a5", "loop"),
    ], loop_at)
    loop += jal("zero", LED_RETURN - (loop_at + len(loop)))
    assert len(first) <= GAPS[FIRST_GAP][1] and len(loop) <= GAPS[0][1], (len(first), len(loop))
    return first, loop


def _engine(version=8, labels_out=None, remap=False):
    """The LED engine (v5; 3 and 4 give the v0.5.1-v0.7.1 and v0.8 ones, to read their builds): part
    one in gap FIRST_GAP, the per-LED loop at ENGINE_AT, then the stick reaction (and from v4 the
    turbo and macro reactions) after the loop; in v5 the button reaction is at BUTTONS_AT.
    a2 = light mode 0..3.

    v5: a7 holds the frame table, which has in front of it: low, high, 0, 0, the left grip's button
    mask, the right grip's. Each grip's raw level r (0..255) becomes low + (r + r >> 7) x (high - low)
    >> 8 at "levels", so a reaction can have a floor, a ceiling, or go darker when on.

    Part one: this frame and the next (blend 0..255 when fading), the button mask in front of the
    frame table, then the reaction as a level per grip and fill or glow, packed with the menu
    brightness into a7: brightness | left << 8 | right << 16 | fill << 24. LEDs 1-5 are the right
    grip (bottom to top), 6-10 the left grip (top to bottom), seen as the player holds it.
    The loop: for each of the 30 LED bytes, blend, times the menu color when the frames are
    brightness only, times the grip level (or, for fill, how far that height is under the level),
    times the menu brightness; then the stock per-LED scaling and send at LED_RETURN.
    """
    hdr_hi, hdr_lo = _hi_lo(HEADERS_AT)
    tick_hi, tick_lo = _hi_lo(TICK_MS_ADDR)
    r_hi, _ = _hi_lo(REPORT)
    r0 = REPORT - (r_hi << 12)
    c_hi, c_lo = _hi_lo(LED_COLOR)
    br_lo = LED_BRIGHTNESS - (c_hi << 12)
    b_hi, b_lo = _hi_lo(BATTERY)
    ch_hi, ch_lo = _hi_lo(CHARGE_STATE)
    first_at, loop_at = GAPS[FIRST_GAP][0], ENGINE_AT
    _, loop = _engine_v2(remap)                  # the per-LED loop (with menu colors: color from t1)
    tail_at = loop_at + len(loop)

    def stick(x, y, rd):
        """rd = max(|x - 128|, |y - 128|) x 2, at most 255 (uses a0)."""
        return [lbu(rd, r0 + x, "a4"), addi(rd, rd, -128), ("b", "bge", rd, "zero", f"ax{x}"),
                sub(rd, "zero", rd), f"ax{x}:",
                lbu("a0", r0 + y, "a4"), addi("a0", "a0", -128), ("b", "bge", "a0", "zero", f"ay{y}"),
                sub("a0", "zero", "a0"), f"ay{y}:",
                ("b", "bge", rd, "a0", f"mx{x}"), addi(rd, "a0", 0), f"mx{x}:",
                slli(rd, rd, 1), addi("a0", "zero", 255), ("b", "bge", "a0", rd, f"cl{x}"),
                addi(rd, "a0", 0), f"cl{x}:"]

    def tail_items(levels):
        items = [*stick(4, 5, "a1"), *stick(6, 7, "a5"), ("j", levels)]
        if version < 4:
            return items
        f_hi, f_lo = _hi_lo(STATUS_FLAGS)
        return items + [                                # a0 = 0 turbo, 1 macro: brighter while it is on
            "flags:",
            lui("a1", f_hi), lbu("a1", f_lo, "a1"),
            addi("a5", "zero", 4), ("b", "beq", "a0", "zero", "pick"), addi("a5", "zero", 16),
            "pick:",
            and_("a1", "a1", "a5"),
            addi("a5", "zero", 255), ("b", "bne", "a1", "zero", "lit"), addi("a5", "zero", 48 if version < 5 else 0),
            "lit:",
            addi("a1", "a5", 0), ("j", levels)]
    tail_labels = {}
    _asm(tail_items(tail_at), tail_at, tail_labels)
    flag_at = tail_labels.get("flags")
    labels = {}
    first = _asm([
        slli("a2", "a2", 3),
        lui("a5", hdr_hi), addi("a5", "a5", hdr_lo), add("a2", "a2", "a5"),     # a2 = header
        lui("a5", tick_hi), lw("a0", tick_lo, "a5"),                             # a0 = ms since boot
        lhu("a5", 4, "a2"),
        divu("a4", "a0", "a5"),
        remu("a6", "a0", "a5"), slli("a6", "a6", 8), divu("a6", "a6", "a5"),    # a6 = blend 0..255
        *([lbu("t1", 7, "a2")] if not remap else [                               # t1 = flags
            lbu("a5", 7, "a2"), or_("t1", "t1", "a5")]),                         # (| color << 8)
        andi("a5", "t1", F_FADE), ("b", "bne", "a5", "zero", "fade"),
        addi("a6", "zero", 0),
        "fade:",
        lbu("a5", 6, "a2"),
        remu("a4", "a4", "a5"),
        addi("a1", "a4", 1), ("b", "bltu", "a1", "a5", "next"),
        addi("a1", "zero", 0),
        "next:",
        lw("a5", 0, "a2"),                                                       # frame table
        lw("a7", -4, "a5") if version < 5 else addi("a7", "a5", 0),            # a7 = mask (v5: table)
        slli("a4", "a4", 2), add("a4", "a4", "a5"), lw("a3", 0, "a4"),           # a3 = this frame
        slli("a1", "a1", 2), add("a1", "a1", "a5"), lw("a2", 0, "a1"),           # a2 = next frame
        # reaction: a1 = left grip level, a5 = right grip level, t0 = fill; a0 counts down the kind
        lui("a4", r_hi),
        addi("a1", "zero", 255), addi("a5", "zero", 255), addi("t0", "zero", 0),
        srli("a0", "t1", 4),
        *([] if not remap else [andi("a0", "a0", 15)]),
        *([] if version < 5 else [("b", "beq", "a0", "zero", "levels")]),         # 0: none
        addi("a0", "a0", -1), ("b", "bne", "a0", "zero", "not1"),                # 1: triggers fill
        addi("t0", "zero", 1), ("j", "triggers"),
        "not1:",
        addi("a0", "a0", -1), ("b", "bne", "a0", "zero", "not2"),                # 2: a button
        *([("j", BUTTONS_AT)] if version >= 5 else [
            lbu("a1", r0, "a4"), and_("a1", "a1", "a7"),
            lbu("a5", r0 + 1, "a4"), srli("a0", "a7", 8), and_("a5", "a5", "a0"), or_("a1", "a1", "a5"),
            lbu("a5", r0 + 2, "a4"), srli("a0", "a7", 16), and_("a5", "a5", "a0"), or_("a1", "a1", "a5"),
            lbu("a5", r0 + 10, "a4"), srli("a0", "a7", 24), and_("a5", "a5", "a0"), or_("a1", "a1", "a5"),
            addi("a5", "zero", 255), ("b", "bne", "a1", "zero", "held"),
            addi("a5", "zero", 48),
            "held:",
            addi("a1", "a5", 0), ("j", "levels")]),
        "not2:",
        addi("a0", "a0", -1), ("b", "bne", "a0", "zero", "not3"),                # 3: triggers glow
        "triggers:",
        lbu("a1", r0 + 8, "a4"), lbu("a5", r0 + 9, "a4"), ("j", "levels"),       # LT left, RT right
        "not3:",
        addi("a0", "a0", -1), ("b", "bne", "a0", "zero", "not4"),                # 4: sticks, after the loop
        ("j", tail_at),
        "not4:",
        addi("a0", "a0", -1), ("b", "bne", "a0", "zero", "levels" if version == 3 else "not5"),  # 5: battery
        *([] if version < 8 else [addi("t0", "zero", 1), "batt:"]),             # v8: charging comes here too
        lui("a0", b_hi), lbu("a1", b_lo, "a0"),
        addi("a0", "zero", 100), ("b", "bgeu", "a0", "a1", "pct"), addi("a1", "a0", 0),
        "pct:",
        addi("a0", "zero", 255), mul("a1", "a1", "a0"), addi("a0", "zero", 100), divu("a1", "a1", "a0"),
        addi("a5", "a1", 0), *([] if version >= 8 else [addi("t0", "zero", 1)]),
        "levels:",
        *([] if version < 5 else [                                               # low + r' x (high - low)
            lbu("a0", -12, "a7"), lbu("a4", -11, "a7"), sub("a4", "a4", "a0"),
            srli("a7", "a1", 7), add("a1", "a1", "a7"), mul("a1", "a1", "a4"), srai("a1", "a1", 8),
            add("a1", "a1", "a0"),
            srli("a7", "a5", 7), add("a5", "a5", "a7"), mul("a5", "a5", "a4"), srai("a5", "a5", 8),
            add("a5", "a5", "a0")]),
        slli("a1", "a1", 8), slli("a5", "a5", 16), or_("a1", "a1", "a5"),
        slli("t0", "t0", 24), or_("a1", "a1", "t0"),
        lui("a5", c_hi), lbu("a7", br_lo, "a5"), or_("a7", "a7", "a1"),         # a7 = packed levels
        addi("a4", "zero", 0),                                                   # a4 = byte 0..29
        ("j", loop_at),
        *([] if version == 3 else [                                              # 6 turbo, 7 macro
            "not5:", addi("a0", "a0", -1),
            *([] if version >= 5 else [
                addi("a7", "zero", 2), ("b", "bgeu", "a0", "a7", "levels")]),     # 0 (none) or unknown: no change
            *([] if version < 6 else [                                           # v6: 8 macro progress
                addi("a5", "zero", 2), ("b", "bne", "a0", "a5", "not8"), ("j", PROGRESS_AT), "not8:"]),
            *([] if version < 8 else [                                           # v8: 9 charging, 10 glow
                addi("a5", "zero", 3), ("b", "bgeu", "a0", "a5", "charge"), ("j", flag_at),
                "charge:",
                addi("t0", "a0", -3), xori("t0", "t0", 1),                       # fill for 9, not for 10
                lui("a0", ch_hi), lbu("a0", ch_lo, "a0"),
                addi("a1", "zero", 255), addi("a5", "zero", 4), ("b", "beq", "a0", "a5", "same"),   # full
                addi("a1", "zero", 0), addi("a5", "zero", 2), ("b", "bne", "a0", "a5", "same"),     # on battery
                ("j", "batt"),                                                   # charging: the battery level
                "same:", addi("a5", "a1", 0), ("j", "levels")]),
            ("j", flag_at)]),
    ], first_at, labels)
    if labels_out is not None:
        labels_out.update(labels)
    tail = _asm(tail_items(labels["levels"]), tail_at)
    assert len(first) <= GAPS[FIRST_GAP][1] and len(loop) + len(tail) <= GAPS[0][1], (len(first), len(loop + tail))
    return first, loop + tail


def _buttons_v5(remap=False, version=8):
    """The v5 button reaction at BUTTONS_AT: each grip 255 while a button of its mask is held, else 0."""
    labels = {}
    _engine(version, labels, remap)
    r0 = REPORT - (_hi_lo(REPORT)[0] << 12)

    m0 = M_BUTTONS_RAW - (_hi_lo(REPORT)[0] << 12)

    def byte(k):                     # a0 = report byte k; for byte 10 from v7 the M buttons, inverted
        if k == 10 and version >= 7:
            return [lbu("a0", m0, "a4"), xori("a0", "a0", -1)]
        return [lbu("a0", r0 + k, "a4")]

    def any_held(off, out):          # out = 255 if (report & mask at a7 + off) != 0, else 0
        return [lw("t0", off, "a7"),
                lbu("a5", r0, "a4"), and_("a5", "a5", "t0"),
                *[x for k in (1, 2, 10) for x in (srli("t0", "t0", 8), *byte(k),
                                                   and_("a0", "a0", "t0"), or_("a5", "a5", "a0"))],
                sltu(out, "zero", "a5"), sub(out, "zero", out), andi(out, out, 255)]
    code = _asm([*any_held(-8, "a1"), *any_held(-4, "a5"), addi("t0", "zero", 0), ("j", labels["levels"])],
                BUTTONS_AT)
    assert len(code) <= GAPS[3][1], len(code)
    return code


def _progress_code(levels_at):
    """v6 macro progress at PROGRESS_AT: both grips get macro_progress() as a fill, then "levels"."""
    p_hi, p_lo = _hi_lo(MACRO_PLAYING)
    b_hi = _hi_lo(MACRO_STEP)[0]
    base = b_hi << 12
    return _asm([
        lui("a0", p_hi), lbu("a1", p_lo, "a0"), andi("a1", "a1", 15),
        addi("a5", "zero", 0), ("b", "beq", "a1", "zero", "done"),               # none plays: 0
        addi("a4", "zero", 0),                                                   # a4 = the first playing
        "find:",
        andi("t0", "a1", 1), ("b", "bne", "t0", "zero", "got"),
        srli("a1", "a1", 1), addi("a4", "a4", 1), ("j", "find"),
        "got:",
        lui("a0", b_hi), add("a0", "a0", "a4"),
        lbu("a1", MACRO_STEP - base, "a0"), lbu("t0", MACRO_COUNT - base, "a0"),
        add("a0", "a0", "a4"),
        lhu("a5", MACRO_ELAPSED - base, "a0"), lhu("a0", MACRO_DURATION - base, "a0"),
        addi("a0", "a0", 1), slli("a5", "a5", 8), divu("a5", "a5", "a0"),       # part of this step
        addi("a0", "zero", 255), ("b", "bgeu", "a0", "a5", "part"), addi("a5", "a0", 0),
        "part:",
        slli("a1", "a1", 8), add("a1", "a1", "a5"), mul("a1", "a1", "a0"),
        slli("t0", "t0", 8), divu("a5", "a1", "t0"),                             # x 255 / steps
        ("b", "bgeu", "a0", "a5", "done"), addi("a5", "a0", 0),
        "done:",
        addi("a1", "a5", 0), addi("t0", "zero", 1), ("j", levels_at),
    ], PROGRESS_AT)


def _stubs(version=2, to=None):
    to = to if to is not None else ENGINE_AT if version == 1 else GAPS[FIRST_GAP][0]
    return b"".join(c_li("a2", i) + jal("zero", to - (STUBS_AT + 6 * i + 2)) for i in range(4))


REMAP_AT = GAPS[1][0] + 32   # the first free bytes after the headers, where menu colors go


def _remap_code(table):
    """Menu colors, at REMAP_AT (a2 = light mode, kept): t1 = the color to use << 8, then part one.

    The table holds 7 entries of 8 bytes: a menu color R G B 0, then the new color R G B 0 or
    REMAP_KEEP. The nearest entry within REMAP_LIMIT (squared distance) wins; the first on a tie.
    """
    c_hi, c_lo = _hi_lo(LED_COLOR)
    t_hi, t_lo = _hi_lo(table)
    e_hi, e_lo = _hi_lo(table + 8 * len(MENU_COLORS))
    l_hi, l_lo = _hi_lo(REMAP_LIMIT)
    channel = [x for k in (1, 2) for x in (lbu("a4", k, "a7"), sub("a4", "a4", ("a1", "a3")[k - 1]),
                                           mul("a4", "a4", "a4"), add("a5", "a5", "a4"))]
    return _asm([
        lui("a5", c_hi), lbu("a0", c_lo, "a5"), lbu("a1", c_lo + 1, "a5"), lbu("a3", c_lo + 2, "a5"),
        lui("a7", t_hi), addi("a7", "a7", t_lo), lui("t0", e_hi), addi("t0", "t0", e_lo),
        lui("a6", l_hi), addi("a6", "a6", l_lo),                                 # a6 = best distance
        addi("t1", "zero", 0),                                                   # t1 = best entry
        "near:",
        lbu("a5", 0, "a7"), sub("a5", "a5", "a0"), mul("a5", "a5", "a5"), *channel,
        ("b", "bgeu", "a5", "a6", "far"),
        addi("a6", "a5", 0), addi("t1", "a7", 0),
        "far:",
        addi("a7", "a7", 8), ("b", "bne", "a7", "t0", "near"),
        ("b", "beq", "t1", "zero", "keep"),
        lw("t1", 4, "t1"), ("b", "bge", "t1", "zero", "done"),
        "keep:",                                                                 # the color as picked
        slli("t1", "a1", 8), or_("t1", "t1", "a0"), slli("a5", "a3", 16), or_("t1", "t1", "a5"),
        "done:",
        slli("t1", "t1", 8),
        ("j", GAPS[FIRST_GAP][0]),
    ], REMAP_AT)


def _remap_table(colors):
    out = b""
    for name, ref in MENU_COLORS.items():
        new = (bytes(_rgb3(colors[name])) + b"\0") if name in colors else REMAP_KEEP.to_bytes(4, "little")
        out += bytes(_rgb3(ref)) + b"\0" + new
    return out


REMAP_LEN = len(_remap_code(REMAP_AT)) + 8 * len(MENU_COLORS)


def _frame_bytes(frame, menu_color):
    if menu_color:      # brightness only: the brightest channel of each color
        return bytes(max(int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)) for c in frame)
    return _grb(frame)


def _data_gaps(version):
    return [g for n, g in enumerate(GAPS) if n and not (version >= 2 and n == FIRST_GAP)
            and not (version >= 5 and GAPS[n][0] == BUTTONS_AT)]


def led_space(version=8):
    """Bytes available for animations (frames, frame tables) and menu colors."""
    return sum(size for _, size, _, _ in _data_gaps(version)) - 32 - 24


def led_used(s):
    """Bytes the custom animations and menu colors in ``s`` need (shared frames counted once)."""
    s = _effective(s)
    seen, used = set(), REMAP_LEN if s.get("menu_colors") else 0
    if any(s[slot] and s[ANIM_OF[slot]]["react"] == "macro_progress" for slot in LED_SLOTS):
        used += len(_progress_code(0x10000000))
    for slot, key in ANIM_OF.items():
        if s.get(slot):
            a = s[key]
            used += 4 * len(a["frames"]) + 12
            for f in a["frames"]:
                fb = _frame_bytes(f, a["menu_color"])
                if fb not in seen:
                    seen.add(fb)
                    used += len(fb)
    return used


def led_fits(s, version=8):
    """True when the custom animations and menu colors in ``s`` fit the free gaps. led_used is only
    the byte count: a frame can't be split between gaps, so a total under led_space can still not fit."""
    try:
        _led_layout(s, version)
        return True
    except ModError:
        return False


def _led_layout(s, version=8):
    """{address: bytes} for the engine, headers, frame tables and frames; {} when all are stock.

    ``version`` 1 is what v0.4.0 wrote (one-part engine, reactions as flag bits 2 and 3), 2 what
    v0.4.1 wrote (two-part engine, no button masks).
    """
    remap = s.get("menu_colors") or {}
    if remap and version < 5:
        raise ModError("v0.9.0 and older builds had no menu colors")
    macros = _macro_plan(_check(BY_KEY["macros"], s.get("macros") or {}), _snap_of(s))[1]
    s = _effective(s)
    if not any(s[k] for k in LED_SLOTS):
        return {}
    progress = any(s[slot] and s[ANIM_OF[slot]]["react"] == "macro_progress" for slot in LED_SLOTS)
    if progress and version < 6:
        raise ModError("v0.10.0 and older builds had no macro progress")
    if version < 8 and any(s[slot] and s[ANIM_OF[slot]]["react"] in ("charging", "charging_glow") for slot in LED_SLOTS):
        raise ModError("v0.15.1 and older builds had no charging reactions")
    labels = {}
    if version == 1:
        out = {ENGINE_AT: _engine_v1(), STUBS_AT: _stubs(1)}
    else:
        first, loop = _engine_v2() if version == 2 else _engine(version, labels, remap=bool(remap))
        out = {GAPS[FIRST_GAP][0]: first, ENGINE_AT: loop, STUBS_AT: _stubs(to=REMAP_AT if remap else None)}
        if version >= 5:
            out[BUTTONS_AT] = _buttons_v5(bool(remap), version)
    free = [[a, a + size] for a, size, _, _ in _data_gaps(version)]
    free[0][0] += 32
    free[1][0] += 24
    taken = sum(len(d) for d in macros.values())
    for at in macros:                 # built-in macros sit at the end of the last gaps
        for f in free:
            if f[0] <= at < f[1]:
                f[1] = at
    if progress:                      # right after the stubs
        assert free[1][0] == PROGRESS_AT
        out[PROGRESS_AT] = _progress_code(labels["levels"])
        free[1][0] += len(out[PROGRESS_AT])
    if remap:                         # the code and its table, right after the headers
        assert free[0][0] == REMAP_AT
        code = _remap_code(REMAP_AT + REMAP_LEN - 8 * len(MENU_COLORS))
        out[REMAP_AT] = code + _remap_table(remap)
        free[0][0] += REMAP_LEN

    def alloc(size, align):
        for f in free:
            at = -(-f[0] // align) * align
            if at + size <= f[1]:
                f[0] = at + size
                return at
        raise ModError(f"the LED animations don't fit: they need {led_used(s)} bytes in free areas "
                       f"of {led_space(version) - taken} bytes"
                       + (f" (the macros take {taken})" if taken else "")
                       + ", and a frame can't be split between areas; use fewer frames"
                       + (" or shorter macros" if taken else ""))
    headers = bytearray(32)
    placed = {}
    for i, slot in enumerate(LED_SLOTS):
        if not s[slot]:
            continue
        a = s[ANIM_OF[slot]]
        frames = [_frame_bytes(f, a["menu_color"]) for f in a["frames"]]
        if version >= 5:              # low, high, 0, 0, left and right masks before the frame table
            table = alloc(12 + 4 * len(frames), 4) + 12
            left, right = react_masks(a)
            out[table - 12] = bytes((*react_range(a), 0, 0, *_mask_out(left, version), *_mask_out(right, version)))
        elif version >= 3:            # the button mask sits in front of the frame table
            if set(a) - {"frames", "ms", "fade", "menu_color", "react"} or a["react"] == "buttons_sides":
                raise ModError("v0.8.1 and older builds had no reaction levels or buttons per grip")
            table = alloc(4 + 4 * len(frames), 4) + 4
            out[table - 4] = bytes(BUTTON_MASK.get(a["react"], (0, 0, 0, 0)))
        else:
            table = alloc(4 * len(frames), 4)
        pointers = b""
        for fb in frames:
            if fb not in placed:
                placed[fb] = alloc(len(fb), 1)
                out[placed[fb]] = fb
            pointers += placed[fb].to_bytes(4, "little")
        out[table] = pointers
        flags = (F_FADE if a["fade"] else 0) | (F_MENU if a["menu_color"] else 0)
        if version == 1:
            flags |= {"none": 0, "triggers": F_TRIGGERS, "buttons": F_BUTTONS}[a["react"]]
        else:
            if version == 2 and a["react"] not in ("none", "triggers", "buttons", "triggers_glow",
                                                   "sticks", "battery"):
                raise ModError("v0.4.1 builds had no single-button reactions")
            if version == 3 and a["react"] in ("turbo", "macro"):
                raise ModError("v0.7.1 and older builds had no turbo or macro reactions")
            flags |= REACT_ID[a["react"]] << 4
        headers[8 * i:8 * i + 8] = (table.to_bytes(4, "little") + a["ms"].to_bytes(2, "little")
                                    + bytes((len(frames), flags)))
    out[HEADERS_AT] = bytes(headers)
    return out


def _gap_writes(layout):
    """[(site, offset, bytes)] for a layout from _led_layout."""
    out = []
    for at, data in sorted(layout.items()):
        for n, (a, size, _, _) in enumerate(GAPS):
            if a <= at and at + len(data) <= a + size:
                out.append((f"gap{n}", at - a, data))
                break
        else:
            raise AssertionError(hex(at))
    return out


def _stub_jump(i, slot):
    return jal("zero", STUBS_AT + 6 * i - (LEDTASK_AT + LED_SLOTS[slot]))


def _anim_label(a):
    n = len(a["frames"])
    words = [f"{n} frames x {a['ms']} ms" if n > 1 else "1 frame"]
    words += [w for w, on in (("fade", a["fade"]), ("menu color", a["menu_color"])) if on]
    if a["react"] != "none":
        words.append(a["react"] + (f"/{a['react_right']}" if "react_right" in a else ""))
        low, high = react_range(a)
        if (low, high) != react_range({"react": a["react"]}):
            words.append(f"levels {low}-{high}")
    return ", ".join(words)


def _check_name(value, limit, label):
    if not isinstance(value, str) or not value.strip():
        raise ModError(f"{label}: empty name")
    if len(value) > limit:
        raise ModError(f"{label}: '{value}' is {len(value)} characters, the limit is {limit}")
    if not all(32 <= ord(ch) < 127 for ch in value):
        raise ModError(f"{label}: use plain ASCII letters, digits and punctuation only")
    return value.rstrip()


def _color_ok(c):
    return isinstance(c, str) and len(c) == 7 and c[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in c[1:])


def _macro_step(label, st):
    """A step as this tool keeps it: hold (buttons in a fixed order), the sticks that are not
    centered, ms as a multiple of 5."""
    keys = {"hold", "left_stick", "right_stick", "ms"}
    if not (isinstance(st, dict) and "ms" in st and set(st) <= keys):
        raise ModError(f"{label}: need ms, and maybe hold, left_stick, right_stick")
    hold, ms = st.get("hold", []), st["ms"]
    if not (isinstance(hold, list) and all(isinstance(b, str) and b in MACRO_BUTTONS for b in hold)):
        raise ModError(f"{label}: hold is a list of {', '.join(MACRO_BUTTONS)}")
    if not (isinstance(ms, int) and not isinstance(ms, bool) and MACRO_UNIT_MS <= ms <= MACRO_MAX_MS):
        raise ModError(f"{label}: ms {ms!r} is outside {MACRO_UNIT_MS}-{MACRO_MAX_MS}")
    out = {"hold": [b for b in MACRO_BUTTONS if b in hold]}
    for k in ("left_stick", "right_stick"):
        v = st.get(k)
        if v not in (None, "", "center"):
            if v not in MACRO_DIRS:
                raise ModError(f"{label}: {k} is one of {', '.join(MACRO_DIRS)}, or left out for centered")
            out[k] = v
    out["ms"] = max(MACRO_UNIT_MS, (ms + MACRO_UNIT_MS // 2) // MACRO_UNIT_MS * MACRO_UNIT_MS)
    return out


def _check(mod, value):
    if mod.kind == "bool":
        if not isinstance(value, bool):
            raise ModError(f"{mod.title}: need true or false")
    elif mod.kind == "choice":
        if value not in mod.choices:
            raise ModError(f"{mod.title}: {value!r} is not one of {mod.choices}")
    elif mod.kind == "int":
        if not (isinstance(value, int) and not isinstance(value, bool) and mod.lo <= value <= mod.hi):
            raise ModError(f"{mod.title}: {value!r} is outside {mod.lo}-{mod.hi}")
    elif mod.kind == "text":
        _check_name(value, mod.hi, mod.title)
    elif mod.kind == "remap":
        if not (isinstance(value, dict) and set(value) <= set(MENU_COLORS) and all(_color_ok(c) for c in value.values())):
            raise ModError(f"{mod.title}: need {{menu color: \"#rrggbb\"}}, menu colors {', '.join(MENU_COLORS)}")
        return {k: value[k].lower() for k in MENU_COLORS if k in value}
    elif mod.kind == "macros":
        if not (isinstance(value, dict) and set(value) <= set(MACRO_KEYS)):
            raise ModError(f"{mod.title}: need {{\"m1\": [steps], ...}} for m1 to m4")
        out = {}
        for key in MACRO_KEYS:
            steps = value.get(key)
            if not steps:
                continue
            if not (isinstance(steps, list) and len(steps) <= MACRO_MAX_STEPS):
                raise ModError(f"{mod.title}: {key.upper()} needs 1 to {MACRO_MAX_STEPS} steps")
            out[key] = [_macro_step(f"{mod.title}: {key.upper()} step {n}", st) for n, st in enumerate(steps, 1)]
        return out
    elif mod.kind == "anim":
        color = _color_ok
        need = {"frames", "ms", "fade", "menu_color", "react"}
        if not (isinstance(value, dict) and need <= set(value) <= need | {"low", "high", "react_right"}):
            raise ModError(f"{mod.title}: need frames, ms, fade, menu_color and react "
                           "(and maybe low, high, react_right)")
        frames = value["frames"]
        if not (isinstance(frames, list) and 1 <= len(frames) <= MAX_FRAMES and all(
                isinstance(f, list) and len(f) == 10 and all(color(c) for c in f) for f in frames)):
            raise ModError(f"{mod.title}: need 1 to {MAX_FRAMES} frames of 10 colors like #ff8000")
        ms = value["ms"]
        if not (isinstance(ms, int) and not isinstance(ms, bool) and 20 <= ms <= 2000):
            raise ModError(f"{mod.title}: frame time {ms!r} is outside 20-2000 ms")
        if not (isinstance(value["fade"], bool) and isinstance(value["menu_color"], bool)):
            raise ModError(f"{mod.title}: fade and menu_color need true or false")
        if value["menu_color"] and mod.key not in MENU_COLOR_OK:
            raise ModError(f"{mod.title}: Multicolor modes have no menu color")
        if value["react"] not in REACT:
            raise ModError(f"{mod.title}: react is one of {REACT}")
        for k in ("low", "high"):
            if k in value and not (isinstance(value[k], int) and not isinstance(value[k], bool)
                                   and 0 <= value[k] <= 255):
                raise ModError(f"{mod.title}: {k} {value[k]!r} is outside 0-255")
        if value["react"] == "none" and {"low", "high"} & set(value):
            raise ModError(f"{mod.title}: low and high need a reaction")
        if "react_right" in value and not (value["react"] in BUTTON_MASK and value["react_right"] in BUTTON_MASK):
            raise ModError(f"{mod.title}: react_right is a button, with a button reaction")
    return value


def _idle_units(minutes):
    return -(-(minutes * 60000 // TICK_MS) // 4096)


SIMPLE_SITES = [k for k in SITES if k != "ledtask" and not k.startswith("gap")]


def _writes(s, legacy=False, min_press=2):
    """[(site, offset in site, bytes, label)] for every setting except the LED animation.

    ``legacy`` gives what v0.3.0 and older wrote: no second copies, names padded with spaces.
    """
    out = []

    def put(site, rel, new, label):
        out.append((site, rel, new, label))

    if s["macro_passthrough"]:
        put("passthrough", 0, addi("zero", "zero", 0), "macro pass-through")
    if s["macro_exact"]:
        put("snap_trigger", 0, jal("ra", SNAP_ENTRIES["triggers"] - SNAP_TRIGGER_AT), "record as played")
        put("snap_stick", 0, jal("ra", SNAP_ENTRIES["sticks"] - SNAP_STICK_AT), "")
    if s["macro_toggle"]:
        put("macro_edge", 0, jal("ra", TOGGLE_AT - TOGGLE_AT_SITE), "macro toggle")
        put("macro_changed", 0, jal("ra", TOGGLE_AT + TOGGLE_CHANGED - TOGGLE_CHANGED_SITE), "")
    if s["macro_stretch"]:
        put("macro_dur_next", 0, jal("ra", STRETCH_ENTRIES["next"] - STRETCH_NEXT_AT), "macro replay speed")
        put("macro_dur_first", 0, jal("ra", STRETCH_ENTRIES["first"] - STRETCH_FIRST_AT), "")
    if s["poll_hid_1ms"]:
        put("poll_hid", 0, b"\x01", "DInput polling 5 ms -> 1 ms")
    if s["poll_switch_1ms"]:
        put("poll_switch", 0, b"\x01", "Switch Pro polling 8 ms -> 1 ms")

    rmin, rmax = s["rumble_min"], s["rumble_max"]
    if rmin > rmax:
        raise ModError("Rumble: the weakest level is above the strongest")
    if (rmin, rmax) != (40, 255):
        put("rumble_gain", 0, addi("a4", "zero", rmax - rmin), f"rumble gain {rmax - rmin}")
        if not legacy:
            put("rumble_gain0", 0, addi("a4", "zero", rmax - rmin), f"rumble gain {rmax - rmin} (motor 2)")
        put("rumble_start", 0, addi("a1", "a1", rmin), f"rumble start {rmin}")

    f, duty = s["turbo_factor"], s["turbo_duty"]
    if f != 10 or duty != 0.5:
        # released while the counter <= speed x k, pressed after: speed x (f - k) - 1 ms. One press
        # step is 0 ms at menu speed 1 (the button never presses), so at least two (min_press 1:
        # builds before v0.16.2, read back only)
        k = f - max(min_press, round(f * duty))
        put("turbo_press", 0, c_li("a4", k), f"turbo pressed {round(100 * duty)}% of the cycle")
    if f != 10:
        put("turbo_period", 0, c_li("a5", f), f"turbo period x{f}")
        put("turbo_timer", 0, c_li("a2", f), f"turbo period x{f} (timer)")
        if not legacy:
            put("turbo_auto", 0, c_li("a4", f), f"turbo period x{f} (auto turbo)")

    if s["trigger_point"] != 16:
        put("trigger", 0, c_li("a3", s["trigger_point"]), f"trigger press point {s['trigger_point']}")
        if not legacy:
            for i in range(1, 5):
                put(f"trigger_remap{i}", 0, c_li("a4", s["trigger_point"]), f"trigger press point (remap {i})")

    minutes = s["idle_off_min"]
    if minutes == 0:
        put("idle_enable", 0, ori("a5", "a5", 0), "auto power-off disabled")
    elif minutes != 10:
        units = _idle_units(minutes)
        put("idle_ticks", 0, lui("a4", units) + C_NOP,
            f"auto power-off {units * 4096 * TICK_MS / 60000:.1f} min")

    if s["force_off_s"] != 10:
        put("force_off", 0, addi("a4", "zero", s["force_off_s"] * 1000 // TICK_MS - 1),
            f"forced power-off {s['force_off_s']} s")

    k = s["snap_window"]
    if k != 2:
        put("snap_left", 0, addi("a0", "a2", k), f"left stick snap +-{k}")
        put("snap_left", 10, c_li("a1", 2 * k - 1), "left stick snap window")
        put("snap_right", 0, addi("a1", "a3", k), f"right stick snap +-{k}")
        put("snap_right", 10, c_li("a2", 2 * k - 1), "right stick snap window")

    for key in ("name_xinput_maker", "name_xinput_product", "name_hid_product"):
        mod = BY_KEY[key]
        if s[key] != mod.default:
            name = _check_name(s[key], mod.hi, mod.title)
            new = _usb_string(name.ljust(mod.hi)) if legacy else _usb_name(name, mod.hi)
            put(key, 0, new, f"{mod.title}: '{s[key]}'")
    if s["name_bt_android"] != "Manba One BFM":
        put("name_bt_android", 0, _check_name(s["name_bt_android"], 13, "Bluetooth name").ljust(13).encode(),
            f"Android Bluetooth name: '{s['name_bt_android']}'")

    v = s["stick_outer"]
    if v != 0x1400:
        hi, lo = (True, v - 0x1000) if v >= 0x800 else (False, v)
        put("outer_left", 0, (bytes.fromhex("0567") if hi else c_li("a4", 0)) + addi("a4", "a4", lo),
            f"stick outer dead zone {v:#x}")
        if not hi:
            put("outer_right", 0, c_li("a3", 0), "")
        put("outer_right", 6, addi("a3", "a3", lo), "")
    if s["stick_curve"] == "linear":
        put("curve", 0, lui("s7", 0x5555B), "linear stick response")
        put("curve", 8, addi("s7", "s7", -0x556), "")
    if s["dpad"] != "stock":
        put("dpad_table", 0, bytes.fromhex(DPAD[s["dpad"]]), f"D-pad 4-way ({s['dpad']} wins)")
    if s["battery_off"] != 5:
        put("battery_off", 0, c_li("a4", s["battery_off"]), f"turn off at {s['battery_off']}% battery")
    m = s["trigger_stop"]
    if m != 1.0:
        put("stop_lt", 0, addi("a5", "zero", round(0x120 * m)), f"trigger stop press point x{m:g}")
        put("stop_rt", 0, addi("a5", "zero", round(0x230 * m)), "")

    if s["led_even"]:
        put("led_scale", 0, bytes([100] * 10), "LEDs: all ten at full brightness")

    speed = s["rainbow_speed"]
    if speed != 1.0:
        hold = round(100 / speed) - 1
        put("rainbow_hold", 0, addi("a2", "zero", hold), f"flowing rainbow {_speed_label(speed)}")

    if s["macros"]:
        stub_at, _ = _macro_plan(s["macros"], _snap_of(s))
        put("macro_load", 0, jal("zero", stub_at - MACRO_HOOK), "built-in macros: " + BY_KEY["macros"].label(s["macros"]))
        put("macro_cmd08", 0, jal("ra", stub_at + MACRO_KEEP - MACRO_CMD08_AT), "")
        put("macro_pc", 0, jal("ra", stub_at + MACRO_KEEP - MACRO_PC_AT), "")
        put("macro_reset", 0, jal("ra", stub_at + MACRO_RESET - MACRO_RESET_AT), "")

    return out


def apply(xcod, settings):
    """Return (patched xcod, [(label, offset, old, new)]) for ``settings`` {key: value}.

    ``xcod`` must be stock V2.21: every site is checked to hold its stock bytes
    before anything changes. Keys left out, or equal to stock, change nothing.
    """
    unknown = set(settings) - set(BY_KEY)
    if unknown:
        raise ModError(f"unknown settings: {', '.join(sorted(unknown))}")
    s = {m.key: _check(m, settings.get(m.key, m.default)) for m in MODS}
    data = bytearray(xcod)
    for site in SITES.values():
        if not site.is_stock(data):
            raise ModError("this firmware is not stock V2.21 (a patch site differs); start from the "
                           "stock updater")
    changes = []

    def put(site, rel, new, label):
        size = len(SITES[site].stock) // 2
        if rel < 0 or rel + len(new) > size:                 # never past the slot's own bytes
            raise ModError(f"internal error: a write of {len(new)} bytes at +{rel} does not fit "
                           f"site {site} ({size} bytes)")
        at = SITES[site].find(data) + rel
        old = bytes(data[at:at + len(new)])
        data[at:at + len(new)] = new
        if old != new:
            changes.append((label, at, old, bytes(new)))

    for site, rel, new, label in _writes(s):
        put(site, rel, new, label)

    for site, rel, new in _gap_writes(_led_layout(s)):
        put(site, rel, new, "")
    for site, rel, new in _gap_writes(_macro_plan(s["macros"], _snap_of(s))[1]):
        put(site, rel, new, "")
    eff = _effective(s)
    for i, slot in enumerate(LED_SLOTS):
        if eff[slot]:
            put("ledtask", LED_SLOTS[slot], _stub_jump(i, slot),
                f"LEDs: {BY_KEY[slot].title}: " + (_anim_label(s[ANIM_OF[slot]]) if s[slot] else "stock look"))
    if s["menu_colors"]:
        changes.append(("LEDs: menu colors " + ", ".join(f"{k} as {v}" for k, v in s["menu_colors"].items()),
                        REMAP_AT, b"", b""))
    return bytes(data), [c for c in changes if c[0]]


def engine_version(xcod):
    """The LED engine version an XCOD carries (1..7), or None when its light modes are stock."""
    r = {key: site.read(xcod) for key, site in SITES.items()}
    task = r["ledtask"]
    if not any(task[LED_SLOTS[slot]:][:4] == _stub_jump(i, slot) for i, slot in enumerate(LED_SLOTS)):
        return None
    if r["gap0"][:len(_engine_v1())] == _engine_v1():
        return 1
    if r[f"gap{FIRST_GAP}"][:len(_engine_v2()[0])] == _engine_v2()[0]:
        return 2
    for version in (3, 4):
        if r[f"gap{FIRST_GAP}"][:len(_engine(version)[0])] == _engine(version)[0]:
            return version
    if any(r[f"gap{FIRST_GAP}"][:len(e)] == e for e in (_engine(5)[0], _engine(5, remap=True)[0])):
        return 5
    if any(r[f"gap{FIRST_GAP}"][:len(e)] == e for e in (_engine(8)[0], _engine(8, remap=True)[0])):
        return 8
    if any(r["gap3"][:len(b)] == b for b in (_buttons_v5(False, 7), _buttons_v5(True, 7))):
        return 7
    return 6


def read(xcod):
    """Return the settings a stock or modded V2.21 XCOD holds."""
    r = {key: site.read(xcod) for key, site in SITES.items()}
    s = {"macro_passthrough": r["passthrough"] == addi("zero", "zero", 0),
         "macro_exact": r["snap_trigger"].hex() != SITES["snap_trigger"].stock,
         "macro_toggle": r["macro_edge"].hex() != SITES["macro_edge"].stock,
         "macro_stretch": 0 if r["macro_dur_next"].hex() == SITES["macro_dur_next"].stock else imm_i(
             r[f"gap{len(GAPS) - 1}"][STRETCH_EXTRA_AT - GAPS[-1][0]:][:4]),
         "poll_hid_1ms": r["poll_hid"] == b"\x01",
         "poll_switch_1ms": r["poll_switch"] == b"\x01",
         "rumble_min": imm_i(r["rumble_start"])}
    s["rumble_max"] = imm_i(r["rumble_gain"]) + s["rumble_min"]
    s["turbo_factor"] = imm_ci(r["turbo_period"])
    if s["turbo_factor"] == 2:
        raise ModError("this updater has turbo 5x faster, an option removed because it never "
                       "presses at the lowest menu speed; rebuild it with this version")
    k = imm_ci(r["turbo_press"])
    f = s["turbo_factor"]
    s["turbo_duty"] = min(DUTY, key=lambda d: abs((f - k) / f - d))
    s["trigger_point"] = imm_ci(r["trigger"])
    lo = imm_i(r["outer_left"][2:])
    s["stick_outer"] = lo + 0x1000 if r["outer_left"][:2] == bytes.fromhex("0567") else lo
    s["stick_curve"] = "linear" if r["curve"][:4] == lui("s7", 0x5555B) else "boosted"
    s["dpad"] = next((k_ for k_, v in DPAD.items() if bytes.fromhex(v) == r["dpad_table"]), "stock")
    s["battery_off"] = imm_ci(r["battery_off"])
    s["trigger_stop"] = min(STOP, key=lambda m: abs(imm_i(r["stop_lt"]) - 0x120 * m))
    if r["idle_enable"] == ori("a5", "a5", 0):
        s["idle_off_min"] = 0
    elif r["idle_ticks"].hex() == SITES["idle_ticks"].stock:
        s["idle_off_min"] = 10
    else:
        units = imm_u(r["idle_ticks"])
        s["idle_off_min"] = next((m for m in IDLE if m and _idle_units(m) == units),
                                 round(units * 4096 * TICK_MS / 60000))
    s["force_off_s"] = (imm_i(r["force_off"]) + 1) * TICK_MS // 1000
    s["snap_window"] = imm_i(r["snap_left"])
    for key in ("name_xinput_maker", "name_xinput_product", "name_hid_product"):
        n = r[key][0]
        s[key] = r[key][2:n].decode("utf-16-le", "replace").rstrip() if 2 <= n <= len(r[key]) else ""
    s["name_bt_android"] = r["name_bt_android"].decode("ascii", "replace").rstrip()
    hold = imm_i(r["rainbow_hold"])
    speed = min(RAINBOW_SPEEDS + RAINBOW_OLD, key=lambda v: abs(100 / v - (hold + 1)))
    if speed in RAINBOW_OLD:
        raise ModError(f"this updater has the flowing rainbow {_speed_label(speed)}, an option "
                       "removed because it only made the colors paler; rebuild it with this version")
    s["rainbow_speed"] = speed
    s["led_even"] = r["led_scale"] == bytes([100] * 10)
    _read_macros(r, s)
    _verify(r, s)
    _read_leds(r, s)
    return s


def _read_macros(r, s):
    """Fill s["macros"] from the read sites ``r``; raise unless this tool wrote them."""
    s["macros"] = {}
    hook = r["macro_load"]
    if hook.hex() == SITES["macro_load"].stock:
        return
    try:
        w = int.from_bytes(hook, "little")
        if w & 0xFFF != 0x6F:                       # jal zero, stub
            raise ValueError("not a jump")
        off = (w >> 31) << 20 | (w >> 12 & 0xFF) << 12 | (w >> 20 & 1) << 11 | (w >> 21 & 0x3FF) << 1
        stub_at = MACRO_HOOK + off - (1 << 21 if off >> 20 else 0)
        if r["macro_cmd08"].hex() == SITES["macro_cmd08"].stock:
            raise ModError("this updater has built-in macros of an earlier version, which the controller's "
                           "screen replaces at every start; rebuild it with this version")
        pos, macros = stub_at + 36, {}
        while _gap_at(r, pos, 4)[0] & 0x7F == 0x37:   # lui a0: one more table
            dst = (imm_u(_gap_at(r, pos, 4)) << 12) + imm_i(_gap_at(r, pos + 4, 4))
            src = (imm_u(_gap_at(r, pos + 8, 4)) << 12) + imm_i(_gap_at(r, pos + 12, 4)) & 0xFFFFFFFF
            n = imm_i(_gap_at(r, pos + 16, 4))
            k, rest = divmod(dst - MACRO_TABLES, MACRO_TABLE_LEN)
            if rest or not 0 <= k < 4 or MACRO_KEYS[k] in macros:
                raise ValueError("not a macro table")
            macros[MACRO_KEYS[k]] = macro_steps(_gap_at(r, src, n))
            pos += 24
        macros = {k: macros[k] for k in MACRO_KEYS if k in macros}
        want_at, layout = _macro_plan(_check(BY_KEY["macros"], macros), _snap_of(dict(s, macros=macros)))
        if want_at != stub_at or any(_gap_at(r, at, len(d)) != d for at, d in layout.items()):
            raise ValueError("not this tool's layout")
        s["macros"] = macros
    except ModError:
        raise
    except (ValueError, IndexError, AssertionError, KeyError):
        raise ModError("the macro changes are not made by this tool") from None


def _gap_at(r, at, n):
    for k, (a, size, _, _) in enumerate(GAPS):
        if a <= at and at + n <= a + size:
            return r[f"gap{k}"][at - a:at - a + n]
    raise ModError("the LED data points outside the free space: not made by this tool")


def _read_leds(r, s):
    """Fill the LED keys of ``s`` from the read sites ``r``; raise unless this tool wrote them."""
    for slot in LED_SLOTS:
        s[slot] = False
        s[ANIM_OF[slot]] = BY_KEY[ANIM_OF[slot]].default
    s["menu_colors"] = {}
    task, stock = r["ledtask"], bytes.fromhex(SITES["ledtask"].stock)
    base = {f"gap{k}": bytearray(size) for k, (_, size, _, _) in enumerate(GAPS)}   # the macros alone
    for site, rel, new in _gap_writes(_macro_plan(s.get("macros") or {}, _snap_of(s))[1]):
        base[site][rel:rel + len(new)] = new
    gaps_empty = all(bytes(base[k]) == r[k] for k in base)
    if task == stock:
        if not gaps_empty:
            raise ModError("this updater has changes not made by this tool")
        return
    if any(task[LED_SLOTS[slot]:][:4] == _stub_jump(i, slot) for i, slot in enumerate(LED_SLOTS)):
        v1, (v2, _) = _engine_v1(), _engine_v2()
        if r["gap0"][:len(v1)] == v1:
            version = 1
        elif r[f"gap{FIRST_GAP}"][:len(v2)] == v2:
            version = 2
        elif r[f"gap{FIRST_GAP}"][:len(_engine(3)[0])] == _engine(3)[0]:
            version = 3
        elif r[f"gap{FIRST_GAP}"][:len(_engine(4)[0])] == _engine(4)[0]:
            version = 4
        elif any(r[f"gap{FIRST_GAP}"][:len(e)] == e for e in (_engine(5)[0], _engine(5, remap=True)[0])):
            version = 5
        elif any(r[f"gap{FIRST_GAP}"][:len(e)] == e for e in (_engine(8)[0], _engine(8, remap=True)[0])):
            version = 8
        elif any(r["gap3"][:len(b)] == b for b in (_buttons_v5(False, 7), _buttons_v5(True, 7))):
            version = 7
        else:
            version = 6
        try:
            if version >= 5 and r["gap2"][:24] == _stubs(to=REMAP_AT):     # menu colors
                table = _gap_at(r, REMAP_AT + REMAP_LEN - 8 * len(MENU_COLORS), 8 * len(MENU_COLORS))
                for k, name in enumerate(MENU_COLORS):
                    new = table[8 * k + 4:8 * k + 8]
                    if int.from_bytes(new, "little") != REMAP_KEEP:
                        s["menu_colors"][name] = "#%02x%02x%02x" % tuple(new[:3])
            for i, slot in enumerate(LED_SLOTS):
                if task[LED_SLOTS[slot]:][:4] != _stub_jump(i, slot):
                    continue
                table, ms = (int.from_bytes(_gap_at(r, HEADERS_AT + 8 * i, 4), "little"),
                             int.from_bytes(_gap_at(r, HEADERS_AT + 8 * i + 4, 2), "little"))
                n, flags = _gap_at(r, HEADERS_AT + 8 * i + 6, 2)
                menu = bool(flags & F_MENU)
                frames = []
                for k in range(n):
                    at = int.from_bytes(_gap_at(r, table + 4 * k, 4), "little")
                    if menu:
                        frames.append([f"#{v:02x}{v:02x}{v:02x}" for v in _gap_at(r, at, 10)])
                    else:
                        frames.append(_rgb_list(_gap_at(r, at, 30)))
                if version == 1:
                    react = "triggers" if flags & F_TRIGGERS else "buttons" if flags & F_BUTTONS else "none"
                else:
                    react = {0: "none", 1: "triggers", 2: "buttons", 3: "triggers_glow", 4: "sticks",
                             5: "battery", 6: "turbo", 7: "macro", 8: "macro_progress", 9: "charging",
                             10: "charging_glow"}[flags >> 4]
                extra = {}
                if version >= 5:
                    low, high, _, _, *masks = _gap_at(r, table - 12, 12)
                    left, right = _mask_in(masks[:4], version), _mask_in(masks[4:], version)
                    if react == "buttons":
                        if (left, right) == BUTTON_SIDES:
                            react = "buttons_sides"
                        else:
                            react = next(k for k, v in BUTTON_MASK.items() if v == left)
                            other = next(k for k, v in BUTTON_MASK.items() if v == right)
                            if other != react:
                                extra["react_right"] = other
                    d_low, d_high = react_range({"react": react})
                    if react != "none":
                        extra.update({k: v for k, v, d in (("low", low, d_low), ("high", high, d_high)) if v != d})
                elif version >= 3 and react == "buttons":
                    mask = tuple(_gap_at(r, table - 4, 4))
                    react = next(k for k, v in BUTTON_MASK.items() if v == mask)
                s[slot] = True
                s[ANIM_OF[slot]] = {"frames": frames, "ms": ms, "fade": bool(flags & F_FADE),
                                    "menu_color": menu, "react": react, **extra}
                _check(BY_KEY[ANIM_OF[slot]], s[ANIM_OF[slot]])
            for slot, a in STOCK_LIKE.items():          # the stand-ins menu colors put in stock modes
                if s["menu_colors"] and s[slot] and s[ANIM_OF[slot]] == a:
                    s[slot], s[ANIM_OF[slot]] = False, BY_KEY[ANIM_OF[slot]].default
            want = {k: bytearray(v) for k, v in base.items()}
            for site, rel, new in _gap_writes(_led_layout(s, version)):
                want[site][rel:rel + len(new)] = new
            expected = bytearray(stock)
            eff = _effective(s)
            for i, slot in enumerate(LED_SLOTS):
                if eff[slot]:
                    expected[LED_SLOTS[slot]:LED_SLOTS[slot] + 4] = _stub_jump(i, slot)
            if bytes(expected) == task and all(bytes(want[k]) == r[k] for k in want):
                return
        except (ModError, ValueError, IndexError, AssertionError, KeyError):
            pass
        raise ModError("the LED changes are not made by this tool")
    _read_legacy_leds(r, s, task, stock)


def _read_legacy_leds(r, s, task, stock):
    """Builds up to v0.3.1: one animation for every light mode it replaced."""
    frames_area = r["gap1"][:LEGACY_MAX_FRAMES * 30]
    code = r["gap2"][CODE_ADDR - GAPS[2][0]:][:112]
    unused = (r["gap0"] + r["gap1"][LEGACY_MAX_FRAMES * 30:] + r["gap2"][:CODE_ADDR - GAPS[2][0]]
              + r["gap2"][CODE_ADDR - GAPS[2][0] + 112:] + b"".join(r[f"gap{k}"] for k in range(3, len(GAPS))))
    if any(unused):
        raise ModError("the LED changes are not made by this tool")
    frames, ms, on = [list(STOCK_PATTERN)], 200, []
    if task[OLD_LEDS_LEN:] == stock[OLD_LEDS_LEN:] and task[LED_SLOTS["led_on_multi"]:][:4] != \
            jal("zero", CODE_ADDR - (LEDTASK_AT + LED_SLOTS["led_on_multi"])):
        # older builds: the code sat in the multicolor block itself
        block = task[LED_BRANCHES:OLD_LEDS_LEN]
        n, old_ms = imm_i(block[ANIM_NFRAMES_AT:]), imm_i(block[ANIM_MS_AT:])
        if block[:LED_CODE_LEN] == _led_code(["#000000"] * 10)[:LED_CODE_LEN]:
            frames = [_rgb_list(block[LED_CODE_LEN:LED_CODE_LEN + 30])]
        elif 2 <= n <= LEGACY_MAX_FRAMES and 20 <= old_ms <= 2000 and block == _anim_code(n, old_ms):
            frames = [_rgb_list(frames_area[i * 30:i * 30 + 30]) for i in range(n)]
            ms = old_ms
        else:
            raise ModError("the LED code is neither stock nor made by this tool")
        on = ["led_on_multi"] + (["led_on_color"] if task[:2] == C_NOP else [])
    else:
        n, ms = imm_i(code[PLAYER_NFRAMES_AT:]), imm_i(code[PLAYER_MS_AT:])
        if not (1 <= n <= LEGACY_MAX_FRAMES and 20 <= ms <= 2000 and code == _player_code(n, ms)):
            raise ModError("the LED code is neither stock nor made by this tool")
        frames = [_rgb_list(frames_area[i * 30:i * 30 + 30]) for i in range(n)]
        expected = bytearray(stock)
        for key, rel in LED_SLOTS.items():
            jump = jal("zero", CODE_ADDR - (LEDTASK_AT + rel))
            if task[rel:rel + 4] == jump:
                on.append(key)
                expected[rel:rel + 4] = jump
        if bytes(expected) != task:
            raise ModError("the LED paths are neither stock nor made by this tool")
    for slot in on:
        s[slot] = True
        s[ANIM_OF[slot]] = {"frames": frames, "ms": ms, "fade": False, "menu_color": False,
                            "react": "none"}


def _verify(r, s):
    """Raise unless every simple site holds exactly what this tool writes for ``s``."""
    try:
        for key in s:
            _check(BY_KEY[key], s[key])
        for legacy, min_press in ((False, 2), (False, 1), (True, 1)):
            want = {k: bytearray.fromhex(SITES[k].stock) for k in SIMPLE_SITES}
            for site, rel, new, _ in _writes(s, legacy, min_press):
                want[site][rel:rel + len(new)] = new
            if all(bytes(want[k]) == r[k] for k in SIMPLE_SITES):
                return
    except (ModError, AssertionError):
        pass
    raise ModError("this updater has changes not made by this tool")


def stock_settings():
    import copy
    return {m.key: copy.deepcopy(m.default) for m in MODS}
