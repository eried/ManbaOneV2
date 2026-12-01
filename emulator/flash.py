"""The SPI flash as the firmware sees it through its flash driver (comm RAM code).

The driver's read 0x1617a(buf, addr, len, key, key2) is replaced: the data comes from a plain
Python copy of the flash (the real chip descrambles with the two keys in hardware). Unknown parts
read as erased (0xFF).
"""

SIZE = 0x100000                  # ZC32RF1M: 1 MB [I]
READ = 0x1617A                   # (buf, addr, len, key, key2)
PROGRAM = 0x162D6                # (buf, addr, len): write enable, page program, wait
ERASE = 0x1632A                  # (addr): write enable, 4 KB sector erase (0x20), wait


class Flash:
    def __init__(self, machine, image=None):
        self.m = machine
        self.data = bytearray(b"\xff" * SIZE)
        if image:
            self.data[:len(image)] = image
        self.log = []            # (op, addr, len)
        machine.replace(READ, self.read)
        machine.replace(PROGRAM, self.program)
        machine.replace(ERASE, self.erase)

    def read(self, m):
        buf, addr, n = m.reg("a0"), m.reg("a1") & 0xFFFFFF, m.reg("a2")
        self.log.append(("read", addr, n))
        m.write(buf, self.data[addr:addr + n].ljust(n, b"\xff"))

    def program(self, m):
        """Page program: like real flash, it can only clear bits."""
        buf, addr, n = m.reg("a0"), m.reg("a1") & 0xFFFFFF, m.reg("a2")
        self.log.append(("program", addr, n))
        new = m.read(buf, n)
        for k, b in enumerate(new):
            if addr + k < SIZE:
                self.data[addr + k] &= b

    def erase(self, m):
        addr = m.reg("a0") & 0xFFF000
        self.log.append(("erase", addr, 0x1000))
        self.data[addr:addr + 0x1000] = b"\xff" * 0x1000
