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

function resize() {
  const w = view.clientWidth, h = view.clientHeight;
  renderer.setSize(w, h, false);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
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
screenImg.onload = () => { screenTex.image = screenImg; screenTex.needsUpdate = true; $("flatimg").src = screenImg.src; };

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
const leds = rig.leds.map((p) => {
  const pos = V(p);
  const out = pos.clone().sub(center).setY(0).normalize();
  const dot = new THREE.Mesh(new THREE.SphereGeometry(0.012, 16, 12), new THREE.MeshBasicMaterial({ color: 0x000000, toneMapped: false }));
  dot.position.copy(pos).addScaledVector(out, 0.004);
  const halo = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, blending: THREE.AdditiveBlending, depthWrite: false, transparent: true, toneMapped: false }));
  halo.position.copy(pos).addScaledVector(out, 0.01);
  halo.scale.setScalar(0.11);
  scene.add(dot, halo);
  return { dot, halo };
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
    usb: $("usb").checked ? "xinput" : null,
    accel: [ax_, ay_, Math.sqrt(Math.max(0, 1 - ax_ * ax_ - ay_ * ay_))], gyro: [motion.gx, motion.gy, motion.gz] };
  return { buttons: [...pressed], axes: ax, params, pad: pad ? pad.name : null };
}

let lastInput = "";
setInterval(() => {
  const inp = inputs();
  for (const [n, s] of Object.entries(rings)) s.visible = inp.buttons.includes(n) || (n === "dpad" && ["up", "down", "left", "right"].some((d) => inp.buttons.includes(d)));
  if (inp.axes.lt > 0.05 && rings.lt) rings.lt.visible = true;
  if (inp.axes.rt > 0.05 && rings.rt) rings.rt.visible = true;
  if ((Math.abs(inp.axes.lx) > 0.2 || Math.abs(inp.axes.ly) > 0.2) && rings.ls) rings.ls.visible = true;
  if ((Math.abs(inp.axes.rx) > 0.2 || Math.abs(inp.axes.ry) > 0.2) && rings.rs) rings.rs.visible = true;
  const s = JSON.stringify(inp);
  if (s !== lastInput) {
    lastInput = s;
    fetch("input", { method: "POST", body: s });
  }
  padName = inp.pad;
}, 16);
let padName = null;

// ------------------------------------------------------------------ frames from the emulator
let lastId = -1, lastNew = performance.now(), lastOk = performance.now();
async function poll() {
  try {
    const f = await (await fetch("frame")).json();
    lastOk = performance.now();
    if (f.id !== lastId && f.id !== undefined) {
      lastId = f.id;
      $("points").style.display = f.edit_points ? "block" : "none";
      lastNew = performance.now();
      restarted(f.t);
      screenImg.src = f.screen;
      f.leds.forEach((c, i) => {
        const col = new THREE.Color(c);
        const lvl = Math.max(col.r, col.g, col.b);
        leds[i].dot.material.color.copy(col).multiplyScalar(lvl > 0 ? 1 / lvl : 0);
        leds[i].dot.material.color.lerp(new THREE.Color(0x202020), 1 - Math.min(1, lvl * 1.6));
        leds[i].halo.material.color.copy(col).multiplyScalar(lvl > 0 ? 1 / lvl : 0);
        leds[i].halo.material.opacity = Math.min(1, lvl * 1.3);
        leds[i].dot.visible = lvl > 0.03;                 // an LED that is off is just the clear bar
      });
      $("status").textContent = (f.crashed ? "CRASHED: " + f.crashed + "\n" : "")
        + (f.off ? "OFF: the firmware switched the controller off (Restart switches it on)\n" : "")
        + (f.error ? "ERROR: " + f.error + "\n" : "")
        + `${(f.t / 1000).toFixed(1)} s   x${f.speed}   ${f.page}   battery ${f.status.battery}%`
        + `${f.status.menu_open ? "   menu open" : ""}\n${padName ? "Pad: " + padName : "Keyboard / panel input"}`;
      $("fw").textContent = "Firmware: " + f.updater;
      $("pc").textContent = f.pc ? `PC sees: ${f.pc.buttons.join(", ") || "no buttons"}\nLX ${f.pc.lx} LY ${f.pc.ly} RX ${f.pc.rx} RY ${f.pc.ry} LT ${f.pc.lt} RT ${f.pc.rt}` : "";
    }
  } catch (e) { /* the emulator is restarting */ }
  const now = performance.now();
  if (now - lastOk > 3000) $("status").textContent = "DISCONNECTED: the emulator is not answering (closed or stopped)";
  else if (now - lastNew > 3000) $("status").textContent = "NOT RESPONDING: the emulator sends no new frames";
  setTimeout(poll, 30);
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
function animateTo(pos, target, done) {
  const p0 = camera.position.clone(), t0 = controls.target.clone(), start = performance.now();
  tween = (now) => {
    const k = Math.min(1, (now - start) / 650), e = k < 0.5 ? 2 * k * k : 1 - Math.pow(-2 * k + 2, 2) / 2;
    camera.position.lerpVectors(p0, pos, e);
    controls.target.lerpVectors(t0, target, e);
    if (k >= 1) { tween = null; done && done(); }
  };
}
let down = null;
renderer.domElement.addEventListener("pointerdown", (ev) => { down = [ev.clientX, ev.clientY]; });
renderer.domElement.addEventListener("pointerup", (ev) => {
  if (!down || Math.hypot(ev.clientX - down[0], ev.clientY - down[1]) > 4) return;   // a drag, not a click
  const r = renderer.domElement.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1), camera);
  if (placing) return place(ray);
  if (zoomed) {
    const back = zoomed;
    zoomed = null;
    animateTo(back.pos, back.target, () => { controls.enabled = true; });
    return;
  }
  if (ray.intersectObject(screenMesh).length) {
    zoomed = { pos: camera.position.clone(), target: controls.target.clone() };
    controls.enabled = false;
    const mid = corners.reduce((a, c) => a.add(c), new THREE.Vector3()).multiplyScalar(0.25);
    const h = corners[0].distanceTo(corners[3]);
    const dist = (h * 0.62) / Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
    animateTo(mid.clone().addScaledVector(normal, dist), mid);
  }
});

// ------------------------------------------------------------------ edit mode: move the points
const names = [...Object.keys(rig.anchors), ...rig.leds.map((_, i) => "LED " + (i + 1))];
$("anchor").innerHTML = names.map((n) => `<option>${n}</option>`).join("");
let placing = false;
$("place").onclick = () => { placing = true; $("hint").textContent = "Click the model where " + $("anchor").value + " is."; };
function place(r) {
  placing = false;
  $("hint").textContent = "Drag to turn, wheel to zoom. Click the screen to look at it; click again to go back.";
  if (!model) return;
  const hit = r.intersectObject(model, true)[0];
  if (!hit) return;
  const n = hit.face ? hit.face.normal.clone().transformDirection(hit.object.matrixWorld) : new THREE.Vector3(0, 1, 0);
  const name = $("anchor").value;
  const p = [hit.point.x, hit.point.y, hit.point.z].map((v) => +v.toFixed(4));
  if (name.startsWith("LED ")) {
    const i = +name.slice(4) - 1;
    rig.leds[i] = p;
    leds[i].dot.position.copy(hit.point);
    leds[i].halo.position.copy(hit.point).addScaledVector(n, 0.01);
  } else {
    rig.anchors[name] = { p, n: [n.x, n.y, n.z].map((v) => +v.toFixed(3)) };
    rings[name].position.copy(hit.point).addScaledVector(n, 0.012);
    rings[name].visible = true;
    setTimeout(() => (rings[name].visible = false), 800);
  }
}
$("saverig").onclick = () => fetch("rig", { method: "POST", body: JSON.stringify(rig) });

// ------------------------------------------------------------------ draw
renderer.setAnimationLoop((now) => {
  if (tween) tween(now);
  controls.update();
  const pulse = 0.065 + 0.01 * Math.sin(now / 120);
  for (const s of Object.values(rings)) if (s.visible) s.scale.setScalar(pulse);
  renderer.render(scene, camera);
});
