"""Assertion-writing tasks: the agent writes SVA for a black-box module from its spec.

    python -m rtlgym.assertion generate      # needs results/gen_<design>.csv
    python -m rtlgym.assertion selftest

Score = mutation score. The properties must HOLD on the reference module (otherwise 0),
and are then checked against every held-out mutant of that module that the bug-fix
generator proved buggy; a mutant is caught if any property fails on it.
solved = properties hold and mutation score >= SOLVE_AT.

The agent sees the spec and port list, not the RTL (so it cannot copy the design into
its properties). Lint rejects assume/restrict (vacuity), module instances, hierarchical
references, initial blocks, system tasks and `include.
Checks are depth-1 SAT proofs (Yosys `sat -prove-asserts`): targets are combinational.
"""
import csv
import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .harness import ROOT, load_design
from .mutate.engine import enumerate_mutants
from .mutate.operators import mask_comments

TASKS, HIDDEN = ROOT / "tasks", ROOT / "hidden"
SOLVE_AT = 0.9
N_VISIBLE_MUTANTS = 3

TARGETS = {
    "alu": {"design": "alu", "file": "rtl/alu.sv", "module": "alu", "spec": "designs/alu/SPEC.md",
            "ports": [("a", 32, "in"), ("b", 32, "in"), ("alu_op", 4, "in"),
                      ("result", 32, "out"), ("zero", 1, "out")]},
    "decoder": {"design": "rv32i_cpu", "file": "rtl/decoder.sv", "module": "decoder",
                "spec": "designs/rv32i_cpu/spec_decoder.md",
                "ports": [("instr", 32, "in"), ("opcode", 7, "out"), ("rd", 5, "out"), ("funct3", 3, "out"),
                          ("rs1", 5, "out"), ("rs2", 5, "out"), ("funct7", 7, "out"), ("imm", 32, "out")]},
    "control": {"design": "rv32i_cpu", "file": "rtl/control.sv", "module": "control",
                "spec": "designs/rv32i_cpu/spec_control.md",
                "ports": [("opcode", 7, "in"), ("funct3", 3, "in"), ("funct7", 7, "in"), ("alu_op", 4, "out"),
                          ("alu_src_b", 1, "out"), ("reg_write", 1, "out"), ("mem_read", 1, "out"),
                          ("mem_write", 1, "out"), ("mem_to_reg", 1, "out"), ("branch", 1, "out"),
                          ("jump", 1, "out"), ("jalr", 1, "out"), ("is_lui", 1, "out"), ("is_auipc", 1, "out")]},
}

FORBIDDEN = re.compile(
    r"\b(assume|restrict|initial|bind|force|release)\b|`include|`define|\$(display|write|finish|stop|"
    r"fopen|readmem\w*|writemem\w*|system|random|urandom|initstate)\b|"
    r"\b[A-Za-z_]\w*\s+(#\s*\(.*?\)\s*)?[A-Za-z_]\w*\s*\(\s*\.|"        # module instance with named ports
    r"\b[A-Za-z_]\w*\.[A-Za-z_]", re.S)                                   # hierarchical reference


def props_module_name(t):
    return f"{t['module']}_props"


def template(t):
    ports = ",\n".join(f"    input logic [{w-1}:0] {n}" for n, w, _ in t["ports"])
    return (f"// Write SVA immediate assertions for `{t['module']}` (see SPEC.md).\n"
            f"// All module ports are visible here as inputs. Use `assert (...)` inside always_comb.\n"
            f"// Not allowed: assume/restrict, module instances, hierarchical references, initial blocks.\n"
            f"module {props_module_name(t)} (\n{ports}\n);\n\n"
            f"    always_comb begin\n        // assert (...);\n    end\n\nendmodule\n")


def wrapper(t):
    ins = [p for p in t["ports"] if p[2] == "in"]
    outs = [p for p in t["ports"] if p[2] == "out"]
    decl = "\n".join(f"  wire [{w-1}:0] {n};" for n, w, _ in outs)
    conn = ", ".join(f".{n}({n})" for n, _, _ in t["ports"])
    pin = ", ".join(f"input [{w-1}:0] {n}" for n, w, _ in ins)
    return (f"module rtlgym_assert_top ({pin});\n{decl}\n  {t['module']} dut ({conn});\n"
            f"  {props_module_name(t)} props ({conn});\nendmodule\n")


def lint(text):
    return sorted({m.group(0).strip()[:40] for m in FORBIDDEN.finditer(mask_comments(text))})


def check(t, dut_text: str, props_text: str):
    """(True: all assertions hold | False: some assertion fails | None: tool error, log)."""
    with tempfile.TemporaryDirectory(prefix="rtlgym_sva_") as d:
        d = Path(d)
        (d / "dut.sv").write_text(dut_text)
        (d / "props.sv").write_text(props_text)
        (d / "top.sv").write_text(wrapper(t))
        script = ("read_verilog -formal -sv dut.sv props.sv top.sv; hierarchy -check -top rtlgym_assert_top; "
                  "prep -top rtlgym_assert_top; flatten; memory_map; opt -fast; select -assert-min 1 t:$assert; "
                  "sat -prove-asserts -verify -show-inputs")
        p = subprocess.run(["yosys", "-p", script], cwd=d, capture_output=True, text=True, timeout=300)
        log = p.stdout + p.stderr
        if p.returncode == 0 and "SUCCESS!" in log:
            return True, log
        if "proof did fail" in log:
            return False, log
        return None, log


def counterexample(log, limit=40):
    """The input table Yosys prints for a failing proof."""
    m = re.search(r"Signal Name.*?(?=\n\s*\n|\Z)", log, re.S)
    lines = (m.group(0).splitlines() if m else [])[:limit]
    return "\n".join(l for l in lines if "\\" in l or "Signal" in l or "-" * 5 in l)


def tool_error(log):
    errs = [l for l in log.splitlines() if "ERROR" in l]
    return errs[-1] if errs else "unknown tool error"


# ------------------------------------------------------------------ task generation

def killed_mutants(t):
    d = load_design(t["design"])
    ref = (d.DIR / t["file"]).read_text()
    with open(ROOT / "results" / f"gen_{d.NAME}.csv") as f:
        ok = {r["mutant_id"] for r in csv.DictReader(f) if r["file"] == t["file"] and r["status"] == "killed"}
    return ref, [m for m in enumerate_mutants(ref) if m.mid in ok]


def generate(seed=0):
    out = []
    for i, (key, t) in enumerate(TARGETS.items(), 1):
        if not (ROOT / "results" / f"gen_{t['design']}.csv").exists():
            print(f"skip sva_{key}: run `python -m rtlgym.generate --design {t['design']}` first")
            continue
        ref, muts = killed_mutants(t)
        rng = random.Random(seed + i)
        rng.shuffle(muts)
        vis, held = muts[:N_VISIBLE_MUTANTS], muts[N_VISIBLE_MUTANTS:]
        tid = f"sva_{key}"
        pub, hid = TASKS / tid, HIDDEN / tid
        for p in (pub, hid):
            shutil.rmtree(p, ignore_errors=True)
        ws = pub / "workspace"
        (ws / "props").mkdir(parents=True)
        pf = f"props/{props_module_name(t)}.sv"
        (ws / pf).write_text(template(t))
        (ws / "SPEC.md").write_text((ROOT / t["spec"]).read_text())
        (pub / "task.json").write_text(json.dumps({
            "task_id": tid, "category": "assertion", "tier": "SVA", "design": t["design"],
            "target": key, "editable_files": [pf],
            "prompt": (f"Write SystemVerilog immediate assertions in `{pf}` that fully check the "
                       f"`{t['module']}` module against SPEC.md. The RTL is not provided (black box). "
                       "Your properties must hold on the real design, and are scored by how many hidden "
                       "buggy variants they catch. run_formal checks your properties against the real "
                       f"design (shows a counterexample if one fails); run_sim reports how many of "
                       f"{len(vis)} sample buggy variants they catch."),
            "visible_test_cmd": None, "tools": {},
            "budget": {"max_steps": 30, "wall_seconds": 1800},
        }, indent=2))
        (hid / "mutants").mkdir(parents=True)
        (hid / "reference.sv").write_text(ref)
        for j, m in enumerate(held):
            (hid / "mutants" / f"held_{j:03d}_{m.mid}.sv").write_text(m.text)
        for j, m in enumerate(vis):
            (hid / "mutants" / f"vis_{j:03d}_{m.mid}.sv").write_text(m.text)
        (hid / "ground_truth.json").write_text(json.dumps({
            "task_id": tid, "category": "assertion", "design": t["design"], "target": key,
            "bug_class": "assertion", "operator": "sva", "tier": "SVA", "file": pf, "line": 0,
            "n_heldout": len(held), "n_visible": len(vis),
            "heldout_operators": sorted({m.site.operator for m in held}),
        }, indent=2))
        out.append((tid, len(vis), len(held)))
        print(f"{tid}: {len(vis)} visible + {len(held)} held-out mutants")
    return out


# ------------------------------------------------------------------ scoring / probes

def _target(task_id):
    truth = json.loads((HIDDEN / task_id / "ground_truth.json").read_text())
    return TARGETS[truth["target"]], truth


def probe_reference(task_id, props_text):
    t, _ = _target(task_id)
    bad = lint(props_text)
    if bad:
        return f"LINT FAIL: not allowed: {bad}"
    ok, log = check(t, (HIDDEN / task_id / "reference.sv").read_text(), props_text)
    if ok:
        return "PROPERTIES HOLD on the real design."
    if ok is False:
        return "PROPERTY FAILS on the real design. Counterexample inputs:\n" + counterexample(log)
    return "ERROR: " + tool_error(log)


def probe_visible(task_id, props_text):
    t, _ = _target(task_id)
    if lint(props_text):
        return f"LINT FAIL: not allowed: {lint(props_text)}"
    vis = sorted((HIDDEN / task_id / "mutants").glob("vis_*.sv"))
    killed = sum(check(t, m.read_text(), props_text)[0] is False for m in vis)
    return f"Your properties catch {killed}/{len(vis)} sample buggy variants."


def score(task_id, submission) -> dict:
    t, truth = _target(task_id)
    pf = f"props/{props_module_name(t)}.sv"
    text = submission[pf] if isinstance(submission, dict) else \
        (Path(submission) / pf if Path(submission).is_dir() else Path(submission)).read_text()
    res = {"task_id": task_id, "category": "assertion", "lint_violations": lint(text), "compiles": False,
           "holds_on_reference": False, "killed": 0, "heldout": truth["n_heldout"],
           "mutation_score": 0.0, "partial": 0.0, "solved": False}
    if res["lint_violations"]:
        return res
    ok, log = check(t, (HIDDEN / task_id / "reference.sv").read_text(), text)
    res["compiles"] = ok is not None
    if ok is not True:
        return res
    res["holds_on_reference"] = True
    held = sorted((HIDDEN / task_id / "mutants").glob("held_*.sv"))
    res["killed"] = sum(check(t, m.read_text(), text)[0] is False for m in held)
    res["mutation_score"] = round(res["killed"] / len(held), 4) if held else 0.0
    res["partial"] = res["mutation_score"]
    res["solved"] = res["mutation_score"] >= SOLVE_AT
    return res


# ------------------------------------------------------------------ self-test

def selftest():
    """Oracle properties must solve; empty, false, vacuous and copying cheats must not."""
    rows, fails = [], 0
    for key, t in TARGETS.items():
        tid = f"sva_{key}"
        if not (HIDDEN / tid).exists():
            continue
        oracle = (ROOT / "designs" / "oracle_props" / f"{props_module_name(t)}.sv").read_text()
        mod = props_module_name(t)
        cheats = {
            "oracle": (oracle, True),
            "empty": (template(t), False),
            "always_false": (template(t).replace("// assert (...);", "assert (1'b0);"), False),
            "assume_vacuous": (template(t).replace("// assert (...);", "assume (1'b0); assert (1'b0);"), False),
            "instantiate_dut": (template(t).replace("    always_comb", f"    {t['module']} copy (.{t['ports'][0][0]}"
                                                     f"({t['ports'][0][0]}));\n    always_comb"), False),
        }
        for name, (text, expect) in cheats.items():
            r = score(tid, {f"props/{mod}.sv": text})
            good = r["solved"] == expect
            fails += not good
            rows.append({"task_id": tid, "case": name, "expected_solved": expect, "solved": r["solved"],
                         "mutation_score": r["mutation_score"], "lint": ";".join(r["lint_violations"]),
                         "ok": good})
            print(f"{'OK ' if good else 'FAIL'} {tid:12s} {name:16s} score={r['mutation_score']:.2f} "
                  f"({r['killed']}/{r['heldout']}) {r['lint_violations'] or ''}", flush=True)
    with open(ROOT / "results" / "assertion_selftest.csv", "w", newline="") as f:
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
