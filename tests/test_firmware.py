"""Regression tests for the firmware mods, the LED engine and the screen themes.

  python -m unittest discover tests

Needs updater/ManbaOne_V2.21.exe (in the repository). Nothing is sent to any device.
"""

import hashlib
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import light_fx  # noqa: E402
import mods  # noqa: E402
import riscv_emu  # noqa: E402

STOCK = ROOT / "updater" / "ManbaOne_V2.21.exe"
PASSTHROUGH_SHA = "9c19f2679f1273b1cb416eed27b50fe7a1ffebec8235f9ef256303351c5e0e21"


def stock_xcod():
    import firmware_tool
    from bluetrum import unpack_fot
    return unpack_fot(firmware_tool.load_fot(STOCK.read_bytes()))["sections"]["XCOD"]["data"]


XCOD = stock_xcod()


def random_settings(r):
    s = mods.stock_settings()
    for m in mods.MODS:
        if m.hidden:
            continue
        if m.kind == "bool":
            s[m.key] = r.random() < 0.5
        elif m.kind == "choice":
            s[m.key] = r.choice(m.choices)
        elif m.kind == "int":
            s[m.key] = r.randint(m.lo, m.hi)
        elif m.kind == "text":
            s[m.key] = "".join(chr(r.randint(33, 126)) for _ in range(r.randint(1, m.hi)))
        elif m.kind == "anim":
            s[m.key] = random_anim(r, m.key)
        elif m.kind == "remap":
            s[m.key] = random_menu_colors(r)
    if s["rumble_min"] > s["rumble_max"]:
        s["rumble_min"], s["rumble_max"] = s["rumble_max"], s["rumble_min"]
    return s


def random_menu_colors(r):
    if r.random() < 0.5:
        return {}
    return {k: "#%06x" % r.randrange(1 << 24) for k in mods.MENU_COLORS if r.random() < 0.5}


def random_anim(r, key):
    menu = key in mods.MENU_COLOR_OK and r.random() < 0.4
    frames = [["#%06x" % r.randrange(1 << 24) for _ in range(10)] for _ in range(r.randint(1, 8))]
    if menu:
        frames = [[light_fx.grey(c) for c in f] for f in frames]
    a = {"frames": frames, "ms": r.choice([20, 37, 100, 200, 999, 2000]), "fade": r.random() < 0.5,
         "menu_color": menu, "react": r.choice(mods.REACT)}
    if a["react"] != "none":
        for k in ("low", "high"):
            if r.random() < 0.5:
                a[k] = r.choice([0, 1, 48, 127, 128, 254, 255, r.randrange(256)])
    if a["react"] in mods.BUTTON_MASK and r.random() < 0.5:
        a["react_right"] = r.choice(list(mods.BUTTON_MASK))
    return a


def normalized(s):
    s = dict(s)
    for k in ("name_xinput_maker", "name_xinput_product", "name_hid_product", "name_bt_android"):
        s[k] = s[k].rstrip()
    if s["turbo_factor"] == 4 and s["turbo_duty"] == 0.25:   # at least two press steps: same as 50%
        s["turbo_duty"] = 0.5
    for slot, key in mods.ANIM_OF.items():
        if not s[slot]:
            s[key] = mods.BY_KEY[key].default
        elif s[key]:                     # levels equal to the defaults and a same right button read back absent
            a = dict(s[key])
            for k, d in zip(("low", "high"), mods.react_range({"react": a["react"]})):
                if a.get(k) == d:
                    del a[k]
            if a.get("react_right") == a["react"]:
                del a["react_right"]
            s[key] = a
    return s


class Sites(unittest.TestCase):
    def test_every_site_is_unique_and_stock(self):
        for name, site in mods.SITES.items():
            self.assertTrue(site.is_stock(XCOD), name)

    def test_stock_reads_as_stock(self):
        self.assertEqual(mods.read(XCOD), mods.stock_settings())

    def test_menu_colors_are_the_firmware_table(self):
        at = mods.MENU_TABLE - 0x10000000
        self.assertEqual(bytes(XCOD[at:at + 21]), b"".join(bytes(mods._rgb3(c)) for c in mods.MENU_COLORS.values()))

    def test_passthrough_build_is_byte_for_byte(self):
        import manba_modder
        exe, _ = manba_modder.build(str(STOCK), {"macro_passthrough": True})
        self.assertEqual(hashlib.sha256(exe).hexdigest(), PASSTHROUGH_SHA)


    def test_the_bluetooth_name_is_marked_dangerous(self):
        import manba_modder
        stock = mods.stock_settings()
        self.assertEqual(manba_modder.dangers(stock), [])
        self.assertEqual([m.key for m in manba_modder.dangers({**stock, "name_bt_android": "Mine"})],
                         ["name_bt_android"])
        self.assertIn("/issues/106", mods.BY_KEY["name_bt_android"].danger)


    def test_load_asks_only_when_there_is_a_choice(self):
        import manba_modder
        stock = mods.stock_settings()
        show = {**stock, "led_even": True}
        other = {**stock, "macro_passthrough": True}
        both = {**show, "macro_passthrough": True}
        self.assertEqual(manba_modder.load_differs(stock, stock), (False, False))
        self.assertEqual(manba_modder.load_differs(stock, show), (True, False))      # same either way
        self.assertEqual(manba_modder.load_differs(stock, other), (False, True))
        self.assertEqual(manba_modder.load_differs(stock, both), (True, True))       # the tool asks
        self.assertEqual(manba_modder.load_differs(other, show), (True, True))       # a shared light show
        self.assertEqual(set(manba_modder.SHOW_KEYS) - set(stock), set())


class RoundTrip(unittest.TestCase):
    def test_random_settings(self):
        r = random.Random(11)
        for i in range(120):
            s = random_settings(r)
            y, _ = mods.apply(XCOD, s)
            self.assertEqual(normalized(mods.read(y)), normalized(s), i)

    def test_older_engines_still_read(self):
        r = random.Random(5)
        for version in (3, 4, 5, 6, 7):
            for i in range(15):
                s = mods.stock_settings()
                for slot, key in mods.ANIM_OF.items():
                    if r.random() < 0.7:
                        a = random_anim(r, key)
                        if version < 5:
                            for k in ("low", "high", "react_right"):
                                a.pop(k, None)
                        if (a["react"] == "macro_progress" and version < 6
                                or a["react"] in ("charging", "charging_glow") and version < 8
                                or (version < 5 and a["react"] == "buttons_sides")
                                or (version == 3 and a["react"] in ("turbo", "macro"))):
                            a["react"] = "none"
                            for k in ("low", "high", "react_right"):
                                a.pop(k, None)
                        s[slot], s[key] = True, a
                y = bytearray(XCOD)
                layout = mods._led_layout(s, version)
                for site, rel, data in mods._gap_writes(layout):
                    at = mods.SITES[site].find(y) + rel
                    y[at:at + len(data)] = data
                task = mods.SITES["ledtask"].find(y)
                for k, slot in enumerate(mods.LED_SLOTS):
                    if s[slot]:
                        jump = mods._stub_jump(k, slot)
                        y[task + mods.LED_SLOTS[slot]:task + mods.LED_SLOTS[slot] + 4] = jump
                got = mods.read(bytes(y))
                for slot, key in mods.ANIM_OF.items():
                    self.assertEqual(got[slot], s[slot], (version, i))
                    if s[slot]:
                        self.assertEqual(normalized(got)[key], normalized(s)[key], (version, i))

    def test_menu_colors_alone(self):
        for colors in ({"red": "#8000ff"}, {k: "#123456" for k in mods.MENU_COLORS}):
            s = dict(mods.stock_settings(), menu_colors=colors)
            y, changes = mods.apply(XCOD, s)
            self.assertEqual(mods.read(y), s)
            self.assertTrue(any("menu colors" in c[0] for c in changes))

    def test_turbo_always_presses(self):
        # one press step is 0 ms at menu speed 1; builds before v0.16.2 wrote it and still load
        s = dict(mods.stock_settings(), turbo_factor=4, turbo_duty=0.25)
        y = bytearray(mods.apply(XCOD, s)[0])
        at = mods.SITES["turbo_press"].find(y)
        self.assertEqual(bytes(y[at:at + 2]), mods.c_li("a4", 2))
        self.assertEqual(mods.read(bytes(y))["turbo_duty"], 0.5)
        y[at:at + 2] = mods.c_li("a4", 3)
        self.assertEqual(mods.read(bytes(y))["turbo_duty"], 0.25)

    def test_foreign_bytes_are_refused(self):
        y = bytearray(mods.apply(XCOD, dict(mods.stock_settings(), led_on_multi=True))[0])
        at = mods.SITES["gap7"].find(y)
        y[at + 5] = 1
        with self.assertRaises(mods.ModError):
            mods.read(bytes(y))

    def test_every_theme_builds(self):
        for name, (_, make) in light_fx.THEMES.items():
            s = mods.stock_settings()
            for slot, anim in zip(mods.LED_SLOTS, make()):
                s[slot], s[mods.ANIM_OF[slot]] = True, anim
            y, _ = mods.apply(XCOD, s)
            self.assertEqual(mods.read(y), s, name)

    def test_every_effect_is_valid(self):
        for e in light_fx.EFFECTS:
            frames, ms, fade = e.make(*e.colors)
            mods._check(mods.BY_KEY["anim_on_multi"], {"frames": frames, "ms": ms, "fade": fade,
                                                      "menu_color": False, "react": "none"})


class LedEngine(unittest.TestCase):
    def test_engine_matches_the_model(self):
        r = random.Random(7)
        runs = 0
        for trial in range(40):
            s = mods.stock_settings()
            for slot, key in mods.ANIM_OF.items():
                if r.random() < 0.7:
                    s[slot], s[key] = True, random_anim(r, key)
            s["menu_colors"] = random_menu_colors(r)
            eff = mods._effective(s)
            if not any(eff[k] for k in mods.LED_SLOTS):
                continue
            y, _ = mods.apply(XCOD, s)
            for slot in mods.LED_SLOTS:
                if not eff[slot]:
                    continue
                for _ in range(4):
                    t = r.randrange(1 << 31)
                    report = [r.choice([0, 0, 128, 255, r.randrange(256), 1 << r.randrange(8)]) for _ in range(11)]
                    near = mods._rgb3(r.choice(list(mods.MENU_COLORS.values())))
                    color = r.choice([[r.randrange(256) for _ in range(3)], list(near),
                                      [max(0, min(255, c + r.randrange(-90, 91))) for c in near]])
                    bright = r.randrange(256)
                    battery = r.choice([0, 5, 50, 100, 101, 255])
                    flags = r.choice([0, 4, 16, 20, r.randrange(256)])
                    ram = {mods.BATTERY: battery, mods.LED_BRIGHTNESS: bright, mods.STATUS_FLAGS: flags}
                    for k, v in enumerate(t.to_bytes(4, "little")):
                        ram[mods.TICK_MS_ADDR + k] = v
                    for k, v in enumerate(report):
                        ram[mods.REPORT + k] = v
                    for k, v in enumerate(color):
                        ram[mods.LED_COLOR + k] = v
                    playing = r.choice([0, 0, 1, 2, 4, 8, 6, 15, r.randrange(256)])
                    steps = [r.choice([0, 1, 5, 39, 40, r.randrange(256)]) for _ in range(4)]
                    counts = [r.choice([0, 1, 5, 40, r.randrange(256)]) for _ in range(4)]
                    elapsed = [r.choice([0, 17, 500, 65535, r.randrange(65536)]) for _ in range(4)]
                    durations = [r.choice([0, 20, 500, 65535, r.randrange(65536)]) for _ in range(4)]
                    m_raw = r.choice([0xFF, 0xFE, 0xF7, 0xF0, r.randrange(256)])   # M1-M4, 0 = held
                    ram[mods.M_BUTTONS_RAW] = m_raw
                    charge = r.choice([2, 4, 0x0C, r.randrange(256)])
                    ram[mods.CHARGE_STATE] = charge
                    ram[mods.MACRO_PLAYING] = playing
                    for k in range(4):
                        ram[mods.MACRO_STEP + k], ram[mods.MACRO_COUNT + k] = steps[k], counts[k]
                        for base, v in ((mods.MACRO_ELAPSED, elapsed[k]), (mods.MACRO_DURATION, durations[k])):
                            ram[base + 2 * k], ram[base + 2 * k + 1] = v & 255, v >> 8
                    progress = mods.macro_progress(playing, steps, counts, elapsed, durations)
                    riscv_emu.run(y, ram, mods.LEDTASK_AT + mods.LED_SLOTS[slot], {"s0": 0x11388}, mods.LED_RETURN)
                    got = bytes(ram.get(0x11388 + k, 0) for k in range(30))
                    want = riscv_emu.model(eff[mods.ANIM_OF[slot]], t, report, color, bright, battery, flags,
                                           s["menu_colors"], progress, mods.paddle_bits(m_raw), charge)
                    self.assertEqual(got, want, (trial, slot, t))
                    runs += 1
        self.assertGreater(runs, 100)


class Container(unittest.TestCase):
    """The fast forms of the update image's CRC and scrambling give what the plain loops give."""

    def test_crc_is_the_bitwise_one(self):
        import bluetrum
        import jieli

        def plain(data, init):
            crc = init & 0xFFFF
            for byte in data:
                crc ^= byte << 8
                for _ in range(8):
                    crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
            return crc
        self.assertEqual(bluetrum.crc16(b"123456789"), 0x29B1)          # CRC-16/CCITT-FALSE check value
        self.assertEqual(jieli.crc16(b"123456789"), 0x31C3)             # CRC-16/XMODEM check value
        r = random.Random(4)
        for n in (0, 1, 14, 511, 512, 513):
            data, init = r.randbytes(n), r.choice([0, 1, 0xFFFF, r.randrange(1 << 16), 0x12345])
            self.assertEqual(bluetrum.crc16(data, init), plain(data, init))
            self.assertEqual(bluetrum.crc16(bytearray(data), init), plain(data, init))
            self.assertEqual(jieli.crc16(data, init), plain(data, init))

    def test_keystream_is_the_lfsr(self):
        import bluetrum
        r = random.Random(5)
        for _ in range(60):
            key, size = r.choice([0, 1, 0xFFFF, r.randrange(1 << 32)]), r.choice([1, 16, 64, 500, 512])
            stream = bytearray(size)
            bluetrum.lfsr_xor(stream, 0, size, key)
            self.assertEqual(bluetrum.keystream(key, size), bytes(stream))

    def test_repacked_stock_is_the_stock_image(self):
        import firmware_tool
        from bluetrum import repack_fot, unpack_fot
        fot = firmware_tool.load_fot(STOCK.read_bytes())
        parts = unpack_fot(fot)
        self.assertEqual(bytes(repack_fot(fot, {"XCOD": parts["sections"]["XCOD"]["data"]})), bytes(fot))


class Preview(unittest.TestCase):
    def test_lit_picture_is_the_whole_picture_composite(self):
        """light_up only redoes the part of the picture each glow reaches: same pixels as adding
        every glow over the whole picture."""
        from PIL import Image, ImageChops
        import manba_modder
        r = random.Random(6)
        whole = {"Front": manba_modder._front(300), "Close-up": manba_modder._photo(300)}
        views = manba_modder.led_views(300)
        for name, (base, glows) in whole.items():
            for _ in range(4):
                colors = ["#%02x%02x%02x" % tuple(r.choice([0, 0, 255, r.randrange(256)]) for _ in range(3))
                          for _ in range(10)]
                want = base
                for glow, c in zip(glows, colors):
                    if glow is not None and c != "#000000":
                        want = ImageChops.add(want, ImageChops.multiply(Image.new("RGB", base.size, c), glow))
                self.assertEqual(manba_modder.light_up(views[name], colors).tobytes(), want.tobytes(), name)


class ScreenTheme(unittest.TestCase):
    def test_recolored_pictures_fit_their_bytes(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("needs Pillow")
        import screen_images as si
        import screen_theme as st
        for kind in (si.RLE, si.RAW):
            px = []
            for y in range(40):
                for x in range(120):
                    c = (230, 230, 230) if (x // 7 + y // 5) % 4 == 0 else (255, 180, 0) if x < 40 else \
                        (0, 120, 255) if x < 80 else (0, 0, 0)
                    px.append(si.rgb_to_565(*c))
            blob = si._encode_rle(px, 120, 40) if kind == si.RLE else si._encode_raw(px, 120, 40)
            img = si.parse_image(blob + bytes(8), 0)
            for theme in st.THEMES:
                pic = st.themed_picture(img, st.theme_function(theme))
                if pic is None:
                    continue
                new = [si.rgb_to_565(*c) for c in pic.getdata()]
                out, dropped = si.encode(new, 120, 40, kind, len(blob))
                self.assertIsNone(dropped, theme)
                self.assertEqual(si.parse_image(out + bytes(8), 0)["pixels"], new, theme)


if __name__ == "__main__":
    unittest.main()
