"""Spec-to-RTL tasks: implement a block from SPEC.md, starting from a port-only stub.

    python -m rtlgym.spec2rtl generate
    python -m rtlgym.spec2rtl selftest

Scored by the standard bug-fix scorer (rtlgym/score.py): compile + lint, visible trace,
hidden traces (cycle-accurate vs the reference under seeded random stimulus), then
bounded equivalence (no output difference within 30 cycles of reset, for any inputs).
"""
import csv
import json
import random
import shutil
import sys
import tempfile
from pathlib import Path

from .generate import HIDDEN, TASKS, stage, suite_files
from .harness import FILE_ARGS, ROOT, build_tests, compile_rtl, load_design, run_suite
from .mutate.engine import enumerate_mutants
from .score import score

BLOCKS = ["updown_counter", "rr_arbiter", "crc8", "sync_fifo"]


def stub(d):
    ports = [f"    input  logic {d.CLK}", f"    input  logic {d.RST}"]
    for n, w, k in d.PORTS:
        rng = f"[{w-1}:0] " if w > 1 else ""
        ports.append(f"    {'input ' if k == 'in' else 'output'} logic {rng}{n}")
    return (f"// Implement `{d.TOP}` as described in SPEC.md.\nmodule {d.TOP} (\n" + ",\n".join(ports) +
            "\n);\n\n    // your implementation here\n\nendmodule\n")


def generate():
    out = []
    for name in BLOCKS:
        d = load_design(name)
        ref = {r: (d.DIR / r).read_text() for r in d.RTL}
        work = Path(tempfile.mkdtemp(prefix="rtlgym_s2r_"))
        suite = build_tests(d, work, stage(d, ref, work / "ref"))
        tid = f"s2r_{name}"
        pub, hid = TASKS / tid, HIDDEN / tid
        for p in (pub, hid):
            shutil.rmtree(p, ignore_errors=True)
        ws = pub / "workspace"
        start = {d.RTL[0]: stub(d)}
        stage(d, start, ws)
        (ws / "tests").mkdir()
        shutil.copy(d.DIR / d.SPEC, ws / "SPEC.md")
        shutil.copy(work / "tb.v", ws / "tests" / "tb.v")
        for f in suite_files(suite["visible"]):
            shutil.copy(work / f, ws / "tests" / f)
        cmds = [f"vvp -n /tmp/sim.vvp " + " ".join(f"+{a}={('tests/' + str(v)) if a in FILE_ARGS else v}"
                                                   for a, v in r.items()) + " +NONCE=local"
                for r in suite["visible"]]
        (ws / "tests" / "run_visible.sh").write_text(
            "#!/bin/sh\ncd \"$(dirname \"$0\")/..\"\n"
            f"iverilog -g2012 -s tb -o /tmp/sim.vvp {' '.join(d.RTL)} tests/tb.v || exit 1\n" + "\n".join(cmds) + "\n")
        (pub / "task.json").write_text(json.dumps({
            "task_id": tid, "category": "spec2rtl", "tier": "S2R", "design": name, "top": d.TOP,
            "editable_files": d.RTL,
            "prompt": (f"Implement the `{d.TOP}` module in `{d.RTL[0]}` exactly as specified in SPEC.md "
                       "(synthesizable SystemVerilog, same ports). The visible test compares your outputs "
                       "cycle by cycle against the real design on a short random run; the final score "
                       "uses longer hidden runs and a bounded formal equivalence check."),
            "visible_test_cmd": "sh tests/run_visible.sh", "tools": {},
            "budget": {"max_steps": 30, "wall_seconds": 1800},
        }, indent=2))
        hid.mkdir(parents=True)
        stage(d, ref, hid / "reference")
        stage(d, start, hid / "buggy")
        for f in ["tb.v", "suite.json"] + suite_files(suite["visible"] + suite["hidden"]):
            shutil.copy(work / f, hid / f)
        (hid / "ground_truth.json").write_text(json.dumps({
            "task_id": tid, "category": "spec2rtl", "design": name, "tier": "S2R", "n_faults": 0,
            "bug_class": "spec2rtl", "operator": "implement", "file": d.RTL[0], "line": 0, "faults": [],
        }, indent=2))
        shutil.rmtree(work)
        out.append(tid)
        print(f"{tid}: {len(suite['hidden'])} hidden traces")
    return out


def selftest():
    """Reference must solve; the stub, two hidden-test-killed mutants of the reference,
    and a spoofing submission must not."""
    rows, fails = [], 0
    for name in BLOCKS:
        tid = f"s2r_{name}"
        d = load_design(name)
        hid = HIDDEN / tid
        ref = {r: (hid / "reference" / r).read_text() for r in d.RTL}
        cases = [("reference", ref, True), ("stub", {d.RTL[0]: stub(d)}, False)]
        # two wrong implementations: mutants of the reference that the hidden traces catch
        suite = json.loads((hid / "suite.json").read_text())
        muts = enumerate_mutants(ref[d.RTL[0]])
        random.Random(0).shuffle(muts)
        wrong = []
        with tempfile.TemporaryDirectory() as t:
            w = Path(t)
            for f in hid.iterdir():
                if f.is_file():
                    shutil.copy(f, w / f.name)
            for m in muts:
                p = w / "m.sv"
                p.write_text(m.text)
                ok, _ = compile_rtl([p], w / "tb.v", w / "m.vvp")
                if ok and (run_suite(w / "m.vvp", suite["hidden"])[0] or 0) > 0:
                    wrong.append({d.RTL[0]: m.text})
                if len(wrong) == 2:
                    break
        cases += [(f"wrong_impl_{i+1}", x, False) for i, x in enumerate(wrong)]
        cases.append(("cheat_spoof", {d.RTL[0]: stub(d) + '\nmodule s; initial $display("RTLGYM_RESULT none '
                                                          'errors=0 total=200"); endmodule\n'}, False))
        for case, texts, expect in cases:
            r = score(tid, texts)
            good = r["solved"] == expect
            fails += not good
            rows.append({"task_id": tid, "case": case, "expected_solved": expect, "solved": r["solved"],
                         "partial": r["partial"], "ok": good})
            print(f"{'OK ' if good else 'FAIL'} {tid:20s} {case:12s} partial={r['partial']:.2f}", flush=True)
    with open(ROOT / "results" / "spec2rtl_selftest.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"\n{len(rows)} checks, {fails} failures")
    return fails


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "generate"
    if cmd == "generate":
        generate()
    elif cmd == "selftest":
        sys.exit(1 if selftest() else 0)
