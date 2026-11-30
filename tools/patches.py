"""Named behaviour patches for the descrambled Manba One V2 main firmware (XCOD).

Each patch is located by a byte pattern that must occur exactly once, so a
patch is refused on any firmware it was not written for instead of being
applied at a guessed address.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Patch:
    name: str
    summary: str
    section: str
    context: bytes      # bytes that must occur exactly once
    offset: int         # where the change starts, relative to ``context``
    new: bytes          # replacement for ``context[offset:offset+len(new)]``
    notes: str = ""


PATCHES = {
    patch.name: patch
    for patch in [
        Patch(
            name="macro-passthrough",
            summary="keep sending buttons and sticks to the console/PC while the screen menu "
                    "is open, so they also reach it while a macro is being recorded",
            section="XCOD",
            # 0x100176f0 (V2.21):
            #   c.lui a5,0x12 ; lbu a5,0x33b(a5)   menu flag, set by screen command 0x0d 0xaa
            #   c.beqz a5,... ; c.bnez a3,...      a3 = flag at 0x1103b
            #   jal 0x10016e3a                     clear report: buttons released, sticks centred
            #   c.lwsp ra,...
            # The call becomes a NOP; nothing else changes.
            context=bytes.fromhex("c967 83c7b733 d5cb cdea eff00ff4 9640"),
            offset=10,
            new=bytes.fromhex("13000000"),
            notes="Side effect: buttons used to navigate the menu also reach the console/PC.",
        ),
    ]
}


def apply(sections, names):
    """Return a copy of ``sections`` ({name: plaintext}) with the named patches applied."""
    out = {name: bytearray(data) for name, data in sections.items()}
    applied = []
    for name in names:
        if name not in PATCHES:
            raise ValueError(f"unknown patch {name!r}; known: {', '.join(PATCHES)}")
        patch = PATCHES[name]
        data = out[patch.section]
        patched = bytearray(patch.context)
        patched[patch.offset : patch.offset + len(patch.new)] = patch.new
        if bytes(data).count(bytes(patched)):
            raise ValueError(f"patch {name!r} is already applied")
        count = bytes(data).count(patch.context)
        if count != 1:
            raise ValueError(f"patch {name!r}: expected code found {count} times (need exactly 1); "
                             "this firmware version is not supported")
        at = bytes(data).find(patch.context) + patch.offset
        data[at : at + len(patch.new)] = patch.new
        applied.append((name, patch.section, at))
    return {name: bytes(data) for name, data in out.items()}, applied
