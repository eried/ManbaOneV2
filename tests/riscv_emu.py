"""A tiny RV32IM interpreter (the instructions the modder's LED engine uses, plus c.li) and a
Python model of what the engine should output. Used by test_firmware.py."""
import mods

BASE = 0x10000000
M32 = 0xFFFFFFFF


def sx(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def run(flash, ram, pc, regs, stop, limit=200000):
    def ld(addr, n):
        if BASE <= addr < BASE + len(flash):
            return int.from_bytes(flash[addr - BASE:addr - BASE + n], "little")
        return int.from_bytes(bytes(ram.get(addr + i, 0) for i in range(n)), "little")

    def st(addr, v, n):
        assert not (BASE <= addr < BASE + len(flash)), "store to flash"
        for i in range(n):
            ram[addr + i] = (v >> (8 * i)) & 0xFF

    R = [0] * 32
    for k, v in regs.items():
        R[mods.REG[k]] = v & M32
    steps = 0
    while pc != stop:
        steps += 1
        assert steps < limit, "runaway"
        h = ld(pc, 2)
        if h & 3 != 3:                       # compressed: only c.li is expected
            assert (h >> 13) == 0b010 and h & 3 == 1, hex(h)
            rd = (h >> 7) & 31
            imm = sx((((h >> 12) & 1) << 5) | ((h >> 2) & 31), 6)
            R[rd] = imm & M32
            pc += 2
            continue
        w = ld(pc, 4)
        op, rd, f3, rs1, rs2, f7 = w & 0x7F, (w >> 7) & 31, (w >> 12) & 7, (w >> 15) & 31, (w >> 20) & 31, w >> 25
        a, b = R[rs1], R[rs2]
        iimm = sx(w >> 20, 12)
        npc = pc + 4
        if op == 0x37:
            v = w & 0xFFFFF000
        elif op == 0x13:
            if f3 == 0: v = a + iimm
            elif f3 == 1: v = a << (iimm & 31)
            elif f3 == 3: v = int(a < (iimm & M32))
            elif f3 == 4: v = a ^ (iimm & M32)
            elif f3 == 5:
                v = sx(a, 32) >> (iimm & 31) if iimm & 0x400 else a >> (iimm & 31)
            elif f3 == 6: v = a | (iimm & M32)
            elif f3 == 7: v = a & (iimm & M32)
            else: raise AssertionError(f3)
        elif op == 0x33:
            if f7 == 1:
                if f3 == 0: v = a * b
                elif f3 == 5: v = a // b if b else M32
                elif f3 == 7: v = a % b if b else a
                else: raise AssertionError(("muldiv", f3))
            elif f7 == 0x20 and f3 == 0: v = a - b
            elif f7 == 0:
                v = {0: a + b, 4: a ^ b, 6: a | b, 7: a & b}[f3]
            else: raise AssertionError(f7)
        elif op == 0x03:
            n = {2: 4, 4: 1, 5: 2}[f3]
            v = ld((a + iimm) & M32, n)
        elif op == 0x23:
            simm = sx(((w >> 25) << 5) | ((w >> 7) & 31), 12)
            assert f3 == 0
            st((a + simm) & M32, b, 1)
            rd = 0
            v = 0
        elif op == 0x63:
            off = sx((((w >> 31) & 1) << 12) | (((w >> 7) & 1) << 11) | (((w >> 25) & 0x3F) << 5)
                     | (((w >> 8) & 0xF) << 1), 13)
            sa, sb_ = sx(a, 32), sx(b, 32)
            take = {0: a == b, 1: a != b, 4: sa < sb_, 5: sa >= sb_, 6: a < b, 7: a >= b}[f3]
            if take:
                npc = pc + off
            rd = 0
            v = 0
        elif op == 0x6F:
            off = sx((((w >> 31) & 1) << 20) | (((w >> 12) & 0xFF) << 12) | (((w >> 20) & 1) << 11)
                     | (((w >> 21) & 0x3FF) << 1), 21)
            v = pc + 4
            npc = pc + off
        else:
            raise AssertionError(hex(op))
        if rd:
            R[rd] = v & M32
        pc = npc
    return R


def model(anim, t, report, color, brightness, battery, flags=0):
    frames = [mods._frame_bytes(f, anim["menu_color"]) for f in anim["frames"]]
    n, ms = len(frames), anim["ms"]
    idx = (t // ms) % n
    frac = ((t % ms) << 8) // ms if anim["fade"] else 0
    cur, nxt = frames[idx], frames[(idx + 1) % n]
    react = anim["react"]
    left = right = 255
    fill = False
    if react in ("triggers", "triggers_glow"):
        left, right, fill = report[8], report[9], react == "triggers"
    elif react in mods.BUTTON_MASK:
        m = mods.BUTTON_MASK[react]
        hit = (report[0] & m[0]) | (report[1] & m[1]) | (report[2] & m[2]) | (report[10] & m[3])
        left = right = 255 if hit else 48
    elif react == "sticks":
        def dev(x, y):
            return min(255, 2 * max(abs(report[x] - 128), abs(report[y] - 128)))
        left, right = dev(4, 5), dev(6, 7)
    elif react in ("turbo", "macro"):
        bit = 4 if react == "turbo" else 16
        left = right = 255 if flags & bit else 48
    elif react == "battery":
        left = right = min(battery, 100) * 255 // 100
        fill = True
    out = []
    for k in range(30):
        j = k // 3 if anim["menu_color"] else k
        v = cur[j] + ((nxt[j] - cur[j]) * frac >> 8)
        if anim["menu_color"]:
            v = v * color[{0: 1, 1: 0, 2: 2}[k % 3]] // 255
        i = k // 3
        level, height = (right, i) if i < 5 else (left, 9 - i)
        f = max(0, min(255, level * 5 - height * 255)) if fill else level
        v = v * f // 255
        out.append(v * brightness // 255)
    return bytes(out)
