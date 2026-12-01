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
    if s["rumble_min"] > s["rumble_max"]:
        s["rumble_min"], s["rumble_max"] = s["rumble_max"], s["rumble_min"]
    return s


def random_anim(r, key):
    menu = key in mods.MENU_COLOR_OK and r.random() < 0.4
    frames = [["#%06x" % r.randrange(1 << 24) for _ in range(10)] for _ in range(r.randint(1, 8))]
    if menu:
        frames = [[light_fx.grey(c) for c in f] for f in frames]
    return {"frames": frames, "ms": r.choice([20, 37, 100, 200, 999, 2000]), "fade": r.random() < 0.5,
            "menu_color": menu, "react": r.choice(mods.REACT)}


def normalized(s):
    s = dict(s)
    for k in ("name_xinput_maker", "name_xinput_product", "name_hid_product", "name_bt_android"):
        s[k] = s[k].rstrip()
    for slot, key in mods.ANIM_OF.items():
        if not s[slot]:
            s[key] = mods.BY_KEY[key].default
    return s


class Sites(unittest.TestCase):
    def test_every_site_is_unique_and_stock(self):
        for name, site in mods.SITES.items():
            self.assertTrue(site.is_stock(XCOD), name)

    def test_stock_reads_as_stock(self):
        self.assertEqual(mods.read(XCOD), mods.stock_settings())

    def test_passthrough_build_is_byte_for_byte(self):
        import manba_modder
        exe, _ = manba_modder.build(str(STOCK), {"macro_passthrough": True})
        self.assertEqual(hashlib.sha256(exe).hexdigest(), PASSTHROUGH_SHA)


class RoundTrip(unittest.TestCase):
    def test_random_settings(self):
        r = random.Random(11)
        for i in range(120):
            s = random_settings(r)
            y, _ = mods.apply(XCOD, s)
            self.assertEqual(normalized(mods.read(y)), normalized(s), i)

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
        for trial in range(25):
            s = mods.stock_settings()
            for slot, key in mods.ANIM_OF.items():
                if r.random() < 0.7:
                    s[slot], s[key] = True, random_anim(r, key)
            if not any(s[k] for k in mods.LED_SLOTS):
                continue
            y, _ = mods.apply(XCOD, s)
            for slot in mods.LED_SLOTS:
                if not s[slot]:
                    continue
                for _ in range(4):
                    t = r.randrange(1 << 31)
                    report = [r.choice([0, 0, 128, 255, r.randrange(256), 1 << r.randrange(8)]) for _ in range(11)]
                    color = [r.randrange(256) for _ in range(3)]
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
                    riscv_emu.run(y, ram, mods.LEDTASK_AT + mods.LED_SLOTS[slot], {"s0": 0x11388}, mods.LED_RETURN)
                    got = bytes(ram.get(0x11388 + k, 0) for k in range(30))
                    want = riscv_emu.model(s[mods.ANIM_OF[slot]], t, report, color, bright, battery, flags)
                    self.assertEqual(got, want, (trial, slot, t))
                    runs += 1
        self.assertGreater(runs, 100)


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
