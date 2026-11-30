#!/usr/bin/env python3
"""Generate original sample images for testing screen image replacement (needs Pillow).

They use flat colors and un-antialiased text because the firmware stores
images run-length encoded in fixed-size slots: busy pictures do not fit.
"""

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 320, 240


def font(size):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # Pillow < 10.1
        return ImageFont.load_default()


def centered(draw, y, text, size, fill):
    draw.fontmode = "1"  # no anti-aliasing: crisp edges compress far better
    f = font(size)
    box = draw.textbbox((0, 0), text, font=f)
    draw.text(((W - (box[2] - box[0])) // 2 - box[0], y), text, font=f, fill=fill)


def boot_logo():
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)
    for y in range(H):  # vertical gradient, few colors so it compresses well
        shade = 16 + (y * 48 // H) // 8 * 8
        draw.line([(0, y), (W, y)], fill=(shade // 3, shade // 2, shade))
    draw.ellipse([110, 40, 210, 140], fill=(0, 220, 120))
    draw.ellipse([122, 52, 198, 128], fill=(20, 30, 60))
    draw.polygon([(150, 70), (150, 110), (185, 90)], fill=(0, 220, 120))
    centered(draw, 160, "CUSTOM BOOT", 28, (255, 255, 255))
    centered(draw, 200, "screen mod test", 14, (150, 200, 255))
    return img


def test_pattern():
    img = Image.new("RGB", (W, H))
    draw = ImageDraw.Draw(img)
    bars = [(255, 255, 255), (255, 255, 0), (0, 255, 255), (0, 255, 0),
            (255, 0, 255), (255, 0, 0), (0, 0, 255), (0, 0, 0)]
    for i, color in enumerate(bars):
        draw.rectangle([i * W // 8, 0, (i + 1) * W // 8 - 1, 119], fill=color)
    for i in range(8):  # gray ramp
        level = i * 255 // 7
        draw.rectangle([i * W // 8, 120, (i + 1) * W // 8 - 1, 139], fill=(level, level, level))
    draw.rectangle([0, 0, W - 1, H - 1], outline=(255, 0, 0))
    for x, y in ((0, 0), (W - 10, 0), (0, H - 10), (W - 10, H - 10)):
        draw.rectangle([x, y, x + 9, y + 9], fill=(255, 0, 0))
    centered(draw, 150, "320 x 240", 30, (255, 255, 255))
    centered(draw, 195, "test pattern", 14, (200, 200, 200))
    return img


def background():
    img = Image.new("RGB", (W, H), (10, 14, 30))
    draw = ImageDraw.Draw(img)
    for y in range(0, H - 30, 16):  # horizontal bands: one run per row
        shade = 14 + (y // 16) % 2 * 10
        draw.rectangle([0, y, W, y + 15], fill=(shade // 2, shade, shade * 2))
    draw.rectangle([0, H - 30, W, H], fill=(0, 90, 160))
    centered(draw, H - 26, "my controller", 16, (255, 255, 255))
    return img


def small_logo(width=128, height=16):
    img = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(img)
    draw.fontmode = "1"
    draw.rectangle([0, 0, width - 1, height - 1], outline=(0, 220, 120))
    f = font(height - 4)
    box = draw.textbbox((0, 0), "MY PAD", font=f)
    draw.text(((width - (box[2] - box[0])) // 2 - box[0], (height - (box[3] - box[1])) // 2 - box[1]),
              "MY PAD", font=f, fill=(255, 255, 255))
    return img


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory to create")
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True)
    samples = {
        "boot_logo_320x240.png": boot_logo(),
        "test_pattern_320x240.png": test_pattern(),
        "background_320x240.png": background(),
        "small_logo_128x16.png": small_logo(),
    }
    for name, img in samples.items():
        img.save(args.output / name)
        print(f"Wrote {args.output / name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
