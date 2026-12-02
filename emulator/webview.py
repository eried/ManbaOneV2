"""The emulated controller in 3D, in the browser: the real firmware runs here, the page shows the model
with the live screen, the LEDs and the buttons being pressed, and takes input from a pad (any
browser gamepad), the keyboard or its panel.

    python emulator/webview.py [updater.exe] [--model controller.glb] [--port 8765] [--no-browser]

Everything stays on this computer: the page talks to http://127.0.0.1 only. The model is looked
for at --model, emulator/web/model.glb, or manba_model.glb next to the emulator .exe.
"""

import argparse
import base64
import http.server
import io
import json
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tools")]
FROZEN = getattr(sys, "frozen", False)
WEB = (Path(sys._MEIPASS) / "web") if FROZEN else HERE / "web"

from manba import Manba  # noqa: E402
from screen import Screen  # noqa: E402

TYPES = {".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".glb": "model/gltf-binary",
         ".png": "image/png", ".css": "text/css", ".ico": "image/x-icon"}


class Sim:
    """The emulator running at real-time pace in its own thread, with the inputs the page sends."""

    def __init__(self, updater=None):
        self.lock = threading.Lock()
        self.inputs = {"buttons": [], "axes": {}, "params": {}}
        self.frame = {}
        self.frame_id = 0
        self.seen = None             # when the page last asked for a frame
        self.bye = None              # when the page said it was closing (it may be a reload)
        self.error = None            # the last error in the emulation thread, shown on the page
        self.speed = 1.0
        self.edit_points = False     # --edit-points: the page shows the points editor
        self.running = True
        self.start(updater)
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def start(self, updater=None, xcod=None):
        """Boot a new emulator; only once it has booted does it replace the running one (an error
        leaves the running one as it was)."""
        e = Manba(updater, slice_instr=10000, xcod=xcod)
        e.boot()
        scr = Screen(e)
        usbv = e.usb_view()
        with self.lock:
            self.updater, self.e, self.scr, self.usb, self.error, self.usbv = updater, e, scr, None, None, usbv

    def apply(self):
        try:
            self._apply()
        except (TypeError, ValueError, KeyError, AttributeError) as error:   # a malformed input from the page
            self.error = f"input ignored: {error}"

    def _apply(self):
        e, inp = self.e, self.inputs
        e.release()
        names = [b for b in inp.get("buttons", []) if b in Manba.BUTTONS]
        if names:
            e.press(*names)
        axes = {k: max(-1.0, min(1.0, float(v))) for k, v in inp.get("axes", {}).items() if k in e.board.analog}
        if axes:
            e.set_axes(**axes)
        p = inp.get("params", {})
        if "accel" in p or "gyro" in p:
            e.set_motion(accel=p.get("accel"), gyro=p.get("gyro"))
        if "battery" in p:
            self.scr.battery = int(p["battery"])
        if "vbus" in p:
            e.board.vbus = bool(p["vbus"])
        if "power" in p:
            e.board.power_on = bool(p["power"])
        usb = p.get("usb") or None
        if usb != self.usb:
            if usb:
                e.usb_connect(usb)
            else:
                e.m.w8(0x1101B, 0)
            self.usb = usb

    def loop(self):
        last_shot = 0
        last = time.perf_counter()
        while self.running:
            t0 = time.perf_counter()
            with self.lock:
                try:                          # the thread must outlive any error, or the page freezes
                    self.apply()
                    for _ in range(2):
                        self.e.run_ms(10)
                        self.scr.update()
                    if time.perf_counter() - last_shot > 0.033:
                        self.snapshot()
                        last_shot = time.perf_counter()
                except Exception:  # noqa: BLE001
                    self.error = traceback.format_exc().strip().splitlines()[-1]
                    traceback.print_exc()
                    time.sleep(0.5)
            time.sleep(max(0.0, 0.02 - (time.perf_counter() - t0)))     # no faster than real time
            now = time.perf_counter()
            self.speed = 0.9 * self.speed + 0.1 * (0.02 / max(now - last, 1e-3))   # 1.0 = real time
            last = now

    def snapshot(self):
        e = self.e
        buf = io.BytesIO()
        self.scr.render().save(buf, "JPEG", quality=88)
        f = e.screen_frames[-1] if e.screen_frames else bytes(21)
        x = e.xinput() if self.usb else None
        self.frame_id += 1
        self.frame = {"id": self.frame_id, "t": e.now, "leds": e.leds, "page": self.scr.page,
                      "speed": round(self.speed, 2), "screen": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode(),
                      "status": {"battery": f[2], "charging": f[3] in (2, 4), "menu_open": bool(f[19] & 1)},
                      "pc": dict(x, buttons=sorted(x["buttons"])) if x else None,
                      "updater": Path(self.updater).name if self.updater else "stock V2.21",
                      "crashed": e.crashed, "off": e.off, "error": self.error, "edit_points": self.edit_points,
                      "usb_view": self.usbv}


def model_path(arg):
    for p in ([Path(arg)] if arg else []) + [WEB / "model.glb", Path(sys.executable).parent / "manba_model.glb",
                                             HERE.parent / "manba_model.glb"]:
        if p.is_file():
            return p
    return None


def serve(sim, model, port):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def ours(self):
            """Only this page: the Host must be this server (no DNS rebinding), and a request from
            another site's page is refused (browsers send its Origin with a cross-site POST)."""
            port = self.server.server_address[1]
            mine = {f"127.0.0.1:{port}", f"localhost:{port}"}
            if self.headers.get("Host") not in mine:
                return False
            origin = self.headers.get("Origin")
            return origin is None or origin.split("://", 1)[-1] in mine

        def send(self, body, ctype="application/json", code=200):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.ours():
                return self.send(b"forbidden", "text/plain", 403)
            path = self.path.split("?")[0]
            if path == "/frame":
                sim.seen, sim.bye = time.time(), None
                return self.send(json.dumps(sim.frame).encode())
            if path == "/events":                     # the event log after ?since=N
                try:
                    since = int(self.path.split("since=")[1]) if "since=" in self.path else 0
                except ValueError:
                    since = 0
                with sim.lock:
                    ev = [{"t": t, "kind": k, "text": x, "n": n} for t, k, x, n in sim.e.events if n > since]
                return self.send(json.dumps(ev).encode())
            if path == "/model.glb":
                if model is None:
                    return self.send(b"no model", "text/plain", 404)
                return self.send(model.read_bytes(), TYPES[".glb"])
            f = (WEB / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
            if WEB.resolve() not in f.parents and f != WEB.resolve() or not f.is_file():
                return self.send(b"not found", "text/plain", 404)
            self.send(f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))

        def do_POST(self):
            if not self.ours():
                return self.send(b"forbidden", "text/plain", 403)
            n = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(n)
            path = self.path.split("?")[0]
            if path == "/input":
                try:
                    inp = json.loads(body)
                except ValueError:
                    inp = None
                if not isinstance(inp, dict):
                    return self.send(json.dumps({"error": "not an input object"}).encode(), code=400)
                sim.inputs = inp
                return self.send(b"{}")
            if path == "/restart":
                try:
                    sim.start(sim.updater)
                except Exception as error:  # noqa: BLE001 - the running emulator stays
                    return self.send(json.dumps({"error": str(error)}).encode(), code=400)
                return self.send(b"{}")
            if path == "/bye":                        # the page is closing or reloading
                sim.bye = time.time()
                return self.send(b"{}")
            if path == "/load":                       # an updater .exe uploaded from the page
                import tempfile
                name = urllib.parse.unquote(self.headers.get("X-Name", "updater.exe"))
                tmp = Path(tempfile.gettempdir()) / ("manba_emulator_" + Path(name).name)
                tmp.write_bytes(body)
                try:
                    sim.start(str(tmp))
                except Exception as error:  # not an updater
                    return self.send(json.dumps({"error": str(error)}).encode(), code=400)
                return self.send(b"{}")
            if path == "/quit":
                self.send(b"{}")
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if path == "/rig":                        # the points editor saves moved points
                if not sim.edit_points:
                    return self.send(b"start with --edit-points", "text/plain", 403)
                (WEB / "rig.json").write_text(json.dumps(json.loads(body), indent=1), encoding="utf-8")
                return self.send(b"{}")
            self.send(b"not found", "text/plain", 404)

    class Server(http.server.ThreadingHTTPServer):
        allow_reuse_address = False           # Windows would let a second emulator share the port
    for p in range(port, port + 20):          # the next free port if this one is taken
        try:
            return Server(("127.0.0.1", p), Handler)
        except OSError:
            continue
    raise OSError(f"no free port from {port}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("updater", nargs="?")
    ap.add_argument("--model")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--edit-points", action="store_true", help="show the editor that moves the points on the model")
    a = ap.parse_args(argv)
    sim = Sim(a.updater)
    sim.edit_points = a.edit_points
    model = model_path(a.model)
    httpd = serve(sim, model, a.port)
    url = f"http://127.0.0.1:{httpd.server_address[1]}/"
    print(f"Manba One V2 emulator: {url}" + ("" if model else "  (no 3D model found: flat view)"), flush=True)
    if not a.no_browser:
        webbrowser.open(url)

    def watchdog():                           # the page was closed: stop (there may be no console)
        while True:
            time.sleep(2)
            now = time.time()
            # closed: the page said bye and no frame came since (a reload asks again within a second);
            # or nothing for a long time (a hidden tab's timers can slow to one a minute)
            if sim.bye is not None and now - sim.bye > 5 or sim.seen is not None and now - sim.seen > 180:
                httpd.shutdown()
                return
    threading.Thread(target=watchdog, daemon=True).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    # let the emulation thread finish its slice: Python exiting while it is inside Unicorn's native
    # code could end the process with a native error instead of exit code 0
    sim.running = False
    sim.thread.join(timeout=5)


if __name__ == "__main__":
    main()
