"""Tunable mods for the descrambled Manba One V2.21 main firmware (XCOD).

Every change is found by a byte pattern that must occur exactly once, and the
bytes it replaces are checked first, so a mod is refused on any firmware it
was not written for. Values are range-checked; nothing can produce an
instruction other than the ones listed here.

Timing assumes the firmware's 5 ms tick: 120000 ticks = the manual's 10 min
auto-off, 1999 ticks = its 10 s forced power-off. Addresses are V2.21 run-time
addresses; see firmware/MAP.md.
"""

from dataclasses import dataclass, field

# ----------------------------------------------------------------------------- RISC-V encoders
REG = {"zero": 0, "ra": 1, "sp": 2, "t0": 5, "t1": 6, "s0": 8, "s1": 9, "a0": 10, "a1": 11,
       "a2": 12, "a3": 13, "a4": 14, "a5": 15, "a6": 16, "a7": 17}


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


def c_li(rd, imm):
    assert -32 <= imm <= 31
    v = (0b010 << 13) | (((imm >> 5) & 1) << 12) | (REG[rd] << 7) | ((imm & 0x1F) << 2) | 0b01
    return v.to_bytes(2, "little")


C_NOP = b"\x01\x00"

# ----------------------------------------------------------------------------- locating code


class ModError(ValueError):
    pass


def locate(data, context_hex, offset, old_hex):
    """Return the index of ``old`` inside the single occurrence of ``context``."""
    context = bytes.fromhex(context_hex.replace(" ", ""))
    old = bytes.fromhex(old_hex.replace(" ", ""))
    count = bytes(data).count(context)
    if count != 1:
        raise ModError(f"code pattern found {count} times (need exactly 1): not stock V2.21, "
                       "or already modified")
    at = bytes(data).find(context) + offset
    if bytes(data[at:at + len(old)]) != old:
        raise ModError("unexpected bytes at the patch site")
    return at


def put(data, at, new, changes, label):
    old = bytes(data[at:at + len(new)])
    data[at:at + len(new)] = new
    if old != new:
        changes.append((label, at, old, bytes(new)))


# ----------------------------------------------------------------------------- the mods
TICK_MS = 5


@dataclass
class Mod:
    key: str
    group: str
    title: str
    help: str
    kind: str                 # bool | int | choice | text | leds
    default: object
    lo: int = 0
    hi: int = 0
    choices: list = field(default_factory=list)
    unit: str = ""
    experimental: bool = False   # advanced: new code or unclear effect; hidden in the first GUI


MODS = [
    Mod("poll_hid_1ms", "USB", "1 ms polling in DInput (HID) mode",
        "Windows asks the controller for input every 1 ms instead of every 5 ms in DInput mode "
        "(switched with BACK+START 5 s). XInput mode already uses 1 ms. Low risk: one byte of "
        "the USB descriptor.", "bool", False),
    Mod("poll_switch_1ms", "USB", "1 ms polling in Switch Pro mode (wired)",
        "Same for the wired Switch Pro mode, which uses 8 ms like a real Pro Controller. Helps on a "
        "PC; a Switch console expects 8 ms, so this is experimental.", "bool", False, experimental=True),
    Mod("rumble_min", "Rumble", "Weakest rumble (start level)",
        "Vibration motor output = start + gain x level x strength. Stock start is 40 of 255. A higher "
        "start makes low settings and light effects stronger. Start + gain can never pass 255.",
        "int", 40, 0, 200),
    Mod("rumble_max", "Rumble", "Strongest rumble",
        "Output at full level and full strength, stock 255 (the maximum). Lower it for a softer "
        "controller.", "int", 255, 60, 255),
    Mod("turbo_factor", "Turbo", "Turbo speed",
        "Turbo period = menu turbo speed x this factor x 5 ms (stock 10). Smaller is faster: 4 makes "
        "every menu speed 2.5 times as fast. Press and release stay 50/50.",
        "choice", 10, choices=[2, 4, 6, 8, 10, 12, 14, 16, 20, 24, 30]),
    Mod("trigger_point", "Triggers", "Digital trigger press point",
        "How far LT/RT must travel before the digital ZL/ZR (Switch) or trigger-button bit counts as "
        "pressed, out of 255. Stock 16 (about 6%). Lower presses earlier. The analog trigger value "
        "is not changed.", "int", 16, 1, 31),
    Mod("idle_off_min", "Power", "Auto power-off when idle",
        "Minutes without input before the controller sleeps (stock 10). 0 = never.",
        "choice", 10, choices=[0, 3, 5, 10, 15, 20, 30, 45, 60, 120]),
    Mod("force_off_s", "Power", "Forced power-off hold time",
        "How long the power-off hold must be held before a forced shutdown (the manual's 'hold HOME "
        "10 s'). Stock 10 s. Inferred from the 5 ms tick.", "int", 10, 4, 10, unit="s"),
    Mod("snap_window", "Sticks", "Stick centre snap window",
        "Raw stick counts around the centre (out of 65536) that snap to exactly centre, stock 2. "
        "The window is tiny, so the effect is small; the real dead zone is in the controller menu. "
        "Experimental: purpose inferred from the code.", "int", 2, 2, 16, experimental=True),
    Mod("name_xinput_maker", "Names", "USB manufacturer name (XInput)",
        "USB manufacturer string, stock 'Manba One'. Windows mostly shows its own 'Xbox 360 "
        "Controller for Windows' name. Max 9 characters, padded with spaces.", "text", "Manba One", hi=9),
    Mod("name_xinput_product", "Names", "USB product name (XInput)",
        "USB product string, stock 'Controller'. Max 10 characters.", "text", "Controller", hi=10),
    Mod("name_hid_product", "Names", "USB product name (DInput/HID)",
        "Stock 'Gamepad'. Max 7 characters. Copied into the settings only when they are created: "
        "needs a factory reset (LB+RB+BACK+START+X 4 s) to show.", "text", "Gamepad", hi=7),
    Mod("name_bt_android", "Names", "Bluetooth name in Android mode",
        "Stock 'Manba One BFM'. Max 13 characters. Needs a factory reset to show. The Switch "
        "('Pro Controller') and iOS ('Xbox Wireless Controller') names are locked: consoles check them.",
        "text", "Manba One BFM", hi=13),
    Mod("led_mode", "LEDs", "Custom 10-LED pattern",
        "Your own colour for each of the 10 LEDs, scaled by the menu brightness. 'multicolour' "
        "replaces only the menu colour that sends black (0,0,0); 'every colour' replaces 'Always on' "
        "for any colour you pick in the menu. Breathing and Close keep working.",
        "choice", "off", choices=["off", "multicolour only", "every colour"], experimental=True),
    Mod("led_colors", "LEDs", "Pattern colours (LED 1-10)", "", "leds",
        ["#ff0000", "#ff8000", "#ffff00", "#00ff00", "#00ffff",
         "#0000ff", "#8000ff", "#ff00ff", "#ff2040", "#ffffff"], experimental=True),
]
BY_KEY = {m.key: m for m in MODS}

LED_ENTRY = 0x10013F5A       # start of the stock multicolour block (134 bytes)
LED_BLOCK_LEN = 134
LED_RETURN = 0x10013EB4      # per-LED scaling and send


def _led_code(colors):
    """Copy loop: frame[i] = data[i] * brightness * fade / 65025, then continue the stock path."""
    code = b"".join([
        lui("a1", 0x11),
        lbu("a7", 0x372, "a1"),          # brightness byte of the LED settings (0x1136c + 6)
        lbu("a6", 0x649, "a1"),          # fade level used by the stock colour path
        auipc("a3", 0),                  # a3 = address of this instruction
        b"",                             # addi a3 filled in below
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
    head_len = len(code) + 4             # + the addi
    loop_start = head_len
    branch_at = loop_start + len(loop)
    tail = bne("a4", "t1", loop_start - branch_at)
    jal_at = branch_at + 4
    tail += jal("zero", LED_RETURN - (LED_ENTRY + jal_at))
    data_at = jal_at + 4
    auipc_at = 12
    parts = code[:16] + addi("a3", "a3", data_at - auipc_at) + code[16:]
    blob = parts + loop + tail
    assert len(blob) == data_at
    grb = b""
    for c in colors:
        r, g, b = int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)
        grb += bytes((g, r, b))
    blob += grb
    assert len(blob) <= LED_BLOCK_LEN, len(blob)
    return blob + b"\x00" * (LED_BLOCK_LEN - len(blob))


def _usb_string(text):
    return bytes((len(text) * 2 + 2, 3)) + text.encode("utf-16-le")


def _check_name(value, limit, label):
    if not isinstance(value, str) or not value.strip():
        raise ModError(f"{label}: empty name")
    if len(value) > limit:
        raise ModError(f"{label}: '{value}' is {len(value)} characters, the limit is {limit}")
    if not all(32 <= ord(ch) < 127 for ch in value):
        raise ModError(f"{label}: use plain ASCII letters, digits and punctuation only")
    return value.ljust(limit)


def _check_int(mod, value):
    if mod.kind == "choice":
        if value not in mod.choices:
            raise ModError(f"{mod.title}: {value} is not one of {mod.choices}")
    elif not (isinstance(value, int) and mod.lo <= value <= mod.hi):
        raise ModError(f"{mod.title}: {value} is outside {mod.lo}-{mod.hi}")
    return value


def apply(xcod, settings):
    """Return (patched xcod bytes, list of (label, offset, old, new)) for ``settings`` {key: value}.

    Keys left out, or equal to the stock value, change nothing.
    """
    data = bytearray(xcod)
    changes = []
    s = {m.key: settings.get(m.key, m.default) for m in MODS}
    unknown = set(settings) - set(BY_KEY)
    if unknown:
        raise ModError(f"unknown settings: {', '.join(sorted(unknown))}")

    if s["poll_hid_1ms"]:
        at = locate(data, "070581034000050705010340000a", 6, "05")
        put(data, at, b"\x01", changes, "DInput polling 5 ms -> 1 ms")
    if s["poll_switch_1ms"]:
        at = locate(data, "0705810340000807050103400008", 6, "08")
        put(data, at, b"\x01", changes, "Switch Pro polling 8 ms -> 1 ms")

    rmin = _check_int(BY_KEY["rumble_min"], s["rumble_min"])
    rmax = _check_int(BY_KEY["rumble_max"], s["rumble_max"])
    if rmin > rmax:
        raise ModError("Rumble: the weakest level is above the strongest")
    if (rmin, rmax) != (40, 255):
        at = locate(data, "c56783c7f732a1c31307700db385e502", 8, "1307700d")
        put(data, at, addi("a4", "zero", rmax - rmin), changes, f"rumble gain {rmax - rmin}")
        at = locate(data, "938717e0b3c5f5029385850293f5f50f", 8, "93858502")
        put(data, at, addi("a1", "a1", rmin), changes, f"rumble start {rmin}")

    factor = _check_int(BY_KEY["turbo_factor"], s["turbo_factor"])
    if factor != 10:
        at = locate(data, "e6fc45678356671e15474565", 8, "1547")
        put(data, at, c_li("a4", factor // 2), changes, f"turbo press time x{factor // 2}")
        at = locate(data, "01c77d57a384e700a947b386", 8, "a947")
        put(data, at, c_li("a5", factor), changes, f"turbo period x{factor}")
        at = locate(data, "9dc3c56683d6661e29464567", 8, "2946")
        put(data, at, c_li("a2", factor), changes, f"turbo period x{factor} (timer)")

    point = _check_int(BY_KEY["trigger_point"], s["trigger_point"])
    if point != 16:
        at = locate(data, "03478400a304a400c14663f8", 8, "c146")
        put(data, at, c_li("a3", point), changes, f"trigger press point {point}")

    minutes = _check_int(BY_KEY["idle_off_min"], s["idle_off_min"])
    if minutes == 0:
        at = locate(data, "070683c7c43493e707f82386", 6, "93e707f8")
        put(data, at, ori("a5", "a5", 0), changes, "auto power-off disabled")
    elif minutes != 10:
        ticks = minutes * 60000 // TICK_MS
        units = -(-ticks // 4096)
        at = locate(data, "23a4070683a6870675671307074cc564", 8, "75671307074c")
        put(data, at, lui("a4", units) + C_NOP, changes,
            f"auto power-off {units * 4096 * TICK_MS / 60000:.1f} min")

    secs = _check_int(BY_KEY["force_off_s"], s["force_off_s"])
    if secs != 10:
        at = locate(data, "c207c1832315f7301307f07c6375", 8, "1307f07c")
        put(data, at, addi("a4", "zero", secs * 1000 // TICK_MS - 1), changes, f"forced power-off {secs} s")

    k = _check_int(BY_KEY["snap_window"], s["snap_window"])
    if k != 2:
        at = locate(data, "83d68d05617613052600aa96c206c1828d4563ee", 6, "13052600")
        put(data, at, addi("a0", "a2", k), changes, f"left stick snap +-{k}")
        put(data, at + 10, c_li("a1", 2 * k - 1), changes, "left stick snap window")
        at = locate(data, "03574900e176938526002e97420741830d46636e", 6, "93852600")
        put(data, at, addi("a1", "a3", k), changes, f"right stick snap +-{k}")
        put(data, at + 10, c_li("a2", 2 * k - 1), changes, "right stick snap window")

    for key, stock, old_hex in [
        ("name_xinput_maker", "Manba One", None),
        ("name_xinput_product", "Controller", None),
        ("name_hid_product", "Gamepad", None),
    ]:
        mod = BY_KEY[key]
        value = s[key]
        if value == stock:
            continue
        new = _check_name(value, mod.hi, mod.title)
        old = _usb_string(stock)
        at = locate(data, old.hex(), 0, old.hex())
        put(data, at, _usb_string(new), changes, f"{mod.title}: '{value}'")
    if s["name_bt_android"] != "Manba One BFM":
        new = _check_name(s["name_bt_android"], 13, "Bluetooth name")
        at = locate(data, b"Manba One BFM\x00\x00\x00Gamepad_Touch".hex(), 0, b"Manba One BFM".hex())
        put(data, at, new.encode("ascii"), changes, f"Android Bluetooth name: '{s['name_bt_android']}'")

    mode = _check_int(BY_KEY["led_mode"], s["led_mode"])
    if mode != "off":
        colors = s["led_colors"]
        if len(colors) != 10 or not all(isinstance(c, str) and len(c) == 7 and c[0] == "#"
                                        and all(ch in "0123456789abcdefABCDEF" for ch in c[1:])
                                        for c in colors):
            raise ModError("LED pattern: need 10 colours like #ff8000")
        stock_block = ("4147fd57a301e400b7e60410154723840438a300f400230104002302f400a302040023"
                       "03f400a303f40023040400a304f40023050400a30504002306f400a30604002307f400"
                       "938484383a860d489386c62aa945b377c70205071377f70f8d04b307f640b3870703b6"
                       "9703c557152386a40003c5471583c76715a386a4002387f400e319b7fc")
        at = locate(data, stock_block, 0, stock_block)
        put(data, at, _led_code(colors), changes, "custom LED pattern")
        if mode == "every colour":
            # lbu a4 / c.bnez a4 / lbu a2 / c.bnez a2 / lbu a3 / c.bnez a3 at 0x10013f44:
            # the three 'colour is not black' branches fall through to the pattern instead
            ctx = "03c716009385c53659eb03c6260041ea83c63600c9e6"
            at = locate(data, ctx, 8, "59eb")
            for rel, old in ((0, "59eb"), (6, "41ea"), (12, "c9e6")):
                if bytes(data[at + rel:at + rel + 2]).hex() != old:
                    raise ModError("unexpected bytes at the LED colour branches")
                put(data, at + rel, C_NOP, changes, "LED pattern for every colour" if rel == 0 else "")
    return bytes(data), [c for c in changes if c[0]]


def stock_settings():
    return {m.key: m.default for m in MODS}
