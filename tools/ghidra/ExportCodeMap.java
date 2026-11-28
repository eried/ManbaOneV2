// Ghidra script: write the address ranges that Ghidra decoded as instructions, one
// "start end" pair (hex, end exclusive) per line, for tools/resources.py.
// Arguments: <output file>
//@category Manba

import ghidra.app.script.GhidraScript;
import ghidra.program.model.address.AddressRange;
import ghidra.program.model.address.AddressSet;
import ghidra.program.model.listing.Instruction;
import ghidra.program.model.listing.InstructionIterator;

import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;

public class ExportCodeMap extends GhidraScript {
    @Override
    public void run() throws Exception {
        AddressSet code = new AddressSet();
        InstructionIterator it = currentProgram.getListing().getInstructions(true);
        while (it.hasNext() && !monitor.isCancelled()) {
            Instruction ins = it.next();
            code.add(ins.getMinAddress(), ins.getMaxAddress());
        }
        int n = 0;
        try (PrintWriter w = new PrintWriter(Files.newBufferedWriter(Paths.get(getScriptArgs()[0]), StandardCharsets.UTF_8))) {
            w.println("# Instruction ranges decoded by Ghidra in " + currentProgram.getName()
                    + " (run-time addresses, end exclusive)");
            for (AddressRange r : code) {
                w.printf("%08x %08x%n", r.getMinAddress().getOffset(), r.getMaxAddress().getOffset() + 1);
                n++;
            }
        }
        println("Wrote " + n + " code ranges");
    }
}
