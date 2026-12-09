"""The real V2.21 firmware running in the emulator (emulator/): boot, inputs, the screen link, LEDs.

Needs the unicorn package (pip install unicorn); skipped without it.
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "emulator"), str(ROOT / "tools")]

try:
    import unicorn  # noqa: F401
    HAVE_UNICORN = True
except ImportError:
    HAVE_UNICORN = False


@unittest.skipUnless(HAVE_UNICORN, "needs unicorn")
class Firmware(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import core
        from manba import Manba
        cls.Manba = Manba
        cls.stock = core.load_xcod()
        cls.e = Manba(xcod=cls.stock)
        cls.e.boot()
        cls.e.run_ms(300)              # led_task sets up the LEDs after 50 of its passes

    def test_time_passes(self):
        t = self.e.now
        self.e.run_ms(25)
        self.assertEqual(self.e.now, t + 25)

    def test_status_frames_to_the_screen(self):
        f = self.e.screen_frames[-1]
        self.assertEqual(f[:2], b"\x55\xaa")
        self.assertEqual(len(f), 21)
        self.assertEqual(f[20], sum(f[:20]) & 0xFF)
        self.assertEqual(list(f[8:12]), [50, 50, 50, 50])        # sticks centered, in percent

    def test_every_button_reaches_xinput(self):
        e = self.e
        e.usb_connect("xinput")
        e.run_ms(30)
        e.release()
        e.run_ms(40)
        self.assertEqual(e.xinput()["buttons"], set())
        for b in ("a", "b", "x", "y", "lb", "rb", "back", "start", "ls", "rs", "home", "up", "down", "left",
                  "right"):
            e.release()
            e.press(b)
            e.run_ms(40)
            self.assertEqual(e.xinput()["buttons"], {b}, b)
        e.release()
        e.run_ms(40)

    def test_sticks_and_triggers(self):
        e = self.e
        e.usb_connect("xinput")
        for axis, v, sign in (("lx", 1, 1), ("lx", -1, -1), ("ly", 1, 1), ("rx", 1, 1), ("ry", -1, -1)):
            e.set_axes(lx=0, ly=0, rx=0, ry=0)
            e.set_axes(**{axis: v})
            e.run_ms(120)
            got = e.xinput()[axis]
            self.assertGreater(got * sign, 30000, (axis, v, got))
        e.set_axes(lx=0, ly=0, rx=0, ry=0, lt=1)
        e.run_ms(80)
        self.assertEqual(e.xinput()["lt"], 255)
        e.set_axes(lt=0)
        e.run_ms(80)

    def test_a_held_stick_reads_the_same_every_time(self):
        """Each ADC result is the sum of 15 samples. The main loop clears the sample counter when it
        takes a result; an ADC interrupt between its test and that clear made the next sum one of
        16 samples (all six channels 16/15 too high, once every second or two)."""
        e = self.Manba(xcod=self.stock)            # its own: the timing must not depend on other tests
        e.boot()
        e.run_ms(300)
        e.usb_connect("xinput")
        e.set_axes(lx=0.3, ly=-0.5, rx=0.7, ry=-0.2, lt=0.5, rt=0.5)
        e.run_ms(300)
        raw, reports = set(), set()
        for _ in range(2500):
            e.run_ms(1)
            raw.add(e.m.read(0x115E8, 12))                       # adc_raw: 6 channels
            x = e.xinput()
            reports.add((x["lx"], x["ly"], x["rx"], x["ry"], x["lt"], x["rt"]))
        self.assertEqual(len(raw), 1, sorted(raw))
        self.assertEqual(len(reports), 1, sorted(reports))
        e.set_axes(lx=0, ly=0, rx=0, ry=0, lt=0, rt=0)

    def test_motion_sensor_is_found_and_read(self):
        e = self.Manba(xcod=self.stock)            # its own: in XInput mode the sensor is not polled
        e.boot()
        e.run_ms(300)
        self.assertEqual(e.m.u8(0x11759), 0xD4)                      # LSM6DS3 at 0x6A, as the probe finds it
        self.assertEqual(bytes(e.board.imu.regs[0x10:0x13]), bytes((0x6C, 0x6C, 0x46)))
        e.set_motion(accel=(0.5, -0.25, 1.0))
        e.run_ms(20)
        self.assertEqual(e.motion_raw[:6], bytes.fromhex("0108fffb0210"))   # accel X Y Z, 0.244 mg/LSB
        e.set_motion(accel=(0, 0, 1))

    def test_screen_sets_a_static_led_color(self):
        e = self.e
        e.send_screen(0x01, bytes([1, 0, 255, 0, 0, 0, 255]))        # static green, full brightness
        e.run_ms(120)
        scale = list(e.m.read(0x17DA8, 10))
        self.assertEqual(e.leds, ["#00%02x00" % (255 * k // 100) for k in scale])

    def test_power_switch_cuts_the_battery_at_once(self):
        for vbus in (False, True):
            e = self.Manba(xcod=self.stock)
            e.boot()
            e.board.vbus = vbus
            e.run_ms(50)
            e.board.power_on = False
            e.run_ms(1)
            self.assertEqual(e.off, not vbus)              # on USB power the controller keeps running


@unittest.skipUnless(HAVE_UNICORN, "needs unicorn")
class RebuiltScreen(unittest.TestCase):
    def test_home_opens_the_menu_and_colors_reach_the_leds(self):
        from manba import Manba
        from screen import Screen
        e = Manba(slice_instr=10000)
        e.boot()
        scr = Screen(e)

        def run(ms):
            for _ in range(ms // 10):
                e.run_ms(10)
                scr.update()

        def tap(key):
            e.press(key)
            run(60)
            e.release()
            run(60)
        run(2000)
        self.assertEqual(scr.page, "home")
        e.press("home")
        run(3200)
        e.release()
        run(60)
        self.assertEqual(scr.page, "menu")
        self.assertEqual(e.screen_frames[-1][19] & 1, 1)        # the main chip has the menu open
        for k in ("down", "down", "start", "down", "start", "right", "right"):   # Display, LED Colors, orange
            tap(k)
        self.assertEqual(scr.page, "LED Colors")
        run(200)
        self.assertEqual(e.m.read(0x1136D, 3), bytes((255, 16, 0)))   # orange, as the firmware's table has it
        self.assertEqual(e.leds[4], "#ff1000")                      # LED 5 is at 100 %
        tap("home")
        self.assertEqual(scr.page, "home")
        self.assertEqual(e.screen_frames[-1][19] & 1, 0)

    def test_settings_pages_change_what_the_pc_gets(self):
        """Button, Joystick and Trigger send the firmware's own commands; a Config is the set of
        them, sent when it is picked."""
        from manba import Manba
        from screen import Screen
        e = Manba(slice_instr=10000)
        e.boot()
        scr = Screen(e)

        def run(ms):
            for _ in range(ms // 10):
                e.run_ms(10)
                scr.update()

        def tap(*keys):
            for key in keys:
                e.press(key)
                run(60)
                e.release()
                run(60)

        def menu():
            e.press("home")
            run(3200)
            e.release()
            run(60)
            self.assertEqual(scr.page, "menu")

        def pc(*buttons, **axes):
            e.press(*buttons)
            e.set_axes(**axes)
            run(150)
            x = e.xinput()
            e.release()
            e.set_axes(**{k: 0 for k in axes})
            run(60)
            return x
        def settings():
            menu()
            tap("down", "right", "start")
            self.assertEqual(scr.page, "Settings")

        def fires(button):                                               # held, it goes on and off
            e.press(button)
            run(60)
            seen = set()
            for _ in range(40):
                run(10)
                seen.add(button in e.xinput()["buttons"])
            e.release()
            run(60)
            return len(seen) == 2
        run(2000)
        e.usb_connect("xinput")
        settings()
        tap("start", "start")                                           # Button, A
        self.assertEqual(scr.page, "Button Mapping")
        tap("b", "start")                                               # A = B, Yes
        tap("down", "start")                                            # B: a stick flips Turbo Setting
        e.set_axes(ly=1)
        run(100)
        e.set_axes(ly=0)
        run(100)
        tap("start", "back")
        tap("down", "start", "right", "start", "down", "right", "right", "right", "right", "up", "back", "back")
        self.assertEqual(scr.cfg["sticks"][0]["inner"], 20)             # Joystick, Dead Zone, left 20%
        tap("down", "start", "start", "down", "right", "right", "right", "right", "up", "back", "back")
        self.assertEqual(scr.cfg["triggers"][0]["start"], 30)           # Trigger, Dead Zone, left 30%
        self.assertEqual(scr.page, "Settings")
        tap("home")
        self.assertEqual(pc("a")["buttons"], {"b"})
        self.assertEqual(pc(lx=0.1)["lx"], 0)
        self.assertGreater(pc(lx=1)["lx"], 30000)
        self.assertEqual(pc(lt=0.2)["lt"], 0)
        self.assertEqual(pc(lt=1)["lt"], 255)
        self.assertTrue(fires("b"))
        self.assertFalse(fires("y"))
        self.assertTrue([ev for ev in e.events if "button mapping: A sends B" in ev[2]])
        settings()
        tap("left", "down", "start")                                    # Config2: nothing changed there
        self.assertEqual((scr.config, scr.col), (1, 1))
        tap("home")
        self.assertEqual(pc("a")["buttons"], {"a"})
        self.assertFalse(fires("b"))
        self.assertGreater(pc(lx=0.1)["lx"], 2000)
        self.assertGreater(pc(lt=0.2)["lt"], 20)
        self.assertEqual(pc(lt=1)["lt"], 255)
        settings()
        tap("left", "up", "start", "x")                                 # Config1 again, then Reset
        self.assertEqual(scr.config, 0)
        tap("left", "up", "start")                                      # Switch asks first
        self.assertEqual(scr.page, "Switch mode")
        tap("start")
        self.assertEqual((scr.page, scr.config), ("home", 3))
        self.assertEqual(pc("a")["buttons"], {"a"})
        self.assertIsNone(e.crashed)
        self.assertFalse([ev for ev in e.events if ev[1] in ("crash", "stuck")])


@unittest.skipUnless(HAVE_UNICORN, "needs unicorn")
class ModdedFirmware(unittest.TestCase):
    """The modder's LED engine inside the real firmware gives what the preview shows, times the
    stock per-LED scaling table (0x17da8)."""

    def test_custom_animation_matches_the_preview(self):
        import core
        import manba_modder
        import mods
        from manba import Manba
        s = mods.stock_settings()
        frame = ["#ff0000", "#00ff00", "#0000ff", "#ffff00", "#ff00ff", "#00ffff", "#ffffff", "#800000",
                 "#008000", "#000080"]
        s["led_on_color"] = True
        s["anim_on_color"] = {"frames": [frame], "ms": 200, "fade": False, "menu_color": False,
                              "react": "button_a", "low": 64, "high": 255}
        y, _ = mods.apply(core.load_xcod(), s)
        e = Manba(xcod=y)
        e.boot()
        e.run_ms(300)
        e.send_screen(0x01, bytes([1, 255, 128, 0, 0, 0, 255]))
        scale = list(e.m.read(0x17DA8, 10))

        def expect(held):
            want = manba_modder.led_colors(s["anim_on_color"], e.now, "#ff8000",
                                           buttons=(1, 0, 0, 0) if held else (0, 0, 0, 0))
            out = []
            for c, k in zip(want, scale):
                out.append("#" + "".join("%02x" % (int(c[i:i + 2], 16) * k // 100) for i in (1, 3, 5)))
            return out
        e.run_ms(120)
        self.assertEqual(e.leds, expect(False))
        e.press("a")
        e.run_ms(60)
        self.assertEqual(e.leds, expect(True))

    def test_built_in_macros_play_and_come_back_after_a_restart(self):
        import core
        import mods
        from manba import Manba
        s = dict(mods.stock_settings(), macros={
            "m1": [{"hold": ["a"], "ms": 300}, {"hold": [], "ms": 100},
                   {"hold": ["b", "lt"], "left_stick": "up", "ms": 200}],
            "m3": [{"hold": ["x"], "ms": 100}, {"hold": [], "ms": 50}]})
        y, _ = mods.apply(core.load_xcod(), s)
        tables = [mods.MACRO_TABLES + k * mods.MACRO_TABLE_LEN for k in range(4)]

        def boot(flash=None):
            e = Manba(xcod=y)
            if flash is not None:        # a restart: the same flash, and settings that are "set up" (the
                e.flash.data[:] = flash  # emulator's own do not survive one, so the firmware would erase)
                e.m.watch(0x100131B6, lambda m: m.write(m.reg("sp"), bytes([0, 0, 0, 0, 0x6C, 0x5D, 0x3F, 0x3F])))
            e.boot()
            e.run_ms(300)
            e.usb_connect("xinput")
            e.run_ms(100)
            return e
        e = boot()
        for k, key in enumerate(mods.MACRO_KEYS):
            want = mods.macro_table(s["macros"][key]) if key in s["macros"] else b"\0"
            self.assertEqual(e.m.read(tables[k], len(want)), want, key)
        paddle = next(p for p in ("m1", "m2", "m3", "m4") if self.plays(e, p) and "a" in self.seen)
        idle = e.xinput()
        e.run_ms(900)
        e.press(paddle)
        last = ((), 0, False)
        rows, log = [(-1, last)], [(0.0, idle)]
        for t in range(800):
            if t == 30:
                e.release(paddle)
            e.run_ms(1)
            x = e.xinput()
            now = (tuple(sorted(x["buttons"])), x["lt"], x["ly"] - idle["ly"] > 20000)
            if now != last:
                rows.append((t, now))
                log.append((1 + t / 1000, x))
                last = now
        self.assertEqual(self.logged_as_macro(log), s["macros"]["m1"])     # played, logged, a macro again
        self.assertEqual([state for _, state in rows],
                         [((), 0, False), (("a",), 0, False), ((), 0, False), (("b",), 255, True), ((), 0, False)])
        starts = [t for t, _ in rows]
        for got, want in zip((starts[2] - starts[1], starts[3] - starts[2], starts[4] - starts[3]), (300, 100, 200)):
            self.assertTrue(want <= got <= want + 8, (got, want))        # each step about 5 ms longer
        self.assertIsNone(e.crashed)
        # recorded on the screen: M1 keeps its built-in macro, M2 (not built in) takes the recorded one
        for frame in ([0, 7, 0, 0, 0x88, 0x80, 0, 40, 0], [1, 7, 0, 0, 0x88, 0x40, 0, 40, 0]):
            e.send_screen(0x08, bytes(frame))
            e.run_ms(500)
        self.assertEqual(e.m.read(tables[0], 18), mods.macro_table(s["macros"]["m1"]))
        self.assertEqual(e.m.read(tables[1], 8).hex(), "0700008840002800")
        self.assertIsNone(e.crashed)
        again = boot(bytes(e.flash.data))
        self.assertEqual(again.m.read(tables[0], 18), mods.macro_table(s["macros"]["m1"]))
        self.assertEqual(again.m.read(tables[1], 8).hex(), "0700008840002800")
        self.assertEqual(again.m.read(tables[2], 13), mods.macro_table(s["macros"]["m3"]))
        self.assertIsNone(again.crashed)

    def test_a_recording_from_the_controller_plays_back_as_pressed(self):
        """The whole way, with the emulated controller as the one that is connected: the Record window's
        loop hears what is pressed, the macro goes through its text file onto M1 and into a build, and
        the paddle then plays what was pressed."""
        import core
        import mods
        import pad_logger
        from manba import Manba
        names = {"home": "Guide", "back": "Back", "start": "Start"}

        def heard(x):
            """An XInput report the way pad_logger reads one."""
            return {"b": [names.get(b, b.upper() if len(b) < 3 else b.capitalize()) for b in x["buttons"]],
                    "lt": x["lt"] / 255, "rt": x["rt"] / 255,
                    **{k: max(-1.0, x[k] / 32767) for k in ("lx", "ly", "rx", "ry")}}

        def timeline(e, ms, script=(), rec=None):
            """Run ``ms``: the script's (time, action) happen on the controller, every change of what the
            PC sees is a (time, state) row, and the recorder (if any) hears each ms like the window does."""
            idle, last, rows, todo = e.xinput(), None, [], list(script)
            for t in range(ms):
                while todo and todo[0][0] <= t:
                    todo.pop(0)[1](e)
                e.run_ms(1)
                x = e.xinput()
                now = (tuple(sorted(x["buttons"])), x["rt"] > 128, x["ly"] - idle["ly"] > 20000)
                if now != last:
                    rows.append((t, now))
                    last = now
                if rec is not None and not rec.feed(t / 1000, heard(x)):
                    break
            return rows

        def boot(xcod=None):
            e = Manba(xcod=xcod) if xcod is not None else Manba()
            e.boot()
            e.run_ms(300)
            e.usb_connect("xinput")
            e.run_ms(100)
            return e
        # pressed by hand on a stock controller: A 300 ms, a pause, B with RT and the left stick up
        script = [(200, lambda e: e.press("a")), (500, lambda e: e.release("a")),
                  (620, lambda e: (e.press("b"), e.set_axes(ly=1.0, rt=1.0))),
                  (880, lambda e: (e.release("b"), e.set_axes(ly=0.0, rt=0.0)))]
        rec = pad_logger.MacroRecorder(quiet=1.0)
        pressed = timeline(boot(), 4000, script, rec)
        self.assertTrue(rec.done and not rec.full)
        text = mods.macro_text(mods._check(mods.BY_KEY["macros"], {"m1": rec.steps})["m1"])
        steps = mods.macro_from_text(text)                       # as the tab reads its file
        held = [(st["hold"], st.get("left_stick")) for st in steps]
        self.assertEqual(held[:2], [(["a"], None), ([], None)], text)
        self.assertIn((["b", "rt"], "up"), held, text)     # the stick and trigger land a few ms after B
        # built onto M1 and played by its paddle
        y, _ = mods.apply(core.load_xcod(), dict(mods.stock_settings(), macros={"m1": steps}))
        e = boot(y)
        paddle = next(p for p in ("m1", "m2", "m3", "m4") if self.plays(e, p) and "a" in self.seen)
        e.run_ms(900)
        played = timeline(e, 1200, [(0, lambda e: e.press(paddle)), (30, lambda e: e.release(paddle))])
        idle = ((), False, False)
        played, pressed = ([row for row in rows if row[1] != idle or row is not rows[0]]
                           for rows in (played, pressed))      # from the first press on
        self.assertEqual([state for _, state in played], [state for _, state in pressed])
        gaps = lambda rows: [b[0] - a[0] for a, b in zip(rows, rows[1:])]
        for got, want in zip(gaps(played), gaps(pressed)):
            self.assertLessEqual(abs(got - want), 12, (gaps(played), gaps(pressed)))
        self.assertIsNone(e.crashed)

    def test_built_in_macros_survive_the_screens_own_list(self):
        """The controller's screen sends its own macro list at every start (seen on a controller:
        it replaced the built-in macros). A button with a built-in macro keeps playing it after
        the screen sends a macro for every button, an empty one for every button, and after a
        factory reset; a button without one plays what the screen sent."""
        import core
        import mods
        from manba import Manba
        screen = mods.macro_table(mods.macro_from_text("Y 100\nwait 50\nY 100\n"))

        def played(e, paddle):
            e.press(paddle)
            seen = set()
            for t in range(450):
                if t == 30:
                    e.release(paddle)
                e.run_ms(1)
                seen |= e.xinput()["buttons"]
            e.run_ms(150)
            return "".join(sorted(seen)) or "-"

        def run(built):
            macros = {k: mods.macro_from_text(v) for k, v in built.items()}
            y, _ = mods.apply(core.load_xcod(), dict(mods.stock_settings(), macros=macros))
            e = Manba(xcod=y)
            e.boot()
            e.run_ms(300)
            e.usb_connect("xinput")
            e.run_ms(300)
            out = [[played(e, p) for p in ("m1", "m2", "m3", "m4")]]
            for sent in (screen, bytes([2, 0, 0])):               # a macro for every button, then an empty one
                for k in range(4):
                    e.send_screen(0x08, bytes([k]) + sent)
                    e.run_ms(20)
                out.append([played(e, p) for p in ("m1", "m2", "m3", "m4")])
            e.send_screen(0xFF)
            e.run_ms(50)
            out.append([played(e, p) for p in ("m1", "m2", "m3", "m4")])
            self.assertIsNone(e.crashed)
            return out
        # the tool's M1 and M3 are the first and third table: the emulator's paddles m2 and m4 play them
        self.assertEqual(run({"m1": "A 100\nwait 50\nA 100\n", "m3": "X 100\nwait 50\nX 100\n"}),
                         [["-", "a", "-", "x"], ["y", "a", "y", "x"], ["-", "a", "-", "x"], ["-", "a", "-", "x"]])
        self.assertEqual(run({}), [["-"] * 4, ["y"] * 4, ["-"] * 4, ["-"] * 4])     # stock: the screen's list rules

    def test_macro_toggle_stops_a_macro_on_a_second_press(self):
        """"Macro toggle": a second press of the playing button stops its macro, a held button plays
        it once, and another back button stops it and plays its own, also while the first is still
        held. Stock ignores the second press, repeats while held and mixes two held buttons."""
        import core
        import mods
        from manba import Manba
        macros = {"m1": mods.macro_from_text("A 200\nwait 100\nB 200\nwait 100\nX 200\n"),
                  "m3": mods.macro_from_text("Y 200\nwait 100\nY 200\n"), "m2": mods.macro_from_text("RB 50\n")}

        def run(plan, **settings):
            """What the PC gets, as "buttons and ms" in turn. The tool's M1 and M3 are on the
            emulator's paddles m2 and m4."""
            s = dict(mods.stock_settings(), macros=macros, **settings)
            y, _ = mods.apply(core.load_xcod(), s)
            self.assertEqual(mods.read(y), s)
            e = Manba(xcod=y)
            e.boot()
            e.run_ms(300)
            e.usb_connect("xinput")
            e.run_ms(300)
            out, last, since = [], "", 0
            for t in range(max(plan) + 1500):
                if t in plan:
                    (e.press if plan[t][0] == "+" else e.release)(plan[t][1:])
                e.run_ms(1)
                now = "".join(sorted(e.xinput()["buttons"])) or "-"
                if now != last:
                    if last:
                        out.append(f"{last}{t - since}")
                    last, since = now, t
            self.assertIsNone(e.crashed)
            return " ".join(out)
        whole, other = "-20 a205 -105 b205 -105 x205", "y205 -105 y205"
        for plan, stock, toggle in (
                ({20: "+m2", 80: "-m2"}, whole, whole),                                           # press and let go
                ({20: "+m2", 80: "-m2", 400: "+m2", 460: "-m2"}, whole, "-20 a205 -105 b70"),       # again: it stops
                ({20: "+m2", 80: "-m2", 400: "+m2", 460: "-m2", 900: "+m2", 960: "-m2"},          # a third press
                 whole + " -55 a205 -105 b205 -105 x205", "-20 a205 -105 b70 -500 a205 -105 b205 -105 x205"),
                ({20: "+m2", 1000: "-m2"}, whole + " a205 -105 b205 -105 x205", whole),              # held: once
                ({20: "+m2", 80: "-m2", 400: "+m4", 460: "-m4"}, "-20 a205 -105 b70 " + other,     # the other button
                 "-20 a205 -105 b70 " + other),
                ({20: "+m2", 300: "+m4", 400: "-m2", 500: "-m4"}, "-20 a205 -75 ay100 " + other,   # while still held
                 "-20 a205 -75 " + other),
                ({20: "+m1", 500: "-m1"}, "-20 rb480", "-20 rb480")):                              # one step: held
            self.assertEqual(run(plan), stock, plan)
            self.assertEqual(run(plan, macro_toggle=True), toggle, plan)

    def test_macro_replay_speed_plays_every_step_longer(self):
        """"Macro replay speed": every step of a macro, the first one too, lasts 97/64 of its
        length plus the units picked; without it the steps last as written."""
        import core
        import mods
        from manba import Manba
        text = "A 200\nwait 100\nB 1000\nwait 50\nX + left stick up 25\nwait 500\nLT 5\n"
        steps = mods.macro_from_text(text)

        def lengths(paddle="m1", **settings):
            """The step lengths of the macro as the screen sent it (the emulator's paddles m1 and
            m3), or as built in (m2 and m4, the first and third table)."""
            s = dict(mods.stock_settings(), macros={"m1": steps, "m3": steps}, **settings)
            y, _ = mods.apply(core.load_xcod(), s)
            self.assertEqual(mods.read(y), s)
            e = Manba(xcod=y)
            e.boot()
            e.run_ms(300)
            e.usb_connect("xinput")
            for k in (1, 3):
                e.send_screen(0x08, bytes([k]) + mods.macro_table(steps))
                e.run_ms(20)
            e.run_ms(400)
            e.press(paddle)
            seen, last, since = [], None, 0
            for t in range(4500):
                if t == 30:
                    e.release(paddle)
                e.run_ms(1)
                x = e.xinput()
                now = (tuple(sorted(x["buttons"])), x["lt"] > 100, abs(x["ly"]) > 20000)
                if now != last:
                    if last is not None:
                        seen.append((last, t - since))
                    last, since = now, t
            self.assertIsNone(e.crashed)
            return seen
        stock, slow = lengths(), lengths(macro_stretch=5)
        self.assertEqual([ms for _, ms in stock], [205, 105, 1005, 55, 30, 505, 10])       # as written, + 5 ms
        self.assertEqual([held for held, _ in stock], [held for held, _ in slow])
        for (_, written), (_, played) in zip(stock, slow):
            units = (written - 5) // 5
            self.assertEqual(played, (units + (units >> 1) + (units >> 6) + 5 + 1) * 5)
        for paddle in ("m3", "m2", "m4"):             # the other recorded one, and both built-in ones: as written
            self.assertEqual(lengths(paddle, macro_stretch=5), slow if paddle == "m3" else stock, paddle)

    def test_every_input_of_a_macro_plays_on_its_paddle(self):
        """Four macros made as text, one per button, that together hold every button, every d-pad
        direction, both triggers and the eight directions of both sticks, alone and in chords: each
        paddle plays one of them, step by step as written."""
        import core
        import mods
        from manba import Manba
        dirs = list(mods.MACRO_DIRS)
        texts = {
            "m1": "".join(f"{mods.MACRO_WORDS[b]} 40\n" for b in mods.MACRO_BUTTONS),
            "m2": "".join(f"left stick {d} 40\n" for d in dirs) + "".join(f"right stick {d} 40\n" for d in dirs),
            "m3": "A + B + X + Y 40\nLB + RB + LT + RT 40\nLS + RS + dpad up + dpad left 40\n"
                  "dpad down + dpad right + left stick up-left + right stick down-right 40\n"
                  "A + LT + left stick down + right stick up 40\n"
                  "dpad up-right 40\ndpad down-left 40\ndpad up-left 40\ndpad down-right 40\n",
            "m4": "A 100\nwait 250\nB 500\n",
        }
        macros = {key: mods.macro_from_text(text) for key, text in texts.items()}
        y, _ = mods.apply(core.load_xcod(), dict(mods.stock_settings(), macros=macros))
        e = Manba(xcod=y)
        e.boot()
        e.run_ms(300)
        e.usb_connect("xinput")
        e.run_ms(100)
        idle = e.xinput()

        def stick(x, y):
            """One of the eight directions, or None: what a macro step holds for a stick."""
            far = 20000
            v = "up" if y > far else "down" if y < -far else ""
            h = "left" if x < -far else "right" if x > far else ""
            return "-".join(p for p in (v, h) if p) or None

        def seen():
            x = e.xinput()
            hold = sorted(x["buttons"] | ({"lt"} if x["lt"] > 128 else set()) | ({"rt"} if x["rt"] > 128 else set()))
            return (tuple(hold), stick(x["lx"] - idle["lx"], x["ly"] - idle["ly"]),
                    stick(x["rx"] - idle["rx"], x["ry"] - idle["ry"]))

        def want(steps):
            return [(tuple(sorted(st["hold"])), st.get("left_stick"), st.get("right_stick")) for st in steps]
        nothing = ((), None, None)
        played, levels = {}, set()
        for paddle in ("m1", "m2", "m3", "m4"):
            e.run_ms(300)
            e.press(paddle)
            rows, last = [], nothing
            for t in range(1400):
                if t == 30:
                    e.release(paddle)
                e.run_ms(1)
                now = seen()
                x = e.xinput()
                levels |= {x["lt"], x["rt"]}
                for sx, sy in ((x["lx"] - idle["lx"], x["ly"] - idle["ly"]), (x["rx"] - idle["rx"], x["ry"] - idle["ry"])):
                    self.assertTrue(abs(sx) + abs(sy) < 2000 or sx * sx + sy * sy > 32000 ** 2, (sx, sy))
                if now != last:
                    rows.append((t, now))
                    last = now
            states = [state for _, state in rows]
            while states and states[-1] == nothing:
                states.pop()
            key = next((k for k, steps in macros.items() if want(steps) == states), None)
            self.assertIsNotNone(key, (paddle, states))
            played[paddle] = key
            if key == "m4":                                     # and for as long as written
                gaps = [b[0] - a[0] for a, b in zip(rows, rows[1:])]
                for got, ms in zip(gaps, (100, 250, 500)):
                    self.assertTrue(ms <= got <= ms + 8, (gaps, paddle))
        self.assertEqual(sorted(played.values()), ["m1", "m2", "m3", "m4"], played)
        self.assertEqual(levels, {0, 255})                      # triggers: fully pressed or not at all
        self.assertIsNone(e.crashed)

    def logged_as_macro(self, log):
        """What the PC got, as pad_logger would log it, turned into a macro by its macro command."""
        import contextlib
        import io
        import json
        import tempfile
        import mods
        import pad_logger
        names = {"home": "Guide", "back": "Back", "start": "Start"}
        with tempfile.TemporaryDirectory() as d:
            take, out = Path(d) / "take.jsonl", Path(d) / "macro.txt"
            lines = [{"type": "header", "tool": "pad_logger", "version": 1}]
            for t, x in log:
                lines.append({"t": t, "b": [names.get(b, b.upper() if len(b) < 3 else b.capitalize()) for b in x["buttons"]],
                              "lt": x["lt"] / 255, "rt": x["rt"] / 255,
                              **{k: max(-1.0, x[k] / 32767) for k in ("lx", "ly", "rx", "ry")}})
            lines.append({"type": "end", "t": log[-1][0] + 3})
            take.write_text("".join(json.dumps(r) + chr(10) for r in lines), encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                pad_logger.main(["macro", str(take), "--out", str(out)])
            return mods.macro_from_text(out.read_text(encoding="utf-8"))

    def plays(self, e, paddle):
        """Press a paddle; self.seen gets every button the PC saw in the next 0.7 s."""
        self.seen = set()
        e.press(paddle)
        for t in range(700):
            if t == 30:
                e.release(paddle)
            e.run_ms(1)
            self.seen |= e.xinput()["buttons"]
        return bool(self.seen)

    def test_record_as_played_sends_what_a_macro_replays(self):
        """Record as played with pass-through: while the screen menu is open the PC gets sticks and
        triggers exactly as a macro plays them, fully tilted or pressed, or nothing, and every frame
        the screen is told says the same. With the menu closed nothing changes. Without
        pass-through the PC gets nothing, as in stock, and the screen is still told all or nothing."""
        import core
        import mods
        from manba import Manba

        def boot(**settings):
            y, _ = mods.apply(core.load_xcod(), dict(mods.stock_settings(), **settings))
            e = Manba(xcod=y)
            e.boot()
            e.run_ms(300)
            e.usb_connect("xinput")
            e.run_ms(300)
            return e

        # what a macro plays: each direction of the left stick, then the triggers
        text = "".join(f"left stick {d} 40\n" for d in mods.MACRO_DIRS) + "LT + RT 40\n"
        e = boot(macros={"m1": mods.macro_from_text(text)})
        idle = e.xinput()
        played, last = [], (idle["lx"], idle["ly"], 0, 0)
        for paddle in ("m1", "m2"):                              # the emulator's name of the paddle
            e.press(paddle)
            for t in range(500):
                if t == 30:
                    e.release(paddle)
                e.run_ms(1)
                x = e.xinput()
                now = (x["lx"], x["ly"], x["lt"], x["rt"])
                if now != last:
                    played.append(now)
                    last = now
            if played:
                break
        ways = {d: xy[:2] for d, xy in zip(mods.MACRO_DIRS, played)}
        self.assertEqual(len(played), 10, played)                # eight directions, the triggers, the end
        self.assertEqual(played[8][2:], (255, 255))
        self.assertEqual(sorted(set(ways.values())),
                         sorted({(x - 0x8000, 0x7FFF - y if y != 0x8000 else 0)       # centered reads as 0
                                 for n, (x, y) in enumerate(mods.SNAP_AXES) if n != 4}))

        def told(frame):
            """What a status frame tells the screen: each stick's direction, LT and RT."""
            def way(x, y):                                       # percent, y as 100 - y
                v = "up" if y > 75 else "down" if y < 25 else ""
                h = "left" if x < 25 else "right" if x > 75 else ""
                return "-".join(p for p in (v, h) if p) or None
            self.assertIn(frame[16], (0, 100), frame.hex())
            self.assertIn(frame[17], (0, 100), frame.hex())
            self.assertEqual(frame[13] & 3, (frame[16] == 100) | (frame[17] == 100) << 1, frame.hex())
            return way(frame[8], frame[9]), way(frame[10], frame[11]), frame[16] == 100, frame[17] == 100

        def sent(e):
            """The same from the XInput report; a stick must be centered or exactly as a macro plays it."""
            x = e.xinput()
            out = []
            for sx, sy in ((x["lx"], x["ly"]), (x["rx"], x["ry"])):
                if (sx, sy) == (0, 0):
                    out.append(None)
                else:
                    self.assertIn((sx, sy), ways.values(), x)
                    out.append(next(d for d, xy in ways.items() if xy == (sx, sy)))
            self.assertIn(x["lt"], (0, 255), x)
            self.assertIn(x["rt"], (0, 255), x)
            return out[0], out[1], x["lt"] == 255, x["rt"] == 255

        tilt = {"up": (0, 1), "up-left": (-1, 1), "left": (-1, 0), "down-left": (-1, -1), "down": (0, -1),
                "down-right": (1, -1), "right": (1, 0), "up-right": (1, 1)}
        cases = [(d, d2, lt, rt, 0.95) for d, d2, lt, rt in zip(
            mods.MACRO_DIRS, mods.MACRO_DIRS[3:] + mods.MACRO_DIRS[:3], (0.9, 0.2) * 4, (0.1, 0.1, 0.8, 0.8) * 2)]
        cases += [("up", "left", 0.4, 0.6, 0.15), ("down-right", "up", 0.0, 1.0, 0.2)]     # light tilts: nothing
        for passthrough in (True, False):
            e = boot(macro_exact=True, macro_passthrough=passthrough)
            e.set_axes(lt=0.4, lx=0.5)
            e.run_ms(60)
            raw = e.xinput()
            self.assertTrue(0 < raw["lt"] < 255 and 2000 < raw["lx"] < 30000, raw)        # menu closed: as it is
            e.send_screen(0x0D, b"\xaa")
            for left, right, lt, rt, far in cases:
                norm = lambda d: [v * far / (2 ** 0.5 if all(tilt[d]) else 1) for v in tilt[d]]
                (lx, ly), (rx, ry) = norm(left), norm(right)
                e.set_axes(lx=lx, ly=ly, rx=rx, ry=ry, lt=lt, rt=rt)
                e.run_ms(60)
                e.screen_frames.clear()
                e.run_ms(25)
                want = (left, right, lt > 0.5, rt > 0.5) if far > 0.5 else (None, None, lt > 0.5, rt > 0.5)
                frames = [f for f in e.screen_frames if len(f) >= 21 and f[:2] == b"\x55\xaa"]
                self.assertTrue(frames)
                for f in frames:
                    self.assertEqual(told(f), want, (f.hex(), passthrough))
                if passthrough:
                    self.assertEqual(sent(e), want)
                else:
                    x = e.xinput()
                    self.assertEqual((x["lx"], x["ly"], x["rx"], x["ry"], x["lt"], x["rt"]), (0,) * 6)
            e.send_screen(0x0D, b"\x00")
            e.set_axes(lx=0.5, ly=0, rx=0, ry=0, lt=0.4, rt=0)
            e.run_ms(60)
            raw = e.xinput()
            self.assertTrue(0 < raw["lt"] < 255 and 2000 < raw["lx"] < 30000, raw)        # closed again
            self.assertIsNone(e.crashed)

    def test_random_builds_run_and_match_the_model(self):
        """Whole random builds (every mod at once) boot, run every light mode with random inputs
        without a crash, and each LED frame of a custom light mode is what the engine's model gives."""
        import random
        import core
        import mods
        from manba import Manba
        sys.path.insert(0, str(ROOT / "tests"))
        import test_firmware
        slots = {(1, True): "led_on_multi", (1, False): "led_on_color",
                 (2, True): "led_breathe_multi", (2, False): "led_breathe_color"}
        stock = core.load_xcod()
        checked = 0
        for seed in (8, 9, 100, 201):
            r = random.Random(seed)
            s = test_firmware.random_settings(r)
            y, _ = mods.apply(stock, s)
            eff = mods._effective(s)
            e = Manba(xcod=y)
            e.boot()
            e.run_ms(200)
            e.usb_connect("xinput")
            rec = []
            e.recording = rec
            for mode, rgb in ((1, (0, 0, 0)), (1, (255, 16, 0)), (2, (0, 0, 0)), (2, (0, 1, 255))):
                e.send_screen(0x01, bytes([mode, *rgb, 0, 0, r.choice([255, 128, 13])]))
                e.run_ms(15)
                for _ in range(3):
                    e.release()
                    e.press(*r.sample(Manba.BUTTONS[:20], r.randint(0, 3)))
                    e.set_axes(lx=r.uniform(-1, 1), ly=r.uniform(-1, 1), rx=r.uniform(-1, 1),
                               ry=r.uniform(-1, 1), lt=r.random(), rt=r.random())
                    e.send_screen(0x0C, bytes([r.choice([0, 3, 50, 100, 255])]))
                    e.board.vbus = r.random() < 0.5
                    e.run_ms(60)
            self.assertIsNone(e.crashed, seed)
            self.assertFalse([ev for ev in e.events if ev[1] in ("crash", "stuck")], seed)
            scale = list(e.m.read(0x17DA8, 10))
            for f in rec:
                slot = slots.get((f["mode"], f["color"] == b"\0\0\0"))
                if slot is None or not eff[slot]:
                    continue
                raw = mods.engine_frame(eff[mods.ANIM_OF[slot]], f["t"], f["report"], f["color"], f["brightness"],
                                        f["battery"], f["flags"], s["menu_colors"],
                                        mods.macro_progress(*f["macro"]), mods.paddle_bits(f["m_raw"]), f["charge"])
                want = ["#%02x%02x%02x" % tuple(raw[3 * i + j] * scale[i] // 100 for j in (1, 0, 2))
                        for i in range(10)]
                self.assertEqual(f["leds"], want, (seed, slot, f["t"]))
                checked += 1
        self.assertGreater(checked, 100)


@unittest.skipUnless(HAVE_UNICORN, "needs unicorn")
class View3D(unittest.TestCase):
    def test_a_frame_carries_the_screen_only_when_the_page_lacks_it(self):
        """The 3D view asks for a frame about 60 times a second: the LEDs come every time, the screen
        picture only when it changed since the one the page says it has."""
        import json
        import threading
        import urllib.request
        import webview
        sim = webview.Sim()
        sim.running = False                    # the test makes the passes itself
        sim.thread.join(timeout=10)
        httpd = webview.serve(sim, None, 0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_address[1]}/frame"

        def get(query=""):
            return json.loads(urllib.request.urlopen(url + query, timeout=5).read())

        def snapshot():
            sim.screen_at = 0                  # the screen is due
            sim.snapshot()
        try:
            snapshot()
            first = get()
            self.assertTrue(first["screen"].startswith("data:image/jpeg;base64,"))
            self.assertEqual(first["leds"], sim.e.leds)
            have = first["screen_id"]
            snapshot()                         # nothing moved: the same picture, the same number
            again = get(f"?screen={have}")
            self.assertEqual(again["screen_id"], have)
            self.assertNotIn("screen", again)
            self.assertEqual(again["id"], first["id"] + 1)
            self.assertIn("screen", get(f"?screen={have - 1}"))      # a page with an older picture gets it
            sim.scr.page = "menu"
            snapshot()
            changed = get(f"?screen={have}")
            self.assertEqual(changed["screen_id"], have + 1)
            self.assertIn("screen", changed)
            self.assertEqual(changed["page"], "menu")
            for low, slice_instr in ((True, webview.SLICE // 4), (False, webview.SLICE)):   # the Low CPU switch
                sim.inputs = {"params": {"low_cpu": low}}
                sim.apply()
                self.assertEqual(sim.e.slice, slice_instr)
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
