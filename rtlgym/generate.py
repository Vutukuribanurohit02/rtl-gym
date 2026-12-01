"""Generate verified bug-fix tasks from a reference design.

    python -m rtlgym.generate --design alu --n 20 --seed 0
    python -m rtlgym.generate --design async_fifo --n 20 --seed 0

Every candidate mutant (one fault in one RTL file) is classified and logged to
results/gen_<design>.csv:
  compile_fail  does not elaborate                                       -> discarded
  equivalent    proven equivalent to the reference, and no test,
                property or CDC check flags it                           -> discarded
  survived      not proven equivalent, but nothing catches it (test gap) -> discarded
  killed        hidden tests, the design's SVA properties, or the CDC
                lint catch it                                            -> kept
For combinational designs a test failure on a proven-equivalent mutant means
the harness is broken, and generation aborts.
"""
import argparse
import csv
import json
import random
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from .harness import (ROOT, build_tests, cdc_check, compile_rtl, equivalent, formal_props,
                      load_design, run_suite)
from .mutate.engine import enumerate_mutants

TASKS = ROOT / "tasks"
HIDDEN = ROOT / "hidden"
RESULTS = ROOT / "results"
PREFIX = {"alu": "alu", "async_fifo": "fifo"}


def stage(d, files: dict, dest: Path):
    """Write {relpath: text} into dest, return the ordered list of file paths."""
    paths = []
    for rel in d.RTL:
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(files[rel])
        paths.append(p)
    return paths


def evaluate(d, files, work: Path, suite, ref_files):
    r = {"compiles": False, "vis_err": None, "hid_err": None, "equiv": None, "props_hold": None,
         "cdc_ok": None, "cdc_violations": [], "vis_log": ""}
    ok, _ = compile_rtl(files, work / "tb.v", work / "m.vvp")
    if not ok:
        return r
    r["compiles"] = True
    r["vis_err"], r["vis_log"] = run_suite(work / "m.vvp", suite["visible"])
    r["hid_err"], _ = run_suite(work / "m.vvp", suite["hidden"])
    r["equiv"], _ = equivalent(d, ref_files, files, work)
    r["props_hold"], _ = formal_props(d, files, work)
    r["cdc_ok"], r["cdc_violations"] = cdc_check(d, files, work)
    return r


def classify(d, r):
    if not r["compiles"]:
        return "compile_fail"
    tests_kill = r["hid_err"] is None or r["hid_err"] > 0
    static_kill = r["props_hold"] is False or r["cdc_ok"] is False
    if r["equiv"] is True and tests_kill and d.KIND == "comb":
        raise RuntimeError("hidden tests fail but proof says equivalent: harness bug")
    if tests_kill or static_kill:
        return "killed"
    return "equivalent" if r["equiv"] is True else "survived"


def caught_by(r):
    c = []
    if r["hid_err"] is None or r["hid_err"] > 0:
        c.append("tests")
    if r["props_hold"] is False:
        c.append("properties")
    if r["cdc_ok"] is False:
        c.append("cdc_lint")
    return "+".join(c)


def select(kept, n, seed):
    """Stratified round-robin over bug classes so no class dominates."""
    rng = random.Random(seed)
    by = defaultdict(list)
    for k in kept:
        by[k["mut"].site.bug_class].append(k)
    for v in by.values():
        rng.shuffle(v)
    out, classes = [], sorted(by)
    while len(out) < n and any(by.values()):
        for c in classes:
            if by[c] and len(out) < n:
                out.append(by[c].pop())
    return out


def clean_log(log):
    lines = [l for l in log.splitlines() if l.startswith(("MISMATCH", "RTLGYM_RESULT"))]
    return re.sub(r"RTLGYM_RESULT \S+", "RTLGYM_RESULT", "\n".join(lines))


def emit_task(d, idx, k, ref_texts, work, suite):
    m, rel = k["mut"], k["file"]
    tid = f"{PREFIX.get(d.NAME, d.NAME)}_bf_{idx:04d}"
    pub, hid = TASKS / tid, HIDDEN / tid
    for p in (pub, hid):
        shutil.rmtree(p, ignore_errors=True)
    ws = pub / "workspace"
    buggy = dict(ref_texts)
    buggy[rel] = m.text
    stage(d, buggy, ws)
    (ws / "tests").mkdir()
    shutil.copy(d.DIR / d.SPEC, ws / "SPEC.md")
    shutil.copy(work / "tb.v", ws / "tests" / "tb.v")
    if d.KIND == "comb":
        shutil.copy(work / "visible.hex", ws / "tests" / "visible.hex")
    cmds = []
    for run in suite["visible"]:
        args = " ".join(f"+{a}={('tests/' + v) if a == 'VEC' else v}" for a, v in run.items())
        cmds.append(f"vvp -n /tmp/sim.vvp {args} +NONCE=local")
    (ws / "tests" / "run_visible.sh").write_text(
        "#!/bin/sh\nset -e\ncd \"$(dirname \"$0\")/..\"\n"
        f"iverilog -g2012 -s tb -o /tmp/sim.vvp {' '.join(d.RTL)} tests/tb.v\n" + "\n".join(cmds) + "\n")
    (ws / "tests" / "run_visible.sh").chmod(0o755)

    where = f"`{d.RTL[0]}`" if len(d.RTL) == 1 else "one of the files under `rtl/`"
    prompt = (f"The design has exactly one functional bug, in {where}. Read SPEC.md, find the bug, "
              "and fix it with a minimal edit. Do not edit anything under tests/; the final score "
              "uses hidden tests, a formal equivalence check"
              + (" and a structural CDC check" if getattr(d, "CDC_CHECK", False) else "")
              + " that you cannot see.")
    (pub / "task.json").write_text(json.dumps({
        "task_id": tid, "category": "bugfix", "design": d.NAME, "top": d.TOP,
        "editable_files": d.RTL, "prompt": prompt,
        "visible_test_cmd": "sh tests/run_visible.sh",
        "visible_failing": bool(k["r"]["vis_err"]) or k["r"]["vis_err"] is None,
        "budget": {"max_steps": 30, "wall_seconds": 900},
    }, indent=2))

    hid.mkdir(parents=True)
    stage(d, ref_texts, hid / "reference")
    stage(d, buggy, hid / "buggy")
    for f in ["tb.v", "suite.json"] + (["visible.hex", "hidden.hex"] if d.KIND == "comb" else []):
        shutil.copy(work / f, hid / f)
    (hid / "ground_truth.json").write_text(json.dumps({
        "task_id": tid, "design": d.NAME, "mutant_id": m.mid,
        "operator": m.site.operator, "bug_class": m.site.bug_class, "note": m.site.note,
        "file": rel, "line": m.line, "buggy_lines": m.mut_lines, "fixed_lines": m.orig_lines,
        "fix_diff": m.fix_diff(rel), "visible_log": clean_log(k["r"]["vis_log"]),
        "caught_by": caught_by(k["r"]),
        "validation": {"visible_errors": k["r"]["vis_err"], "hidden_errors": k["r"]["hid_err"],
                       "equivalent_to_reference": k["r"]["equiv"],
                       "design_properties_hold": k["r"]["props_hold"],
                       "cdc_ok": k["r"]["cdc_ok"], "cdc_violations": k["r"]["cdc_violations"][:5]},
    }, indent=2))
    return tid


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--design", default="alu")
    ap.add_argument("--n", type=int, default=20)
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)

    d = load_design(a.design)
    ref_texts = {rel: (d.DIR / rel).read_text() for rel in d.RTL}
    work = Path(tempfile.mkdtemp(prefix="rtlgym_gen_"))
    suite = build_tests(d, work)
    ref_files = stage(d, ref_texts, work / "ref")

    base = evaluate(d, ref_files, work, suite, ref_files)
    assert base["compiles"] and base["vis_err"] == 0 and base["hid_err"] == 0 \
        and base["equiv"] is True and base["props_hold"] is not False and base["cdc_ok"] is not False, \
        f"reference design fails its own harness: {base}"

    rows, kept = [], []
    for rel in d.RTL:
        for m in enumerate_mutants(ref_texts[rel]):
            files = dict(ref_texts)
            files[rel] = m.text
            mdir = work / "mut"
            shutil.rmtree(mdir, ignore_errors=True)
            r = evaluate(d, stage(d, files, mdir), work, suite, ref_files)
            status = classify(d, r)
            rows.append({"design": d.NAME, "file": rel, "mutant_id": m.mid,
                         "operator": m.site.operator, "bug_class": m.site.bug_class,
                         "line": m.line, "note": m.site.note, "status": status,
                         "caught_by": caught_by(r) if r["compiles"] else "",
                         "visible_errors": r["vis_err"], "hidden_errors": r["hid_err"],
                         "equivalent": r["equiv"], "properties_hold": r["props_hold"],
                         "cdc_ok": r["cdc_ok"]})
            if status == "killed":
                kept.append({"mut": m, "file": rel, "r": r})
            print(f"{status:12s} {rows[-1]['caught_by']:22s} {rel.split('/')[-1]}:{m.line:<3d} "
                  f"{m.site.operator:16s} {m.site.note}", flush=True)

    RESULTS.mkdir(exist_ok=True)
    with open(RESULTS / f"gen_{d.NAME}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    prefix = PREFIX.get(d.NAME, d.NAME)
    for p in list(TASKS.glob(f"{prefix}_bf_*")) + list(HIDDEN.glob(f"{prefix}_bf_*")):
        shutil.rmtree(p)
    chosen = select(kept, a.n, a.seed)
    tids = [emit_task(d, i + 1, k, ref_texts, work, suite) for i, k in enumerate(chosen)]
    shutil.rmtree(work)
    print(f"\n{len(rows)} mutants: {dict(Counter(r['status'] for r in rows))}; "
          f"emitted {len(tids)} tasks -> tasks/, hidden/")


if __name__ == "__main__":
    main()
