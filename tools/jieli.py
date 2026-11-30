"""JieLi (AC69xx / BR25) firmware containers: UFW update files and raw flash images.

Clean-room implementation of the formats documented by
https://github.com/kagaimiq/jielie (datafmt/newfw.md, jlfs.md).

* ENC: an LFSR keystream (CRC-16/CCITT feedback) XORed over the data;
  key 0xFFFF for headers.
* CRC: CRC-16/CCITT, initial value 0.
* UFW: 0x40-byte header + 0x50-byte entries (each ENC-ciphered), payloads.
* Flash: 32-byte flash header, JLFS entries; the app area is ciphered in
  32-byte blocks with ``chipkey ^ ((offset - app_base) >> 2)``.

Both ciphers are plain XOR keystreams, so changes are written back as
``raw ^ old_plain ^ new_plain`` without re-deriving keystreams.
"""

import struct


def crc16(data, init=0):
    crc = init & 0xFFFF
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def enc(buf, offset, size, key=0xFFFF):
    for i in range(size):
        buf[offset + i] ^= key & 0xFF
        key = ((key << 1) ^ (0x1021 if key & 0x8000 else 0)) & 0xFFFF


def sfc(buf, offset, size, base, key):
    for i in range(0, size, 32):
        enc(buf, offset + i, min(size - i, 32), key ^ ((offset + i - base) >> 2))


def chipkey_decode(blob):
    total = sum(blob[:16]) & 0xFF
    total = 0xAA if total >= 0xE0 else (0x55 if total <= 0x10 else total)
    key = 0
    for i in range(16):
        if (blob[16 + i] ^ blob[15 - i]) < total:
            key |= 1 << i
    return key


def _cstr(raw):
    return raw.split(b"\0", 1)[0].decode("ascii", "replace")


# --- UFW -----------------------------------------------------------------

def load_ufw(data):
    """Parse a UFW file; returns (chip name, entries). Entries keep their raw slot offset."""
    header = bytearray(data[:0x40])
    enc(header, 0, 0x40)
    header_crc, list_crc, _, count = struct.unpack_from("<HHIH", header)
    if crc16(header[2:0x40]) != header_crc:
        raise ValueError("not a JieLi UFW file (header CRC mismatch)")
    raw_entries = data[0x40 : 0x40 + count * 0x50]
    if crc16(raw_entries) != list_crc:
        raise ValueError("UFW entry list CRC mismatch")
    chip = _cstr(bytes(header[0x10:0x40]))
    entries = []
    for index in range(count):
        entry = bytearray(raw_entries[index * 0x50 : (index + 1) * 0x50])
        enc(entry, 0, 0x50)
        kind, number, crc, _, offset, size, _ = struct.unpack_from("<HHHHIII", entry)
        name = _cstr(bytes(entry[0x40:0x50]))
        entries.append(dict(slot=index, kind=kind, number=number, crc=crc, offset=offset, size=size, name=name))
    return chip, entries


def replace_ufw_payloads(data, payloads):
    """Return a UFW with some payloads ({entry name: bytes, same size}) replaced, CRCs updated.

    The trailing ``tail.bin`` block (40 bytes, apparently a signature) is
    kept as it is; JieLi's PC tool may or may not check it.
    """
    out = bytearray(data)
    _, entries = load_ufw(data)
    by_name = {e["name"]: e for e in entries}
    for name, payload in payloads.items():
        entry = by_name.get(name)
        if entry is None:
            raise ValueError(f"UFW has no entry {name!r}")
        if len(payload) != entry["size"]:
            raise ValueError(f"{name}: size must stay {entry['size']}")
        out[entry["offset"] : entry["offset"] + entry["size"]] = payload
        slot = 0x40 + entry["slot"] * 0x50
        plain = bytearray(out[slot : slot + 0x50])
        enc(plain, 0, 0x50)
        struct.pack_into("<H", plain, 4, crc16(payload))
        enc(plain, 0, 0x50)
        out[slot : slot + 0x50] = plain
    header = bytearray(out[:0x40])
    enc(header, 0, 0x40)
    count = struct.unpack_from("<H", header, 8)[0]
    struct.pack_into("<H", header, 2, crc16(out[0x40 : 0x40 + count * 0x50]))
    struct.pack_into("<H", header, 0, crc16(header[2:0x40]))
    enc(header, 0, 0x40)
    out[:0x40] = header
    return bytes(out)


def ufw_payload(data, name):
    for entry in load_ufw(data)[1]:
        if entry["name"] == name:
            return data[entry["offset"] : entry["offset"] + entry["size"]]
    raise ValueError(f"UFW has no entry {name!r}")


def flash_payload_names(data):
    """Names of the UFW payloads that are flash images (flash.bin, flash2.bin, ...)."""
    return [e["name"] for e in load_ufw(data)[1] if e["name"].startswith("flash") and e["size"] >= 0x10000]


# --- flash images --------------------------------------------------------

class Entry:
    """A 32-byte JLFS entry: crc16 of the next 30 bytes, then the fields."""

    def __init__(self, buf, offset):
        header_crc, body = struct.unpack_from("<H30s", buf, offset)
        if crc16(body) != header_crc:
            raise ValueError(f"JLFS entry CRC mismatch at 0x{offset:x}")
        self.header = offset
        self.crc, self.offset, self.size, self.flags, _, self.index, raw = struct.unpack("<HIIBBH16s", body)
        self.name = _cstr(raw)


def _flash_base(raw):
    for offset in (0, 0x1000, 0x10000):
        head = bytearray(raw[offset : offset + 32])
        enc(head, 0, 32)
        stored = head[0] | head[1] << 8
        if stored and crc16(head[2:]) == stored:
            return offset
    raise ValueError("JieLi flash header not found")


def open_flash(raw):
    """Decode a JieLi flash image far enough to reach ``app.bin``.

    Returns dict(plain=bytearray (decoded copy), app=(offset, size),
    app_entry=entry offset, area_entry=entry offset, area=(start, end)).
    """
    buf = bytearray(raw)
    base = _flash_base(buf)
    chipkey = app_base = None
    offset = base + 32
    while True:
        enc(buf, offset, 32)
        entry = Entry(buf, offset)
        if entry.name == "isd_config.ini":
            blob = buf[base + entry.offset : base + entry.offset + 34]
            if crc16(blob[:32]) == struct.unpack_from("<H", blob, 32)[0]:
                chipkey = chipkey_decode(blob[:32])
        if entry.flags == 0x81 and entry.name == "app_dir_head":
            app_base = base + entry.offset
        offset += 32
        if entry.index != 0 or offset > base + 0x1000:
            break
    if chipkey is None or app_base is None:
        raise ValueError("isd_config.ini or app_dir_head not found")
    # The app area: area entry, then its directory, then the data; all SFC-ciphered.
    sfc(buf, app_base, 32, app_base, chipkey)
    area = Entry(buf, app_base)
    end = app_base + area.size
    sfc(buf, app_base + 32, end - app_base - 32, app_base, chipkey)
    app_entry = None
    pos = app_base + 32
    while pos < app_base + (area.offset & 0xFFFF):
        entry = Entry(buf, pos)
        if entry.name == "app.bin":
            app_entry = entry
        pos += 32
        if entry.index:
            break
    if app_entry is None:
        raise ValueError("app.bin not found in the app area")
    return dict(plain=buf, app=(app_base + app_entry.offset, app_entry.size), app_entry=app_entry.header,
                area_entry=app_base, area=(app_base + 32, end))


def replace_app(raw, new_app):
    """Return the raw flash image with ``app.bin`` replaced (same size) and its CRCs fixed."""
    info = open_flash(raw)
    plain = info["plain"]
    old = bytes(plain)
    start, size = info["app"]
    if len(new_app) != size:
        raise ValueError(f"app.bin must stay {size} bytes")
    plain[start : start + size] = new_app
    # app.bin entry, then the area entry whose CRC covers directory + app.
    struct.pack_into("<H", plain, info["app_entry"] + 2, crc16(new_app))
    struct.pack_into("<H", plain, info["app_entry"], crc16(plain[info["app_entry"] + 2 : info["app_entry"] + 32]))
    a0, a1 = info["area"]
    struct.pack_into("<H", plain, info["area_entry"] + 2, crc16(plain[a0:a1]))
    struct.pack_into("<H", plain, info["area_entry"], crc16(plain[info["area_entry"] + 2 : info["area_entry"] + 32]))
    lo, hi = info["area_entry"], a1
    delta = int.from_bytes(old[lo:hi], "little") ^ int.from_bytes(plain[lo:hi], "little")
    patched = (int.from_bytes(raw[lo:hi], "little") ^ delta).to_bytes(hi - lo, "little")
    return bytes(raw[:lo]) + patched + bytes(raw[hi:])


def read_app(raw):
    info = open_flash(raw)
    start, size = info["app"]
    app = bytes(info["plain"][start : start + size])
    plain = info["plain"]
    stored = struct.unpack_from("<H", plain, info["app_entry"] + 2)[0]
    if crc16(app) != stored:
        raise ValueError("app.bin CRC mismatch")
    a0, a1 = info["area"]
    if crc16(plain[a0:a1]) != struct.unpack_from("<H", plain, info["area_entry"] + 2)[0]:
        raise ValueError("app area CRC mismatch")
    return app
