// Ghidra pre-analysis script for a descrambled Manba One V2 main firmware (xcod.bin).
//
// Import xcod.bin as a raw binary at 0x10000000 (RISCV:LE:32:default), then run
// this as a -preScript with arguments: <symbols.txt> [<seeds.txt>]
//
// It recreates the run-time memory map (the startup code copies parts of the
// image to RAM), marks the peripheral registers, applies names and comments
// from the symbols file and starts disassembly at the seed addresses.
//@category Manba

import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.listing.CodeUnit;
import ghidra.program.model.listing.Function;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.SourceType;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.List;

public class ManbaSetup extends GhidraScript {

    private Memory mem;

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 1) {
            throw new IllegalArgumentException("usage: ManbaSetup.java <symbols.txt> [<seeds.txt>]");
        }
        mem = currentProgram.getMemory();

        MemoryBlock flash = mem.getBlock(toAddr(0x10000000L));
        if (flash == null || flash.getStart().getOffset() != 0x10000000L) {
            throw new IllegalStateException("import xcod.bin as a raw binary at base 0x10000000");
        }
        if (mem.getBlock("comm") == null) {
            createMemoryMap(flash);
        } else {
            println("Memory map already present; only applying symbols");
        }
        applySymbols(args);
    }

    private void createMemoryMap(MemoryBlock flash) throws Exception {
        // Copied from flash by the startup code at 0x1001b936.
        copy("comm", 0x14400L, 0x10000200L, 0x3c00, true);
        copy("aram", 0x50000L, 0x10003e00L, 0x3e00, true);
        copy("dram", 0x54000L, 0x10007c00L, 0x2400, true);

        // flash_init: reset code; flash_copies: load images of the three blocks above
        // (data here, so they are not analyzed twice); flash: code and constants.
        mem.split(flash, toAddr(0x10000200L));
        MemoryBlock copies = mem.getBlock(toAddr(0x10000200L));
        mem.split(copies, toAddr(0x1000a000L));
        setBlock(mem.getBlock(toAddr(0x10000000L)), "flash_init", true);
        setBlock(mem.getBlock(toAddr(0x10000200L)), "flash_copies", false);
        setBlock(mem.getBlock(toAddr(0x1000a000L)), "flash", true);

        // Not part of the image.
        blank("sfr", 0x0L, 0x1000, false).setVolatile(true);
        blank("ram", 0x10000L, 0x4400, false);
        blank("ram_hi", 0x18000L, 0x8000, false);
        blank("aram_bss", 0x53e00L, 0x200, false);
        blank("dram_bss", 0x56400L, 0x1c00, false);
        blank("rom", 0x80000L, 0x10000, true);
    }

    private void applySymbols(String[] args) throws Exception {
        int named = 0;
        for (String raw : Files.readAllLines(Paths.get(args[0]), StandardCharsets.UTF_8)) {
            String line = raw.strip();
            if (line.isEmpty() || line.startsWith("#")) {
                continue;
            }
            String comment = null;
            int hash = line.indexOf(" #");
            if (hash >= 0) {
                comment = line.substring(hash + 2).strip();
                line = line.substring(0, hash).strip();
            }
            String[] parts = line.split("\\s+");
            Address addr = toAddr(Long.decode(parts[0]));
            String kind = parts[1];
            String name = parts.length > 2 ? parts[2] : null;
            if (kind.equals("func")) {
                boolean code = disassemble(addr);
                Function f = getFunctionAt(addr);
                if (f == null && code) {
                    f = createFunction(addr, name);
                }
                if (f == null) {
                    // Mask ROM (not in the image): a one-address function still names the calls.
                    f = currentProgram.getFunctionManager().createFunction(name, addr,
                            new ghidra.program.model.address.AddressSet(addr), SourceType.USER_DEFINED);
                }
                if (name != null) {
                    f.setName(name, SourceType.USER_DEFINED);
                }
                if (comment != null) {
                    setPlateComment(addr, comment);
                }
            } else if (kind.equals("label")) {
                if (name != null) {
                    createLabel(addr, name, true, SourceType.USER_DEFINED);
                }
                if (parts.length > 3) {
                    // Optional size: make it a byte array so the decompiler shows name[i].
                    int size = Integer.decode(parts[3]);
                    // comm also holds initialized data, so only refuse real instructions.
                    if (currentProgram.getListing().getInstructions(
                            new ghidra.program.model.address.AddressSet(addr, addr.add(size - 1)), true).hasNext()) {
                        throw new IllegalArgumentException("refusing to retype code at " + addr);
                    }
                    clearListing(addr, addr.add(size - 1));
                    createData(addr, new ghidra.program.model.data.ArrayDataType(
                            ghidra.program.model.data.ByteDataType.dataType, size, 1));
                }
                if (comment != null) {
                    setEOLComment(addr, comment);
                }
            } else if (kind.equals("comment")) {
                currentProgram.getListing().setComment(addr, CodeUnit.PRE_COMMENT, comment);
            } else {
                throw new IllegalArgumentException("unknown kind '" + kind + "' in: " + raw);
            }
            named++;
        }
        println("Applied " + named + " symbols");

        if (args.length > 1) {
            List<String> seeds = Files.readAllLines(Paths.get(args[1]), StandardCharsets.UTF_8);
            int count = 0;
            for (String s : seeds) {
                s = s.strip();
                if (s.isEmpty() || s.startsWith("#")) {
                    continue;
                }
                Address addr = toAddr(Long.decode(s));
                if (getFunctionAt(addr) == null && disassemble(addr)) {
                    createFunction(addr, null);
                    count++;
                }
            }
            println("Seeded " + count + " functions");
        }
    }

    private void copy(String name, long vma, long lma, int size, boolean exec) throws Exception {
        byte[] bytes = new byte[size];
        if (mem.getBytes(toAddr(lma), bytes) != size) {
            throw new IllegalStateException("short read for " + name);
        }
        MemoryBlock block = mem.createInitializedBlock(name, toAddr(vma), new ByteArrayInputStream(bytes),
                size, monitor, false);
        block.setRead(true);
        block.setWrite(true);
        block.setExecute(exec);
        block.setComment(String.format("copied from flash 0x%08x at startup", lma));
    }

    private void setBlock(MemoryBlock block, String name, boolean exec) throws Exception {
        block.setName(name);
        block.setRead(true);
        block.setWrite(false);
        block.setExecute(exec);
    }

    private MemoryBlock blank(String name, long start, int size, boolean exec) throws Exception {
        MemoryBlock block = mem.createUninitializedBlock(name, toAddr(start), size, false);
        block.setRead(true);
        block.setWrite(!exec);
        block.setExecute(exec);
        return block;
    }
}
