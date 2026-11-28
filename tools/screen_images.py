"""Images in the ZhiXu/JieLi screen firmware (the screen board's ``app.bin``).

Format, worked out from the Anbernic RG G01 LCD firmware (same OEM, 320x240
screen). Images are stored back to back; each one is:

* u16 LE width;
* u16 LE ``kind << 14 | height``;
* kind 3 (RLE): ``height`` u16 LE row lengths in 16-bit words, then the rows.
  In a row, the word ``00 00`` starts a run (colour as big-endian RGB565, then
  a u16 LE count); any other word is one big-endian RGB565 pixel. Black
  (``0x0000``) can therefore only appear in runs;
* kind 1 (raw): ``width * height`` big-endian RGB565 pixels.

The firmware code refers to images by fixed addresses, so a replacement must
stay in place: :func:`encode` fits the image into the original byte budget
(reducing colour depth if needed) and pads the rest.
"""

import struct

RLE, RAW = 3, 1


def _header(data, offset):
    if offset + 4 > len(data):
        return None
    width, field = struct.unpack_from("<HH", data, offset)
    kind, height = field >> 14, field & 0x3FFF
    if not (0 < width <= 1024 and 0 < height <= 1024) or kind not in (RLE, RAW):
        return None
    return width, height, kind


def _decode_row(data, pos, end, width):
    """Return pixels of one RLE row, or None if it does not decode to ``width``."""
    out = []
    while pos < end:
        value = data[pos] << 8 | data[pos + 1]
        if value == 0:
            if pos + 6 > end:
                return None
            colour = data[pos + 2] << 8 | data[pos + 3]
            out.extend([colour] * (data[pos + 4] | data[pos + 5] << 8))
            pos += 6
        else:
            out.append(value)
            pos += 2
        if len(out) > width:
            return None
    return out if len(out) == width and pos == end else None


def parse_image(data, offset):
    """Decode the image at ``offset``: dict(width, height, kind, pixels, end) or None."""
    head = _header(data, offset)
    if head is None:
        return None
    width, height, kind = head
    if kind == RAW:
        end = offset + 4 + width * height * 2
        if end > len(data):
            return None
        pixels = list(struct.unpack_from(f">{width * height}H", data, offset + 4))
        return dict(offset=offset, width=width, height=height, kind=kind, pixels=pixels, end=end)
    table = offset + 4
    if table + 2 * height > len(data):
        return None
    lengths = struct.unpack_from(f"<{height}H", data, table)
    pos = table + 2 * height
    pixels = []
    for length in lengths:
        end = pos + 2 * length
        if end > len(data):
            return None
        row = _decode_row(data, pos, end, width)
        if row is None:
            return None
        pixels.extend(row)
        pos = end
    return dict(offset=offset, width=width, height=height, kind=kind, pixels=pixels, end=pos)


def find_images(data, start=None):
    """Return the chain of images (list of dicts) starting at ``start``.

    Without ``start``, the first offset from which at least 50 images chain
    without a gap is used.
    """
    if start is None:
        start = find_image_area(data)
    images, offset = [], start
    while True:
        image = parse_image(data, offset)
        if image is None and images:
            # A replaced image smaller than the original leaves zero padding.
            skip = offset
            while skip < len(data) - 1 and data[skip] == 0 and data[skip + 1] == 0 and skip - offset < 0x40000:
                skip += 2
            if skip > offset:
                image = parse_image(data, skip)
                if image is not None:
                    images[-1]["end_padded"] = skip
        if image is None:
            return images
        images.append(image)
        offset = image["end"]


def resource_table(data, images):
    """Locate the resource table that indexes ``images``; returns its offset or None.

    In the G01 firmware a u32 table ends right where the first image starts:
    entry k is image k's offset from the table start in 16-bit words, and one
    extra entry marks the end of the area. The firmware picks images by number
    through it, which is one more reason images must stay in place.
    """
    if not images:
        return None
    table = images[0]["offset"] - 4 * (len(images) + 1)
    if table < 0:
        return None
    entries = struct.unpack_from(f"<{len(images) + 1}I", data, table)
    if all(table + 2 * entries[k] == image["offset"] for k, image in enumerate(images)):
        return table
    return None


def find_image_area(data, min_chain=50):
    for offset in range(0, len(data) - 4, 2):
        head = _header(data, offset)
        if head is None or head[2] != RLE:
            continue
        pos, count = offset, 0
        while count < min_chain:
            image = parse_image(data, pos)
            if image is None:
                break
            pos, count = image["end"], count + 1
        if count >= min_chain:
            return offset
    raise ValueError("no image area found")


def _encode_rle(pixels, width, height):
    rows = []
    for y in range(height):
        row = pixels[y * width : (y + 1) * width]
        out = bytearray()
        x = 0
        while x < width:
            colour = row[x]
            run = 1
            while x + run < width and row[x + run] == colour and run < 0xFFFF:
                run += 1
            if colour == 0 or run >= 3:
                out += b"\0\0" + struct.pack(">H", colour) + struct.pack("<H", run)
                x += run
            else:
                out += struct.pack(">H", colour)
                x += 1
        rows.append(bytes(out))
    body = b"".join(rows)
    head = struct.pack("<HH", width, RLE << 14 | height)
    head += struct.pack(f"<{height}H", *(len(r) // 2 for r in rows))
    return head + body


def _encode_raw(pixels, width, height):
    return struct.pack("<HH", width, RAW << 14 | height) + struct.pack(f">{len(pixels)}H", *pixels)


def rgb_to_565(r, g, b):
    return (r >> 3) << 11 | (g >> 2) << 5 | b >> 3


def rgb565_to_rgb(value):
    r, g, b = value >> 11, (value >> 5) & 0x3F, value & 0x1F
    return (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2)


def encode(pixels, width, height, kind, budget, fallbacks=()):
    """Encode RGB565 ``pixels`` in at most ``budget`` bytes; returns (bytes, reduction used).

    Raw images always fit when the size matches. For RLE, colours are reduced
    step by step (fewer bits per channel, then the ``fallbacks``: a list of
    (label, pixels) such as palette-quantised versions) until the image fits.
    """
    if kind == RAW:
        blob = _encode_raw(pixels, width, height)
        if len(blob) > budget:
            raise ValueError("raw image does not fit")
        return blob + bytes(budget - len(blob)), None
    candidates = []
    for drop in range(0, 4):
        mask_r = (0x1F >> drop) << drop
        mask_g = (0x3F >> drop) << drop
        reduced = [((p >> 11 & mask_r) << 11) | ((p >> 5 & 0x3F & mask_g) << 5) | (p & mask_r) for p in pixels]
        candidates.append((None if drop == 0 else f"{drop} colour bit(s) dropped", reduced))
    candidates.extend(fallbacks)
    smallest = None
    for label, candidate in candidates:
        blob = _encode_rle(candidate, width, height)
        if len(blob) <= budget:
            return blob + bytes(budget - len(blob)), label
        smallest = len(blob) if smallest is None else min(smallest, len(blob))
    raise ValueError(f"image needs at least {smallest} bytes even with reduced colours; only {budget} "
                     "available (use a simpler picture: flat colours and large areas compress best)")
