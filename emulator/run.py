"""The emulator in a terminal: run scenarios, or take steps one line at a time.

    python emulator/run.py tests/scenarios/rainbow_follows_triggers.json      # trace, exit 0 / 1
    python emulator/run.py a.json b.json --quiet                               # only the verdicts
    python emulator/run.py a.json --json                                       # one JSON result per scenario
    python emulator/run.py --repl [--firmware stock|updater.exe|settings.json]

In --repl mode each input line is a step, as JSON ({"press": "a", "for": 100}) or short words:
    wait 100 | press a b | press a for 100 | release [a] | set lt=0.5 lx=-1 | ramp lt=0:1 over 500
    screen led_mode=breathing color=red brightness=50 | menu down start | usb xinput | battery 40
    record NAME | stop NAME | expect engine=NAME | picture out.png | state | quit
and the answer is one JSON line: time, LEDs, screen page, what a PC sees, and any check results.
Scenario format: emulator/scenario.py.
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tools")]

import scenario  # noqa: E402


def words(line):
    """A short-words line as a step dict."""
    parts = line.split()
    cmd, args = parts[0], parts[1:]

    def kv(items):
        out = {}
        for it in items:
            k, v = it.split("=", 1)
            try:
                out[k] = float(v) if "." in v or k in ("lx", "ly", "rx", "ry", "lt", "rt") else int(v)
            except ValueError:
                out[k] = {"true": True, "false": False}.get(v.lower(), v.replace("_", " "))
        return out
    if cmd == "wait":
        return {"wait": int(args[0])}
    if cmd == "press":
        if "for" in args:
            i = args.index("for")
            return {"press": args[:i], "for": int(args[i + 1])}
        return {"press": args}
    if cmd == "release":
        return {"release": args or "all"}
    if cmd == "set":
        return {"set": kv(args)}
    if cmd == "ramp":
        over = 500
        if "over" in args:
            i = args.index("over")
            over, args = int(args[i + 1]), args[:i]
        return {"ramp": {a.split("=")[0]: [float(x) for x in a.split("=")[1].split(":")] for a in args}, "over": over}
    if cmd == "screen":
        return {"screen": kv(args)}
    if cmd == "menu":
        return {"menu": args}
    if cmd in ("usb", "battery", "vbus", "power", "record", "stop", "picture"):
        v = args[0] if args else None
        if cmd == "battery":
            v = int(v)
        elif cmd in ("vbus", "power"):
            v = v.lower() in ("1", "true", "on", "yes")
        elif cmd == "usb" and v in ("off", "none", "false"):
            v = False
        return {cmd: v}
    if cmd == "expect":
        return {"expect": kv(args)}
    raise ValueError(f"unknown command {cmd!r}")


def state(r, checks=(), since=None):
    e = r.e
    out = {"t": e.now, "leds": e.leds, "page": r.screen.page}
    if since is not None:
        out["events"] = [{"t": t, "kind": k, "text": x} for t, k, x, n in e.events if n > since]
    if e.m.u8(0x1101B) == 4:
        x = e.xinput()
        out["xinput"] = dict(x, buttons=sorted(x["buttons"]))
    if checks:
        out["checks"] = [{"check": c[1], "ok": c[2], "detail": c[3]} for c in checks]
    return out


def repl(fw):
    spec = None if fw in (None, "stock") else ({"settings_file": fw} if fw.endswith(".json") else fw)
    r = scenario.Run({"firmware": spec, "steps": []})
    print(json.dumps(state(r)), flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line in ("quit", "exit"):
            break
        try:
            if line == "state":
                print(json.dumps(state(r)), flush=True)
                continue
            st = json.loads(line) if line.startswith("{") else words(line)
            before = len(r.results)
            seen = r.e.monitor.seq
            r.step(len(r.results), st)
            print(json.dumps(state(r, r.results[before:], seen)), flush=True)
        except Exception as error:  # the session goes on after a bad line
            print(json.dumps({"error": str(error)}), flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenarios", nargs="*", help="scenario .json files")
    ap.add_argument("--repl", action="store_true", help="one step per input line, one JSON state per output line")
    ap.add_argument("--firmware", help="for --repl: stock, an updater .exe or a settings .json")
    ap.add_argument("--quiet", action="store_true", help="only the verdicts")
    ap.add_argument("--json", action="store_true", help="one JSON result per scenario")
    ap.add_argument("--events", action="store_true", help="also print the event log (what reached the PC, the screen "
                                                          "link, LEDs, rumble, macros, crashes)")
    a = ap.parse_args(argv)
    if a.repl:
        repl(a.firmware)
        return 0
    if not a.scenarios:
        ap.print_help()
        return 2
    all_ok = True
    for path in a.scenarios:
        log = (lambda line: None) if (a.quiet or a.json) else print
        ok, r = scenario.run_file(path, log=log)
        all_ok &= ok
        if a.events and not a.json:
            for t, kind, text, _ in r.e.events:
                print(f"  {t:7d} ms  {kind:7s} {text}")
        if a.json:
            print(json.dumps({"scenario": path, "ok": ok, "t": r.e.now, "leds": r.e.leds,
                              "events": [{"t": t, "kind": k, "text": x} for t, k, x, _ in r.e.events] if a.events else None,
                              "checks": [{"step": c[0], "check": c[1], "ok": c[2], "detail": c[3]} for c in r.results]}))
        else:
            fails = [c for c in r.results if not c[2]]
            print(f"{'PASS' if ok else 'FAIL'}  {path}  ({len(r.results)} checks"
                  + (f", {len(fails)} failed: " + "; ".join(f"{c[1]}: {c[3]}" for c in fails) if fails else "") + ")")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
