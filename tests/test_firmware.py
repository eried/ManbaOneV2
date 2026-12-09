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


def random_macros(r):
    out = {}
    for key in mods.MACRO_KEYS:
        if r.random() < 0.6:
            steps = []
            for _ in range(r.choice([1, 2, 7, mods.MACRO_MAX_STEPS])):
                st = {"hold": [b for b in mods.MACRO_BUTTONS if r.random() < 0.2]}
                for stick in ("left_stick", "right_stick"):
                    if r.random() < 0.3:
                        st[stick] = r.choice(mods.MACRO_DIRS)
                st["ms"] = 5 * r.choice([1, 2, 20, 200, 65535, r.randint(1, 65535)])
                steps.append(st)
            out[key] = steps
    return out


class Macros(unittest.TestCase):
    def test_random_macros_round_trip(self):
        r = random.Random(23)
        for i in range(60):
            s = random_settings(r) if i % 2 else mods.stock_settings()
            s["macros"] = random_macros(r)
            y, changes = mods.apply(XCOD, s)
            self.assertEqual(normalized(mods.read(y)), normalized(s), i)
            self.assertEqual(any("built-in macros" in c[0] for c in changes), bool(s["macros"]), i)

    def test_a_table_is_what_the_firmware_plays(self):
        steps = [{"hold": ["a"], "ms": 500}, {"hold": [], "ms": 100},
                 {"hold": ["b", "lt", "up"], "left_stick": "up-left", "right_stick": "right", "ms": 250}]
        table = mods.macro_table(steps)
        self.assertEqual(table.hex(), "110000" "8810006400" "8800001400" "6122043200")
        self.assertEqual(mods.macro_steps(table), steps)
        self.assertEqual(mods.macro_ms(steps), 865)          # 5 ms more per step
        for bad in (table[:-1], b"\x07\x01\x00\x88\x10\x00\x01\x00", b"\x07\x00\x00\x98\x10\x00\x01\x00",
                    b"\x07\x00\x00\x88\x10\x40\x01\x00", b"\x07\x00\x00\x88\x10\x00\x00\x00"):
            with self.assertRaises(ValueError):
                mods.macro_steps(bad)

    def test_steps_are_checked_and_tidied(self):
        check = lambda v: mods._check(mods.BY_KEY["macros"], v)   # noqa: E731
        self.assertEqual(check({"m2": [{"ms": 7, "hold": ["rt", "a", "a"], "left_stick": "center"}], "m4": []}),
                         {"m2": [{"hold": ["a", "rt"], "ms": 5}]})
        for bad in ({"m5": [{"ms": 5}]}, {"m1": [{"hold": ["home"], "ms": 5}]}, {"m1": [{"ms": 0}]},
                    {"m1": [{"ms": 5}] * (mods.MACRO_MAX_STEPS + 1)}, {"m1": [{"ms": 5, "left_stick": "north"}]},
                    {"m1": [{"hold": []}]}, {"m1": [{"ms": True}]}, ["m1"]):
            with self.assertRaises(mods.ModError):
                check(bad)

    def test_macros_only_touch_their_own_bytes(self):
        s = dict(mods.stock_settings(), macros={"m3": [{"hold": ["x"], "ms": 300}, {"hold": [], "ms": 50}]})
        y, _ = mods.apply(XCOD, s)
        differ = [k for k in range(len(XCOD)) if XCOD[k] != y[k]]
        hooks = [at - 0x10000000 for at in (mods.MACRO_HOOK, mods.MACRO_CMD08_AT, mods.MACRO_PC_AT, mods.MACRO_RESET_AT)]
        last = mods.GAPS[-1]
        self.assertTrue(all(any(h <= k < h + 4 for h in hooks) or last[0] - 0x10000000 <= k < last[0] + last[1] - 0x10000000
                            for k in differ), [hex(k) for k in differ[:8]])
        self.assertEqual(len([k for k in differ if any(h <= k < h + 4 for h in hooks)]), 16)   # four jumps
        self.assertEqual(mods.read(mods.apply(XCOD, mods.stock_settings())[0])["macros"], {})

    def test_foreign_macro_bytes_are_refused(self):
        s = dict(mods.stock_settings(), macros={"m1": [{"hold": ["a"], "ms": 500}]})
        good = mods.apply(XCOD, s)[0]
        at = mods.SITES[f"gap{len(mods.GAPS) - 1}"].find(good)
        size = mods.GAPS[-1][1]
        for k in (size - 1, size - 40, size - 70, 0):     # the copy loop, the stub, the table, free space
            y = bytearray(good)
            y[at + k] ^= 0x10
            with self.assertRaises(mods.ModError, msg=k):
                mods.read(bytes(y))

    def test_a_macro_as_text(self):
        steps = [{"hold": ["a"], "ms": 500}, {"hold": [], "ms": 100},
                 {"hold": ["b", "lt", "up"], "left_stick": "up-left", "right_stick": "right", "ms": 250}]
        text = mods.macro_text(steps)
        self.assertEqual(text, "A 500\nwait 100\nB + LT + dpad up + left stick up-left + right stick right 250\n")
        self.assertEqual(mods.macro_from_text(text), steps)
        loose = "# a note\n\n  a   500 ms  # jump\nWAIT 100\nlt+B + Up + Left Stick up left + right stick RIGHT 251\n"
        self.assertEqual(mods.macro_from_text(loose), steps)
        self.assertEqual(mods.macro_from_text("# nothing yet\n\n"), [])
        for loose, tidy in (("X + leftstick down right 300", "X + left stick down-right 300"),
                            ("x+Left-Stick right-down 300ms", "X + left stick down-right 300"),
                            ("dpad up-right 100", "dpad up-right 100"), ("d-pad right up 100", "dpad up-right 100"),
                            ("D pad down-left 100 ms", "dpad down-left 100"), ("up + left 100", "dpad up-left 100"),
                            ("dpad up + dpad left 100", "dpad up-left 100"),
                            ("dpad up + dpad down 100", "dpad up + dpad down 100"),     # no d-pad holds both
                            ("A + dpad down + RT 50", "A + RT + dpad down 50")):
            self.assertEqual(mods.macro_text(mods.macro_from_text(loose + "\n")), tidy + "\n", loose)
        for bad, says in (("AA + d-pad down 100", "'aa' is not something a macro can hold. Did you mean 'A'?"),
                          ("dpad upp 100", "Did you mean 'dpad up'?"), ("wiat 100", "Did you mean 'wait'?"),
                          ("rigth stick up 50", "Did you mean 'right stick up'?"), ("jump 100", "Use A, B, X"),
                          ("dpad up-down 100", "'dpad up-down' is not"), ("A + + B 100", "both sides"),
                          ("dpad upp -1", "then the ms"), ("left stick north 5", "'left stick north': one direction")):
            with self.assertRaises(mods.ModError) as e:
                mods.macro_from_text("A 100\n" + bad + "\n")
            self.assertIn("line 2: ", str(e.exception))
            self.assertIn(says, str(e.exception))
        r = random.Random(4)
        for _ in range(40):
            for steps in random_macros(r).values():
                self.assertEqual(mods.macro_from_text(mods.macro_text(steps)), steps)
        for bad, line in (("A 100\nQ 50\n", "line 2"), ("A\n", "line 1"), ("A 100\n\nleft stick north 5\n", "line 3"),
                          ("A 0\n", "line 1"), ("left stick up + left stick down 50\n", "line 1"),
                          ("500\n", "line 1"), ("back 100\n", "line 1"), ("A 5\n" * 41, "41 steps")):
            with self.assertRaises(mods.ModError) as e:
                mods.macro_from_text(bad)
            self.assertIn(line, str(e.exception))

    def test_the_macro_timing_program(self):
        """macro_timing.py: from what a controller would send it finds the macro by its number of
        steps, the ms a step lasts, and says what that means."""
        import macro_timing

        def play(steps, each, start=300, blip=False):
            """A and B in turn, one reading per ms; ``blip``: both for a ms where they change."""
            t = [0]

            def held():
                n, into = divmod(t[0] - start, each)
                if t[0] < start or n >= steps:
                    return set()
                return {"A", "B"} if blip and n and into == 0 else {"A" if n % 2 == 0 else "B"}
            return macro_timing.measure(*macro_timing.listen(held, lambda: t[0] / 1000,
                                                             lambda: t.__setitem__(0, t[0] + 1)))
        self.assertEqual(macro_timing.test_macros()["m3"][:2], [{"hold": ["a"], "ms": 1000}, {"hold": ["b"], "ms": 1000}])
        self.assertEqual([n * ms for n, ms in macro_timing.TESTS.values()], [2000, 10000, 10000, 10000])
        for key, (steps, ms) in macro_timing.TESTS.items():
            r = play(steps, ms + 5)
            self.assertEqual((r["macro"], r["sure"], r["steps"], r["measured_ms"], r["extra_ms"]),
                             (key, True, steps, ms + 5, 5))
        self.assertEqual(play(40, 250, blip=True)["measured_ms"], 250)
        self.assertEqual(play(9, 1001)["macro"], "m3")                    # a step missed: by the step length
        self.assertFalse(play(9, 1001)["sure"])
        self.assertIsNone(macro_timing.listen(set, iter(range(100)).__next__, lambda: None, limit=20))
        late = macro_timing.report({"m1": play(40, 255), "m2": play(40, 55), "m3": play(4, 2505), "m4": play(10, 1005)})
        self.assertIn("every step lasts about +5.0 ms longer than written", " ".join(late))
        self.assertNotIn("clock runs", " ".join(late))
        self.assertIn("M1 played the tool's M2, M2 played the tool's M1, M3 played the tool's M4", " ".join(late))
        slow = {k: play(n, round(ms * 1.02) + 5) for k, (n, ms) in macro_timing.TESTS.items()}     # 2% slow, +5 ms
        extra, factor = macro_timing.fit(slow)
        self.assertTrue(abs(extra - 5) < 0.6 and abs(factor - 1.02) < 0.001, (extra, factor))
        self.assertIn("clock runs 2.0% slow", " ".join(macro_timing.report(slow)))
        self.assertIn("too few macros", " ".join(macro_timing.report({"m1": play(40, 55)})))
        # the toggle check: a long macro stopped by a second press, or played to its end
        whole = play(40, 255)
        cut = macro_timing.toggled(([1.0, 1.255, 1.51], 3.1), whole)
        self.assertEqual((cut["stopped"], cut["played_ms"], cut["whole_ms"]), (True, 2100.0, 10200.0))
        self.assertIn("the second press stopped the macro after 2.1 s", " ".join(macro_timing.report({"m2": whole, "toggle": cut})))
        full = macro_timing.toggled(([1.0], 11.2), whole)
        self.assertIn("did not stop it", " ".join(macro_timing.report({"m2": whole, "toggle": full})))
        self.assertEqual(macro_timing.SETTINGS, {"macro_toggle": True})
        # the updater is opened only after Enter, and without a controller in update mode only on a yes
        class Seen:
            mode = None
        opened, said, answers = [], [], iter(["", "n", "", "y"])
        macro_timing.flash("x.exe", Seen, lambda prompt: next(answers), said.append,
                           lambda path: opened.append(path) or 7, lambda handle: said.append(f"waited {handle}"))
        self.assertEqual((opened, said[-2:]), (["x.exe"], ["waited 7", "  The updater is closed."]))
        self.assertEqual(list(answers), [])
        Seen.mode, answers = "update", iter([""])
        macro_timing.flash("y.exe", Seen, lambda prompt: next(answers), said.append,
                           lambda path: opened.append(path) or 8, lambda handle: None)
        self.assertEqual(opened, ["x.exe", "y.exe"])
        self.assertNotIn("Turn the controller off", " ".join(said[-4:]))   # in update mode already: no steps

        def refused(path, tries=[]):                                      # Windows' prompt answered No, once
            tries.append(path)
            if len(tries) == 1:
                raise OSError(22, "The operation was canceled by the user.")
            return 9
        answers = iter(["", ""])
        macro_timing.flash("z.exe", Seen, lambda prompt: next(answers), said.append, refused, lambda handle: None)
        self.assertIn("did not open: The operation was canceled by the user.", " ".join(said))
        self.assertEqual(list(answers), [])
        import tempfile
        with tempfile.TemporaryDirectory() as d:                          # the log of the whole test
            said = []
            say, ask, note = macro_timing.logged(Path(d) / "log.txt", said.append, lambda prompt: "y")
            say("one\ntwo")
            self.assertEqual((ask("Open? "), said), ("y", ["one\ntwo"]))
            note("[over]")
            lines = [line[9:] for line in (Path(d) / "log.txt").read_text(encoding="utf-8").splitlines()]
            self.assertEqual(lines, ["one", "two", "Open? [waiting for an answer]", "  [answered: 'y']", "[over]"])
        right = macro_timing.report({"m1": play(40, 50), "m2": play(40, 250)})
        self.assertIn("No correction is needed", " ".join(right))
        self.assertIn("each one played the macro the tool put on it", " ".join(right))

    def test_the_macro_timing_sets(self):
        """macro_compare.compare_sets: a set starts with its first input; every set is lined up
        against the reference set, whichever of the two holds more than the macro; it tells the
        delay of each step, the speed and the steps that are missing; a dropped set stays out and
        another set can be the reference."""
        import tempfile
        import macro_compare as mc
        NONE = {"b": [], "lx": 0, "ly": 0, "rx": 0, "ry": 0, "lt": 0, "rt": 0}
        ONE = [({"b": ["A"]}, 200), ({}, 100), ({"b": ["B"], "lt": 0.6}, 300), ({}, 100),
               ({"lx": 0.7}, 250), ({}, 150), ({"rt": 1.0}, 200), ({}, 100), ({"b": ["X"], "ry": 1.0}, 120)]
        PRESSED = ([({"b": ["Down"]}, 80), ({}, 200), ({"b": ["Start"]}, 90), ({}, 400)] + ONE
                   + [({}, 500), ({"b": ["Start"]}, 70)])
        FULL = {"lt": 1.0, "rt": 1.0, "lx": 1.0}
        at = lambda speed, extra=0, macro=ONE: [({k: FULL.get(k, v) for k, v in s.items()}, ms * speed + extra)
                                                for s, ms in macro]

        def log(path, *sets, drop=(), reference=None):
            rec, t = mc.Recorder(path, layout="sets"), [0]

            def hold(state, ms):
                for _ in range(round(ms)):
                    rec.feed(t[0] / 1000, dict(NONE, **state))
                    t[0] += 1
            kept = []
            for name, steps in sets:
                hold({}, 700)
                rec.arm()
                hold({"lx": 0.05}, 50)                                  # a stick at rest is no input
                self.assertTrue(rec.armed and rec.open is None)
                for state, ms in steps:
                    hold(state, ms)
                hold({}, 900)
                self.assertFalse(rec.armed)
                kept.append(rec.close_set(name))
            for n in drop:
                rec.note("drop", kept[n]["from"])
            if reference is not None:
                rec.note("reference", kept[reference]["from"])
            rec.stop()
            return path

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            lost = [s for s in at(0.66, -14) if s[0].get("b") != ["B"]]
            path = log(d / "a.jsonl", ("What I pressed", PRESSED), ("Replay 1", at(0.66, -14)), ("Replay 2", at(0.66, -13)),
                       ("Replay 3", lost), ("Replay 4", [({"b": ["Y"]}, 100)]))
            sets, ref = mc.load_sets(path)
            self.assertEqual((len(sets), ref, sets[0]["from"], sets[0]["name"]), (5, 0, 0.75, "What I pressed"))
            report, lines = mc.compare_sets(path)
            text = " ".join(lines)
            self.assertEqual((report["reference"], [e["n"] for e in report["sets"]]), ("Set 1 (What I pressed)", [2, 3, 4, 5]))
            one, two, three, four = (e["numbers"] for e in report["sets"])
            self.assertEqual((one["same"], two["same"], three["same"], four), (True, True, False, None))
            self.assertTrue(abs(one["scale"] - 0.577) < 0.01 and abs(one["k"] - 0.66) < 0.01 and abs(one["c_ms"] + 14) < 1.5, one)
            self.assertTrue(abs(one["delay_ms"] + 588) < 8 and one["delay_ms"] == one["delay_end_ms"], one)
            points = report["sets"][0]["points"]                         # a point per step both have
            self.assertEqual((len(points), points[0][:2], points[2][2]), (9, (0.0, 0.0), "B + LT"))
            self.assertTrue(abs(points[2][0] - 0.3) < 0.002 and abs(points[2][1] + 130) < 4, points[2])
            self.assertEqual((three["only_recording"], three["only_replay"]), (1, 0))
            self.assertIn("Set 2 (Replay 1) against set 1:     The same inputs in the same order (5 inputs here).", text)
            self.assertIn("58% of set 1 (1.73 x faster)", text)
            self.assertIn("Only in set 1: B + LT (300 ms).", text)
            self.assertIn("B + LT: LT 60% in set 1, 100% here", text)
            self.assertIn("Nothing in this set looks like set 1.", text)
            self.assertIn("The 3 other sets are within", text)
            self.assertEqual([r[0] for r in report["tracks"]], [1, 2, 3, 4])
            html = mc.sets_page("Macro timing test", report, lines)
            self.assertEqual((html.count("<svg"), html.count("<h2>"), html.count("<table")), (4, 7, 3))
            # every step and pause of every set lined up with the baseline's, in the report and on the page
            self.assertEqual(report["baseline"], {"n": 1, "inputs": 5, "seconds": report["baseline"]["seconds"]})
            table = report["table"]
            self.assertEqual((table["ref"], [n for n, _ in table["sets"]], len(table["rows"])), (1, [2, 3, 4], 9))
            held = lambda row, n: round(row["cells"][n].length * 1000) if n in row["cells"] else None
            self.assertEqual([(mc.plain(r["key"]), round(r["step"].length * 1000), held(r, 2), held(r, 4)) for r in table["rows"][:4]],
                             [("A", 200, 118, 118), ("(nothing)", 100, 52, None), ("B + LT", 300, 184, None),
                              ("(nothing)", 100, 52, 104)])
            self.assertEqual(mc.plain(("X", "R:U", "L:DL")), "X + right stick up + left stick down-left")
            self.assertIn("     2  B + LT                         300      184 (-116)       185 (-115)         -", lines)
            self.assertIn("        pause                          100       52 (-48)         53 (-47)       none", lines)
            self.assertIn("     5  X + right stick up            1400      812 (-588)       820 (-580)       628 (-772)", lines)
            self.assertIn('<td class="miss">missing</td>', html)
            extra = at(0.66, -14)
            extra[4:4] = [({"b": ["Y"]}, 40), ({}, 30)]                   # a step the baseline lacks gets its own row
            report, lines = mc.compare_sets(log(d / "x.jsonl", ("", ONE), ("", extra), ("", extra)))
            row = next(r for r in report["table"]["rows"] if r["key"] == ("Y",))
            self.assertEqual((row["step"], sorted(row["cells"])), (None, [2, 3]))
            self.assertIn("     +  Y                                -       40 (extra)       40 (extra)", lines)
            # replays alone: the same speed, a few ms apart
            report, lines = mc.compare_sets(log(d / "b.jsonl", ("Replay 1", at(1)), ("Replay 2", at(1, 2)), ("Replay 3", at(1))))
            two, three = (e["numbers"] for e in report["sets"])
            self.assertTrue(two["same"] and abs(two["scale"] - 1) < 0.02 and 10 < two["delay_ms"] < 20, two)
            self.assertTrue(three["same"] and abs(three["delay_ms"]) < 2, three)
            self.assertIn("(the same speed)", " ".join(lines))
            self.assertTrue(12 < report["spread_ms"] < 24, report["spread_ms"])
            # the reference is a replay and a later set holds the menu presses too
            report, _ = mc.compare_sets(log(d / "c.jsonl", ("Replay 1", at(0.5)), ("What I pressed", PRESSED)))
            got = report["sets"][0]["numbers"]
            self.assertTrue(got["same"] and abs(got["scale"] - 2) < 0.02 and got["replayed"] == 5, got)
            # a dropped set stays out, and another set is the reference
            path = log(d / "d.jsonl", ("What I pressed", PRESSED), ("Replay 1", lost), ("Replay 2", at(0.66)),
                       ("Replay 3", at(0.66, 1)), drop=(1,), reference=2)
            sets, ref = mc.load_sets(path)
            self.assertEqual(([s["name"] for s in sets], ref), (["What I pressed", "Replay 2", "Replay 3"], 1))
            report, _ = mc.compare_sets(path)
            self.assertEqual((report["reference"], [e["title"] for e in report["sets"]]),
                             ("Set 2 (Replay 2)", ["Set 1 (What I pressed)", "Set 3 (Replay 3)"]))
            self.assertTrue(all(e["numbers"]["same"] for e in report["sets"]))
            report, lines = mc.compare_sets(log(d / "e.jsonl", ("Replay 1", at(1))))
            self.assertEqual((report["sets"], report["tracks"]), ([], []))
            self.assertIn("nothing to compare yet", " ".join(lines))

    def test_the_macro_record_test(self):
        """macro_record_test.py: each play of a macro is found in its recording by what is held and
        in which order, whatever its speed; menu presses and presses by hand stay out; it tells
        the speed, the steps and the levels that differ, and how much the plays differ."""
        import tempfile
        import macro_record_test as rt
        NONE = {"b": [], "lx": 0, "ly": 0, "rx": 0, "ry": 0, "lt": 0, "rt": 0}
        ONE = [({"b": ["A"]}, 200), ({}, 100), ({"b": ["B"], "lt": 0.6}, 300), ({}, 100),
               ({"lx": 0.7}, 250), ({}, 150), ({"rt": 0.3}, 200), ({}, 100), ({"b": ["X"], "ry": 1.0}, 120)]
        TWO = [({"b": ["Y"]}, 400), ({}, 200), ({"b": ["Up"]}, 30), ({}, 200), ({"b": ["A"]}, 600)]
        FULL = {"lt": 1.0, "rt": 1.0, "lx": 1.0}
        full = lambda macro: [({k: FULL.get(k, v) for k, v in s.items()}, ms) for s, ms in macro]
        BACK = [({"b": ["Back"]}, 90), ({}, 300)]

        def take(path, *macros):
            """A log in pairs. Each macro: (what the PC gets while it is recorded, or None for
            nothing; the plays, each a list of steps at full level)."""
            rec, t = rt.Recorder(path), [0]

            def hold(state, ms):
                for _ in range(round(ms)):
                    rec.feed(t[0] / 1000, dict(NONE, **state))
                    t[0] += 1
            for sent, plays in macros:
                hold({}, 300)
                for state, ms in ([({"b": ["Down"]}, 80), ({}, 200), ({"b": ["Start"]}, 90), ({}, 400)] + sent
                                  + [({}, 500), ({"b": ["Start"]}, 70)] if sent else []):
                    hold(state, ms)
                hold({}, 600)
                rec.mark()
                for play in plays:
                    hold({}, 400)
                    for state, ms in play:
                        hold(state, ms)
                    hold({}, 900)
                rec.mark()
            rec.stop()
            return path
        at = lambda macro, speed, extra=0: [(s, ms * speed + extra) for s, ms in full(macro)]

        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            results, lines, pictures = rt.compare(take(
                d / "a.jsonl", (ONE, [BACK + at(ONE, 0.5), at(ONE, 0.5, 2), at(ONE, 0.5)]), (TWO, [at(TWO, 0.5)]), (ONE, [])))
            text = " ".join(lines)
            self.assertEqual(list(results), ["M1", "M2", "M3"])
            r = results["M1"]                                             # three plays at half speed, found apart
            self.assertEqual((r["recorded"], len(r["plays"]), [p["same"] for p in r["plays"]]), (5, 3, [True] * 3))
            self.assertTrue(all(abs(p["scale"] - 0.5) < 0.03 for p in r["plays"]) and abs(r["from_s"] - 1.07) < 0.02, r)
            self.assertTrue(5 < r["spread_ms"] < 30, r)                   # the second play is 9 steps of 2 ms longer
            again = [({"b": ["A"]}, 100), ({}, 100)] * 3 + [({"b": ["B"]}, 100)]              # a macro that repeats itself
            twice = rt.compare(take(d / "f.jsonl", (again, [at(again, 0.66)] * 3)))[0]["M1"]
            self.assertEqual((twice["recorded"], len(twice["plays"]), twice["plays"][0]["replayed"]), (4, 3, 4))
            self.assertEqual(r["plays"][0]["levels_differ"], 3)
            self.assertIn("Play 1: 9 steps, 0.760 s, 50% of the recorded time (2.00 x faster). The same inputs in the same order", text)
            self.assertIn("The 3 plays are within", text)
            self.assertIn("B + LT: LT 60% while recording, 100% replayed", text)
            self.assertIn("1 input(s) between the plays are not in the recording and were left out", text)
            self.assertIn("a trigger as pressed from 10% to 30%", text)     # RT at 30% was recorded
            self.assertEqual((results["M2"]["recorded"], len(results["M2"]["plays"])), (3, 1))
            self.assertEqual(results["M3"], {"recorded": 0, "plays": []})
            self.assertIn("M3:     Nothing was replayed", text)
            self.assertEqual(sorted(pictures), ["M1", "M2"])
            html = rt.page("Test", results, lines, pictures)
            self.assertEqual((html.count("<svg"), html.count("<h2>")), (2, 3))
            results, lines, _ = rt.compare(take(d / "b.jsonl", (full(ONE), [at(ONE, 1.0)])))   # sent as replayed
            p = results["M1"]["plays"][0]
            self.assertEqual((p["same"], p["levels_differ"]), (True, 0))
            self.assertTrue(abs(p["scale"] - 1) < 0.01, p)
            self.assertIn("(the same speed)", " ".join(lines))
            self.assertIn("sent at the level the macro replays", " ".join(lines))
            self.assertNotIn("fits the replay best", " ".join(lines))
            results, lines, _ = rt.compare(take(d / "c.jsonl", (None, [at(ONE, 1.0)])))        # stock: nothing recorded
            self.assertEqual(results["M1"], {"recorded": 0, "plays": []})
            self.assertIn("the PC got nothing", " ".join(lines))
            short = [s for s in TWO if s[0] != {"b": ["Up"]}]                                   # a short press is lost
            results, lines, _ = rt.compare(take(d / "d.jsonl", (TWO, [at(short, 1.0)])))
            self.assertFalse(results["M1"]["plays"][0]["same"])
            self.assertIn("Only while recording: Up (30 ms)", " ".join(lines))
            other = [({"b": ["LB"]}, 90), ({}, 90), ({"b": ["RB"]}, 90)]
            results, lines, _ = rt.compare(take(d / "e.jsonl", (ONE, [other])))
            self.assertIn("Nothing the PC got while you recorded looks like what was replayed", " ".join(lines))
            table = " ".join(rt.overview({"stock": rt.compare(d / "c.jsonl")[0], "passthrough": rt.compare(d / "a.jsonl")[0]}))
            self.assertIn("nothing", table)
            self.assertIn("50% of the time", table)
        self.assertEqual([s for _, _, s in rt.FIRMWARES],
                         [{}, {"macro_passthrough": True}, {"macro_passthrough": True, "macro_exact": True},
                          {"macro_passthrough": True, "macro_exact": True, "macro_stretch": 5}])
        # the turbo check: the pace of a pulsing button against a tick of 1 ms and of 0.67 ms
        pulses = lambda period: [(n * period / 2000, dict(NONE, b=["A"] if n % 2 == 0 else [])) for n in range(60)]
        slow, fast = rt.turbo_rates(pulses(80)), rt.turbo_rates(pulses(160 / 3))
        self.assertEqual((slow["A"][0], round(slow["A"][1], 1), round(fast["A"][1], 1)), (30, 80.0, 53.3))
        self.assertIn("that is a tick of 1 ms", " ".join(rt.turbo_lines(slow)))
        self.assertIn("that is a tick of 0.67 ms", " ".join(rt.turbo_lines(fast)))
        self.assertIn("speed 6.0 with a tick of 1 ms, or 9.0 with 0.67 ms", " ".join(rt.turbo_lines(rt.turbo_rates(pulses(60)))))
        self.assertIn("No input pulsed steadily", " ".join(rt.turbo_lines(rt.turbo_rates([(0, NONE), (1, NONE)]))))

    def test_the_macros_folder(self):
        import tempfile
        import manba_modder
        steps = [{"hold": ["a"], "ms": 500}, {"hold": [], "left_stick": "down", "ms": 100}]
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            self.assertEqual(manba_modder.macro_library(d), {})
            (d / "Combo.txt").write_text(mods.macro_text(steps), encoding="utf-8")
            (d / "broken.txt").write_text("A 100\nnope 5\n", encoding="utf-8")
            (d / "blank.txt").write_text("# later\n", encoding="utf-8")
            (d / "notes.md").write_text("not a macro", encoding="utf-8")
            lib = manba_modder.macro_library(d)
            self.assertEqual(list(lib), ["blank", "broken", "Combo"])
            self.assertEqual(lib["Combo"][1], steps)
            self.assertEqual(lib["blank"][1], [])
            self.assertIsNone(lib["broken"][1])
            self.assertIn("line 2", lib["broken"][2])
            # loaded settings: a macro goes to the file that already has it, else to a new one
            self.assertEqual(manba_modder.keep_macro(steps, "loaded m1", d), "Combo")
            other = [{"hold": ["y"], "ms": 20}]
            self.assertEqual(manba_modder.keep_macro(other, "loaded m1", d), "loaded m1")
            self.assertEqual(manba_modder.keep_macro(other, "loaded m2", d), "loaded m1")
            self.assertEqual(manba_modder.macro_library(d)["loaded m1"][1], other)
            self.assertEqual(manba_modder.free_macro_name("loaded m1", d), "loaded m1 2")
            self.assertEqual(manba_modder.free_macro_name("fresh", d), "fresh")
            # the file a settings file names: itself while it has the steps, else it is made again
            (d / "twin.txt").write_text(mods.macro_text(steps), encoding="utf-8")
            self.assertEqual(manba_modder.keep_macro(steps, "twin", d), "twin")      # not Combo, the first with them
            (d / "twin.txt").unlink()
            (d / "Combo.txt").unlink()
            self.assertEqual(manba_modder.keep_macro(steps, "twin", d), "twin")      # the file was gone: it is back
            self.assertEqual(manba_modder.macro_library(d)["twin"][1], steps)
            (d / "twin.txt").write_text("B 50\n", encoding="utf-8")                 # edited since: both are kept
            self.assertEqual(manba_modder.keep_macro(steps, "twin", d), "twin 2")
            saved = d / "my.json"
            manba_modder.save_settings(saved, dict(mods.stock_settings(), macros={"m2": steps},
                                                   macro_files={"m2": "twin", "m9": "x", "m1": "a/b"}))
            self.assertEqual(manba_modder.load_settings(saved)["macros"], {"m2": steps})
            self.assertEqual(manba_modder.load_macro_files(saved), {"m2": "twin"})
            self.assertEqual(manba_modder.load_macro_files(d / "none.json"), {})
        # the folders of a release: each with a file that says what goes there, macros with the example
        self.assertFalse(manba_modder.SHOW_MACROS)               # the Macros tab is hidden: no macros folder
        with tempfile.TemporaryDirectory() as d:
            manba_modder.make_folders(d)
            self.assertEqual([p.name for p in Path(d).iterdir()], ["build"])
        self.addCleanup(setattr, manba_modder, "SHOW_MACROS", False)
        manba_modder.SHOW_MACROS = True
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            manba_modder.make_folders(d)
            self.assertEqual(sorted(p.name for p in (d / "build").iterdir()), ["Updaters you build go here"])
            self.assertEqual(sorted(p.name for p in (d / "macros").iterdir()), ["Macro files go here", "example.txt"])
            self.assertEqual(list(manba_modder.macro_library(d / "macros")), ["example"])    # the note is no macro
            (d / "macros" / "example.txt").unlink()
            (d / "build" / "Updaters you build go here").unlink()
            manba_modder.make_folders(d)                         # folders that exist are left as they are
            self.assertEqual(sorted(p.name for p in (d / "macros").iterdir()), ["Macro files go here"])
            self.assertEqual(list((d / "build").iterdir()), [])
        with tempfile.TemporaryDirectory() as d:                 # a text file dragged onto the tool
            d = Path(d)
            folder, src = d / "macros", d / "elsewhere"
            (src / "other").mkdir(parents=True)
            (src / "combo.txt").write_text("A 100\nB 200\n", encoding="utf-8")
            (src / "other" / "combo.txt").write_text("X 300\n", encoding="utf-8")
            (src / "wide.txt").write_bytes("Y 120\r\nwait 40\r\n".encode("utf-16"))
            (src / "old.txt").write_bytes(b"A 100 # caf" + bytes([0xE9]) + b"\r\n")
            self.assertEqual(manba_modder.take_macro_file(src / "combo.txt", folder), "combo")
            self.assertEqual(manba_modder.take_macro_file(src / "combo.txt", folder), "combo")     # it is there
            self.assertEqual(manba_modder.take_macro_file(src / "other" / "combo.txt", folder), "combo 2")
            self.assertEqual(manba_modder.take_macro_file(src / "wide.txt", folder), "wide")
            self.assertEqual(manba_modder.take_macro_file(src / "old.txt", folder), "old")
            self.assertEqual(manba_modder.take_macro_file(folder / "combo.txt", folder), "combo")  # of the folder
            self.assertEqual(sorted(p.name for p in folder.iterdir()),
                             ["combo 2.txt", "combo.txt", "old.txt", "wide.txt"])
            lib = manba_modder.macro_library(folder)
            self.assertEqual(lib["wide"][1], [{"hold": ["y"], "ms": 120}, {"hold": [], "ms": 40}])
            self.assertEqual(lib["old"][1], [{"hold": ["a"], "ms": 100}])
            self.assertEqual(lib["combo 2"][1], [{"hold": ["x"], "ms": 300}])
            (src / "big.txt").write_bytes(b"A 100\n" * 20000)
            with self.assertRaises(OSError):
                manba_modder.take_macro_file(src / "big.txt", folder)
        rules = manba_modder.MACRO_RULES.splitlines()            # short lines, and the examples are macros
        self.assertTrue(all(line.startswith("#") and len(line) <= 38 for line in rules), rules)
        examples = "".join(line[1:] + "\n" for line in rules[rules.index("# Like:") + 1:])
        self.assertEqual(mods.macro_from_text(examples),
                         [{"hold": ["a", "b"], "ms": 200}, {"hold": [], "ms": 150}, {"hold": ["down"], "ms": 100},
                          {"hold": ["x"], "left_stick": "down-right", "ms": 300}])
        self.assertEqual(mods.macro_from_text(manba_modder.MACRO_EXAMPLE),
                         [{"hold": ["a"], "ms": 200}, {"hold": [], "ms": 100},
                          {"hold": ["b"], "left_stick": "up", "ms": 300}])
        for name, ok in (("combo 2", True), ("", False), (" x", False), ("a/b", False), ("a:b", False), ("..", False)):
            self.assertEqual(manba_modder.macro_name_ok(name), ok, name)
        self.assertIn("macros1", manba_modder.suggested_name({"macros": {"m4": other}}))

    def test_a_logged_take_becomes_a_macro(self):
        import contextlib
        import io
        import json
        import tempfile
        import pad_logger
        idle = {"b": [], "lx": 0, "ly": 0, "rx": 0, "ry": 0, "lt": 0, "rt": 0}
        states = [(0.0, idle), (1.0, dict(idle, b=["A"])), (1.505, idle),
                  (1.61, dict(idle, b=["B", "Back"], lt=1.0, ly=1.0)), (1.865, dict(idle, b=["Back"])),
                  (1.9, idle), (2.4, dict(idle, b=["Up"], rx=-0.8, ry=-0.8)), (2.43, idle)]
        with tempfile.TemporaryDirectory() as d:
            log, out = Path(d) / "take.jsonl", Path(d) / "combo.txt"
            rows = [{"type": "header", "tool": "pad_logger", "version": 1}]
            rows += [dict(state, t=t) for t, state in states] + [{"type": "end", "t": 6.0}]
            log.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                pad_logger.main(["macro", str(log), "--out", str(out)])
            self.assertIn("Back", said.getvalue())               # a macro can't hold it
            self.assertEqual(out.read_text(encoding="utf-8"),
                             "A 500\nwait 100\nB + LT + left stick up 250\nwait 530\n"
                             "dpad up + right stick down-left 25\n")
            with self.assertRaises(SystemExit):                  # it does not overwrite
                pad_logger.main(["macro", str(log), "--out", str(out)])

    def test_the_recorder_starts_at_the_first_press_and_ends_when_quiet(self):
        import pad_logger
        idle = {"b": [], "lx": 0, "ly": 0, "rx": 0, "ry": 0, "lt": 0, "rt": 0}

        def play(rec, script, until, step=0.001):
            """Feed a script of (time, state) changes every ms; the time it ended, or None."""
            t, state, k = 0.0, idle, 0
            while t < until:
                while k < len(script) and script[k][0] <= t + 1e-9:
                    state, k = script[k][1], k + 1
                if not rec.feed(t, state):
                    return round(t, 3)
                t += step
            return None
        script = [(2.0, dict(idle, b=["A"])), (2.5, idle), (2.6, dict(idle, b=["B", "Start"], lx=-0.3, ly=0.9)),
                  (2.85, dict(idle, b=["Start"])), (2.9, idle), (9.0, dict(idle, b=["X"]))]
        rec = pad_logger.MacroRecorder(quiet=5.0)
        self.assertTrue(rec.feed(0.0, idle))                 # waiting: the 2 s before the first press don't count
        self.assertIsNone(rec.started)
        ended = play(rec, script, 20)
        self.assertEqual(ended, 7.899)                       # 5 s after everything was let go
        self.assertTrue(rec.done and not rec.full)
        self.assertEqual(mods._check(mods.BY_KEY["macros"], {"m1": rec.steps})["m1"],
                         [{"hold": ["a"], "ms": 495}, {"hold": [], "ms": 95},
                          {"hold": ["b"], "left_stick": "up", "ms": 245}])     # 5 ms off each: it plays as pressed
        self.assertEqual(rec.dropped, ["Start"])
        self.assertFalse(rec.feed(30.0, dict(idle, b=["Y"])))                 # ended: nothing more gets in
        # Stop while a button is still held: it counts up to the last reading
        rec = pad_logger.MacroRecorder(quiet=5.0)
        self.assertIsNone(play(rec, [(1.0, dict(idle, b=["A"])), (1.2, dict(idle, b=["A", "B"]))], 1.5))
        rec.finish()
        self.assertEqual([st["hold"] for st in rec.steps], [["a"], ["a", "b"]])
        self.assertEqual([st["ms"] for st in rec.steps], [195, 295])
        # nothing pressed, then Stop
        rec = pad_logger.MacroRecorder()
        play(rec, [], 1.0)
        rec.finish()
        self.assertEqual(rec.steps, [])
        # a full macro ends the recording
        taps = []
        for n in range(30):
            taps += [(1 + n * 0.1, dict(idle, b=["A"])), (1.05 + n * 0.1, idle)]
        rec = pad_logger.MacroRecorder()
        play(rec, taps, 10)
        self.assertTrue(rec.done and rec.full)
        self.assertEqual(len(rec.steps), mods.MACRO_MAX_STEPS - 1)            # 20 presses, 19 pauses
        self.assertEqual(rec.steps[-1]["hold"], ["a"])
        # a controller that goes away reads as nothing held
        rec = pad_logger.MacroRecorder(quiet=3.0)
        self.assertEqual(play(rec, [(1.0, dict(idle, b=["A"])), (1.3, None)], 10), 4.3)
        self.assertEqual([st["hold"] for st in rec.steps], [["a"]])

    def test_the_light_show_and_full_macros_share_the_space(self):
        full = [{"hold": ["a"], "ms": 5}] * mods.MACRO_MAX_STEPS
        s = dict(mods.stock_settings(), macros={k: full for k in mods.MACRO_KEYS})
        self.assertEqual(mods.macro_used(s), 4 * 203 + mods.MACRO_STUB_LEN + 4 * 24)
        for name, (_, make) in light_fx.THEMES.items():
            t = dict(s)
            for slot, anim in zip(mods.LED_SLOTS, make()):
                t[slot], t[mods.ANIM_OF[slot]] = True, anim
            if mods.led_fits(t):
                self.assertEqual(mods.read(mods.apply(XCOD, t)[0]), t, name)
            else:
                with self.assertRaises(mods.ModError, msg=name) as e:
                    mods.apply(XCOD, t)
                self.assertIn("the macros take", str(e.exception))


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
