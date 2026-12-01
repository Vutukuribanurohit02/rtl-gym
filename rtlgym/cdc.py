"""Structural clock-domain-crossing check on a flattened Yosys netlist.

Rule (classic 2-flop synchronizer discipline):
  For every flop R clocked by domain C whose D input is fed by a flop of another
  domain (a "receiver"):
    1. R's D must come straight from the source flop's Q (no combinational logic),
    2. R's Q must feed the D of another flop in domain C directly (2nd stage),
    3. R's Q must not feed any combinational logic (only that 2nd stage, or
       top-level debug output ports).
Crossings through a memory ($mem_v2) are exempt: the FIFO protects them with
the synchronized pointers. This is a lint, not a proof: it checks structure,
which is what RTL simulation cannot see.
"""
import json
import subprocess
from collections import defaultdict
from pathlib import Path

FLOP_PREFIX = ("$dff", "$adff", "$dffe", "$adffe", "$sdff", "$sdffe", "$sdffce", "$aldff", "$dffsr")


def netlist(files, top, workdir: Path):
    out = workdir / "cdc_netlist.json"
    srcs = " ".join(str(Path(f).resolve()) for f in files)
    script = (f"read_verilog -sv {srcs}; hierarchy -top {top}; proc; flatten; "
              f"memory -nomap; opt_clean; write_json {out}")
    p = subprocess.run(["yosys", "-q", "-p", script], cwd=workdir, capture_output=True, text=True, timeout=300)
    if p.returncode != 0 or not out.exists():
        return None, p.stdout + p.stderr
    return json.loads(out.read_text())["modules"][top], ""


def check(files, top, workdir: Path):
    """Returns (ok: bool | None on tool error, list of violation strings)."""
    mod, err = netlist(files, top, workdir)
    if mod is None:
        return None, [f"yosys error: {err[-300:]}"]
    cells = mod["cells"]
    names = {}
    for n, info in mod["netnames"].items():
        for i, b in enumerate(info["bits"]):
            if isinstance(b, int) and (b not in names or n.startswith("$") is False):
                names[b] = f"{n}[{i}]" if len(info["bits"]) > 1 else n
    out_port_bits = {b for p in mod["ports"].values() if p["direction"] == "output" for b in p["bits"]}

    driver, sinks = {}, defaultdict(list)
    flops = {}
    for cn, c in cells.items():
        is_flop = c["type"].startswith(FLOP_PREFIX)
        for port, bits in c["connections"].items():
            d = c["port_directions"].get(port, "input")
            for b in bits:
                if not isinstance(b, int):
                    continue
                if d == "output":
                    driver[b] = (cn, port)
                else:
                    sinks[b].append((cn, port))
        if is_flop:
            flops[cn] = tuple(c["connections"]["CLK"])

    def is_flop(cn):
        return cn in flops

    def sources(bit, seen):
        """Flops/mem reachable backwards from bit through combinational cells."""
        if bit in seen or not isinstance(bit, int):
            return set()
        seen.add(bit)
        if bit not in driver:
            return set()           # primary input / constant
        cn, port = driver[bit]
        c = cells[cn]
        if is_flop(cn) or c["type"].startswith("$mem"):
            return {cn}
        res = set()
        for p, bits in c["connections"].items():
            if c["port_directions"].get(p) == "input":
                for b in bits:
                    res |= sources(b, seen)
        return res

    violations = []
    for rcv, clk in flops.items():
        c = cells[rcv]
        for i, b in enumerate(c["connections"]["D"]):
            src = sources(b, set())
            foreign = [s for s in src if is_flop(s) and flops[s] != clk]
            if not foreign:
                continue
            q = c["connections"]["Q"][i]
            label = names.get(q, rcv)
            # rule 1: direct connection from a foreign flop's Q
            if not (b in driver and is_flop(driver[b][0]) and driver[b][1] == "Q"):
                violations.append(f"{label}: combinational logic between source domain and synchronizer")
                continue
            # rules 2 + 3: Q feeds only a same-domain flop D (and optionally output ports)
            q_sinks = sinks.get(q, [])
            stage2 = [s for s, p in q_sinks if is_flop(s) and p == "D" and flops[s] == clk]
            logic = [s for s, p in q_sinks if not (is_flop(s) and p == "D" and flops[s] == clk)]
            if not stage2:
                violations.append(f"{label}: crossing has only one synchronizer flop")
            elif logic:
                violations.append(f"{label}: first synchronizer stage drives logic before 2nd stage")
    return not violations, sorted(set(violations))


if __name__ == "__main__":
    import argparse
    import sys
    import tempfile
    ap = argparse.ArgumentParser(description="Structural CDC lint")
    ap.add_argument("--top", required=True)
    ap.add_argument("files", nargs="+")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as t:
        ok, v = check(a.files, a.top, Path(t))
    print("CDC: PASS" if ok else ("CDC: ERROR" if ok is None else "CDC: FAIL"))
    for x in v[:20]:
        print("  " + x)
    sys.exit(0 if ok else 1)
