"""Stand-ins for the mask ROM's small RTOS (threads, mutexes, events), as the firmware uses it.

Seen at boot (startup 0x1001c004): thread_create(name, entry, param, stack, priority, tick)
0x84208, thread_startup(thread) 0x84224, mutex/semaphore create(name, flag) 0x84268, event
create(name, a1, a2) 0x84248, scheduler start 0x84154 (does not return). The firmware runs one
thread of its own, "mai" (0x1001bd92); "idl" is the ROM's idle thread and is not run.

Objects live in a scratch area at the top of RAM that the firmware does not use (to be checked).
"""

from core import REG

SCRATCH, SCRATCH_END = 0x7C000, 0x80000
THREAD_EXIT = 0x8FF00            # a thread returning lands here


class Rtos:
    def __init__(self, machine):
        self.m = machine
        self.next = SCRATCH
        self.threads = []        # dicts: name, entry, param, stack, prio, handle, started
        self.objects = {}        # handle -> (kind, name)
        machine.rtos = self

    def alloc(self, n):
        at = self.next
        self.next = (self.next + n + 15) & ~15
        assert self.next <= SCRATCH_END, "RTOS scratch area full"
        return at

    def thread_create(self, m):
        name = m.cstr(m.reg("a0"), 16)
        t = dict(name=name, entry=m.reg("a1"), param=m.reg("a2"), stack=m.reg("a3"), prio=m.reg("a4"),
                 handle=self.alloc(64), started=False)
        self.threads.append(t)
        self.objects[t["handle"]] = ("thread", name)
        m.log(f"rtos: thread {name!r} entry {t['entry']:#x} stack {t['stack']:#x} prio {t['prio']}")
        m.reg("a0", t["handle"])

    def thread_startup(self, m):
        for t in self.threads:
            if t["handle"] == m.reg("a0"):
                t["started"] = True
        m.reg("a0", 0)

    def object_create(self, kind):
        def make(m):
            name = m.cstr(m.reg("a0"), 16)
            h = self.alloc(32)
            self.objects[h] = (kind, name)
            m.reg("a0", h)
        return make

    def scheduler_start(self, m):
        """Switch to the firmware's main thread (the one with the highest priority that is not
        in ROM), on its own stack. It never comes back here."""
        own = [t for t in self.threads if t["started"] and t["entry"] >= 0x10000000]
        if not own:
            m.log("rtos: no thread to run")
            return
        t = min(own, key=lambda t: t["prio"])
        size = t["stack"]
        base = self.alloc(size)
        m.log(f"rtos: running thread {t['name']!r}")
        m.reg("sp", base + size - 16)
        m.reg("a0", t["param"])
        m.reg("ra", THREAD_EXIT)
        m.uc.reg_write(REG["pc"], t["entry"])
        self.current = t

    def install(self):
        self.m.rom_funcs.update({
            0x84208: self.thread_create,
            0x84224: self.thread_startup,
            0x84268: self.object_create("mutex"),
            0x84248: self.object_create("event"),
            0x84154: self.scheduler_start,
        })
