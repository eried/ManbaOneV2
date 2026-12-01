"""Hardware register (SFR) models for the emulator. Addresses are byte offsets in 0x000-0xfff."""


class Sfr:
    def __init__(self, log=print):
        self.log = log
        self.regs = {}             # last value written, per word address
        self.reads = {}            # (addr, pc) -> count, for finding what the firmware waits on
        self.readers = {}          # addr -> fn(sfr, pc) giving a read value
        self.writers = {}          # addr -> fn(sfr, value, pc)
        self.quiet = set()
        self.trace = False         # count reads per (register, pc): slower, for finding what code waits on

    def read(self, off, size, pc):
        addr = off & ~3
        if self.trace:
            key = (addr, pc)
            self.reads[key] = self.reads.get(key, 0) + 1
        fn = self.readers.get(addr)
        v = fn(self, pc) if fn is not None else self.regs.get(addr, 0)
        if size == 4 and not off & 3:
            return v
        return (v >> ((off & 3) * 8)) & ((1 << (8 * size)) - 1)

    def write(self, off, size, value, pc):
        addr = off & ~3
        if size == 4 and not off & 3:
            v = value & 0xFFFFFFFF
        else:
            shift = (off & 3) * 8
            mask = ((1 << (8 * size)) - 1) << shift
            v = (self.regs.get(addr, 0) & ~mask) | ((value << shift) & mask)
        self.regs[addr] = v
        fn = self.writers.get(addr)
        if fn is not None:
            fn(self, v, pc)
