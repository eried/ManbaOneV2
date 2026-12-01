#!/usr/bin/env python3
"""Make a screen theme: recolor every picture of a JieLi screen firmware, or swap in your own.

Works on a screen update file (.ufw) or a raw flash dump, the same inputs as
``firmware_tool.py screen-replace``, and rebuilds them the same way (every checksum fixed, every
picture checked after the rebuild). Nothing is sent to any device.

Each color maps to exactly one new color, so runs of equal pixels stay runs and a recolored
picture never needs more bytes than the original. Greys, black and white stay as they are, so text
stays readable; only colored pixels change.

  python tools/screen_theme.py lcd.ufw themed.ufw --theme ocean --sheet ocean.png
  python tools/screen_theme.py lcd.ufw themed.ufw --hue 120
  python tools/screen_theme.py lcd.ufw themed.ufw --theme christmas --images my_pictures
      (my_pictures/156.png replaces picture 156; numbers as in images.json from screen-unpack)
  python tools/screen_theme.py lcd.ufw themed.ufw --theme ocean --background 001020   (EXPERIMENTAL)
  python tools/screen_theme.py --list
Only the G01's screen firmware is public. Never flash a G01 screen firmware to a Manba.
"""

import argparse
import colorsys
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import screen_images  # noqa: E402

# name: (description, function of (h, s, v) for colored pixels -> (h, s, v))
THEMES = {
    "ocean": ("blues and cyans", lambda h, s, v: (0.5 + 0.12 * ((h * 3) % 1), s, v)),
    "forest": ("greens", lambda h, s, v: (0.25 + 0.12 * ((h * 3) % 1), s, v)),
    "sunset": ("oranges to pinks", lambda h, s, v: ((0.95 + 0.12 * ((h * 3) % 1)) % 1, s, v)),
    "candy": ("pinks and purples", lambda h, s, v: (0.8 + 0.15 * ((h * 3) % 1), s * 0.8, v)),
    "christmas": ("red and green", lambda h, s, v: (0.0 if (h * 6) % 2 < 1 else 0.33, max(s, 0.7), v)),
    "halloween": ("orange and purple", lambda h, s, v: (0.07 if (h * 6) % 2 < 1 else 0.78, max(s, 0.7), v)),
    "neon": ("the same hues, fully saturated", lambda h, s, v: (h, 1.0, v if v < 0.35 else max(v, 0.6))),
    "mono": ("greys only", lambda h, s, v: (h, 0.0, v)),
}


# EXPERIMENTAL, not run on hardware. render_task fills each screen line with bg_color, which it
# loads here (G01 V1.93: 0x01030284, lh.z r0,[r10 + r0]); the parallel movz after it hands that value
# to the fill. Replacing the load with movz r0,#COLOR gives a fixed background (callers all pass 0,
# so the color-table path is not taken). Found by its surrounding bytes; refused if they differ.
BACKGROUND_SITE = (bytes.fromhex("40e0510141e0f701d8eea011"), bytes.fromhex("d8eda800"), bytes.fromhex("40f04b018021"))


def background_patch(app, rgb):
    """app.bin with the fill color fixed to ``rgb``; raises if the code is not the known one."""
    before, load, after = BACKGROUND_SITE
    at = app.find(before + load + after)
    if at < 0 or app.count(before + load + after) != 1:
        raise ValueError("the background code was not found: only the G01 V1.93 screen code is known")
    value = screen_images.rgb_to_565(*rgb)
    at += len(before)
    return app[:at] + bytes((0x40, 0xE0, value & 0xFF, value >> 8)) + app[at + 4:]


def recolor(rgb, fn, min_sat=0.15):
    r, g, b = (c / 255 for c in rgb)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if s < min_sat or v < 0.08:
        return rgb                                   # greys, black, white: keep (text, outlines)
    h2, s2, v2 = fn(h, s, v)
    return tuple(round(c * 255) for c in colorsys.hsv_to_rgb(h2 % 1, max(0, min(1, s2)), max(0, min(1, v2))))


def theme_function(theme=None, hue=None):
    if theme:
        return THEMES[theme][1]
    return lambda h, s, v: ((h + hue / 360) % 1, s, v)


def themed_picture(image, fn):
    """A PIL picture of ``image`` (from screen_images) with every color mapped, or None if unchanged."""
    from PIL import Image
    # One-to-one on RGB565 values: no two colors may merge, or runs would join and the picture's
    # bytes (and the chain of pictures behind it) would change. A clash is nudged to a free value.
    cache, out, changed = {}, [], False
    colors = sorted(set(image["pixels"]))
    used = set()
    for value in colors:
        rgb = screen_images.rgb565_to_rgb(value)
        new = screen_images.rgb_to_565(*recolor(rgb, fn))
        if new == value:
            used.add(value)
            cache[value] = value
    for value in colors:
        if value in cache:
            continue
        new = screen_images.rgb_to_565(*recolor(screen_images.rgb565_to_rgb(value), fn))
        step = 0
        while new in used or new == 0:
            step += 1
            new = (new + (1 if step % 2 else 32)) & 0xFFFF
        used.add(new)
        cache[value] = new
        changed = True
    for value in image["pixels"]:
        out.append(screen_images.rgb565_to_rgb(cache[value]))
    if not changed:
        return None
    pic = Image.new("RGB", (image["width"], image["height"]))
    pic.putdata(out)
    return pic


def contact_sheet(before, after, path, limit=48, cell=120):
    """Side-by-side before/after of the largest pictures."""
    from PIL import Image, ImageDraw
    pairs = sorted(after, key=lambda n: -before[n]["width"] * before[n]["height"])[:limit]
    cols = 4
    rows = (len(pairs) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (2 * cell + 16), rows * (cell + 20)), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    for k, n in enumerate(pairs):
        x0, y0 = (k % cols) * (2 * cell + 16), (k // cols) * (cell + 20)
        for j, img in enumerate((before[n], after[n])):
            pic = Image.new("RGB", (img["width"], img["height"]))
            pic.putdata([screen_images.rgb565_to_rgb(v) for v in img["pixels"]])
            pic.thumbnail((cell, cell))
            sheet.paste(pic, (x0 + j * (cell + 4), y0))
        d.text((x0, y0 + cell + 4), f"#{n}", fill=(160, 160, 170))
    sheet.save(path)


def make_theme(data, theme=None, hue=None, images_dir=None, background=None):
    """(new firmware bytes, report, before images, after images by index).

    ``background``: (r, g, b) for a fixed screen background, EXPERIMENTAL (see BACKGROUND_SITE).
    """
    import screen_tool
    from PIL import Image
    if background is not None:
        kind, app, names = screen_tool.read_firmware(data)
        new_app = background_patch(app, background)
        data = screen_tool.write_firmware(data, kind, names, new_app)
        if screen_tool.read_firmware(data)[1] != new_app:
            raise ValueError("rebuilt firmware does not decode to the patched app.bin")
    _, app, _ = screen_tool.read_firmware(data)
    images = screen_images.find_images(app)
    replacements = {}
    if theme or hue is not None:
        fn = theme_function(theme, hue)
        for n, image in enumerate(images):
            pic = themed_picture(image, fn)
            if pic is not None:
                replacements[n] = pic
    if images_dir:
        for png in Path(images_dir).glob("*.png"):
            if png.stem.isdigit():
                replacements[int(png.stem)] = Image.open(png).convert("RGB")
    if not replacements:
        if background is not None:
            return data, [], images, {}
        raise ValueError("nothing to change: pick --theme, --hue, --images or --background")
    out, report, after = screen_tool.replace(data, replacements)
    return out, report, images, {n: after[n] for n in replacements}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("firmware", nargs="?", type=Path, help=".ufw screen update or raw screen flash dump")
    p.add_argument("output", nargs="?", type=Path, help="new file to create")
    p.add_argument("--theme", choices=list(THEMES))
    p.add_argument("--hue", type=float, help="rotate every color by this many degrees instead")
    p.add_argument("--images", type=Path, help="folder of NUMBER.png pictures that replace those pictures")
    p.add_argument("--sheet", type=Path, help="before/after contact sheet PNG")
    p.add_argument("--background", metavar="RRGGBB", help="EXPERIMENTAL, not tried on hardware: fixed screen "
                   "background color (G01 V1.93 screen code only)")
    p.add_argument("--list", action="store_true", help="list the themes")
    args = p.parse_args(argv)
    if args.list or not args.firmware:
        for name, (about, _) in THEMES.items():
            print(f"{name:10} {about}")
        return
    if args.output is None or args.output.exists():
        sys.exit("give a new output file (existing files are never overwritten)")
    bg = None
    if args.background:
        v = args.background.lstrip("#")
        bg = (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))
        print("EXPERIMENTAL: the background patch has not been run on any screen yet.")
    out, report, before, after = make_theme(args.firmware.read_bytes(), args.theme, args.hue, args.images, bg)
    args.output.write_bytes(out)
    print(f"{len(report)} pictures changed; wrote {args.output} (checksums fixed, every picture verified)")
    if args.sheet and after:
        contact_sheet(before, after, args.sheet)
        print(f"Contact sheet: {args.sheet}")


if __name__ == "__main__":
    main()
