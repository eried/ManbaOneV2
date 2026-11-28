// Ghidra pre-analysis script for a ZhiXu/JieLi screen firmware app.bin (pi32v2).
//
// Needs a pi32v2 language module (for example https://github.com/quarkslab/ghidra-jieli).
// Import app.bin as a raw binary at 0x1000100 (language pi32v2:LE:32:default), then run
// this as a -preScript with arguments: <symbols.txt> [<seeds.txt>]
// Symbols use the same format as manba_v2.21_symbols.txt.
//@category Manba

import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.Address;
import ghidra.program.model.address.AddressSet;
import ghidra.program.model.listing.CodeUnit;
import ghidra.program.model.listing.Function;
import ghidra.program.model.mem.Memory;
import ghidra.program.model.mem.MemoryBlock;
import ghidra.program.model.symbol.SourceType;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;

public class JieliScreenSetup extends GhidraScript {

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        Memory mem = currentProgram.getMemory();
        MemoryBlock app = mem.getBlock(toAddr(0x1000100L));
        if (app == null) {
            throw new IllegalStateException("import app.bin as a raw binary at 0x1000100");
        }
        if (mem.getBlock("ram") == null) {
            app.setName("app");
            app.setWrite(false);
            app.setExecute(true);
            MemoryBlock ram = mem.createUninitializedBlock("ram", toAddr(0x0L), 0x40000, false);
            ram.setRead(true);
            ram.setWrite(true);
        }
        int named = 0;
        if (args.length > 0) {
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
                String name = parts.length > 2 ? parts[2] : null;
                if (parts[1].equals("func")) {
                    disassemble(addr);
                    Function f = getFunctionAt(addr);
                    if (f == null) {
                        f = createFunction(addr, name);
                    }
                    if (f != null && name != null) {
                        f.setName(name, SourceType.USER_DEFINED);
                    }
                    if (comment != null) {
                        setPlateComment(addr, comment);
                    }
                } else if (parts[1].equals("label")) {
                    if (name != null) {
                        createLabel(addr, name, true, SourceType.USER_DEFINED);
                    }
                    if (comment != null) {
                        setEOLComment(addr, comment);
                    }
                } else if (parts[1].equals("comment")) {
                    currentProgram.getListing().setComment(addr, CodeUnit.PRE_COMMENT, comment);
                }
                named++;
            }
        }
        int seeded = 0;
        if (args.length > 1) {
            for (String s : Files.readAllLines(Paths.get(args[1]), StandardCharsets.UTF_8)) {
                s = s.strip();
                if (s.isEmpty() || s.startsWith("#")) {
                    continue;
                }
                Address addr = toAddr(Long.decode(s));
                if (getFunctionAt(addr) == null && disassemble(addr) && createFunction(addr, null) != null) {
                    seeded++;
                }
            }
        }
        println("Applied " + named + " symbols, seeded " + seeded + " functions");
    }
}
