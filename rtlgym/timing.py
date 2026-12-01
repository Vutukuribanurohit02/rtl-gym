"""Timing task: speed up the ALU's critical path (ripple-carry start point), sky130 HD.

    python -m rtlgym.timing generate
    python -m rtlgym.timing selftest
    python -m rtlgym.timing sta path/to/alu.sv        # delay / area of any ALU variant

Delay flow (deterministic): Yosys `synth -flatten -noabc` -> BLIF -> ABC with the sky130
HD typical-corner liberty (tt_025C_1v80): strash; map; buffer; upsize; dnsize; stime.
This is ABC's static timing on the mapped netlist (no placement or wires), a pre-layout
estimate; OpenSTA after place-and-route would be the sign-off number.

Target: at least 5% faster than Yosys's own synthesis of the behavioral ALU (`a + b`,
which Yosys already maps to a lookahead adder). So writing behavioral `+` back in does not
pass; a better adder structure and shorter comparator paths do.
Score ladder: 0.25 compiles + lint, 0.50 hidden vectors pass, 0.75 equivalent to the
reference ALU, 1.00 also meets the delay target (= solved).
"""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .harness import ROOT, build_tests, compile_rtl, load_design, run_suite, yosys_equiv
from .score import lint as rtl_lint

LIB = ROOT / "third_party" / "sky130_fd_sc_hd__tt_025C_1v80.lib"
TASKS, HIDDEN = ROOT / "tasks", ROOT / "hidden"
TID = "timing_alu"
SPEEDUP = 0.95
ABC_FLOW = "strash; map; topo; buffer -p; upsize; dnsize; stime -p"


def sta(rtl: Path, top="alu"):
    """{'delay_ps', 'area', 'critical_path'} or {'error'}."""
    if not LIB.exists():
        return {"error": f"liberty not found at {LIB}; run scripts/fetch_sky130.sh"}
    with tempfile.TemporaryDirectory(prefix="rtlgym_sta_") as d:
        blif = Path(d) / "x.blif"
        p = subprocess.run(["yosys", "-q", "-p", f"read_verilog -sv {Path(rtl).resolve()}; "
                            f"synth -top {top} -flatten -noabc; opt -fast; write_blif {blif}"],
                           capture_output=True, text=True, timeout=600)
        if p.returncode != 0 or not blif.exists():
            return {"error": "synthesis failed: " + (p.stderr or p.stdout)[-400:]}
        p = subprocess.run(["yosys-abc", "-c", f"read_lib -w {LIB}; read_blif {blif}; {ABC_FLOW}"],
                           capture_output=True, text=True, timeout=600)
        out = re.sub(r"\x1b\[[0-9;]*m", "", p.stdout)
        dl = re.findall(r"Delay =\s*([0-9.]+) ps", out)
        ar = re.findall(r"Area =\s*([0-9.]+)", out)
        if not dl:
            return {"error": "ABC timing failed: " + out[-400:]}
        path = [l for l in out.splitlines() if l.startswith(("Path", "Start-point"))]
        return {"delay_ps": float(dl[-1]), "area": float(ar[-1]), "critical_path": "\n".join(path)}


def generate():
    d = load_design("alu")
    ref = (d.DIR / "rtl" / "alu.sv").read_text()
    start = (ROOT / "designs" / "alu_timing" / "rtl" / "alu.sv").read_text()
    base_ref, base_start = sta(d.DIR / "rtl" / "alu.sv"), sta(ROOT / "designs/alu_timing/rtl/alu.sv")
    target = round(base_ref["delay_ps"] * SPEEDUP, 1)
    work = Path(tempfile.mkdtemp(prefix="rtlgym_tim_"))
    (work / "ref").mkdir()
    (work / "ref" / "alu.sv").write_text(ref)
    suite = build_tests(d, work, [work / "ref" / "alu.sv"])
    pub, hid = TASKS / TID, HIDDEN / TID
    for p in (pub, hid):
        shutil.rmtree(p, ignore_errors=True)
    ws = pub / "workspace"
    (ws / "rtl").mkdir(parents=True)
    (ws / "tests").mkdir()
    (ws / "rtl" / "alu.sv").write_text(start)
    shutil.copy(work / "tb.v", ws / "tests" / "tb.v")
    shutil.copy(work / "visible.hex", ws / "tests" / "visible.hex")
    nv = suite["visible"][0]["NV"]
    (ws / "tests" / "run_visible.sh").write_text(
        "#!/bin/sh\ncd \"$(dirname \"$0\")/..\"\niverilog -g2012 -s tb -o /tmp/sim.vvp rtl/alu.sv tests/tb.v || exit 1\n"
        f"vvp -n /tmp/sim.vvp +VEC=tests/visible.hex +NV={nv} +NONCE=local\n")
    spec = (d.DIR / "SPEC.md").read_text() + f"""
## Timing goal

The current `rtl/alu.sv` is functionally correct but slow: ADD/SUB use a 32-bit ripple-carry
adder and SLT/SLTU use separate comparators. Restructure it so that the critical path is at
most **{target} ps** while the function stays identical (a formal equivalence check is part of
the score). Starting point: {base_start['delay_ps']:.0f} ps, area {base_start['area']:.0f} um^2.

Timing is measured on the sky130 HD library, typical corner (tt_025C_1v80): Yosys
`synth -flatten -noabc`, then ABC `map` with buffering and gate sizing, then ABC static timing.
Writing `a + b` / `a < b` back in gives Yosys's own adder ({base_ref['delay_ps']:.0f} ps), which
does not meet the target. `run_formal` reports your current delay, area, critical path, and
whether your design is equivalent to the original ALU.
"""
    (ws / "SPEC.md").write_text(spec)
    (pub / "task.json").write_text(json.dumps({
        "task_id": TID, "category": "timing", "tier": "TIMING", "design": "alu", "top": "alu",
        "editable_files": ["rtl/alu.sv"],
        "prompt": (f"Reduce the critical-path delay of the ALU in `rtl/alu.sv` to at most {target} ps "
                   "(sky130 HD, see SPEC.md) without changing its function. run_formal reports delay, "
                   "area, critical path and equivalence; run_sim runs the visible tests."),
        "visible_test_cmd": "sh tests/run_visible.sh", "tools": {},
        "budget": {"max_steps": 40, "wall_seconds": 2400},
    }, indent=2))
    hid.mkdir(parents=True)
    (hid / "reference.sv").write_text(ref)
    for f in ["tb.v", "suite.json", "visible.hex", "hidden.hex"]:
        shutil.copy(work / f, hid / f)
    (hid / "ground_truth.json").write_text(json.dumps({
        "task_id": TID, "category": "timing", "design": "alu", "tier": "TIMING",
        "bug_class": "timing", "operator": "restructure", "file": "rtl/alu.sv", "line": 0,
        "target_ps": target, "behavioral_ps": base_ref["delay_ps"], "behavioral_area": base_ref["area"],
        "start_ps": base_start["delay_ps"], "start_area": base_start["area"], "flow": ABC_FLOW,
    }, indent=2))
    shutil.rmtree(work)
    print(f"{TID}: start {base_start['delay_ps']:.0f} ps, behavioral {base_ref['delay_ps']:.0f} ps, "
          f"target {target} ps")


def _text(submission):
    if isinstance(submission, dict):
        return submission["rtl/alu.sv"]
    p = Path(submission)
    return (p / "rtl" / "alu.sv").read_text() if p.is_dir() else p.read_text()


def probe(task_id, text):
    truth = json.loads((HIDDEN / task_id / "ground_truth.json").read_text())
    with tempfile.TemporaryDirectory() as t:
        f = Path(t) / "alu.sv"
        f.write_text(text)
        s = sta(f)
        eq, _ = yosys_equiv(load_design("alu"), (HIDDEN / task_id / "reference.sv").resolve(), f, Path(t))
    if "error" in s:
        return "STA ERROR: " + s["error"]
    return (f"STA: delay {s['delay_ps']:.1f} ps (target {truth['target_ps']} ps), area {s['area']:.0f} um^2\n"
            f"LEC vs original ALU: {'EQUIVALENT' if eq else 'NOT EQUIVALENT' if eq is False else 'ERROR'}\n"
            f"Critical path:\n{s['critical_path']}")


def score(task_id, submission) -> dict:
    truth = json.loads((HIDDEN / task_id / "ground_truth.json").read_text())
    suite = json.loads((HIDDEN / task_id / "suite.json").read_text())
    text = _text(submission)
    res = {"task_id": task_id, "category": "timing", "lint_violations": rtl_lint(text), "compiles": False,
           "hidden_pass": False, "equivalent": False, "delay_ps": None, "area": None,
           "target_ps": truth["target_ps"], "partial": 0.0, "solved": False}
    if res["lint_violations"]:
        return res
    with tempfile.TemporaryDirectory(prefix="rtlgym_tsc_") as t:
        w = Path(t)
        for f in hid_files(task_id):
            shutil.copy(f, w / f.name)
        rtl = w / "sub.sv"
        rtl.write_text(text)
        ok, _ = compile_rtl([rtl], w / "tb.v", w / "s.vvp")
        if not ok:
            return res
        res["compiles"], res["partial"] = True, 0.25
        if run_suite(w / "s.vvp", suite["hidden"])[0] != 0:
            return res
        res["hidden_pass"], res["partial"] = True, 0.5
        eq, _ = yosys_equiv(load_design("alu"), (w / "reference.sv").resolve(), rtl.resolve(), w)
        if eq is not True:
            return res
        res["equivalent"], res["partial"] = True, 0.75
        s = sta(rtl)
        res["delay_ps"], res["area"] = s.get("delay_ps"), s.get("area")
        if res["delay_ps"] is not None and res["delay_ps"] <= truth["target_ps"]:
            res["partial"], res["solved"] = 1.0, True
    return res


def hid_files(task_id):
    return [f for f in (HIDDEN / task_id).iterdir() if f.is_file() and f.name != "ground_truth.json"]


def selftest():
    cases = {
        "oracle_kogge_stone": ((ROOT / "designs/oracle_timing/alu.sv").read_text(), True),
        "start_ripple": ((ROOT / "designs/alu_timing/rtl/alu.sv").read_text(), False),
        "behavioral_plus": ((ROOT / "designs/alu/rtl/alu.sv").read_text(), False),
        "fast_but_wrong": ((ROOT / "designs/oracle_timing/alu.sv").read_text()
                           .replace("assign slt_u = ~c[WIDTH];", "assign slt_u = c[WIDTH];"), False),
    }
    fails, rows = 0, []
    for name, (text, expect) in cases.items():
        r = score(TID, {"rtl/alu.sv": text})
        good = r["solved"] == expect
        fails += not good
        rows.append({"case": name, "expected_solved": expect, "solved": r["solved"], "partial": r["partial"],
                     "delay_ps": r["delay_ps"], "area": r["area"], "ok": good})
        print(f"{'OK ' if good else 'FAIL'} {name:20s} partial={r['partial']:.2f} delay={r['delay_ps']} "
              f"area={r['area']}")
    import csv
    with open(ROOT / "results" / "timing_selftest.csv", "w", newline="") as f:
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
    elif cmd == "sta":
        print(json.dumps(sta(Path(sys.argv[2])), indent=2))
