"""Write a self-contained HTML viewer for a resources.Inventory.

The page lists every item (filter, search, sort), shows where each lives in
every layer (updater .exe, FOT image, descrambled section, run-time address),
and previews it: pictures, decoded descriptors and strings, and a hex dump.
Bytes of the firmware layers are embedded, so it works from a local folder.
"""

import base64
import html
import json

import resources

CATEGORIES = [
    ("pictures and media", {"picture", "audio", "eq-preset", "updater-resource", "program"}),
    ("device identity (USB, HID, Bluetooth)", {"usb-descriptor", "hid-descriptor", "bt-sdp-record"}),
    ("strings and text", {"string", "string-table", "text"}),
    ("tables", {"table"}),
    ("headers, checksums, scrambled data", {"config", "checksum", "firmware", "scrambled"}),
    ("code", {"code"}),
    ("unidentified data", {"data"}),
    ("padding", {"fill"}),
    ("behaviour patch sites", {"patch-site"}),
]
EMBED = ("fot", "xcod", "xres", "boot")


def category(kind):
    for name, kinds in CATEGORIES:
        if kind in kinds:
            return name
    return "other"


def write(inv, out_dir):
    out_dir.mkdir()
    for rel, blob in inv.files.items():
        path = out_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
    items = []
    for item in inv.items:
        entry = {k: item[k] for k in ("id", "layer", "start", "size", "kind", "name", "fmt", "note", "details",
                                      "preview", "text", "container", "links", "loc")}
        entry["category"] = category(item["kind"])
        if item["layer"] == "updater":
            data = inv.layers["updater"].data
            entry["hex"] = resources.hexdump(data[item["start"] : item["start"] + min(item["size"], 256)], item["start"], 256)
        items.append(entry)
    layers = [dict(name=l.name, title=l.title, size=len(l.data)) for l in inv.layers.values()]
    payload = dict(facts=inv.facts, checks=inv.checks, layers=layers, items=items,
                   categories=[c for c, _ in CATEGORIES])
    blobs = "\n".join(
        f'<script type="application/octet-stream" id="blob-{name}">{base64.b64encode(inv.layers[name].data).decode()}</script>'
        for name in EMBED if name in inv.layers)
    title = f"Firmware resources: {inv.facts.get('build', '')}"
    page = PAGE.replace("{{TITLE}}", html.escape(title)) \
        .replace("{{DATA}}", json.dumps(payload).replace("</", "<\\/")) \
        .replace("{{BLOBS}}", blobs)
    (out_dir / "index.html").write_text(page, encoding="utf-8")
    (out_dir / "inventory.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")
    return out_dir / "index.html"


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{TITLE}}</title>
<style>
.viz-root {
  color-scheme: light;
  --surface-1: #ffffff; --surface-2: #f5f5f4; --border: #dddddd;
  --text-primary: #191919; --text-secondary: #666666;
  --mark: #257de0; --mark-fill: #b0b0b0; --mark-patch: #ec4647; --select: #f2a600;
}
@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) .viz-root {
    color-scheme: dark;
    --surface-1: #191919; --surface-2: #232323; --border: #3a3a3a;
    --text-primary: #efefef; --text-secondary: #9c9c9c;
    --mark: #338ced; --mark-fill: #5a5a5a; --mark-patch: #eb6263; --select: #d28e05;
  }
}
:root[data-theme="dark"] .viz-root {
  color-scheme: dark;
  --surface-1: #191919; --surface-2: #232323; --border: #3a3a3a;
  --text-primary: #efefef; --text-secondary: #9c9c9c;
  --mark: #338ced; --mark-fill: #5a5a5a; --mark-patch: #eb6263; --select: #d28e05;
}
* { box-sizing: border-box; }
body { margin: 0; }
.viz-root { background: var(--surface-1); color: var(--text-primary); font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; min-height: 100vh; }
header { padding: 20px 24px 8px; }
h1 { font-size: 20px; margin: 0 0 4px; font-weight: 600; }
h2 { font-size: 15px; margin: 22px 0 8px; font-weight: 600; }
.muted { color: var(--text-secondary); }
.mono { font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; font-size: 12.5px; }
main { display: grid; grid-template-columns: minmax(0, 1fr) 420px; gap: 0 24px; padding: 0 24px 40px; }
@media (max-width: 1100px) { main { grid-template-columns: 1fr; } }
.facts { display: flex; flex-wrap: wrap; gap: 6px 20px; margin: 8px 0 0; }
.facts div span { color: var(--text-secondary); margin-right: 6px; }
.callout { border-left: 3px solid var(--mark); background: var(--surface-2); padding: 10px 14px; margin: 14px 0 0; border-radius: 0 6px 6px 0; }
.track { margin: 4px 0 16px; }
.track svg { display: block; width: 100%; overflow: visible; }
.track text { fill: var(--text-secondary); font-size: 11.5px; }
.track .name { fill: var(--text-primary); }
.track rect.bg { fill: var(--surface-2); }
.track rect.seg { fill: var(--mark); }
.track rect.seg.fill { fill: var(--mark-fill); }
.track rect.seg.patch { fill: var(--mark-patch); }
.track rect.seg:hover, .track rect.seg.sel { fill: var(--select); }
.controls { display: flex; flex-wrap: wrap; gap: 8px 14px; align-items: center; margin: 6px 0 10px; position: sticky; top: 0; background: var(--surface-1); padding: 8px 0; z-index: 2; border-bottom: 1px solid var(--border); }
.controls input[type=search] { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-1); color: inherit; min-width: 240px; }
.controls select { padding: 5px 8px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-1); color: inherit; }
.controls label { white-space: nowrap; color: var(--text-secondary); }
table { border-collapse: collapse; width: 100%; }
th, td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--border); vertical-align: top; }
th { font-weight: 600; font-size: 12.5px; color: var(--text-secondary); cursor: pointer; user-select: none; position: sticky; top: 52px; background: var(--surface-1); }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
tr.row { cursor: pointer; }
tr.row:hover td { background: var(--surface-2); }
tr.row.sel td { background: var(--surface-2); box-shadow: inset 3px 0 0 var(--select); }
aside { position: sticky; top: 12px; align-self: start; max-height: calc(100vh - 24px); overflow: auto; border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; margin-top: 22px; }
aside h3 { margin: 0 0 6px; font-size: 15px; word-break: break-word; }
aside dl { display: grid; grid-template-columns: auto 1fr; gap: 2px 12px; margin: 10px 0; }
aside dt { color: var(--text-secondary); }
aside dd { margin: 0; }
aside pre { background: var(--surface-2); padding: 8px 10px; border-radius: 6px; overflow: auto; max-height: 420px; white-space: pre; }
aside img { image-rendering: pixelated; background: repeating-conic-gradient(#ccc 0 25%, #fff 0 50%) 0 0/12px 12px; max-width: 100%; min-width: 96px; border-radius: 4px; }
.chip { display: inline-block; border: 1px solid var(--border); border-radius: 10px; padding: 0 8px; font-size: 12px; margin: 0 4px 4px 0; color: var(--text-secondary); }
.tip { position: fixed; pointer-events: none; background: var(--surface-1); color: var(--text-primary); border: 1px solid var(--border); border-radius: 6px; padding: 6px 9px; font-size: 12.5px; box-shadow: 0 2px 10px rgba(0,0,0,.18); display: none; z-index: 5; max-width: 360px; }
.checks td { padding: 3px 10px 3px 0; border: none; }
button.theme { margin-left: auto; padding: 4px 10px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface-1); color: inherit; cursor: pointer; }
</style>
</head>
<body>
<div class="viz-root">
<header>
  <div style="display:flex;align-items:center;gap:12px"><h1 id="title"></h1><button class="theme" id="theme" type="button">Light / dark</button></div>
  <div class="facts mono" id="facts"></div>
  <div class="callout" id="callout"></div>
</header>
<main>
<section>
  <h2>Byte map</h2>
  <p class="muted" style="margin:0 0 6px">One row per category; each row shows where that category's items sit in the layer. Hover for details, click to select.</p>
  <div id="tracks"></div>
  <h2>Integrity checks in this image</h2>
  <table class="checks mono" id="checks"></table>
  <h2>All items</h2>
  <div class="controls">
    <input type="search" id="q" placeholder="Search name, format, details, hex offset">
    <label>Layer <select id="layer"></select></label>
    <label>Category <select id="cat"></select></label>
    <label><input type="checkbox" id="hidebig"> hide code, data and padding</label>
    <span class="muted" id="count"></span>
  </div>
  <table>
    <thead><tr><th data-k="category">Category</th><th data-k="name">Name</th><th data-k="layer">Layer</th><th data-k="start" class="num">Offset</th><th data-k="fot" class="num">FOT</th><th data-k="updater" class="num">.exe</th><th data-k="address" class="num">Address</th><th data-k="size" class="num">Size</th></tr></thead>
    <tbody id="rows"></tbody>
  </table>
</section>
<aside id="detail"><p class="muted">Select an item to see where it is stored and what it contains.</p></aside>
</main>
<div class="tip" id="tip"></div>
</div>
<script type="application/json" id="data">{{DATA}}</script>
{{BLOBS}}
<script>
const D = JSON.parse(document.getElementById('data').textContent);
const blobs = {};
function blob(name) {
  if (blobs[name] !== undefined) return blobs[name];
  const el = document.getElementById('blob-' + name);
  if (!el) return (blobs[name] = null);
  const bin = atob(el.textContent.trim());
  const a = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) a[i] = bin.charCodeAt(i);
  return (blobs[name] = a);
}
const hx = (v, w = 1) => v === null || v === undefined ? '' : '0x' + v.toString(16).padStart(w, '0');
const el = (tag, attrs = {}, text) => { const e = document.createElement(tag); for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v); if (text !== undefined) e.textContent = text; return e; };
function hexdump(bytes, base, limit = 512) {
  const out = [];
  for (let i = 0; i < Math.min(bytes.length, limit); i += 16) {
    const row = bytes.slice(i, i + 16);
    out.push((base + i).toString(16).padStart(8, '0') + '  ' + Array.from(row, b => b.toString(16).padStart(2, '0')).join(' ').padEnd(48) + ' ' + Array.from(row, b => b >= 32 && b < 127 ? String.fromCharCode(b) : '.').join(''));
  }
  if (bytes.length > limit) out.push('... ' + (bytes.length - limit) + ' more bytes');
  return out.join('\n');
}
const layerTitle = Object.fromEntries(D.layers.map(l => [l.name, l.title]));
const items = D.items;
const leaves = items.filter(i => !i.container && !(i.links && i.links.parent !== undefined));

// Header
document.getElementById('title').textContent = 'Firmware resources: ' + D.facts.build;
const f = D.facts;
for (const [k, v] of [['file', f.source], ['chip', f.chip], ['hardware id', f.hardware_id], ['version', f.version], ['code map', f.code_map]]) {
  const d = el('div'); d.append(el('span', {}, k), document.createTextNode(String(v))); document.getElementById('facts').append(d);
}
const fwLayers = new Set(['fot', 'xcod', 'xres', 'boot']);
const fwPictures = items.filter(i => i.kind === 'picture' && fwLayers.has(i.layer)).length;
const exePictures = items.filter(i => i.kind === 'picture' && i.layer === 'updater').length;
const count = k => items.filter(i => i.kind === k).length;
document.getElementById('callout').textContent =
  `Pictures in the controller firmware: ${fwPictures}. ` +
  `Pictures in the updater program (Windows icons, cursors, toolbar bitmaps): ${exePictures}. ` +
  `Device identity: ${count('usb-descriptor')} USB descriptors, ${count('hid-descriptor')} HID report descriptors, ` +
  `${count('bt-sdp-record')} Bluetooth service records. Voice prompts: ${items.filter(i => i.kind === 'audio' && i.size).length}, EQ presets: ${count('eq-preset')} (not used by the code). ` +
  `No signatures: every check below is a CRC16, a fixed key, or a hardware id/version comparison.`;
const checks = document.getElementById('checks');
checks.append(Object.assign(el('tr'), { innerHTML: '<td class="muted">check</td><td class="muted">stored</td><td class="muted">computed</td><td></td>' }));
for (const c of D.checks) {
  const tr = el('tr');
  const copy = c.name === 'header_copy';
  tr.append(el('td', {}, copy ? 'header copy (0x200 bytes)' : c.name + ' (CRC16)'), el('td', {}, copy ? (c.stored ? 'identical' : 'differs') : hx(c.stored, 4)),
            el('td', {}, copy ? '' : hx(c.computed, 4)), el('td', {}, c.stored === c.computed ? 'ok' : 'MISMATCH'));
  checks.append(tr);
}

// Tracks
const tip = document.getElementById('tip');
function showTip(ev, it) {
  tip.style.display = 'block';
  tip.innerHTML = '';
  tip.append(el('div', { style: 'font-weight:600' }, it.name), el('div', { class: 'muted' }, it.category),
             el('div', { class: 'mono' }, `${it.layer} ${hx(it.start)}  ${it.size} bytes`));
  const x = Math.min(ev.clientX + 14, innerWidth - 380);
  tip.style.left = x + 'px'; tip.style.top = (ev.clientY + 14) + 'px';
}
const segIndex = {};
function drawTracks() {
  const host = document.getElementById('tracks');
  host.innerHTML = '';
  for (const k in segIndex) delete segIndex[k];
  for (const L of D.layers) {
    const mine = leaves.filter(i => i.layer === L.name && i.size > 0);
    const cats = D.categories.filter(c => mine.some(i => i.category === c));
    const LBL = 270, ROW = 16, GAP = 6, H = cats.length * (ROW + GAP) + 16;
    const W = Math.max(300, host.clientWidth - LBL);
    const wrap = el('div', { class: 'track' });
    wrap.append(el('div', { style: 'font-weight:600' }, L.title), el('div', { class: 'muted mono' }, `${L.name} - ${L.size.toLocaleString()} bytes`));
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', `0 0 ${W + LBL} ${H}`);
    svg.setAttribute('width', W + LBL); svg.setAttribute('height', H);
    const scale = (W - 8) / L.size;
    cats.forEach((c, r) => {
      const y = r * (ROW + GAP);
      const bytes = mine.filter(i => i.category === c).reduce((s, i) => s + i.size, 0);
      const t = document.createElementNS(svg.namespaceURI, 'text');
      t.setAttribute('x', 0); t.setAttribute('y', y + 12); t.setAttribute('class', 'name');
      t.textContent = `${c}`;
      const t2 = document.createElementNS(svg.namespaceURI, 'text');
      t2.setAttribute('x', LBL - 10); t2.setAttribute('y', y + 12); t2.setAttribute('text-anchor', 'end');
      t2.textContent = (100 * bytes / L.size).toFixed(bytes / L.size < 0.01 ? 2 : 1) + '%';
      const bg = document.createElementNS(svg.namespaceURI, 'rect');
      bg.setAttribute('x', LBL); bg.setAttribute('y', y); bg.setAttribute('width', W - 8); bg.setAttribute('height', ROW); bg.setAttribute('rx', 3); bg.setAttribute('class', 'bg');
      svg.append(t, t2, bg);
      for (const it of mine.filter(i => i.category === c)) {
        const s = document.createElementNS(svg.namespaceURI, 'rect');
        s.setAttribute('x', LBL + it.start * scale); s.setAttribute('y', y + 2);
        s.setAttribute('width', Math.max(1, it.size * scale)); s.setAttribute('height', ROW - 4); s.setAttribute('rx', 1);
        s.setAttribute('class', 'seg' + (it.kind === 'fill' ? ' fill' : '') + (it.kind === 'patch-site' ? ' patch' : ''));
        s.addEventListener('mousemove', ev => showTip(ev, it));
        s.addEventListener('mouseleave', () => tip.style.display = 'none');
        s.addEventListener('click', () => select(it.id, true));
        (segIndex[it.id] = segIndex[it.id] || []).push(s);
        svg.append(s);
      }
    });
    const axis = document.createElementNS(svg.namespaceURI, 'text');
    axis.setAttribute('x', LBL); axis.setAttribute('y', H - 2); axis.textContent = '0x0';
    const axis2 = document.createElementNS(svg.namespaceURI, 'text');
    axis2.setAttribute('x', LBL + W - 8); axis2.setAttribute('y', H - 2); axis2.setAttribute('text-anchor', 'end'); axis2.textContent = hx(L.size);
    svg.append(axis, axis2);
    wrap.append(svg);
    host.append(wrap);
  }
}

// Table
const q = document.getElementById('q'), layerSel = document.getElementById('layer'), catSel = document.getElementById('cat'), hideBig = document.getElementById('hidebig');
layerSel.append(el('option', { value: '' }, 'all'));
for (const L of D.layers) layerSel.append(el('option', { value: L.name }, L.name));
catSel.append(el('option', { value: '' }, 'all'));
for (const c of D.categories) catSel.append(el('option', { value: c }, c));
let sortKey = 'layer', sortDir = 1, selected = null;
const layerOrder = Object.fromEntries(D.layers.map((l, i) => [l.name, i]));
function val(it, k) {
  if (k === 'layer') return layerOrder[it.layer] * 1e9 + it.start;
  if (k === 'fot' || k === 'updater' || k === 'address') return it.loc[k] ?? -1;
  return it[k];
}
function render() {
  const s = q.value.trim().toLowerCase();
  const num = /^0x[0-9a-f]+$/.test(s) ? parseInt(s, 16) : null;
  const rows = items.filter(it => {
    if (layerSel.value && it.layer !== layerSel.value) return false;
    if (catSel.value && it.category !== catSel.value) return false;
    if (hideBig.checked && (it.kind === 'code' || it.kind === 'data' || it.kind === 'fill' || it.container)) return false;
    if (!s) return true;
    if (num !== null) return [it.start, it.loc.fot, it.loc.updater, it.loc.address].some(v => v !== undefined && v !== null && num >= v && num < v + Math.max(1, it.size));
    return (it.name + ' ' + it.fmt + ' ' + it.kind + ' ' + (it.details || []).join(' ') + ' ' + (it.text || '')).toLowerCase().includes(s);
  }).sort((a, b) => { const x = val(a, sortKey), y = val(b, sortKey); return (x > y ? 1 : x < y ? -1 : 0) * sortDir; });
  const body = document.getElementById('rows');
  body.innerHTML = '';
  const frag = document.createDocumentFragment();
  for (const it of rows.slice(0, 3000)) {
    const tr = el('tr', { class: 'row' + (it.id === selected ? ' sel' : ''), 'data-id': it.id });
    tr.append(el('td', {}, it.category + (it.container ? ' (container)' : '')), el('td', {}, it.name), el('td', {}, it.layer),
      el('td', { class: 'num mono' }, hx(it.start)), el('td', { class: 'num mono' }, hx(it.loc.fot)), el('td', { class: 'num mono' }, hx(it.loc.updater)),
      el('td', { class: 'num mono' }, hx(it.loc.address)), el('td', { class: 'num mono' }, it.size.toLocaleString()));
    tr.addEventListener('click', () => select(it.id, false));
    frag.append(tr);
  }
  body.append(frag);
  document.getElementById('count').textContent = `${rows.length} of ${items.length} items` + (rows.length > 3000 ? ' (first 3000 shown)' : '');
}
document.querySelectorAll('th[data-k]').forEach(th => th.addEventListener('click', () => {
  const k = th.dataset.k; sortDir = sortKey === k ? -sortDir : 1; sortKey = k; render();
}));
[q, layerSel, catSel, hideBig].forEach(c => c.addEventListener('input', render));

// Detail
function select(id, scroll) {
  selected = id;
  document.querySelectorAll('rect.seg.sel').forEach(r => r.classList.remove('sel'));
  (segIndex[id] || []).forEach(r => r.classList.add('sel'));
  document.querySelectorAll('tr.row').forEach(tr => tr.classList.toggle('sel', +tr.dataset.id === id));
  const it = items[id], a = document.getElementById('detail');
  a.innerHTML = '';
  a.append(el('h3', {}, it.name));
  a.append(el('span', { class: 'chip' }, it.category), el('span', { class: 'chip' }, it.kind));
  if (it.fmt) a.append(el('div', {}, it.fmt));
  const dl = el('dl', { class: 'mono' });
  const add = (k, v) => { if (v === undefined || v === null || v === '') return; dl.append(el('dt', {}, k), el('dd', {}, v)); };
  add('size', it.size.toLocaleString() + ' bytes');
  add(it.layer + ' offset', hx(it.start));
  add('FOT offset', it.layer !== 'fot' && it.loc.fot !== undefined ? hx(it.loc.fot) + (it.loc.stored ? ' (' + it.loc.stored + ')' : '') : undefined);
  add('.exe offset', it.layer !== 'updater' && it.loc.updater !== undefined ? hx(it.loc.updater) + (it.loc.stored ? ' (' + it.loc.stored + ')' : '') : undefined);
  add('run-time address', it.loc.address !== undefined && it.loc.address !== null ? hx(it.loc.address, 5) : undefined);
  a.append(dl);
  if (it.note) a.append(el('p', { class: 'muted' }, it.note));
  if (it.preview && /\.png$/.test(it.preview)) a.append(el('img', { src: it.preview, alt: it.name }));
  else if (it.preview && /\.mp3$/.test(it.preview)) {
    a.append(el('audio', { controls: '', preload: 'none', src: it.preview }));
    const p = el('p'); p.append(el('a', { href: it.preview, download: '' }, 'decoded file: ' + it.preview)); a.append(p);
  }
  else if (it.preview) { const p = el('p'); p.append(el('a', { href: it.preview, download: '' }, 'extracted file: ' + it.preview)); a.append(p); }
  if (it.details && it.details.length) a.append(el('pre', { class: 'mono' }, it.details.join('\n')));
  if (it.text) a.append(el('pre', { class: 'mono' }, it.text));
  const b = blob(it.layer);
  if (b && it.size) a.append(el('div', { class: 'muted' }, 'Bytes (' + it.layer + ' layer, plain)'), el('pre', { class: 'mono' }, hexdump(b.subarray(it.start, it.start + Math.min(it.size, 1024)), it.start, 1024)));
  else if (it.hex) a.append(el('div', { class: 'muted' }, 'Bytes'), el('pre', { class: 'mono' }, it.hex));
  if (scroll) { const tr = document.querySelector(`tr.row[data-id="${id}"]`); if (tr) tr.scrollIntoView({ block: 'center' }); }
}
document.getElementById('theme').addEventListener('click', () => {
  const r = document.documentElement, dark = r.dataset.theme ? r.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  r.dataset.theme = dark ? 'light' : 'dark';
});
drawTracks();
render();
let resizeTimer;
addEventListener('resize', () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(() => { drawTracks(); if (selected !== null) (segIndex[selected] || []).forEach(r => r.classList.add('sel')); }, 150); });
</script>
</body>
</html>
"""
