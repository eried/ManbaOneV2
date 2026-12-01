"""Hardware register (SFR) models for the emulator. Addresses are byte offsets in 0x000-0xfff."""


class Sfr:
    def __init__(self, log=print):
        self.log = log
        self.regs = {}             # last value written, per word address
        self.reads = {}            # (addr, pc) -> count, for finding what the firmware waits on
        self.readers = {}          # addr -> fn(sfr, pc) giving a read value
        self.writers = {}          # addr -> fn(sfr, value, pc)
        self.quiet = set()

    def read(self, off, size, pc):
        addr = off & ~3
        key = (addr, pc)
        self.reads[key] = self.reads.get(key, 0) + 1
        if addr in self.readers:
            v = self.readers[addr](self, pc)
        else:
            v = self.regs.get(addr, 0)
        shift = (off & 3) * 8
        return (v >> shift) & ((1 << (8 * size)) - 1)

    def write(self, off, size, value, pc):
        addr = off & ~3
        shift = (off & 3) * 8
        mask = ((1 << (8 * size)) - 1) << shift
        old = self.regs.get(addr, 0)
        v = (old & ~mask) | ((value << shift) & mask)
        self.regs[addr] = v
        if addr in self.writers:
            self.writers[addr](self, v, pc)
