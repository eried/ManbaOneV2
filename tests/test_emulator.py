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
            for low, slice_instr in ((True, webview.SLICE // 2), (False, webview.SLICE)):   # the Low CPU switch
                sim.inputs = {"params": {"low_cpu": low}}
                sim.apply()
                self.assertEqual(sim.e.slice, slice_instr)
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
