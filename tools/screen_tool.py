"""Extract and replace images in a ZhiXu/JieLi screen firmware (UFW update or raw flash dump).

Needs Pillow (``pip install pillow``) for PNG input/output.
"""

import json

import jieli
import screen_images


def read_firmware(data):
    """Return (kind, app.bin, flash payload names) for a .ufw file or a raw flash image."""
    try:
        names = jieli.flash_payload_names(data)
    except ValueError:
        return "flash", jieli.read_app(data), []
    apps = {name: jieli.read_app(jieli.ufw_payload(data, name)) for name in names}
    first = apps[names[0]]
    if any(app != first for app in apps.values()):
        raise ValueError("the flash images in this UFW hold different app.bin files; not supported")
    return "ufw", first, names


def write_firmware(data, kind, names, new_app):
    if kind == "flash":
        return jieli.replace_app(data, new_app)
    payloads = {name: jieli.replace_app(jieli.ufw_payload(data, name), new_app) for name in names}
    return jieli.replace_ufw_payloads(data, payloads)


def to_png(image):
    from PIL import Image

    out = Image.new("RGB", (image["width"], image["height"]))
    out.putdata([screen_images.rgb565_to_rgb(p) for p in image["pixels"]])
    return out


def unpack(data, folder):
    kind, app, names = read_firmware(data)
    images = screen_images.find_images(app)
    folder.mkdir()
    (folder / "app.bin").write_bytes(app)
    pictures = folder / "images"
    pictures.mkdir()
    index = []
    for number, image in enumerate(images):
        name = f"{number:04d}_{image['width']}x{image['height']}.png"
        to_png(image).save(pictures / name)
        index.append(dict(index=number, file=name, offset=image["offset"], width=image["width"],
                          height=image["height"], encoding="rle" if image["kind"] == screen_images.RLE else "raw",
                          bytes=image["end"] - image["offset"]))
    table = screen_images.resource_table(app, images)
    (folder / "images.json").write_text(json.dumps(dict(
        source=kind, flash_images=names, image_area=images[0]["offset"] if images else None,
        resource_table=table, images=index), indent=1))
    return kind, len(images)


def _fit(picture, width, height):
    """Scale ``picture`` to fit width x height (keeping its aspect), centred on black."""
    from PIL import Image

    picture = picture.convert("RGB")
    if picture.size == (width, height):
        return picture, False
    scale = min(width / picture.width, height / picture.height)
    size = (max(1, round(picture.width * scale)), max(1, round(picture.height * scale)))
    canvas = Image.new("RGB", (width, height))
    canvas.paste(picture.resize(size, Image.LANCZOS), ((width - size[0]) // 2, (height - size[1]) // 2))
    return canvas, True


def _quantised(picture):
    """Palette-reduced versions (no dithering, which would break up RLE runs)."""
    from PIL import Image

    for colours in (64, 32, 16, 8, 4, 2):
        reduced = picture.quantize(colours, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).convert("RGB")
        yield f"reduced to {colours} colours", [screen_images.rgb_to_565(*rgb) for rgb in reduced.getdata()]


def replace(data, replacements):
    """Replace images; ``replacements`` maps image index -> PIL image. Returns (new data, report)."""
    kind, app, names = read_firmware(data)
    images = screen_images.find_images(app)
    new_app = bytearray(app)
    report, intended = [], {}
    for number, picture in sorted(replacements.items()):
        if not 0 <= number < len(images):
            raise ValueError(f"image {number} does not exist (0..{len(images) - 1})")
        image = images[number]
        fitted, resized = _fit(picture, image["width"], image["height"])
        pixels = [screen_images.rgb_to_565(*rgb) for rgb in fitted.getdata()]
        budget = image.get("end_padded", image["end"]) - image["offset"]
        blob, dropped = screen_images.encode(pixels, image["width"], image["height"], image["kind"], budget,
                                             _quantised(fitted))
        new_app[image["offset"] : image["offset"] + budget] = blob
        intended[number] = screen_images.parse_image(blob, 0)["pixels"]
        report.append(dict(index=number, width=image["width"], height=image["height"], resized=resized,
                           reduction=dropped, budget=budget))
    new_app = bytes(new_app)
    out = write_firmware(data, kind, names, new_app)
    # Verify: decode the result and compare every image with what was intended.
    if read_firmware(out)[1] != new_app:
        raise ValueError("rebuilt firmware does not decode to the new app.bin")
    after = [screen_images.parse_image(new_app, image["offset"]) for image in images]
    for number, (before, now) in enumerate(zip(images, after)):
        if now is None or (now["width"], now["height"]) != (before["width"], before["height"]):
            raise ValueError(f"image {number} at 0x{before['offset']:x} no longer decodes")
        expected = intended.get(number, before["pixels"])
        if now["pixels"] != expected:
            raise ValueError(f"image {number} decodes to different pixels")
    if len(screen_images.find_images(new_app)) != len(images):
        raise ValueError("image chain broken after replacement")
    if screen_images.resource_table(app, images) != screen_images.resource_table(new_app, images):
        raise ValueError("resource table no longer matches the images")
    return out, report, after
