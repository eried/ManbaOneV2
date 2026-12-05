// The emulated controller in 3D. The firmware runs in webview.py; this page shows the model with the
// live screen (under a glass layer), the 10 LEDs and the buttons being pressed, and sends input.
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

const $ = (id) => document.getElementById(id);
const view = $("view");
const rig = await (await fetch("rig.json")).json();

// ------------------------------------------------------------------ scene
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(2, window.devicePixelRatio));
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.05;
view.appendChild(renderer.domElement);
const scene = new THREE.Scene();
scene.background = new THREE.Color(0x15181d);
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(renderer), 0.04).texture;
const camera = new THREE.PerspectiveCamera(35, 1, 0.01, 50);
camera.position.set(0, 1.25, 1.45);
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.set(0, 0.12, 0.02);
controls.enableDamping = true;
controls.minDistance = 0.45;
controls.maxDistance = 4;

window.view3d = { camera, controls, scene };     // for scripted views and screenshots

// The view is only drawn again when something in it changed (the camera, an LED, the screen, a ring),
// so a still controller costs no GPU time. Whatever changes the scene calls redraw().
let dirty = true;
const redraw = () => { dirty = true; };
controls.addEventListener("change", redraw);

// The start view: the whole model across the view with a margin, from above the player's side
// (rig.view, when the rig has one, overrides it). Zooming in stops where the model fills the width.
const ELEVATION = THREE.MathUtils.degToRad(64);
let modelBox = null;
function fitDistance(width, height, margin) {
  const v = THREE.MathUtils.degToRad(camera.fov / 2), hz = Math.atan(Math.tan(v) * camera.aspect);
  return Math.max((width / 2) * margin / Math.tan(hz), (height / 2) * margin / Math.tan(v));
}
function frame(reset) {
  if (!modelBox) return;
  const size = modelBox.getSize(new THREE.Vector3()), center = modelBox.getCenter(new THREE.Vector3());
  const seenH = size.z * Math.sin(ELEVATION) + size.y * Math.cos(ELEVATION);       // its height as seen from there
  controls.minDistance = fitDistance(size.x, seenH, 1.0) + size.y / 2;
  controls.maxDistance = controls.minDistance * 4;
  if (!reset) return;
  if (rig.view) {
    camera.position.set(...rig.view.position);
    controls.target.set(...rig.view.target);
  } else {
    const dist = fitDistance(size.x, seenH, 1.18) + size.y / 2;
    controls.target.copy(center);
    camera.position.copy(center).add(new THREE.Vector3(0, Math.sin(ELEVATION), Math.cos(ELEVATION)).multiplyScalar(dist));
  }
  controls.update();
  redraw();
}
function resize() {
  const w = view.clientWidth, h = view.clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  frame(false);
  redraw();
}
window.addEventListener("resize", resize);
resize();

// ------------------------------------------------------------------ the model
let model = null;
new GLTFLoader().load("model.glb", (g) => {
  model = g.scene;
  model.traverse((o) => {
    if (o.isMesh) o.material.envMapIntensity = 0.9;
  });
  scene.add(model);
  modelBox = new THREE.Box3().setFromObject(model);
  frame(true);
  redraw();
}, undefined, () => {
  // no model: show the screen flat
  $("flat").style.display = "flex";
  $("view").style.display = "none";
  $("hint").textContent = "No 3D model found: showing the screen only. Put manba_model.glb next to the emulator for the 3D view.";
});

const V = (a) => new THREE.Vector3(a[0], a[1], a[2]);

// ------------------------------------------------------------------ the screen and its glass
const corners = rig.screen.corners.map(V);
const normal = V(rig.screen.normal).normalize();
const screenTex = new THREE.Texture();
screenTex.colorSpace = THREE.SRGBColorSpace;
function quad(lift) {
  const g = new THREE.BufferGeometry();
  const p = corners.map((c) => c.clone().addScaledVector(normal, lift));
  g.setAttribute("position", new THREE.Float32BufferAttribute(p.flatMap((v) => [v.x, v.y, v.z]), 3));
  g.setAttribute("uv", new THREE.Float32BufferAttribute([0, 1, 1, 1, 1, 0, 0, 0], 2));
  g.setIndex([0, 3, 1, 1, 3, 2]);
  g.computeVertexNormals();
  return g;
}
const screenMesh = new THREE.Mesh(quad(0), new THREE.MeshBasicMaterial({ map: screenTex, toneMapped: false, side: THREE.DoubleSide }));
scene.add(screenMesh);
const glass = new THREE.Mesh(quad(0.004), new THREE.MeshPhysicalMaterial({
  color: 0xffffff, metalness: 0, roughness: 0.04, clearcoat: 1, clearcoatRoughness: 0.02,
  transparent: true, opacity: 0.16, envMapIntensity: 2.2, depthWrite: false, side: THREE.DoubleSide }));
scene.add(glass);
const screenImg = new Image();
screenImg.onload = () => { screenTex.image = screenImg; screenTex.needsUpdate = true; $("flatimg").src = screenImg.src; redraw(); };

// ------------------------------------------------------------------ glows: LEDs and pressed buttons
function spriteTexture(draw) {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  draw(c.getContext("2d"));
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
const glowTex = spriteTexture((x) => {
  const g = x.createRadialGradient(64, 64, 0, 64, 64, 64);
  g.addColorStop(0, "rgba(255,255,255,1)"); g.addColorStop(0.25, "rgba(255,255,255,.55)"); g.addColorStop(1, "rgba(255,255,255,0)");
  x.fillStyle = g; x.fillRect(0, 0, 128, 128);
});
const ringTex = spriteTexture((x) => {
  x.strokeStyle = "rgba(255,255,255,1)"; x.lineWidth = 14; x.beginPath(); x.arc(64, 64, 46, 0, Math.PI * 2); x.stroke();
  const g = x.createRadialGradient(64, 64, 20, 64, 64, 64);
  g.addColorStop(0, "rgba(255,255,255,.35)"); g.addColorStop(1, "rgba(255,255,255,0)");
  x.fillStyle = g; x.fillRect(0, 0, 128, 128);
});
const center = new THREE.Vector3(0, 0.1, 0.05);
// An LED is a soft glow lying on the light bar, facing out of it; "LED halos" adds a halo that faces
// the camera, as a bright LED looks to the eye.
const additive = (map) => ({ map, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, toneMapped: false });
const grip = (i) => (i < 5 ? [0, 1, 2, 3, 4] : [5, 6, 7, 8, 9]);
function tangentAt(i) {                            // along the light bar, from the LED before to the one after
  const g = grip(i), k = g.indexOf(i);
  const a = V(rig.leds[g[Math.max(0, k - 1)]]), b = V(rig.leds[g[Math.min(4, k + 1)]]);
  return b.sub(a).normalize();
}
let halosOn = false;
try { halosOn = localStorage.getItem("ledHalos") === "1"; } catch (e) { /* no storage */ }
function makeLed(i) {
  const glow = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ ...additive(glowTex), side: THREE.DoubleSide }));
  glow.scale.set(0.1, 0.1, 1);
  const halo = new THREE.Sprite(new THREE.SpriteMaterial(additive(glowTex)));
  halo.scale.setScalar(0.11);
  halo.visible = halosOn;
  scene.add(glow, halo);
  return {
    glow, halo,
    move(pos, out) {
      const t = tangentAt(i), up = out.clone().cross(t).normalize();
      glow.position.copy(pos).addScaledVector(out, 0.006);
      glow.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(t, up, out));
      halo.position.copy(pos).addScaledVector(out, 0.01);
    },
    show(hue, seen) {
      for (const o of [glow, halo]) {
        o.material.color.copy(hue);
        o.material.opacity = Math.min(1, seen * 1.2);
      }
    },
  };
}
const leds = rig.leds.map((p, i) => {
  const led = makeLed(i);
  const pos = V(p);
  led.move(pos, pos.clone().sub(center).setY(0).normalize());
  return led;
});
$("halos").checked = halosOn;
$("halos").addEventListener("change", () => {
  halosOn = $("halos").checked;
  for (const led of leds) led.halo.visible = halosOn;
  redraw();
  try { localStorage.setItem("ledHalos", halosOn ? "1" : "0"); } catch (e) { /* no storage */ }
});
try { $("lowcpu").checked = localStorage.getItem("lowCpu") === "1"; } catch (e) { /* no storage */ }
$("lowcpu").addEventListener("change", () => {
  try { localStorage.setItem("lowCpu", $("lowcpu").checked ? "1" : "0"); } catch (e) { /* no storage */ }
});
const rings = {};
for (const [name, a] of Object.entries(rig.anchors)) {
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: ringTex, color: 0xe8b830, blending: THREE.AdditiveBlending,
                                                         depthWrite: false, transparent: true, toneMapped: false }));
  s.position.copy(V(a.p)).addScaledVector(V(a.n), 0.012);
  s.scale.setScalar(0.07);
  s.visible = false;
  scene.add(s);
  rings[name] = s;
}

// ------------------------------------------------------------------ inputs
const KEYS = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", z: "a", x: "b", c: "x", v: "y",
  q: "lb", e: "rb", Backspace: "back", Enter: "start", h: "home", f: "capture", "1": "m1", "2": "m2", "3": "m3", "4": "m4" };
const KEY_HELP = [["Arrows", "D-pad"], ["Z X C V", "A B X Y"], ["Q E", "LB RB"], ["T G", "LT RT"], ["I J K L", "Left stick"],
  ["Backspace", "- (Back)"], ["Enter", "+ (Start)"], ["H", "Home (hold 3 s: menu)"], ["F", "Capture"], ["1 2 3 4", "M1 M2 M3 M4"], ["`", "Console"]];
$("keys").innerHTML = KEY_HELP.map(([k, v]) => `<tr><td><kbd>${k}</kbd></td><td>${v}</td></tr>`).join("");
const held = new Set();
const heldBy = new Map();           // physical key -> the name it went down as (Shift can change ev.key before keyup)
const keyName = (ev) => (ev.key.length === 1 ? ev.key.toLowerCase() : ev.key);
window.addEventListener("keydown", (ev) => {
  if (ev.target.tagName === "INPUT" || ev.target.tagName === "SELECT") return;
  if (!heldBy.has(ev.code)) heldBy.set(ev.code, keyName(ev));
  held.add(heldBy.get(ev.code));
  if (ev.key === "Backspace" || ev.key.startsWith("Arrow")) ev.preventDefault();
});
window.addEventListener("keyup", (ev) => {
  held.delete(heldBy.has(ev.code) ? heldBy.get(ev.code) : keyName(ev));
  heldBy.delete(ev.code);
});
window.addEventListener("blur", () => { held.clear(); heldBy.clear(); });

const AXES = [["lx", "Left X", -1, 1], ["ly", "Left Y", -1, 1], ["rx", "Right X", -1, 1], ["ry", "Right Y", -1, 1], ["lt", "LT", 0, 1], ["rt", "RT", 0, 1]];
const axisVal = {};
$("axes").innerHTML = AXES.map(([k, label, lo, hi]) =>
  `<div class="row"><span>${label}</span><input type="range" id="ax_${k}" min="${lo}" max="${hi}" step="0.01" value="0"><span id="ax_${k}v">0</span></div>`).join("");
for (const [k] of AXES) {
  axisVal[k] = 0;
  $("ax_" + k).addEventListener("input", (ev) => { axisVal[k] = +ev.target.value; $("ax_" + k + "v").textContent = (+ev.target.value).toFixed(2); });
  $("ax_" + k).addEventListener("dblclick", (ev) => { ev.target.value = 0; axisVal[k] = 0; $("ax_" + k + "v").textContent = "0"; });
}
const BTN = ["a", "b", "x", "y", "lb", "rb", "back", "start", "ls", "rs", "home", "capture", "up", "down", "left", "right", "m1", "m2", "m3", "m4"];
const latched = new Set();          // with "Latch buttons": a click keeps a button pressed
const mouseHeld = new Set();        // otherwise: pressed while the mouse button is down on it
$("btns").innerHTML = BTN.map((b) => `<button data-b="${b}">${b.toUpperCase()}</button>`).join("");
const showOn = (el) => el.classList.toggle("on", latched.has(el.dataset.b) || mouseHeld.has(el.dataset.b));
$("btns").addEventListener("pointerdown", (ev) => {
  const b = ev.target.dataset.b;
  if (!b) return;
  if ($("latch").checked) latched.has(b) ? latched.delete(b) : latched.add(b);
  else { mouseHeld.add(b); ev.target.setPointerCapture(ev.pointerId); }
  showOn(ev.target);
});
for (const type of ["pointerup", "pointercancel"]) {
  $("btns").addEventListener(type, (ev) => {
    const b = ev.target.dataset.b;
    if (!b || !mouseHeld.delete(b)) return;
    showOn(ev.target);
  });
}
$("latch").addEventListener("change", () => {       // switching it off lets go of latched buttons
  if (!$("latch").checked) latched.clear();
  for (const el of $("btns").children) showOn(el);
});
const MOTION = [["tiltx", "Tilt left/right", -90, 90], ["tilty", "Tilt fwd/back", -90, 90], ["gx", "Turn X °/s", -500, 500], ["gy", "Turn Y °/s", -500, 500], ["gz", "Turn Z °/s", -500, 500]];
const motion = {};
$("motion").innerHTML = MOTION.map(([k, label, lo, hi]) =>
  `<div class="row"><span>${label}</span><input type="range" id="mo_${k}" min="${lo}" max="${hi}" step="1" value="0"><span id="mo_${k}v">0</span></div>`).join("");
for (const [k] of MOTION) {
  motion[k] = 0;
  $("mo_" + k).addEventListener("input", (ev) => { motion[k] = +ev.target.value; $("mo_" + k + "v").textContent = ev.target.value; });
}
$("battery").addEventListener("input", (ev) => $("batteryv").textContent = ev.target.value + "%");

// gamepads (standard mapping): it takes over an axis while it is moved
const PAD_BTN = { 0: "a", 1: "b", 2: "x", 3: "y", 4: "lb", 5: "rb", 8: "back", 9: "start", 10: "ls", 11: "rs", 12: "up", 13: "down", 14: "left", 15: "right", 16: "home" };
function padState() {
  for (const p of navigator.getGamepads ? navigator.getGamepads() : []) {
    if (!p) continue;
    const b = new Set();
    for (const [i, n] of Object.entries(PAD_BTN)) if (p.buttons[i] && p.buttons[i].pressed) b.add(n);
    const dz = (v) => (Math.abs(v) < 0.08 ? 0 : v);
    return { name: p.id, buttons: b, axes: { lx: dz(p.axes[0] || 0), ly: -dz(p.axes[1] || 0), rx: dz(p.axes[2] || 0), ry: -dz(p.axes[3] || 0),
      lt: p.buttons[6] ? p.buttons[6].value : 0, rt: p.buttons[7] ? p.buttons[7].value : 0 } };
  }
  return null;
}

function inputs() {
  const pressed = new Set([...latched, ...mouseHeld]);
  for (const k of held) if (KEYS[k]) pressed.add(KEYS[k]);
  const ax = { ...axisVal };
  const kb = (a, b) => (held.has(a) ? 1 : 0) - (held.has(b) ? 1 : 0);
  if (kb("l", "j") || kb("i", "k")) { ax.lx = kb("l", "j"); ax.ly = kb("i", "k"); }
  if (held.has("t")) ax.lt = 1;
  if (held.has("g")) ax.rt = 1;
  const pad = padState();
  if (pad) {
    pad.buttons.forEach((b) => pressed.add(b));
    for (const [k, v] of Object.entries(pad.axes)) if (Math.abs(v) > 0.02) ax[k] = v;
  }
  const rad = (d) => (d * Math.PI) / 180;
  const ax_ = Math.sin(rad(motion.tiltx)), ay_ = Math.sin(rad(motion.tilty));
  const params = { battery: +$("battery").value, vbus: $("vbus").checked, power: $("power").checked,
    usb: $("usb").checked ? "xinput" : null, low_cpu: $("lowcpu").checked,
    accel: [ax_, ay_, Math.sqrt(Math.max(0, 1 - ax_ * ax_ - ay_ * ay_))], gyro: [motion.gx, motion.gy, motion.gz] };
  return { buttons: [...pressed], axes: ax, params, pad: pad ? pad.name : null };
}

let lastInput = "", ringsShown = "";
setInterval(() => {
  const inp = inputs();
  for (const [n, s] of Object.entries(rings)) s.visible = inp.buttons.includes(n) || (n === "dpad" && ["up", "down", "left", "right"].some((d) => inp.buttons.includes(d)));
  if (inp.axes.lt > 0.05 && rings.lt) rings.lt.visible = true;
  if (inp.axes.rt > 0.05 && rings.rt) rings.rt.visible = true;
  if ((Math.abs(inp.axes.lx) > 0.2 || Math.abs(inp.axes.ly) > 0.2) && rings.ls) rings.ls.visible = true;
  if ((Math.abs(inp.axes.rx) > 0.2 || Math.abs(inp.axes.ry) > 0.2) && rings.rs) rings.rs.visible = true;
  const on = Object.keys(rings).filter((n) => rings[n].visible).join();
  if (on !== ringsShown) { ringsShown = on; redraw(); }
  const s = JSON.stringify(inp);
  if (s !== lastInput) {
    lastInput = s;
    fetch("input", { method: "POST", body: s });
  }
  padName = inp.pad;
}, 16);
let padName = null;

// ------------------------------------------------------------------ frames from the emulator
// Asked for about 60 times a second. The answer is small: the screen picture only comes when it
// changed (the page says which one it has), and the page only touches what changed.
let lastId = -1, lastNew = performance.now(), lastOk = performance.now();
let screenId = -1, ledsShown = "";
const text = (id, s) => { const el = $(id); if (el.textContent !== s) el.textContent = s; };
async function poll() {
  try {
    const f = await (await fetch("frame?screen=" + screenId)).json();
    lastOk = performance.now();
    if (f.id !== lastId && f.id !== undefined) {
      lastId = f.id;
      if (f.edit_points) $("dev").hidden = false;
      lastNew = performance.now();
      restarted(f.t);
      if (f.screen) { screenId = f.screen_id; screenImg.src = f.screen; }
      if (f.leds.join() !== ledsShown) {
        ledsShown = f.leds.join();
        f.leds.forEach((c, i) => {
          // the bytes are how hard each LED is driven: light, already linear (not an sRGB color)
          const v = [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16) / 255);
          const col = new THREE.Color().setRGB(v[0], v[1], v[2]);
          const lvl = Math.max(v[0], v[1], v[2]);
          const seen = Math.pow(lvl, 1 / 2.2);                // how bright it looks: 20% looks about half
          const hue = lvl > 0 ? col.clone().multiplyScalar(1 / lvl) : col;
          leds[i].show(hue, seen);
        });
        redraw();
      }
      text("status", (f.crashed ? "CRASHED: " + f.crashed + "\n" : "")
        + (f.off ? "OFF: the firmware switched the controller off (Restart switches it on)\n" : "")
        + (f.error ? "ERROR: " + f.error + "\n" : "")
        + `${(f.t / 1000).toFixed(1)} s   x${f.speed}   ${f.page}   battery ${f.status.battery}%`
        + `${f.status.menu_open ? "   menu open" : ""}\n${padName ? "Pad: " + padName : "Keyboard / panel input"}`);
      text("fw", "Firmware: " + f.updater);
      const u = f.usb_view || {};
      const said = (v) => (v == null ? "?" : `"${v}"`);
      text("pc", f.pc ? `PC sees: ${f.pc.buttons.join(", ") || "no buttons"}\nLX ${f.pc.lx} LY ${f.pc.ly} RX ${f.pc.rx} RY ${f.pc.ry} LT ${f.pc.lt} RT ${f.pc.rt}` +
        `\nNamed ${said(u.maker)} ${said(u.product_xinput)} (XInput), ${said(u.product_dinput)} (DInput); Bluetooth ${said(u.bt_android)}` +
        `\nPolled every 1 ms (XInput), ${u.poll_ms_dinput ?? "?"} ms (DInput), ${u.poll_ms_switch ?? "?"} ms (Switch Pro)` : "");
    }
  } catch (e) { /* the emulator is restarting */ }
  const now = performance.now();
  if (now - lastOk > 3000) text("status", "DISCONNECTED: the emulator is not answering (closed or stopped)");
  else if (now - lastNew > 3000) text("status", "NOT RESPONDING: the emulator sends no new frames");
  setTimeout(poll, 12);                 // a timer, not an animation frame: a hidden tab must keep asking
}
poll();
window.addEventListener("pagehide", () => navigator.sendBeacon("bye"));   // closing, or a reload

// ------------------------------------------------------------------ the console: the event log
let since = 0, lastT = 0;
const log = $("log");
function toggleConsole() { $("console").classList.toggle("open"); }
$("toggleconsole").onclick = toggleConsole;
window.addEventListener("keydown", (ev) => { if (ev.key === "`") { toggleConsole(); ev.preventDefault(); } });
$("clear").onclick = () => (log.textContent = "");
async function pollEvents() {
  try {
    const ev = await (await fetch("events?since=" + since)).json();
    for (const e of ev) {
      since = Math.max(since, e.n);
      const line = document.createElement("div");
      line.innerHTML = `<span class="t">${String(e.t).padStart(8)} ms</span>  <span class="${e.kind}">${e.kind.padEnd(7)} ${e.text.replace(/</g, "&lt;")}</span>`;
      log.appendChild(line);
    }
    while (log.childElementCount > 400) log.firstChild.remove();
    if (ev.length && $("follow").checked) log.scrollTop = log.scrollHeight;
  } catch (e) { /* restarting */ }
  setTimeout(pollEvents, 250);
}
pollEvents();
function restarted(t) {              // a restart starts the log over
  if (t < lastT) { since = 0; log.textContent = ""; }
  lastT = t;
}

// ------------------------------------------------------------------ firmware
$("restart").onclick = async () => {
  const r = await fetch("restart", { method: "POST" });
  if (!r.ok) alert((await r.json()).error);
};
$("quit").onclick = async () => {
  await fetch("quit", { method: "POST" });
  document.body.innerHTML = '<p style="padding:20px;color:#8a909a">The emulator stopped. You can close this tab.</p>';
};
$("load").onclick = () => $("file").click();
$("file").onchange = async () => {
  const f = $("file").files[0];
  if (!f) return;
  const r = await fetch("load", { method: "POST", body: await f.arrayBuffer(), headers: { "X-Name": encodeURIComponent(f.name) } });
  if (!r.ok) alert((await r.json()).error);
};

// ------------------------------------------------------------------ look at the screen (click), turn freely again (click)
const ray = new THREE.Raycaster();
let zoomed = null;
let tween = null;
const WORLD_UP = new THREE.Vector3(0, 1, 0);
function animateTo(pos, target, up, done) {
  const p0 = camera.position.clone(), t0 = controls.target.clone(), u0 = camera.up.clone(), start = performance.now();
  tween = (now) => {
    const k = Math.min(1, (now - start) / 650), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    camera.position.lerpVectors(p0, pos, e);
    controls.target.lerpVectors(t0, target, e);
    camera.up.lerpVectors(u0, up, e).normalize();          // roll so the screen stays upright
    if (k >= 1) { tween = null; done && done(); }
  };
}
let down = null;
renderer.domElement.addEventListener("pointerdown", (ev) => { down = [ev.clientX, ev.clientY]; });
renderer.domElement.addEventListener("pointerup", (ev) => {
  if (!down || Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 4) return;   // a drag, not a click
  const r = renderer.domElement.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1), camera);
  if (devOn() && selected) return place(ray);
  if (zoomed) {
    const back = zoomed;
    zoomed = null;
    animateTo(back.pos, back.target, WORLD_UP, () => { camera.up.copy(WORLD_UP); frame(false); controls.enabled = true; });
    return;
  }
  if (ray.intersectObject(screenMesh).length) {
    zoomed = { pos: camera.position.clone(), target: controls.target.clone() };
    controls.enabled = false;
    controls.minDistance = 0;                       // the zoom limit is for turning the model, not this
    const mid = corners.reduce((a, c) => a.add(c), new THREE.Vector3()).multiplyScalar(0.25);
    const w = corners[0].distanceTo(corners[1]), h = corners[0].distanceTo(corners[3]);
    const up = corners[0].clone().sub(corners[3]).normalize();          // bottom edge to top edge
    animateTo(mid.clone().addScaledVector(normal, fitDistance(w, h, 1.12)), mid, up);
  }
});

// ------------------------------------------------------------------ edit mode: move the points
// In dev mode every point shows on the model as a dot with a label; the picked one is gold.
const names = [...Object.keys(rig.anchors), ...rig.leds.map((_, i) => "LED " + (i + 1))];
$("anchor").innerHTML = `<option value="">(none)</option>` + names.map((n) => `<option>${n}</option>`).join("");
const pointPos = (name) => V(name.startsWith("LED ") ? rig.leds[+name.slice(4) - 1] : rig.anchors[name].p);
const markers = new THREE.Group();
markers.visible = false;
scene.add(markers);
const labels = document.createElement("div");
labels.id = "labels";
labels.hidden = true;
view.appendChild(labels);
const markerOf = {}, labelOf = {};
for (const name of names) {
  const m = new THREE.Mesh(new THREE.SphereGeometry(0.008, 12, 8),
    new THREE.MeshBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true, opacity: 0.9, toneMapped: false }));
  m.renderOrder = 10;
  m.position.copy(pointPos(name));
  markers.add(m);
  markerOf[name] = m;
  const el = document.createElement("button");
  el.className = "plabel";
  el.textContent = name.startsWith("LED ") ? "L" + name.slice(4) : name.toUpperCase();
  el.title = name;
  el.addEventListener("click", () => select(selected === name ? "" : name));
  labels.appendChild(el);
  labelOf[name] = el;
}
let selected = "";
function select(name) {
  selected = name;
  $("anchor").value = name;
  for (const n of names) {
    labelOf[n].classList.toggle("sel", n === name);
    markerOf[n].material.color.set(n === name ? 0xe8b830 : 0xffffff);
    markerOf[n].scale.setScalar(n === name ? 1.7 : 1);
  }
  $("devmsg").textContent = name ? `Click the model where ${name} goes.` : "";
}
$("anchor").addEventListener("change", () => select($("anchor").value));
const devOn = () => !$("dev").hidden;
function drawPoints() {                 // labels follow their dots on screen
  const on = devOn() && !!model;
  markers.visible = on;
  labels.hidden = !on;
  if (!on) return;
  const w = view.clientWidth, h = view.clientHeight;
  for (const n of names) {
    const p = markerOf[n].position.clone().project(camera), el = labelOf[n];
    el.hidden = p.z > 1;
    el.style.transform = `translate(${Math.round(((p.x + 1) / 2) * w + 7)}px, ${Math.round(((1 - p.y) / 2) * h - 9)}px)`;
  }
}
function place(r) {
  if (!model) return;
  const hit = r.intersectObject(model, true)[0];
  if (!hit) return;
  const n = hit.face ? hit.face.normal.clone().transformDirection(hit.object.matrixWorld) : new THREE.Vector3(0, 1, 0);
  const name = selected;
  markerOf[name].position.copy(hit.point);
  const p = [hit.point.x, hit.point.y, hit.point.z].map((v) => +v.toFixed(4));
  if (name.startsWith("LED ")) {
    const i = +name.slice(4) - 1;
    rig.leds[i] = p;
    leds[i].move(hit.point.clone(), n.clone());
  } else {
    rig.anchors[name] = { p, n: [n.x, n.y, n.z].map((v) => +v.toFixed(3)) };
    rings[name].position.copy(hit.point).addScaledVector(n, 0.012);
  }
  $("devmsg").textContent = `${name} moved. Click again to adjust, or pick another point.`;
}
$("saverig").onclick = async () => {
  const r = await fetch("rig", { method: "POST", body: JSON.stringify(rig) });
  $("devmsg").textContent = r.ok ? "Saved to rig.json." : "Saving needs the emulator started with --edit-points; use Copy points.";
};

// ------------------------------------------------------------------ dev mode: click "Firmware" 5 times
let devClicks = [];
$("fwhead").addEventListener("click", () => {
  const now = performance.now();
  devClicks = devClicks.filter((t) => now - t < 2500).concat(now);
  if (devClicks.length >= 5) { devClicks = []; $("dev").hidden = !$("dev").hidden; if (!devOn()) select(""); redraw(); }
});
const r4 = (v) => [v.x, v.y, v.z].map((x) => +x.toFixed(4));
function cameraJSON() {
  return JSON.stringify({ view: { position: r4(camera.position), target: r4(controls.target) } });
}
async function copyText(text, what) {
  try { await navigator.clipboard.writeText(text); $("devmsg").textContent = what + " copied: paste it to Claude."; }
  catch (e) { $("devout").value = text; $("devout").select(); $("devmsg").textContent = "Copying is blocked: the text is selected below."; }
}
$("copycam").onclick = () => copyText(cameraJSON(), "Camera");
$("copyrig").onclick = () => copyText(JSON.stringify(rig, null, 1), "Points");
$("reframe").onclick = () => frame(true);
setInterval(() => { if (!$("dev").hidden) $("camnow").textContent = cameraJSON(); }, 300);

// ------------------------------------------------------------------ draw
let lastDraw = 0;
renderer.setAnimationLoop((now) => {
  if (tween) { tween(now); redraw(); }
  controls.update();                      // fires "change" while the camera moves or glides to a stop
  if (ringsShown) {                       // rings pulse while they show
    const pulse = 0.065 + 0.01 * Math.sin(now / 120);
    for (const s of Object.values(rings)) if (s.visible) s.scale.setScalar(pulse);
    redraw();
  }
  if (devOn()) redraw();                  // dev mode: points and labels follow every change
  if (!dirty && now - lastDraw < 500) return;
  dirty = false;
  lastDraw = now;
  drawPoints();
  renderer.render(scene, camera);
});
