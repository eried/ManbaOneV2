"""Bluetrum (AB532x "EPIC") FOT update image parsing and descrambling.

The Manba One V2 main chip (marked ZC32RF1M) reports the Bluetrum chip code
name EPIC in its boot header. Its FOT sections use Bluetrum's public LFSR
scrambling, documented by https://github.com/kagaimiq/bluetrum-tools:

* every 512-byte block is XORed with an LFSR keystream seeded with
  ``section_key ^ block_crc``;
* ``block_crc`` is stored in the section header and equals
  ``crc16_ccitt(plain_block, init=block_index + 1)``;
* XRES uses ``section_key = 0``; XCOD uses a per-product code key.

The LFSR is linear, so the XCOD code key is recovered from zero-filled
plaintext and accepted only if it makes every block CRC verify.
"""

import binascii
import functools
import struct
from collections import Counter

MAGIC_LVMG = 0x474D564C  # flash header and boot code
MAGIC_XAPP = 0x50504158  # region table (and part of the XCOD key)
BLOCK = 512


def crc16(data, init=0xFFFF):
    """CRC-16/CCITT (poly 0x1021, MSB first, no reflection, no final XOR)."""
    return binascii.crc_hqx(bytes(data), init & 0xFFFF)       # the same CRC, in C


def _lfsr_table():
    table = []
    for value in range(256):
        for _ in range(8):
            value = (value >> 1) ^ (0xA3000000 if value & 1 else 0)
        table.append(value)
    return table


_TABLE = _lfsr_table()


def lfsr_xor(buf, offset, size, key):
    """XOR ``buf[offset:offset+size]`` in place with the keystream for ``key``."""
    table = _TABLE
    for i in range(offset, offset + size):
        buf[i] ^= key & 0xFF
        key = (key >> 8) ^ table[key & 0xFF]
    return key


@functools.lru_cache(maxsize=None)
def _one_bit_streams(size):
    """The keystreams of the 32 one-bit keys, as integers."""
    out = []
    for bit in range(32):
        buf = bytearray(size)
        lfsr_xor(buf, 0, size, 1 << bit)
        out.append(int.from_bytes(buf, "little"))
    return out


def keystream(key, size):
    """The LFSR is linear: a key's stream is the XOR of the streams of its bits."""
    value = 0
    for bit, stream in enumerate(_one_bit_streams(size)):
        if key >> bit & 1:
            value ^= stream
    return value.to_bytes(size, "little")


def tag_name(raw):
    return bytes(b & 0x7F for b in raw).rstrip(b"\0").decode("ascii", "replace")


class Section:
    """An XCOD/XRES section: 16-byte header, block CRC list, scrambled data."""

    def __init__(self, image, offset):
        header, header_crc = struct.unpack_from("<14sH", image, offset)
        if crc16(header) != header_crc:
            raise ValueError(f"section header CRC mismatch at 0x{offset:x}")
        raw, self.header_size, self.data_size, self.flags = struct.unpack_from("<4sIIH", image, offset)
        if self.data_size % BLOCK:
            raise ValueError(f"section at 0x{offset:x} is not a whole number of blocks")
        self.name = tag_name(raw)
        self.offset = offset
        self.data_offset = offset + self.header_size
        self.blocks = self.data_size // BLOCK
        if 16 + self.blocks * 2 > self.header_size:
            raise ValueError(f"section at 0x{offset:x} has no room for its block CRCs")
        self.block_crcs = struct.unpack_from(f"<{self.blocks}H", image, offset + 16)
        self.end = self.data_offset + self.data_size

    def unmasked_blocks(self, image):
        """Blocks with only the per-block (``block_crc``) keystream removed."""
        out = []
        for index, block_crc in enumerate(self.block_crcs):
            start = self.data_offset + index * BLOCK
            out.append(_xor(image[start : start + BLOCK], keystream(block_crc, BLOCK)))
        return out


def _xor(a, b):
    n = min(len(a), len(b))
    return (int.from_bytes(a[:n], "little") ^ int.from_bytes(b[:n], "little")).to_bytes(n, "little")


def _verify(blocks, crcs, key):
    stream = keystream(key, BLOCK)
    return all(crc16(_xor(block, stream), index + 1) == crc for index, (block, crc) in enumerate(zip(blocks, crcs)))


def _solve_key(chunk, offset):
    """Find the 32-bit key whose keystream equals ``chunk`` at ``offset`` (GF(2) elimination)."""
    columns = [int.from_bytes(keystream(1 << bit, offset + len(chunk))[offset:], "little") for bit in range(32)]
    basis = {}
    for bit, column in enumerate(columns):
        vector, combo = column, 1 << bit
        for pivot in sorted(basis, reverse=True):
            if vector >> pivot & 1:
                vector ^= basis[pivot][0]
                combo ^= basis[pivot][1]
        if vector:
            basis[vector.bit_length() - 1] = (vector, combo)
    vector, combo = int.from_bytes(chunk, "little"), 0
    for pivot in sorted(basis, reverse=True):
        if vector >> pivot & 1:
            vector ^= basis[pivot][0]
            combo ^= basis[pivot][1]
    return None if vector else combo


def recover_key(section, image, hint=None):
    """Return the section key, verified against every block CRC."""
    blocks = section.unmasked_blocks(image)
    candidates = [0] + ([hint] if hint is not None else [])
    for key in candidates:
        if _verify(blocks, section.block_crcs, key):
            return key
    # Zero-filled plaintext leaves the bare keystream; the most common
    # 16-byte chunk at a given offset across blocks is usually exactly that.
    tried = set(candidates)
    for offset in range(0, BLOCK, 16):
        chunk, count = Counter(block[offset : offset + 16] for block in blocks).most_common(1)[0]
        if count < 2:
            continue
        key = _solve_key(chunk, offset)
        if key is None or key in tried:
            continue
        tried.add(key)
        if _verify(blocks, section.block_crcs, key):
            return key
    raise ValueError(f"could not recover the {section.name} key")


def descramble(section, image, key):
    stream = keystream(key, BLOCK)
    return b"".join(_xor(block, stream) for block in section.unmasked_blocks(image))


def parse_tags(image, start=0x54, end=0x200):
    tags = {}
    offset = start
    while offset + 8 <= end:
        raw, size = struct.unpack_from("<4sI", image, offset)
        if raw == bytes(4) or offset + 8 + size > end:
            break
        tags[tag_name(raw)] = (offset + 8, image[offset + 8 : offset + 8 + size])
        offset += 8 + size
    return tags


def parse_resources(blob, base=0x11000000):
    """Parse an XRES 'ENTR' table; returns [(name, offset, size)]."""
    magic, _, count = struct.unpack_from("<4s24sI", blob, 0)
    if tag_name(magic) != "ENTR":
        raise ValueError("resource table magic mismatch")
    entries = []
    for index in range(count):
        raw, address, size = struct.unpack_from("<24sII", blob, 32 + index * 32)
        name = raw.split(b"\0", 1)[0].decode("ascii", "replace")
        offset = address - base
        if offset < 0 or offset + size > len(blob):
            raise ValueError(f"resource {name!r} lies outside the blob")
        entries.append((name, offset, size))
    return entries


def parse_flash_header(image, offset):
    """Decode the boot header, boot code and region table stored at ``offset``."""
    header = bytearray(image[offset : offset + 0x100])
    lfsr_xor(header, 0, 0x40, MAGIC_LVMG)
    body, header_crc = struct.unpack_from("<62sH", header)
    if crc16(body) != header_crc:
        raise ValueError("flash header CRC mismatch")
    magic, chip, load, entry, boot_offset, boot_size, boot_crc = struct.unpack_from("<4s8sIIIIH", header)
    boot = bytearray(image[offset + boot_offset : offset + boot_offset + boot_size])
    for block in range(0, boot_size, BLOCK):
        key = MAGIC_LVMG ^ (0x00010001 * boot_crc) ^ (((boot_offset + block) >> 9) - 1)
        lfsr_xor(boot, block, min(BLOCK, boot_size - block), key)
    table_crc, = struct.unpack_from("<H", header, 0x80)
    lfsr_xor(header, 0x40, 0x40, MAGIC_XAPP ^ (0x00010001 * table_crc))
    regions = []
    for entry_offset in range(0x40, 0x80, 0x10):
        start, size, _, crc, kind, flags = struct.unpack_from("<IIIHBB", header, entry_offset)
        if size:
            regions.append(dict(flash_offset=start, size=size, crc=crc, kind=kind, flags=flags))
    return dict(
        magic=magic.hex(),
        chip=chip.rstrip(b"\0\x01").decode("ascii", "replace"),
        boot_load=load,
        boot_entry=entry,
        boot_crc=boot_crc,
        boot_crc_ok=crc16(boot) == boot_crc,
        region_table_crc_ok=crc16(header[0x40:0x80]) == table_crc,
        regions=regions,
        boot=bytes(boot),
    )


def scramble(section, plain, key):
    """Inverse of :func:`descramble`; returns (scrambled data, block CRC list)."""
    if len(plain) != section.data_size:
        raise ValueError(f"{section.name} must stay {section.data_size} bytes (got {len(plain)})")
    stream = keystream(key, BLOCK)
    out, crcs = bytearray(), []
    for index in range(section.blocks):
        block = plain[index * BLOCK : (index + 1) * BLOCK]
        crc = crc16(block, index + 1)
        out += _xor(_xor(block, stream), keystream(crc, BLOCK))
        crcs.append(crc)
    return bytes(out), crcs


def _masked_boot_block(config, start):
    """A 512-byte block of the flash header with device-specific bytes zeroed.

    The device keeps some bytes (e.g. its Bluetooth address) across updates; a
    ``cb d0`` record at +0x84 lists them as (id, offset from +0x100, length),
    and the update check zeroes them before computing the CRC.

    On the device this CRC is compared with its *current* flash header: equal
    CRCs mean the same firmware is already installed and the update is refused
    (error 1, "no update"), so a modified image is accepted.
    """
    block = bytearray(config[start : start + BLOCK])
    if config[0x84:0x86] == b"\xcb\xd0" and config[0x87] <= 2:
        count = config[0x87]
        if sum(config[0x86 : 0x88 + count * 5]) & 0xFF == 0:
            for index in range(count):
                _, offset, length = struct.unpack_from("<HHB", config, 0x88 + index * 5)
                for i in range(length):
                    position = 0x100 + offset + i - start
                    if 0 <= position < BLOCK:
                        block[position] = 0
    return bytes(block)


def fot_checksums(image):
    """Recompute every FOT header checksum the device verifies.

    Matches the device-side parser (Manba V2.21 XCOD, 0x1001c23a):
    INFO+0x28/+0x2a are CRC16s of the two 512-byte halves of the flash header
    area, INFO+0x2c covers the sections, INFO+0x2e the whole flash header
    area, and the u16 at 0xFE covers the first 0xFE header bytes.
    """
    image = bytearray(image)
    tags = parse_tags(image)
    data_start, _, directory, config = struct.unpack_from("<4I", tags["DATA"][1])
    info = tags["INFO"][0]
    size = len(image)
    area = image[config:size]
    struct.pack_into(
        "<4H", image, info + 0x28,
        crc16(_masked_boot_block(area, 0)), crc16(_masked_boot_block(area, BLOCK)),
        crc16(image[data_start:directory]), crc16(area),
    )
    struct.pack_into("<H", image, 0xFE, crc16(image[:0xFE]))
    image[directory : directory + 0x200] = image[:0x200]
    return bytes(image)


def repack_fot(image, replacements):
    """Rebuild a FOT image with new plaintext for some sections.

    ``replacements`` maps a section name (``"XCOD"``/``"XRES"``) to its new
    plaintext, which must keep the original size. Untouched sections, the
    boot code and the device key are kept as they are; every CRC that the
    device or its boot code checks is recomputed.
    """
    original = unpack_fot(image)
    size = original["size"]
    out = bytearray(image[:size])
    tags = parse_tags(out)
    data_start, _, directory, config = struct.unpack_from("<4I", tags["DATA"][1])
    unknown = set(replacements) - set(original["sections"])
    if unknown:
        raise ValueError(f"no such section(s): {', '.join(sorted(unknown))}")
    offset = data_start
    plains = {}
    while offset < directory:
        section = Section(out, offset)
        info = original["sections"][section.name]
        plain = replacements.get(section.name, info["data"])
        data, crcs = scramble(section, plain, info["key"])
        out[section.data_offset : section.end] = data
        struct.pack_into(f"<{len(crcs)}H", out, section.offset + 16, *crcs)
        plains[section.name] = plain + bytes(info["padding"])
        if info["padding"]:
            break
        offset = section.end
    # Region table: plain CRC of each flash region, then re-encrypt.
    header = bytearray(out[config : config + 0x100])
    table_crc, = struct.unpack_from("<H", header, 0x80)
    table = bytearray(header[0x40:0x80])
    lfsr_xor(table, 0, 0x40, MAGIC_XAPP ^ (0x00010001 * table_crc))
    for entry in range(0, 0x40, 0x10):
        start, length, _, _, kind, _ = struct.unpack_from("<IIIHBB", table, entry)
        if not length:
            continue
        name = "XCOD" if kind == 0 else "XRES"
        if name in plains:
            # The region CRC also covers the zero padding after the section.
            if len(original["sections"][name]["data"]) != length:
                raise ValueError(f"flash region {name} size mismatch")
            struct.pack_into("<H", table, entry + 12, crc16(plains[name]))
    table_crc = crc16(table)
    lfsr_xor(table, 0, 0x40, MAGIC_XAPP ^ (0x00010001 * table_crc))
    out[config + 0x40 : config + 0x80] = table
    struct.pack_into("<H", out, config + 0x80, table_crc)
    return fot_checksums(out)


def problems(result):
    """List every failed check in an :func:`unpack_fot` result (empty = all good)."""
    found = [f"FOT {name} checksum" for name, v in result["checksums"].items() if v["stored"] != v["computed"]]
    flash = result["flash_header"]
    if not flash["boot_crc_ok"]:
        found.append("boot code CRC")
    if not flash["region_table_crc_ok"]:
        found.append("region table CRC")
    found += [f"flash region {r.get('section', '?')} CRC" for r in flash["regions"] if not r.get("crc_ok")]
    return found


def unpack_fot(image):
    """Fully decode a Manba-style FOT image. Returns a dict with plaintext parts."""
    if image[:4] != b"FOT\0":
        raise ValueError("not a FOT image")
    size = struct.unpack_from("<I", image, 4)[0] + 8
    image = image[:size]
    tags = parse_tags(image)
    if "DATA" not in tags or "INFO" not in tags:
        raise ValueError("FOT header lacks INFO/DATA tags")
    data_start, data_size, directory, config = struct.unpack_from("<4I", tags["DATA"][1])
    info = tags["INFO"][1]
    result = dict(
        size=size,
        chip=info[:4].decode("ascii", "replace"),
        hardware_id=info[0x14:0x24].hex(),
        version=struct.unpack_from("<I", info, 0x24)[0],
        tags={name: value.hex() for name, (_, value) in tags.items()},
        sections={},
    )
    # Every checksum the device-side update parser verifies (see fot_checksums).
    stored = struct.unpack_from("<4H", info, 0x28) + struct.unpack_from("<H", image, 0xFE)
    area = image[config:size]
    computed = (
        crc16(_masked_boot_block(area, 0)), crc16(_masked_boot_block(area, BLOCK)),
        crc16(image[data_start:directory]), crc16(area), crc16(image[:0xFE]),
    )
    names = ("flash_header_block0", "flash_header_block1", "sections", "flash_header", "header")
    result["checksums"] = {
        name: dict(stored=s, computed=c) for name, s, c in zip(names, stored, computed)
    }
    result["checksums"]["header_copy"] = dict(
        stored=int(image[directory : directory + 0x200] == image[:0x200]), computed=1
    )
    flash = parse_flash_header(image, config)
    result["flash_header"] = {k: v for k, v in flash.items() if k != "boot"}
    result["boot"] = flash["boot"]
    offset = data_start
    last = None
    while offset < directory:
        section = Section(image, offset)
        # Seen for Manba V2.21; anything else is recovered from the data.
        hint = 0xC4816401 if section.name == "XCOD" else None
        key = recover_key(section, image, hint)
        plain = descramble(section, image, key)
        last = result["sections"][section.name] = dict(
            offset=section.offset, header_size=section.header_size, data_size=section.data_size,
            flags=section.flags, key=key, data=plain, padding=0,
        )
        offset = section.end
        # The last section is padded to a 4 KiB flash boundary; the padding
        # blocks have their own CRC entries and descramble to zeros.
        if offset < directory and image[offset : offset + 4] not in (b"\xd8\xc3\xcf\xc4", b"\xd8\xd2\xc5\xd3"):
            last["padding"] = directory - offset
            break
    for region in flash["regions"]:
        name = "XCOD" if region["kind"] == 0 else "XRES"
        if name in result["sections"]:
            section = result["sections"][name]
            region["section"] = name
            region["crc_ok"] = crc16(section["data"] + bytes(section["padding"])) == region["crc"]
    return result
