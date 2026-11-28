"""Inventory of everything stored in a Manba updater (.exe) or FOT firmware image.

Every byte of each layer is assigned to an item, so nothing can hide:

* ``updater``: the Windows updater program (PE sections, its own resources,
  the embedded FOT image);
* ``fot``: the update image as stored (header, scrambled sections, flash header);
* ``xcod``: the descrambled main-chip program (code, descriptors, strings, tables);
* ``xres``: the descrambled resource section (voice prompts, EQ presets);
* ``boot``: the descrambled boot code from the flash header.

Code ranges come from ``tools/data/codemap_<hash>.txt`` (exported from Ghidra);
without one, code is reported as unidentified data.
"""

import hashlib
import io
import math
import re
import struct
from collections import Counter
from pathlib import Path

import bluetrum
import patches

DATA_DIR = Path(__file__).with_name("data")

# XCOD file offset -> run-time address (startup code copies three parts to RAM).
XCOD_MAP = [
    (0x0000, 0x0200, 0x10000000, "flash (reset code)"),
    (0x0200, 0x3E00, 0x00014400, "comm (copied to RAM)"),
    (0x3E00, 0x7C00, 0x00050000, "aram (copied to RAM)"),
    (0x7C00, 0xA000, 0x00054000, "dram (copied to RAM)"),
    (0xA000, None, 0x1000A000, "flash"),
]
XRES_BASE = 0x11000000
BOOT_BASE = 0x10800

# Known facts for the two published builds, keyed by SHA-256 of the plain XCOD.
KNOWN_BUILDS = {
    "65e12da5541eec58": "Manba One V2, firmware V2.21",
    "198436e702c6776f": "Manba One V1 (KM008), firmware 2.56",
}
RESOURCES_UNUSED = ("No code in this firmware reads the resource area (0x11000000) or any resource name; "
                    "checked for V2.21 and V1 2.56. These are leftovers from Bluetrum's speaker SDK.")


# --------------------------------------------------------------------------- helpers

def entropy(data):
    if not data:
        return 0.0
    counts = Counter(data)
    return -sum(c / len(data) * math.log2(c / len(data)) for c in counts.values())


def hexdump(data, base=0, limit=512):
    lines = []
    for i in range(0, min(len(data), limit), 16):
        row = data[i : i + 16]
        lines.append("%08x  %-48s %s" % (base + i, row.hex(" "), "".join(chr(b) if 32 <= b < 127 else "." for b in row)))
    if len(data) > limit:
        lines.append(f"... {len(data) - limit} more bytes")
    return "\n".join(lines)


def xcod_address(offset):
    for start, end, address, _ in XCOD_MAP:
        if offset >= start and (end is None or offset < end):
            return address + offset - start
    return None


def xcod_offset(address, size):
    for start, end, base, _ in XCOD_MAP:
        span = (end - start) if end is not None else size - start
        if base <= address < base + span:
            return address - base + start
    return None


def load_codemap(xcod):
    digest = hashlib.sha256(xcod).hexdigest()[:16]
    path = DATA_DIR / f"codemap_{digest}.txt"
    if not path.exists():
        return digest, None
    ranges = []
    for line in path.read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        a, b = (int(x, 16) for x in line.split())
        start = xcod_offset(a, len(xcod))
        if start is not None:
            ranges.append((start, start + (b - a)))
    return digest, ranges


class Layer:
    """One byte array with a claim map; items claim byte ranges in priority order."""

    def __init__(self, name, data, title):
        self.name, self.data, self.title = name, data, title
        self.owner = [None] * len(data)

    def free(self, start, size):
        return all(o is None for o in self.owner[start : start + size])

    def claim(self, item):
        for i in range(item["start"], item["start"] + item["size"]):
            if self.owner[i] is None:
                self.owner[i] = item["id"]

    def gaps(self):
        start = None
        for i, o in enumerate(self.owner + [0]):
            if o is None and start is None:
                start = i
            elif o is not None and start is not None:
                yield start, i
                start = None


class Inventory:
    def __init__(self):
        self.items = []
        self.layers = {}
        self.facts = {}
        self.checks = []
        self.files = {}  # relative path -> bytes, written next to the viewer

    def layer(self, name, data, title):
        self.layers[name] = Layer(name, data, title)
        return self.layers[name]

    def add(self, layer, start, size, kind, name, fmt="", note="", details=None, preview=None,
            text=None, container=False, claim=True, links=None):
        item = dict(id=len(self.items), layer=layer, start=start, size=size, kind=kind, name=name, fmt=fmt,
                    note=note, details=details or [], preview=preview, text=text, container=container,
                    links=links or {})
        self.items.append(item)
        if claim and not container and size:
            self.layers[layer].claim(item)
        return item


# --------------------------------------------------------------------------- PE (updater)

PE_TYPES = {1: "cursor", 2: "bitmap", 3: "icon", 4: "menu", 5: "dialog", 6: "string table", 9: "accelerators",
            10: "raw data", 12: "cursor group", 14: "icon group", 16: "version info", 24: "manifest"}


def pe_layout(data):
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    count = struct.unpack_from("<H", data, pe + 6)[0]
    optional = pe + 24
    table = optional + struct.unpack_from("<H", data, pe + 20)[0]
    sections = []
    for i in range(count):
        entry = table + i * 40
        name = data[entry : entry + 8].rstrip(b"\0").decode("ascii", "replace")
        vsize, rva, size, offset = struct.unpack_from("<4I", data, entry + 8)
        sections.append(dict(name=name, rva=rva, vsize=vsize, offset=offset, size=size))
    rsrc_rva, rsrc_size = struct.unpack_from("<II", data, optional + 96 + 8 * 2)
    return sections, rsrc_rva, rsrc_size


def pe_resources(data, sections, rsrc_rva):
    def rva_to_offset(rva):
        for s in sections:
            if s["rva"] <= rva < s["rva"] + max(s["vsize"], s["size"]):
                return rva - s["rva"] + s["offset"]
        return None

    base = rva_to_offset(rsrc_rva)
    out = []

    def name_of(raw):
        if raw & 0x80000000:
            o = base + (raw & 0x7FFFFFFF)
            n = struct.unpack_from("<H", data, o)[0]
            return data[o + 2 : o + 2 + 2 * n].decode("utf-16le", "replace")
        return raw

    def walk(offset, path, depth=0):
        if depth > 3:
            return
        named, numbered = struct.unpack_from("<HH", data, base + offset + 12)
        for i in range(named + numbered):
            raw_name, target = struct.unpack_from("<II", data, base + offset + 16 + 8 * i)
            p = path + [name_of(raw_name)]
            if target & 0x80000000:
                walk(target & 0x7FFFFFFF, p, depth + 1)
            else:
                rva, size = struct.unpack_from("<II", data, base + target)
                out.append(dict(type=p[0], name=p[1], lang=p[2] if len(p) > 2 else None,
                                offset=rva_to_offset(rva), size=size))

    if base is not None:
        walk(0, [])
    return out


def _utf16_strings(blob, minimum=2):
    return [m.decode("utf-16le") for m in re.findall(rb"(?:[\x20-\x7e]\x00){%d,}" % minimum, blob)]


def _dib_to_png(dib, cursor_hotspot=None):
    """Convert a resource DIB (icon/cursor with AND mask, or plain bitmap) to PNG bytes via Pillow."""
    from PIL import Image
    header_size, width, height = struct.unpack_from("<Iii", dib, 0)
    if cursor_hotspot is not None or height == 2 * abs(width) or header_size == 40 and height > abs(width) * 1.5:
        # Icon/cursor: wrap in an ICO/CUR container so Pillow applies the mask.
        kind = 2 if cursor_hotspot is not None else 1
        hx, hy = cursor_hotspot or (0, 0)
        bits = struct.unpack_from("<H", dib, 14)[0]
        w = width if width < 256 else 0
        h = (height // 2) if height // 2 < 256 else 0
        head = struct.pack("<HHH", 0, kind, 1) + struct.pack("<BBBBHHII", w, h, 0, 0, hx if kind == 2 else 1,
                                                              hy if kind == 2 else bits, len(dib), 22)
        image = Image.open(io.BytesIO(head + dib))
    else:
        bits = struct.unpack_from("<H", dib, 14)[0]
        colours = struct.unpack_from("<I", dib, 32)[0] or (1 << bits if bits <= 8 else 0)
        offset = 14 + header_size + 4 * colours
        head = b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, offset)
        image = Image.open(io.BytesIO(head + dib))
    image = image.convert("RGBA")
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue(), image.size


def scan_updater(inv, data, fot_offset, fot_size):
    layer = inv.layer("updater", data, "Updater program (.exe)")
    sections, rsrc_rva, _ = pe_layout(data)
    first = min(s["offset"] for s in sections if s["size"])
    inv.add("updater", 0, first, "config", "PE headers", "MZ/PE headers and section table; no code signature")
    descriptions = {".text": "updater program code", ".rdata": "updater constants", ".data": "updater variables",
                    ".rsrc": "updater resources", ".reloc": "relocations"}
    for s in sections:
        inv.add("updater", s["offset"], s["size"], "container", f"section {s['name']}",
                descriptions.get(s["name"], "PE section"), container=True)
    # The embedded firmware and its trailing zero padding (stored in .data).
    end = fot_offset + fot_size
    pad = end
    while pad < len(data) and data[pad] == 0:
        pad += 1
    inv.add("updater", fot_offset, fot_size, "firmware", "FOT firmware image (main chip)",
            "Bluetrum FOT update image; see the fot layer", links={"fot": 0})
    if pad > end:
        inv.add("updater", end, pad - end, "fill", "zero padding after the FOT image", "zeros")
    for res in pe_resources(data, sections, rsrc_rva):
        if res["offset"] is None:
            continue
        blob = data[res["offset"] : res["offset"] + res["size"]]
        rtype = PE_TYPES.get(res["type"], str(res["type"]))
        name = f"{rtype} {res['name']}"
        kind, fmt, preview, text, details = "updater-resource", rtype, None, None, []
        try:
            if res["type"] in (1, 2, 3):
                hotspot = struct.unpack_from("<HH", blob, 0) if res["type"] == 1 else None
                png, size = _dib_to_png(blob[4:] if res["type"] == 1 else blob, hotspot)
                path = f"files/updater_{rtype}_{res['name']}.png"
                inv.files[path] = png
                preview, kind = path, "picture"
                bits = struct.unpack_from("<H", (blob[4:] if res["type"] == 1 else blob), 14)[0]
                fmt = f"{rtype}, {size[0]}x{size[1]}, {bits}-bit DIB"
            elif res["type"] == 6:
                strings = []
                pos, block = 0, int(res["name"]) - 1
                for i in range(16):
                    n = struct.unpack_from("<H", blob, pos)[0]
                    if n:
                        strings.append(f"{block * 16 + i}: " + blob[pos + 2 : pos + 2 + 2 * n].decode("utf-16le", "replace"))
                    pos += 2 + 2 * n
                text, kind = "\n".join(strings), "text"
            elif res["type"] in (5, 16):
                text, kind = "\n".join(_utf16_strings(blob)), "text"
            elif res["type"] == 24:
                text, kind = blob.decode("utf-8", "replace"), "text"
            elif blob[:2] == b"MZ":
                kind, fmt = "program", "Windows DLL"
                exports = sorted(set(re.findall(rb"deviceUsb_\w+", blob)))
                text = "Exports: " + ", ".join(e.decode() for e in exports)
                inv.files[f"files/updater_{res['name']}.dll"] = blob
                details = ["Talks to the controller's update mode through SCSI pass-through "
                           "(IOCTL_SCSI_PASS_THROUGH_DIRECT); see firmware/README.md."]
            else:
                text = hexdump(blob, res["offset"], 256)
        except Exception as error:  # keep the item, report why there is no preview
            details.append(f"no preview: {error}")
        inv.add("updater", res["offset"], res["size"], kind, name, fmt,
                note="Updater (PC program) resource: changes the Windows tool only, not the controller.",
                preview=preview, text=text, details=details + [f"language id {res['lang']}"])
    for s in sections:
        for a, b in list(layer.gaps()):
            lo, hi = max(a, s["offset"]), min(b, s["offset"] + s["size"])
            if lo < hi:
                kind = "fill" if not any(data[lo:hi]) else ("code" if s["name"] == ".text" else "data")
                inv.add("updater", lo, hi - lo, kind, descriptions.get(s["name"], s["name"]),
                        f"part of {s['name']}")
    for a, b in list(layer.gaps()):
        inv.add("updater", a, b - a, "data", "outside any section")


# --------------------------------------------------------------------------- FOT container

def _decoded_flash_header(image, offset):
    header = bytearray(image[offset : offset + 0x100])
    bluetrum.lfsr_xor(header, 0, 0x40, bluetrum.MAGIC_LVMG)
    boot_offset, boot_size = struct.unpack_from("<II", header, 0x14)
    return bytes(header), boot_offset, boot_size


def scan_fot(inv, image, unpacked):
    inv.layer("fot", image, "FOT update image (as stored)")
    tags = bluetrum.parse_tags(image)
    info = tags["INFO"][1]
    inv.add("fot", 0, 8, "config", "FOT magic and size", "'FOT\\0' + u32 image size - 8")
    first_tag = min(offset - 8 for offset, _ in tags.values())
    inv.add("fot", 8, first_tag - 8, "config", "FOT header fields", "u32 0, u32 size of the tag list, zeros",
            details=[image[8:first_tag].hex(" ")])
    bt = image[0x100:0x200]
    if b"\x98\xb6\xe9" in bt:
        addresses = [":".join(f"{b:02X}" for b in bt[i : i + 6]) for i in (0x12, 0x22, 0x42)]
        inv.add("fot", 0x100, 0x100, "config", "Bluetooth address settings",
                "address used and the range new addresses are drawn from (Nintendo prefix 98:B6:E9)",
                details=[f"address {addresses[0]}", f"range {addresses[1]} - {addresses[2]}",
                         bt[:0x50].hex(" "), "The device keeps its own address on update (kept-bytes record)."])
    meanings = {
        "INFO": [f"chip {info[:4].decode(errors='replace')}", f"device key (INFO+0x10) 0x{struct.unpack_from('<I', info, 0x10)[0]:08x}: "
                 "must equal a constant held by the controller; it does not depend on the image",
                 f"hardware id {info[0x14:0x24].hex()}", f"version {struct.unpack_from('<I', info, 0x24)[0]}",
                 "INFO+0x28/+0x2A: CRC16 of the two flash-header halves (kept bytes zeroed); equal to the "
                 "installed ones means 'no update'",
                 "INFO+0x2C: CRC16 of both sections; INFO+0x2E: CRC16 of the flash header area"],
        "DATA": ["data start, data size, header copy offset, flash header offset (u32 each)"],
    }
    for name, (offset, value) in tags.items():
        inv.add("fot", offset - 8, len(value) + 8, "config", f"tag {name}", f"{len(value)}-byte tag",
                details=meanings.get(name, []) + [value.hex(" ")])
    inv.add("fot", 0xFE, 2, "checksum", "header CRC16", "CRC16 of bytes 0x00-0xFD")
    data_start, data_size, directory, config = struct.unpack_from("<4I", tags["DATA"][1])
    for name, sec in unpacked["sections"].items():
        hs = sec["header_size"]
        blocks = (sec["data_size"] + sec["padding"]) // 512
        inv.add("fot", sec["offset"], 16, "config", f"{name} section header",
                f"name, header size, data size, flags, CRC16; key 0x{sec['key']:08x}")
        inv.add("fot", sec["offset"] + 16, blocks * 2, "checksum", f"{name} block CRC list",
                f"{blocks} x CRC16 (one per 512-byte block, padding included; also seeds the scrambling)")
        rest = sec["offset"] + 16 + blocks * 2
        if rest < sec["offset"] + hs:
            inv.add("fot", rest, sec["offset"] + hs - rest, "fill" if not any(image[rest:sec["offset"] + hs]) else "data",
                    f"{name} header remainder", "after the block CRC list; not referenced by the parser, "
                    "covered by the INFO+0x2C CRC; kept as is")
        layer = name.lower()
        inv.add("fot", sec["offset"] + hs, sec["data_size"], "scrambled", f"{name} data (scrambled)",
                f"{sec['data_size']} bytes, LFSR-scrambled; plain copy in the {layer} layer", links={layer: 0})
        if sec["padding"]:
            inv.add("fot", sec["offset"] + hs + sec["data_size"], sec["padding"], "fill",
                    f"{name} padding (scrambled zeros)", "to a 4 KiB flash boundary")
    inv.add("fot", directory, 0x200, "config", "header copy", "byte-identical copy of 0x000-0x200")
    header, boot_offset, boot_size = _decoded_flash_header(image, config)
    inv.add("fot", config, 0x40, "config", "flash boot header (scrambled, key LVMG)",
            "magic, chip, boot load/entry, boot code offset/size/CRC, header CRC",
            details=[f"boot code loads and runs at 0x{struct.unpack_from('<I', header, 0x0C)[0]:x}",
                     "decoded: " + header[:0x40].hex(" ")])
    inv.add("fot", config + 0x40, 0x40, "config", "flash region table (scrambled, key XAPP^CRC)",
            "XCOD and XRES flash offset, size, CRC16",
            details=[f"{r['section']}: flash 0x{r['flash_offset']:x}, {r['size']} bytes, CRC16 0x{r['crc']:04x}"
                     for r in unpacked["flash_header"]["regions"]])
    inv.add("fot", config + 0x80, 4, "checksum", "region table CRC16", "")
    rec = image[config + 0x84 : config + 0x90]
    inv.add("fot", config + 0x84, 12, "config", "kept-bytes record", "'cb d0' record: bytes the device keeps "
            "from its current flash (the Bluetooth address)", details=[rec.hex(" ")])
    inv.add("fot", config + 0xC0, 0x40, "config", "device record", "chip name (scrambled), hardware id, version")
    settings = image[config + 0x100 : config + boot_offset]
    names = re.findall(rb"[\x20-\x7e]{4,}", settings)
    inv.add("fot", config + 0x100, boot_offset - 0x100, "config", "SDK settings block ('INFO')",
            "Bluetrum configuration-tool settings (xcfg)",
            details=["strings: " + ", ".join(n.decode() for n in names),
                     "BT-BOX / BT-Photo / LE-Remoter are the SDK's default speaker names; the controller "
                     "uses the names in the xcod layer"])
    inv.add("fot", config + boot_offset, boot_size, "scrambled", "boot code (scrambled)",
            f"{boot_size} bytes; plain copy in the boot layer", links={"boot": 0})
    for a, b in list(inv.layers["fot"].gaps()):
        inv.add("fot", a, b - a, "fill" if not any(image[a:b]) else "data",
                "zeros" if not any(image[a:b]) else "unassigned bytes")
    return config


# --------------------------------------------------------------------------- XCOD structures

def parse_hid(data, start, limit=1024):
    """Parse a HID report descriptor; returns (length, lines) or None."""
    pos, depth, collections, mains, lines = start, 0, 0, 0, []
    usage_pages = {0x01: "Generic Desktop", 0x02: "Simulation", 0x06: "Generic Device", 0x07: "Keyboard",
                   0x08: "LED", 0x09: "Button", 0x0C: "Consumer", 0x0D: "Digitizer", 0x0F: "PID (force feedback)"}
    names = {(0, 8): "Input", (0, 9): "Output", (0, 0xB): "Feature", (0, 0xA): "Collection", (0, 0xC): "End Collection",
             (1, 0): "Usage Page", (1, 1): "Logical Min", (1, 2): "Logical Max", (1, 3): "Physical Min",
             (1, 4): "Physical Max", (1, 5): "Unit Exponent", (1, 6): "Unit", (1, 7): "Report Size",
             (1, 8): "Report ID", (1, 9): "Report Count", (1, 0xA): "Push", (1, 0xB): "Pop",
             (2, 0): "Usage", (2, 1): "Usage Min", (2, 2): "Usage Max"}
    while pos < min(len(data), start + limit):
        b = data[pos]
        size = (0, 1, 2, 4)[b & 3]
        kind, tag = (b >> 2) & 3, b >> 4
        if b == 0xFE or kind == 3 or (kind, tag) not in names or pos + 1 + size > len(data):
            return None
        value = int.from_bytes(data[pos + 1 : pos + 1 + size], "little")
        name = names[(kind, tag)]
        if name == "Collection":
            depth += 1
            collections += 1
        elif name == "End Collection":
            depth -= 1
            if depth < 0:
                return None
        elif kind == 0:
            mains += 1
            if depth == 0:
                return None
        if name == "Usage Page":
            text = f"Usage Page ({usage_pages.get(value, hex(value))})"
        else:
            text = f"{name} ({value})" if size else name
        lines.append("  " * max(0, depth - (1 if name == "Collection" else 0)) + text)
        pos += 1 + size
        if depth == 0 and collections:
            if mains == 0 or pos - start < 16:
                return None
            return pos - start, lines
        if pos - start == 1 and name != "Usage Page":
            return None
    return None


SDP_ATTRS = {0x0000: "ServiceRecordHandle", 0x0001: "ServiceClassIDList", 0x0004: "ProtocolDescriptorList",
             0x0005: "BrowseGroupList", 0x0006: "LanguageBaseAttributeIDList", 0x0009: "ProfileDescriptorList",
             0x000D: "AdditionalProtocolDescriptorLists", 0x0100: "ServiceName", 0x0101: "ServiceDescription",
             0x0102: "ProviderName", 0x0200: "HIDDeviceReleaseNumber / SpecificationID",
             0x0201: "HIDParserVersion / VendorID", 0x0202: "HIDDeviceSubclass / ProductID",
             0x0203: "HIDCountryCode / Version", 0x0204: "HIDVirtualCable / PrimaryRecord",
             0x0205: "HIDReconnectInitiate / VendorIDSource", 0x0206: "HIDDescriptorList",
             0x0207: "HIDLANGIDBaseList", 0x0209: "HIDBatteryPower", 0x020A: "HIDRemoteWake",
             0x020B: "HIDProfileVersion", 0x020C: "HIDSupervisionTimeout", 0x020D: "HIDNormallyConnectable",
             0x020E: "HIDBootDevice"}
UUIDS = {0x1124: "HID", 0x1200: "PnP Information", 0x0100: "L2CAP", 0x0011: "HIDP", 0x0001: "SDP", 0x1002: "PublicBrowseRoot"}


def parse_sdp_element(data, pos, end):
    """Return (value, next position); value is int, bytes, str, ('uuid', n) or list."""
    if pos >= end:
        raise ValueError("truncated")
    head = data[pos]
    etype, sidx = head >> 3, head & 7
    pos += 1
    if etype == 0:
        return None, pos
    if etype in (1, 2, 3, 5):
        size = (1, 2, 4, 8, 16)[sidx] if sidx < 5 else None
        if size is None or pos + size > end:
            raise ValueError("bad size")
        raw = data[pos : pos + size]
        if etype == 3:
            return ("uuid", int.from_bytes(raw, "big")), pos + size
        return int.from_bytes(raw, "big", signed=etype == 2), pos + size
    if etype in (4, 6, 7, 8):
        if sidx < 5:
            raise ValueError("bad size")
        n = 1 << (sidx - 5)
        length = int.from_bytes(data[pos : pos + n], "big")
        pos += n
        if pos + length > end:
            raise ValueError("overrun")
        if etype in (4, 8):
            return data[pos : pos + length], pos + length
        items, inner = [], pos
        while inner < pos + length:
            value, inner = parse_sdp_element(data, inner, pos + length)
            items.append(value)
        return items, pos + length
    raise ValueError("unknown type")


def _sdp_text(value):
    if isinstance(value, tuple):
        return f"UUID 0x{value[1]:04x} ({UUIDS.get(value[1], '?')})"
    if isinstance(value, bytes):
        text = value.rstrip(b"\0")
        return f'"{text.decode("ascii", "replace")}"' if all(32 <= c < 127 for c in text) else f"{len(value)} bytes"
    if isinstance(value, list):
        return "[" + ", ".join(_sdp_text(v) for v in value) + "]"
    return hex(value) if isinstance(value, int) else str(value)


def scan_xcod(inv, xcod):
    layer = inv.layer("xcod", xcod, "Main-chip program (XCOD, descrambled)")
    digest, code = load_codemap(xcod)
    inv.facts["xcod_sha256"] = hashlib.sha256(xcod).hexdigest()
    inv.facts["build"] = KNOWN_BUILDS.get(digest, "unknown build (no code map)")
    # Ghidra sometimes decodes a few bytes of data as instructions; strings may
    # override such short fragments (marked 1), but not real code (marked 2).
    code_bytes = bytearray(len(xcod))
    for a, b in code or []:
        code_bytes[a:b] = (b"\1" if b - a < 32 else b"\2") * (b - a)

    def add(start, size, kind, name, fmt="", **kw):
        return inv.add("xcod", start, size, kind, name, fmt, **kw)

    # Behaviour patch sites (read-only cross reference).
    for patch in patches.PATCHES.values():
        if patch.section != "XCOD":
            continue
        applied = bytearray(patch.context)
        applied[patch.offset : patch.offset + len(patch.new)] = patch.new
        for ctx, state in ((patch.context, "stock"), (bytes(applied), "already patched")):
            if xcod.count(ctx) == 1:
                at = xcod.find(ctx) + patch.offset
                add(at, len(patch.new), "patch-site", f"patch site: {patch.name}", state, claim=False,
                    details=[patch.summary, f"stock bytes {patch.context[patch.offset:patch.offset + len(patch.new)].hex(' ')}"
                             f" -> {patch.new.hex(' ')}", patch.notes])

    # USB device and configuration descriptors.
    for o in range(len(xcod) - 18):
        if xcod[o] == 0x12 and xcod[o + 1] == 1:
            bcd, cls, sub, proto, mps, vid, pid, rel, s1, s2, s3, ncfg = struct.unpack_from("<HBBBBHHHBBBB", xcod, o + 2)
            if bcd in (0x100, 0x110, 0x200, 0x201) and mps in (8, 16, 32, 64) and 1 <= ncfg <= 4 and layer.free(o, 18):
                known = {(0x057E, 0x2009): "Nintendo Switch Pro Controller", (0x045E, 0x028E): "Xbox 360 controller (XInput)",
                         (0x8087, 0x1024): "update mode (USB mass storage)"}.get((vid, pid), "generic HID gamepad")
                add(o, 18, "usb-descriptor", f"USB device descriptor {vid:04x}:{pid:04x}", f"USB {bcd >> 8}.{bcd & 0xff:02x}, {known}",
                    details=[f"VID 0x{vid:04x} PID 0x{pid:04x} release 0x{rel:04x}", f"class {cls:02x}/{sub:02x}/{proto:02x}, "
                             f"EP0 {mps} bytes, string indexes {s1}/{s2}/{s3}"])
        if xcod[o] == 9 and xcod[o + 1] == 2:
            total = struct.unpack_from("<H", xcod, o + 2)[0]
            if 18 <= total <= 512 and o + total <= len(xcod):
                pos, ok, lines = o, True, []
                while pos < o + total:
                    n, t = xcod[pos], xcod[pos + 1]
                    if n < 2 or pos + n > o + total:
                        ok = False
                        break
                    body = xcod[pos : pos + n]
                    if t == 4:
                        lines.append(f"interface {body[2]} alt {body[3]}: {body[4]} endpoints, class {body[5]:02x}/{body[6]:02x}/{body[7]:02x}")
                    elif t == 5:
                        lines.append(f"  endpoint 0x{body[2]:02x}, {['control', 'iso', 'bulk', 'interrupt'][body[3] & 3]}, "
                                     f"{struct.unpack_from('<H', body, 4)[0]} bytes, interval {body[6]}")
                    elif t == 0x21 and n == 9:
                        lines.append(f"  HID descriptor: report descriptor {struct.unpack_from('<H', body, 7)[0]} bytes")
                    elif t != 2:
                        lines.append(f"  descriptor type 0x{t:02x}, {n} bytes")
                    pos += n
                if ok and pos == o + total and lines and layer.free(o, total):
                    add(o, total, "usb-descriptor", "USB configuration descriptor set", f"{total} bytes", details=lines)
    # USB string descriptors (UTF-16LE text) and the language list.
    for m in re.finditer(rb"(?=([\x06-\xfe])\x03)", xcod):
        o, n = m.start(), xcod[m.start()]
        body = xcod[o + 2 : o + n]
        if n % 2 == 0 and len(body) == n - 2 and all(body[i + 1] == 0 and 32 <= body[i] < 127 for i in range(0, len(body), 2)) \
                and layer.free(o, n) and not code_bytes[o]:
            add(o, n, "usb-descriptor", f'USB string "{body.decode("utf-16le")}"', "USB string descriptor")
    for m in re.finditer(rb"\x04\x03\x09\x04", xcod):
        if layer.free(m.start(), 4) and not code_bytes[m.start()]:
            add(m.start(), 4, "usb-descriptor", "USB language list (English)", "USB string descriptor 0")

    # Bluetooth SDP records (with their HID report descriptors).
    for o in range(len(xcod) - 8):
        if xcod[o] in (0x35, 0x36) and xcod[o + (2 if xcod[o] == 0x35 else 3) : o + (5 if xcod[o] == 0x35 else 6)] == b"\x09\x00\x00":
            try:
                record, end = parse_sdp_element(xcod, o, min(len(xcod), o + 2048))
            except (ValueError, IndexError):
                continue
            if not isinstance(record, list) or len(record) % 2 or not layer.free(o, end - o):
                continue
            attrs = dict(zip(record[0::2], record[1::2]))
            classes = [v[1] for v in attrs.get(1, []) if isinstance(v, tuple)]
            lines, title = [], None
            for key, value in attrs.items():
                lines.append(f"0x{key:04x} {SDP_ATTRS.get(key, '')}: {_sdp_text(value)}"[:300])
            if 0x1200 in classes:
                vid, pid, ver = attrs.get(0x201), attrs.get(0x202), attrs.get(0x203)
                title = f"Bluetooth PnP record {vid:04x}:{pid:04x}" if isinstance(vid, int) and isinstance(pid, int) else "Bluetooth PnP record"
            else:
                name = attrs.get(0x100)
                title = "Bluetooth HID record" + (f' "{name.rstrip(bytes(1)).decode(errors="replace")}"' if isinstance(name, bytes) else "")
            item = add(o, end - o, "bt-sdp-record", title, f"SDP service record, {end - o} bytes", details=lines)
            descriptor = attrs.get(0x206)
            if isinstance(descriptor, list) and descriptor and isinstance(descriptor[0], list) and len(descriptor[0]) == 2:
                raw = descriptor[0][1]
                at = xcod.find(raw, o, end)
                parsed = parse_hid(xcod, at) if at >= 0 else None
                if parsed:
                    inv.add("xcod", at, len(raw), "hid-descriptor", f"HID report descriptor in {title}",
                            f"{len(raw)} bytes (Bluetooth)", details=parsed[1], claim=False, links={"parent": item["id"]})

    # USB HID report descriptors outside the SDP records.
    o = 0
    while o < len(xcod) - 16:
        if xcod[o] in (0x05, 0x06) and layer.free(o, 2):
            parsed = parse_hid(xcod, o)
            if parsed and layer.free(o, parsed[0]):
                add(o, parsed[0], "hid-descriptor", "HID report descriptor", f"{parsed[0]} bytes (USB)", details=parsed[1])
                o += parsed[0]
                continue
        o += 1

    # Lookup tables with known contents.
    known_tables = [
        ("CRC-16/CCITT table", b"".join(struct.pack("<H", bluetrum.crc16(bytes([i]), 0) ) for i in range(256)), "crc16 lookup"),
        ("Bluetrum scrambling LFSR table", struct.pack("<256I", *bluetrum._TABLE), "LFSR (poly 0xA3000000) lookup"),
    ]
    for name, table, fmt in known_tables:
        at = xcod.find(table[:64])
        if at >= 0 and xcod[at : at + len(table)] == table:
            add(at, len(table), "table", name, fmt)
    # SHA-256 and elliptic-curve constants (Bluetooth Secure Simple Pairing).
    p192 = (2**192 - 2**64 - 1).to_bytes(24, "little")
    p256 = (2**256 - 2**224 + 2**192 + 2**96 - 1).to_bytes(32, "little")
    for name, needle, size in (("SHA-256 initial hash values", struct.pack("<8I", 0x6A09E667, 0xBB67AE85, 0x3C6EF372,
                                0xA54FF53A, 0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19), 32),
                               ("SHA-256 round constants", struct.pack("<4I", 0x428A2F98, 0x71374491, 0xB5C0FBCF, 0xE9B5DBA5), 256),
                               ("P-192 field prime", p192, 24), ("P-256 field prime", p256, 32)):
        at = xcod.find(needle)
        if at >= 0 and layer.free(at, size):
            add(at, size, "table", name, "crypto constants", note="Used by the Bluetooth pairing code "
                "(0x1003a404-0x1003b0d2 in V2.21), not by the update code.")

    # Strings outside code (grouped into tables when only NUL padding separates them).
    found = []
    for m in re.finditer(rb"[\x20-\x7e\t\r\n]{4,}\x00", xcod):
        a, b = m.start(), m.end()
        letters = sum(chr(c).isalpha() for c in m.group())
        strong = b - a >= 7 and letters >= (b - a) // 2
        if max(code_bytes[a:b]) <= (1 if strong else 0) and layer.free(a, b - a) and letters >= 3:
            found.append((a, b))
    groups = []
    for a, b in found:
        if groups and a - groups[-1][-1][1] <= 8 and not any(xcod[groups[-1][-1][1]:a]):
            groups[-1].append((a, b))
        else:
            groups.append([(a, b)])
    for g in groups:
        texts = [xcod[a:b - 1].decode("ascii") for a, b in g]
        start, end = g[0][0], g[-1][1]
        while end < len(xcod) and end % 4 and xcod[end] == 0 and layer.free(end, 1):
            end += 1
        fmt = "debug/log format strings" if any("%" in t for t in texts) else "text"
        title = f'"{texts[0][:40]}"' + (f" + {len(texts) - 1} more" if len(texts) > 1 else "")
        add(start, end - start, "string" if len(g) == 1 else "string-table", title, f"{len(g)} ASCII string(s), {fmt}",
            details=[repr(t) for t in texts])

    # Pointer tables (u32 values pointing into code), e.g. jump tables and callbacks.
    def is_code_pointer(v):
        if 0x10000000 <= v < 0x10000000 + len(xcod):
            return True
        return any(base <= v < base + (end - start) for start, end, base, _ in XCOD_MAP[1:4])
    o = 0
    while o + 12 <= len(xcod):
        n = 0
        while o + 4 * (n + 1) <= len(xcod) and is_code_pointer(struct.unpack_from("<I", xcod, o + 4 * n)[0]) \
                and not code_bytes[o + 4 * n] and layer.free(o + 4 * n, 4):
            n += 1
        if n >= 3:
            add(o, 4 * n, "table", f"pointer table ({n} entries)", "u32 addresses into the program",
                details=[" ".join(f"{struct.unpack_from('<I', xcod, o + 4 * i)[0]:08x}" for i in range(min(n, 64)))])
            o += 4 * n
        else:
            o += 4

    # Code (from the Ghidra code map), then fill and leftover data.
    for a, b in code or []:
        start = None
        for i in range(a, b + 1):
            free = i < b and layer.owner[i] is None
            if free and start is None:
                start = i
            elif not free and start is not None:
                add(start, i - start, "code", "code", "RISC-V RV32IMC instructions")
                start = None
    for a, b in list(layer.gaps()):
        _fill_and_data(inv, "xcod", a, b)
    inv.facts["code_map"] = f"tools/data/codemap_{digest}.txt" if code else "none (code shown as data)"


def _fill_and_data(inv, layer_name, a, b):
    data = inv.layers[layer_name].data
    pos = a
    while pos < b:
        value = data[pos]
        run = pos
        while run < b and data[run] == value:
            run += 1
        if value in (0, 0xFF) and run - pos >= 16:
            inv.add(layer_name, pos, run - pos, "fill", f"0x{value:02x} fill", f"{run - pos} bytes")
            pos = run
            continue
        end = pos
        while end < b:
            v = data[end]
            r = end
            while r < b and data[r] == v:
                r += 1
            if v in (0, 0xFF) and r - end >= 16:
                break
            end = r
        chunk = data[pos:end]
        words = len(chunk) // 4
        small = sum(1 for i in range(words) if struct.unpack_from("<I", chunk, 4 * i)[0] < 0x10000)
        guess = "mostly small 32-bit numbers (table or settings)" if words >= 4 and small / words > 0.75 else \
            "byte data" if entropy(chunk) < 5 else "dense data or undecoded code"
        inv.add(layer_name, pos, end - pos, "data", "unidentified data", f"{end - pos} bytes, entropy {entropy(chunk):.2f}",
                details=[guess])
        pos = end


# --------------------------------------------------------------------------- XRES and boot

_MP3_KBPS = {1: 8, 2: 16, 3: 24, 4: 32, 5: 40, 6: 48, 7: 56, 8: 64, 9: 80, 10: 96, 11: 112, 12: 128, 13: 144, 14: 160}
_MP3_RATE = {0: 22050, 1: 24000, 2: 16000}
PROMPT_HEAD = 64      # first bytes of a prompt, masked with a key that is not recovered
PROMPT_BLOCK = 512    # the masking key changes at the first frame on or after each block


def _mp3_frame_length(head):
    """Length of an MPEG-2 Layer III frame starting with ``head``, or None."""
    if len(head) < 3 or head[0] != 0xFF or (head[1] & 0xF6) != 0xF2:
        return None
    rate, freq, pad = head[2] >> 4, (head[2] >> 2) & 3, (head[2] >> 1) & 1
    if rate not in _MP3_KBPS or freq not in _MP3_RATE:
        return None
    return 72 * _MP3_KBPS[rate] * 1000 // _MP3_RATE[freq] + pad


def _unmask(blob, pos, size, key):
    return bytes(blob[i] ^ key[i % 4] for i in range(pos, pos + size))


def _key_for(blob, pos, head):
    key = bytearray(4)
    for i in range(4):
        key[(pos + i) % 4] = blob[pos + i] ^ head[i]
    return bytes(key)


def _frames_from(blob, end, pos, key, limit=4):
    count = 0
    while count < limit and pos + 4 <= end:
        length = _mp3_frame_length(_unmask(blob, pos, 4, key))
        if not length:
            break
        pos += length
        count += 1
    return count if pos + 4 <= end else limit


def decode_prompt(blob):
    """Unmask a voice prompt; returns (MPEG audio bytes, first frame header) or None.

    Each prompt is an MPEG-2 Layer III stream. From byte 64 on, its frames are
    XORed with a repeating 32-bit key that changes at the first frame starting
    on or after every 512 bytes. The first key follows from the run of
    identical words at the end of the clip and the silent first frame; the
    later ones from the frame header, which repeats. The first 64 bytes use a
    key of their own and are left out (players skip them anyway)."""
    end = len(blob.rstrip(b"\0"))
    end -= end % 4
    if end < PROMPT_HEAD + 8:
        return None
    tail = blob[end - 4 : end]
    seen = _unmask(blob, PROMPT_HEAD, 2, tail)
    key = bytes(t ^ m for t, m in zip(tail, bytes([seen[0] ^ 0xFF, seen[1] ^ 0xF3]) * 2))
    first = _unmask(blob, PROMPT_HEAD, 4, key)
    if not _mp3_frame_length(first):
        return None
    heads = (first, first[:2] + bytes([first[2] ^ 2]) + first[3:])
    out, pos, boundary = bytearray(), PROMPT_HEAD, PROMPT_HEAD + PROMPT_BLOCK
    while pos + 4 <= end:
        if pos >= boundary:
            key = max((_key_for(blob, pos, h) for h in heads), key=lambda k: _frames_from(blob, end, pos, k))
            while boundary <= pos:
                boundary += PROMPT_BLOCK
        length = _mp3_frame_length(_unmask(blob, pos, 4, key))
        if not length:
            return None
        out += _unmask(blob, pos, min(length, end - pos), key)
        pos += length
    return bytes(out), first


def scan_xres(inv, xres, xcod_digest):
    inv.layer("xres", xres, "Resource section (XRES, descrambled)")
    entries = bluetrum.parse_resources(xres)
    inv.add("xres", 0, 32 + 32 * len(entries), "config", "resource directory ('ENTR')",
            f"{len(entries)} entries: name[24], address (0x11000000 + offset), size",
            details=[f"{n}: offset 0x{o:x}, {s} bytes" for n, o, s in entries])
    unused = RESOURCES_UNUSED if xcod_digest in KNOWN_BUILDS else "Use by the code not checked for this build."
    for name, offset, size in entries:
        blob = xres[offset : offset + size]
        details = [f"address 0x{XRES_BASE + offset:08x}", f"entropy {entropy(blob):.2f}" if size else "size 0"]
        preview = None
        if name.endswith(".eq"):
            kind = "eq-preset"
            fmt = f"Bluetrum EQ preset, header {blob[:4].hex(' ')}"
        else:
            kind = "audio"
            fmt = "empty entry (no data)"
            decoded = decode_prompt(blob) if size else None
            if decoded:
                audio, head = decoded
                fmt = (f"voice prompt, MPEG-2 Layer III, {_MP3_RATE[(head[2] >> 2) & 3]} Hz, "
                       f"{_MP3_KBPS[head[2] >> 4]} kbit/s, {'mono' if head[3] >> 6 == 3 else 'stereo'}, masked")
                preview = f"files/xres_{name.rsplit('.', 1)[0]}_decoded.mp3"
                inv.files[preview] = audio
                details.append(f"decoded: {len(audio)} bytes of frames from byte {PROMPT_HEAD} "
                               f"(the first {PROMPT_HEAD} bytes are not decoded)")
            elif size:
                fmt = "voice prompt, masked MPEG audio (this clip does not decode with the mono prompt key scheme)"
        if size:
            inv.files[f"files/xres_{name}.bin"] = blob
            preview = preview or f"files/xres_{name}.bin"
        inv.add("xres", offset, size, kind, name, fmt, note=unused, preview=preview, details=details)
    for a, b in list(inv.layers["xres"].gaps()):
        _fill_and_data(inv, "xres", a, b)


def scan_boot(inv, boot):
    inv.layer("boot", boot, "Boot code (descrambled)")
    inv.add("boot", 0, len(boot), "code", "boot code", f"RISC-V, loaded and run at 0x{BOOT_BASE:x} before the firmware",
            details=["Identical in V2.21 and V1 2.56; contains no cryptographic constants.",
                     "Calls mask-ROM routines at 0x80064, 0x8007c, 0x84000, 0x8401c, 0x8402c, 0x84040."])


# --------------------------------------------------------------------------- locations and entry point

def locate(inv, item, fot_offset_in_exe, sections, config, boot_offset):
    """All places an item's first byte can be found: per layer offset plus run-time address."""
    loc = {item["layer"]: item["start"]}
    start = item["start"]
    if item["layer"] == "xcod":
        sec = sections["XCOD"]
        loc["fot"] = sec["offset"] + sec["header_size"] + start
        loc["address"] = xcod_address(start)
        loc["stored"] = "scrambled"
    elif item["layer"] == "xres":
        sec = sections["XRES"]
        loc["fot"] = sec["offset"] + sec["header_size"] + start
        loc["address"] = XRES_BASE + start
        loc["stored"] = "scrambled"
    elif item["layer"] == "boot":
        loc["fot"] = config + boot_offset + start
        loc["address"] = BOOT_BASE + start
        loc["stored"] = "scrambled"
    if "fot" in loc and fot_offset_in_exe is not None:
        loc["updater"] = fot_offset_in_exe + loc["fot"]
    elif item["layer"] == "fot" and fot_offset_in_exe is not None:
        loc["updater"] = fot_offset_in_exe + start
    return loc


def build(data, source_name="input"):
    """Return an Inventory for an updater .exe or a raw FOT image."""
    import firmware_tool

    inv = Inventory()
    inv.facts["source"] = source_name
    inv.facts["source_sha256"] = hashlib.sha256(data).hexdigest()
    fot_in_exe = None
    if data[:2] == b"MZ":
        fot_in_exe, image = firmware_tool.extract_image(data)
        scan_updater(inv, data, fot_in_exe, len(image))
    else:
        image = firmware_tool.load_fot(data)
        image = image[: struct.unpack_from("<I", image, 4)[0] + 8]
    unpacked = bluetrum.unpack_fot(image)
    inv.facts.update(chip=unpacked["chip"], hardware_id=unpacked["hardware_id"], version=unpacked["version"])
    inv.checks = [dict(name=k, stored=v["stored"], computed=v["computed"]) for k, v in unpacked["checksums"].items()]
    config = scan_fot(inv, image, unpacked)
    sections = unpacked["sections"]
    scan_xcod(inv, sections["XCOD"]["data"])
    scan_xres(inv, sections["XRES"]["data"], hashlib.sha256(sections["XCOD"]["data"]).hexdigest()[:16])
    scan_boot(inv, unpacked["boot"])
    _, boot_offset, _ = _decoded_flash_header(image, config)
    for item in inv.items:
        item["loc"] = locate(inv, item, fot_in_exe, sections, config, boot_offset)
    return inv


def summary(inv):
    """Counts and bytes per kind, per layer (leaf items only)."""
    out = {}
    for item in inv.items:
        if item["container"] or item["kind"] == "patch-site" or item["links"].get("parent") is not None:
            continue
        layer = out.setdefault(item["layer"], {})
        count, size = layer.get(item["kind"], (0, 0))
        layer[item["kind"]] = (count + 1, size + item["size"])
    return out
