// Ghidra post-analysis script: decompile every function into one C file plus an index.
// Arguments: <output directory>
//@category Manba

import ghidra.app.decompiler.DecompInterface;
import ghidra.app.decompiler.DecompileOptions;
import ghidra.app.decompiler.DecompileResults;
import ghidra.app.script.GhidraScript;
import ghidra.program.model.listing.Function;

import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;

public class ExportDecompiled extends GhidraScript {

    @Override
    public void run() throws Exception {
        String[] args = getScriptArgs();
        if (args.length < 1) {
            throw new IllegalArgumentException("usage: ExportDecompiled.java <output directory>");
        }
        Path out = Paths.get(args[0]);
        Files.createDirectories(out);

        DecompInterface decompiler = new DecompInterface();
        decompiler.setOptions(new DecompileOptions());
        decompiler.toggleCCode(true);
        if (!decompiler.openProgram(currentProgram)) {
            throw new IllegalStateException("decompiler: " + decompiler.getLastMessage());
        }

        int total = 0, failed = 0;
        String stem = currentProgram.getName().replaceFirst("\\.[^.]*$", "");
        try (PrintWriter code = new PrintWriter(Files.newBufferedWriter(out.resolve(stem + "_decompiled.c"), StandardCharsets.UTF_8));
             PrintWriter index = new PrintWriter(Files.newBufferedWriter(out.resolve("functions.tsv"), StandardCharsets.UTF_8))) {
            code.println("// Decompiled with Ghidra from " + currentProgram.getName() + ".");
            code.println("// Addresses are run-time addresses; see tools/ghidra/README.md.");
            index.println("address\tname\tbytes\tcallers\tcallees\tdecompiled");
            for (Function f : currentProgram.getFunctionManager().getFunctions(true)) {
                if (monitor.isCancelled()) {
                    break;
                }
                if (!currentProgram.getMemory().getBlock(f.getEntryPoint()).isInitialized()) {
                    // Mask ROM routine: no code in the image, only a name.
                    index.println(f.getEntryPoint() + "\t" + f.getName() + "\t0\t"
                            + f.getCallingFunctions(monitor).size() + "\t0\trom");
                    continue;
                }
                total++;
                DecompileResults r = decompiler.decompileFunction(f, 60, monitor);
                boolean ok = r != null && r.decompileCompleted() && r.getDecompiledFunction() != null;
                code.println();
                code.println("// ---- " + f.getEntryPoint() + " " + f.getName()
                        + (ok ? "" : "  (decompilation failed: " + (r == null ? "?" : r.getErrorMessage()) + ")"));
                if (ok) {
                    code.print(r.getDecompiledFunction().getC());
                } else {
                    failed++;
                }
                index.println(f.getEntryPoint() + "\t" + f.getName() + "\t" + f.getBody().getNumAddresses() + "\t"
                        + f.getCallingFunctions(monitor).size() + "\t" + f.getCalledFunctions(monitor).size() + "\t"
                        + (ok ? "yes" : "no"));
            }
        } finally {
            decompiler.dispose();
        }
        println("Decompiled " + (total - failed) + " of " + total + " functions into " + out);
    }
}
