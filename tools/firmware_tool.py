#!/usr/bin/env python3
"""Extract and descramble FOT firmware, and patch a recognizable updater version check."""

import argparse
import hashlib
import struct
import sys
from pathlib import Path


ORIGINAL_UPDATER_SHA256 = "8ee648c9d5edbc34632089fef045205fa88e7ad1cae28e077c879b54e1f59f84"
FOT_MAGIC = b"FOT\0"
HEADER_SIZE = 0x200
VERSION_MESSAGE = "The hardware version[ver:%d.%2.2d] is up to date!\n".encode("utf-16le")
VERSION_CHECK_PREFIX = bytes.fromhex("b8 1f 85 eb 51 3b fb")
VERSION_CHECK_SUFFIX = bytes.fromhex("f7 e7 c1 ea 05 8b c2 6b c0 64 2b f8 57 52")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def find_images(data):
    """Find complete FOT images with the observed Manba directory structure."""
    images = []
    start = 0
    while True:
        offset = data.find(FOT_MAGIC, start)
        if offset < 0:
            return images
        start = offset + 1
        if len(data) - offset < HEADER_SIZE:
            continue
        size = struct.unpack_from("<I", data, offset + 4)[0] + 8
        if size < HEADER_SIZE * 2 or size % HEADER_SIZE or size > len(data) - offset:
            continue
        data_start, data_size, directory, config = struct.unpack_from("<4I", data, offset + 0xB8)
        if not (
            data_start == HEADER_SIZE
            and data_start + data_size == directory
            and directory + HEADER_SIZE == config
            and config <= size
        ):
            continue
        if data[offset + data_start : offset + data_start + 4] != b"\xd8\xc3\xcf\xc4":
            continue
        header = data[offset : offset + HEADER_SIZE]
        if data[offset + directory : offset + directory + HEADER_SIZE] != header:
            continue
        images.append((offset, size))


def extract_image(data):
    images = find_images(data)
    if not images:
        raise ValueError("no complete supported FOT image found")
    if len(images) != 1:
        raise ValueError(f"found {len(images)} FOT images; refusing to choose one")
    offset, size = images[0]
    return offset, data[offset : offset + size]


def pe_sections(data):
    if len(data) < 0x40 or data[:2] != b"MZ":
        raise ValueError("not a supported x86 PE executable")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if pe > len(data) - 24 or data[pe : pe + 4] != b"PE\0\0":
        raise ValueError("invalid PE header")
    machine, count = struct.unpack_from("<HH", data, pe + 4)
    optional_size = struct.unpack_from("<H", data, pe + 20)[0]
    optional = pe + 24
    table = optional + optional_size
    if machine != 0x14C or optional_size < 32 or table > len(data) or count > (len(data) - table) // 40:
        raise ValueError("not a supported x86 PE executable")
    if struct.unpack_from("<H", data, optional)[0] != 0x10B:
        raise ValueError("not a supported PE32 executable")
    image_base = struct.unpack_from("<I", data, optional + 28)[0]
    sections = []
    for index in range(count):
        entry = table + index * 40
        virtual_size, rva, size, offset = struct.unpack_from("<4I", data, entry + 8)
        flags = struct.unpack_from("<I", data, entry + 36)[0]
        if offset > len(data) or size > len(data) - offset:
            raise ValueError("PE section extends beyond the file")
        sections.append((offset, size, rva, virtual_size, flags))
    return image_base, sections


def patch_updater(data):
    extract_image(data)
    image_base, sections = pe_sections(data)
    message_addresses = set()
    for offset, size, rva, virtual_size, _ in sections:
        start = offset
        while True:
            found = data.find(VERSION_MESSAGE, start, offset + min(size, virtual_size))
            if found < 0:
                break
            address = image_base + rva + found - offset
            if address <= 0xFFFFFFFF:
                message_addresses.add(address)
            start = found + 1
    if not message_addresses:
        raise ValueError("version message not found in PE sections")

    matches = []
    for offset, size, _, _, flags in sections:
        if not flags & 0x20000000:
            continue
        end = offset + size
        start = offset
        while True:
            found = data.find(VERSION_CHECK_PREFIX, start, end)
            if found < 0:
                break
            start = found + 1
            branch = found + len(VERSION_CHECK_PREFIX)
            suffix = branch + 2
            if suffix + len(VERSION_CHECK_SUFFIX) > end:
                continue
            if data[branch] not in (0x74, 0x75) or data[suffix : suffix + len(VERSION_CHECK_SUFFIX)] != VERSION_CHECK_SUFFIX:
                continue
            destination = suffix + struct.unpack_from("<b", data, branch + 1)[0]
            if not suffix < destination <= end:
                continue
            if any(
                data.find(b"\x68" + struct.pack("<I", address), suffix, destination) >= 0
                for address in message_addresses
            ):
                matches.append(branch)
    if len(matches) != 1:
        raise ValueError(f"found {len(matches)} matching version checks; refusing to patch")
    branch = matches[0]
    if data[branch] == 0x74:
        raise ValueError("version check appears to be already patched")
    patched = bytearray(data)
    patched[branch] = 0x74
    return branch, bytes(patched)


def write_new_file(path, data):
    with path.open("xb") as output:
        output.write(data)


def load_fot(data):
    """Accept either an updater executable or a raw FOT image."""
    if data[:2] == b"MZ":
        return extract_image(data)[1]
    if data[:4] != FOT_MAGIC:
        raise ValueError("input is neither an updater executable nor a FOT image")
    return data


def unpack(data, output):
    import json
    from bluetrum import parse_resources, unpack_fot

    result = unpack_fot(load_fot(data))
    output.mkdir()
    sections = result.pop("sections")
    write_new_file(output / "boot.bin", result.pop("boot"))
    summary = dict(result, sections={})
    for name, section in sections.items():
        plain = section.pop("data")
        write_new_file(output / f"{name.lower()}.bin", plain)
        summary["sections"][name] = dict(section, key=f"0x{section['key']:08x}")
        if name == "XRES":
            resources = parse_resources(plain)
            folder = output / "res"
            folder.mkdir()
            for res_name, offset, size in resources:
                if size:
                    write_new_file(folder / res_name, plain[offset : offset + size])
            summary["resources"] = [dict(name=n, offset=o, size=s) for n, o, s in resources]
    (output / "info.json").write_text(json.dumps(summary, indent=2))
    return summary


def build_patched(source, names, keep_version_check=False, edit=None):
    """Apply behaviour patches; returns (output bytes, applied patches, updater branch or None).

    For an updater executable the patched FOT replaces the embedded one in
    place and, unless ``keep_version_check``, the version check is reversed
    so the same version can be installed again. ``edit``, if given, is called
    with the patched sections ({name: plaintext}) and returns new sections
    (used by tools/mods.py).
    """
    import patches
    from bluetrum import problems, repack_fot, unpack_fot

    fot = load_fot(source)
    original = unpack_fot(fot)
    issues = problems(original)
    if issues:
        raise ValueError("input image fails its own checks: " + ", ".join(issues))
    plain = {name: section["data"] for name, section in original["sections"].items()}
    patched, applied = patches.apply(plain, names)
    if edit is not None:
        patched = edit(dict(patched))
        if set(patched) != set(plain) or any(len(patched[n]) != len(plain[n]) for n in plain):
            raise ValueError("an edit changed the section layout")
    new_fot = repack_fot(fot, {n: d for n, d in patched.items() if d != plain[n]})
    result = unpack_fot(new_fot)
    issues = problems(result)
    if issues:
        raise ValueError("rebuilt image fails: " + ", ".join(issues))
    for name, data in patched.items():
        if result["sections"][name]["data"] != data:
            raise ValueError(f"rebuilt {name} does not decode to the patched code")
    if source[:2] != b"MZ":
        return new_fot, applied, None
    offset, old = extract_image(source)
    if len(new_fot) != len(old):
        raise ValueError("rebuilt image changed size")
    exe = bytearray(source)
    exe[offset : offset + len(new_fot)] = new_fot
    exe = bytes(exe)
    branch = None
    if not keep_version_check:
        branch, exe = patch_updater(exe)
    if extract_image(exe)[1] != new_fot:
        raise ValueError("embedded image check failed")
    return exe, applied, branch


def screen_main(args):
    try:
        import screen_tool
        from PIL import Image
    except ImportError as error:
        print(f"error: {error}; screen commands need Pillow (pip install pillow)", file=sys.stderr)
        return 1
    try:
        if args.output.exists():
            raise FileExistsError(f"{args.output} already exists; refusing to overwrite")
        if args.command == "screen-replace" and args.preview is not None and args.preview.exists():
            raise FileExistsError(f"{args.preview} already exists; refusing to overwrite")
        data = args.updater.read_bytes()
        if args.command == "screen-unpack":
            kind, count = screen_tool.unpack(data, args.output)
            print(f"Read {'UFW update' if kind == 'ufw' else 'flash image'}; extracted {count} images "
                  f"to {args.output / 'images'} (index in images.json)")
            return 0
        replacements = {}
        for item in args.image:
            number, sep, path = item.partition("=")
            if not sep or not number.isdigit():
                raise ValueError(f"--image expects INDEX=FILE.png, got {item!r}")
            replacements[int(number)] = Image.open(path)
        result, report, images = screen_tool.replace(data, replacements)
        for entry in report:
            notes = []
            if entry["resized"]:
                notes.append("fitted to size")
            if entry["reduction"]:
                notes.append(f"{entry['reduction']} to fit its {entry['budget']}-byte slot")
            print(f"Image {entry['index']} ({entry['width']}x{entry['height']}) replaced"
                  + (f": {', '.join(notes)}" if notes else ""))
        print("Rebuilt image passes the app.bin, app area and container checksums and decodes as intended")
        write_new_file(args.output, result)
        print(f"Wrote {len(result)} bytes to {args.output}")
        if args.preview is not None:
            args.preview.mkdir()
            for entry in report:
                screen_tool.to_png(images[entry["index"]]).save(args.preview / f"{entry['index']:04d}.png")
            print(f"Previews in {args.preview}")
        print("Untested on hardware: flash at your own risk.")
        return 0
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Unpack, patch and rebuild Manba One V2 FOT firmware images; never flashes a controller."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    extract = commands.add_parser("extract", help="extract one supported FOT image without trailing padding")
    extract.add_argument("updater", type=Path)
    extract.add_argument("output", type=Path)
    patch = commands.add_parser(
        "make-reinstaller", help="reverse a recognizable x86 updater version check"
    )
    patch.add_argument("updater", type=Path)
    patch.add_argument("output", type=Path)
    unpack_cmd = commands.add_parser(
        "unpack", help="descramble a FOT image (or updater) into code, resources and boot code"
    )
    unpack_cmd.add_argument("updater", type=Path, help="updater .exe or raw FOT image")
    unpack_cmd.add_argument("output", type=Path, help="new directory to create")
    patch_cmd = commands.add_parser(
        "patch", help="apply behaviour patches and rebuild a verified FOT image or updater .exe"
    )
    patch_cmd.add_argument("updater", type=Path, nargs="?", help="updater .exe (output: .exe) or raw FOT (output: FOT)")
    patch_cmd.add_argument("output", type=Path, nargs="?", help="new file to create")
    patch_cmd.add_argument("--apply", action="append", default=[], metavar="NAME",
                           help="patch to apply (repeatable); see --list")
    patch_cmd.add_argument("--list", action="store_true", help="list available patches and exit")
    patch_cmd.add_argument("--keep-version-check", action="store_true",
                           help="for an .exe, keep the stock version check (by default it is reversed "
                                "so the same version can be installed again)")
    resources_cmd = commands.add_parser(
        "resources", help="inventory every resource in an updater .exe or FOT image and write an HTML viewer"
    )
    resources_cmd.add_argument("updater", type=Path, help="updater .exe or raw FOT image")
    resources_cmd.add_argument("output", type=Path, help="new directory to create (index.html, inventory.json, files/)")
    screen_unpack = commands.add_parser(
        "screen-unpack", help="extract app.bin and every image (PNG) from a JieLi screen firmware (.ufw or flash dump)"
    )
    screen_unpack.add_argument("updater", type=Path, help=".ufw update file or raw screen flash image")
    screen_unpack.add_argument("output", type=Path, help="new directory to create")
    screen_replace = commands.add_parser(
        "screen-replace", help="replace screen images and rebuild the .ufw or flash image with fixed CRCs"
    )
    screen_replace.add_argument("updater", type=Path, help=".ufw update file or raw screen flash image")
    screen_replace.add_argument("output", type=Path, help="new file to create")
    screen_replace.add_argument("--image", action="append", default=[], metavar="INDEX=FILE.png", required=True,
                                help="image number (see images.json from screen-unpack) and its new picture; "
                                     "pictures are fitted to the original size")
    screen_replace.add_argument("--preview", type=Path, help="new directory for PNGs decoded from the result")
    args = parser.parse_args(argv)

    if args.command in ("screen-unpack", "screen-replace"):
        return screen_main(args)

    if args.command == "resources":
        import resources
        import resource_viewer
        if args.output.exists():
            print(f"error: {args.output} already exists; refusing to overwrite", file=sys.stderr)
            return 1
        inventory = resources.build(args.updater.read_bytes(), args.updater.name)
        page = resource_viewer.write(inventory, args.output)
        print(f"{inventory.facts['build']}: {len(inventory.items)} items")
        for layer, kinds in resources.summary(inventory).items():
            parts = ", ".join(f"{kind} {count} ({size:,} B)" for kind, (count, size)
                              in sorted(kinds.items(), key=lambda kv: -kv[1][1]))
            print(f"  {layer} ({len(inventory.layers[layer].data):,} bytes): {parts}")
        pictures = sum(1 for i in inventory.items if i["kind"] == "picture" and i["layer"] != "updater")
        print(f"Pictures in the controller firmware: {pictures}")
        print(f"Viewer: {page}")
        return 0

    if args.command == "patch" and (args.list or not args.apply):
        import patches
        for patch in patches.PATCHES.values():
            print(f"{patch.name}: {patch.summary}." + (f" {patch.notes}" if patch.notes else ""))
        if not args.list:
            parser.error("patch needs at least one --apply NAME")
        return 0
    if args.command == "patch" and (args.updater is None or args.output is None):
        parser.error("patch needs an input and an output file")

    try:
        if args.output.exists():
            raise FileExistsError(f"{args.output} already exists; refusing to overwrite")
        source = args.updater.read_bytes()
        if args.command == "patch":
            result, applied, branch = build_patched(source, args.apply, args.keep_version_check)
            for name, section, offset in applied:
                print(f"Applied {name} in {section} at 0x{offset:x} (address 0x{0x10000000 + offset:08x})")
            print("Rebuilt image passes every block, region, boot and header checksum")
            if branch is not None:
                print(f"Updater version check reversed at offset 0x{branch:x} (reinstalls the same version)")
            write_new_file(args.output, result)
            print(f"Wrote {len(result)} bytes to {args.output}")
            print(f"SHA-256: {digest(result)}")
            print("Untested on hardware: flash at your own risk.")
            return 0
        if args.command == "unpack":
            summary = unpack(source, args.output)
            checks = summary["checksums"]
            print(f"Chip {summary['chip']}, version {summary['version']}, hardware ID {summary['hardware_id']}")
            for name, section in summary["sections"].items():
                print(f"{name}: {section['data_size']} bytes, key {section['key']} (all block CRCs verified)")
            for name, values in checks.items():
                state = "ok" if values["stored"] == values["computed"] else "MISMATCH"
                print(f"FOT check {name}: {state}")
            flash = summary["flash_header"]
            print(f"Flash header: chip {flash['chip']}, boot code CRC {'ok' if flash['boot_crc_ok'] else 'MISMATCH'}, "
                  f"region table CRC {'ok' if flash['region_table_crc_ok'] else 'MISMATCH'}")
            for region in flash["regions"]:
                state = "ok" if region.get("crc_ok") else "MISMATCH"
                print(f"  flash region {region.get('section', '?')} @0x{region['flash_offset']:x}: data CRC {state}")
            print(f"Wrote {args.output}")
            return 0
        if args.command == "extract":
            offset, result = extract_image(source)
            print(f"FOT offset: 0x{offset:x}")
        else:
            offset, result = patch_updater(source)
            if digest(source) != ORIGINAL_UPDATER_SHA256:
                print(
                    "warning: unverified updater version; the matching pattern does not prove safe behaviour. "
                    "Inspect the result and ensure a recovery path before use.",
                    file=sys.stderr,
                )
            print(f"Patched offset: 0x{offset:x} (75 -> 74)")
        write_new_file(args.output, result)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {len(result)} bytes to {args.output}")
    print(f"SHA-256: {digest(result)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
