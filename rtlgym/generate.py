"""Generate verified bug-fix tasks from a reference design.

    python -m rtlgym.generate --design alu --n 20 --multi 10 --seed 0

Every candidate single-fault mutant is classified and logged to results/gen_<design>.csv:
  compile_fail  does not elaborate                                       -> discarded
  equivalent    proven equivalent to the reference, and nothing flags it -> discarded
  survived      not proven equivalent, but nothing catches it (test gap) -> discarded
  killed        hidden tests, the design's SVA properties, or the CDC
                lint catch it                                            -> kept
Tiers:
  T1  single fault, visible tests expose it
  T2  single fault, visible tests pass (only hidden tests / static checks catch it)
  T3  2-3 faults in one design, count not disclosed, CDC lint hint withheld
For combinational designs a test failure on a proven-equivalent mutant means the
harness is broken, and generation aborts. For sequential designs the (slow)
equivalence proof is only run on mutants the tests do not already catch.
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

from .harness import (FILE_ARGS, ROOT, build_tests, cdc_check, comb_module_equiv, compile_rtl, equivalent,
                      formal_props, load_design, run_suite)
from .mutate.engine import enumerate_mutants

TASKS = ROOT / "tasks"
HIDDEN = ROOT / "hidden"
RESULTS = ROOT / "results"
PREFIX = {"alu": "alu", "async_fifo": "fifo", "rv32i_cpu": "cpu"}


def stage(d, files: dict, dest: Path):
    """Write {relpath: text} into dest, return the ordered list of file paths."""
    paths = []
    for rel in d.RTL:
        p = dest / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(files[rel])
        paths.append(p)
    return paths


def evaluate(d, files, work: Path, suite, ref_files, full=False, mutated=None):
    r = {"compiles": False, "vis_err": None, "hid_err": None, "equiv": None, "props_hold": None,
         "cdc_ok": None, "cdc_violations": [], "vis_log": "", "hid_log": ""}
    ok, _ = compile_rtl(files, work / "tb.v", work / "m.vvp")
    if not ok:
        return r
    r["compiles"] = True
    r["vis_err"], r["vis_log"] = run_suite(work / "m.vvp", suite["visible"])
    r["hid_err"], r["hid_log"] = run_suite(work / "m.vvp", suite["hidden"])
    r["props_hold"], _ = formal_props(d, files, work)
    r["cdc_ok"], r["cdc_violations"] = cdc_check(d, files, work)
    tests_kill = r["hid_err"] is None or r["hid_err"] > 0
    if full or d.KIND == "comb" or not tests_kill:
        mods = getattr(d, "EQUIV_MODULES", {})
        if mutated in mods and not full:
            i = d.RTL.index(mutated)
            eq, _ = comb_module_equiv(mods[mutated], ref_files[i], files[i], work)
            r["equiv"] = True if eq else None        # module-level difference may be masked: unknown
        else:
            # generation only needs this to label discarded mutants (equivalent vs survived),
            # so it is time-capped; inconclusive -> None -> "survived"
            r["equiv"], _ = equivalent(d, ref_files, files, work, timeout=600 if full else 90)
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


def tier_of(r):
    return "T1" if (r["vis_err"] is None or r["vis_err"] > 0) else "T2"


def select(kept, n, seed):
    """All T2 (hidden-only) tasks first, then stratified round-robin over bug classes."""
    rng = random.Random(seed)
    t2 = [k for k in kept if k["tier"] == "T2"]
    rng.shuffle(t2)
    out = t2[:n]
    by = defaultdict(list)
    for k in kept:
        if k["tier"] == "T1":
            by[k["mut"].site.bug_class].append(k)
    for v in by.values():
        rng.shuffle(v)
    classes = sorted(by)
    while len(out) < n and any(by.values()):
        for c in classes:
            if by[c] and len(out) < n:
                out.append(by[c].pop())
    return out


def clean_log(log):
    lines = [l for l in log.splitlines() if l.startswith(("MISMATCH", "RTLGYM_RESULT"))]
    return re.sub(r"RTLGYM_RESULT \S+", "RTLGYM_RESULT", "\n".join(lines))


def apply_faults(ref_texts, faults):
    """faults: list of (file, Mutant) with non-overlapping sites; returns new file texts."""
    files = dict(ref_texts)
    by_file = defaultdict(list)
    for rel, m in faults:
        by_file[rel].append(m.site)
    for rel, sites in by_file.items():
        t = ref_texts[rel]
        for s in sorted(sites, key=lambda s: s.start, reverse=True):
            t = t[:s.start] + s.replacement + t[s.end:]
        files[rel] = t
    return files


def fault_record(rel, m):
    return {"file": rel, "line": m.line, "operator": m.site.operator, "bug_class": m.site.bug_class,
            "note": m.site.note, "buggy_lines": m.mut_lines, "fixed_lines": m.orig_lines,
            "fix_diff": m.fix_diff(rel)}


def make_multi(d, kept, ref_texts, work, suite, ref_files, count, seed):
    """Combine 2-3 kept single faults at distinct, non-overlapping sites."""
    rng = random.Random(seed + 1)
    out, tries = [], 0
    while len(out) < count and tries < count * 20 and len(kept) >= 2:
        tries += 1
        k = rng.choice([2, 2, 3])
        pick = rng.sample(kept, min(k, len(kept)))
        spans = [(p["file"], p["mut"].site.start, p["mut"].site.end, p["mut"].line) for p in pick]
        if len({(f, ln) for f, _, _, ln in spans}) < len(spans):
            continue
        if any(f1 == f2 and a1 < b2 and a2 < b1 for i, (f1, a1, b1, _) in enumerate(spans)
               for (f2, a2, b2, _) in spans[i + 1:]):
            continue
        files = apply_faults(ref_texts, [(p["file"], p["mut"]) for p in pick])
        mdir = work / "multi"
        shutil.rmtree(mdir, ignore_errors=True)
        r = evaluate(d, stage(d, files, mdir), work, suite, ref_files)
        if classify(d, r) != "killed":
            continue
        out.append({"faults": pick, "files": files, "r": r})
        print(f"multi        {caught_by(r):22s} " + " + ".join(p["mut"].site.note for p in pick), flush=True)
    return out


def emit_task(d, tid, tier, faults, files, r, ref_texts, work, suite):
    pub, hid = TASKS / tid, HIDDEN / tid
    for p in (pub, hid):
        shutil.rmtree(p, ignore_errors=True)
    ws = pub / "workspace"
    stage(d, files, ws)
    (ws / "tests").mkdir()
    shutil.copy(d.DIR / d.SPEC, ws / "SPEC.md")
    shutil.copy(work / "tb.v", ws / "tests" / "tb.v")
    for f in [f for f in suite_files(suite["visible"])]:
        shutil.copy(work / f, ws / "tests" / f)
    cmds = []
    for run in suite["visible"]:
        args = " ".join(f"+{a}={('tests/' + str(v)) if a in FILE_ARGS else v}" for a, v in run.items())
        cmds.append(f"vvp -n /tmp/sim.vvp {args} +NONCE=local")
    (ws / "tests" / "run_visible.sh").write_text(
        "#!/bin/sh\ncd \"$(dirname \"$0\")/..\"\n"
        f"iverilog -g2012 -s tb -o /tmp/sim.vvp {' '.join(d.RTL)} tests/tb.v || exit 1\n"
        + "\n".join(cmds) + "\n")
    (ws / "tests" / "run_visible.sh").chmod(0o755)

    multi = len(faults) > 1
    cdc_hint = getattr(d, "CDC_CHECK", False) and tier != "T3"
    where = f"`{d.RTL[0]}`" if len(d.RTL) == 1 else "the files under `rtl/`"
    count = "one or more functional bugs" if multi else "exactly one functional bug"
    prompt = (f"The design has {count}, in {where}. Read SPEC.md, find the bug(s), and fix them "
              "with minimal edits. Do not edit anything under tests/; the final score uses hidden "
              "tests and a formal equivalence check"
              + (" and a structural CDC check" if getattr(d, "CDC_CHECK", False) else "")
              + " that you cannot see.")
    (pub / "task.json").write_text(json.dumps({
        "task_id": tid, "category": "bugfix", "tier": tier, "design": d.NAME, "top": d.TOP,
        "editable_files": d.RTL, "prompt": prompt,
        "visible_test_cmd": "sh tests/run_visible.sh",
        "visible_failing": bool(r["vis_err"]) or r["vis_err"] is None,
        "tools": {"cdc_lint": cdc_hint},
        "budget": {"max_steps": 40 if multi or d.NAME == "rv32i_cpu" else 30,
                   "wall_seconds": 1800},
    }, indent=2))

    hid.mkdir(parents=True)
    stage(d, ref_texts, hid / "reference")
    stage(d, files, hid / "buggy")
    for f in ["tb.v", "suite.json"] + suite_files(suite["visible"] + suite["hidden"]):
        shutil.copy(work / f, hid / f)
    recs = [fault_record(rel, m) for rel, m in faults]
    first = recs[0]
    (hid / "ground_truth.json").write_text(json.dumps({
        "task_id": tid, "design": d.NAME, "tier": tier, "n_faults": len(recs),
        "mutant_id": "+".join(m.mid for _, m in faults),
        "operator": "+".join(x["operator"] for x in recs) if multi else first["operator"],
        "bug_class": "multi" if multi else first["bug_class"],
        "note": " ; ".join(x["note"] for x in recs),
        "file": first["file"], "line": first["line"], "faults": recs,
        "buggy_lines": first["buggy_lines"], "fixed_lines": first["fixed_lines"],
        "fix_diff": "".join(x["fix_diff"] for x in recs),
        "visible_log": clean_log(r["vis_log"]), "caught_by": caught_by(r),
        "validation": {"visible_errors": r["vis_err"], "hidden_errors": r["hid_err"],
                       "equivalent_to_reference": r["equiv"],
                       "design_properties_hold": r["props_hold"],
                       "cdc_ok": r["cdc_ok"], "cdc_violations": r["cdc_violations"][:5]},
    }, indent=2))
    return tid


def suite_files(runs):
    return sorted({str(r[k]) for r in runs for k in FILE_ARGS if k in r})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--design", default="alu")
    ap.add_argument("--n", type=int, default=20, help="single-fault tasks (T1/T2)")
    ap.add_argument("--multi", type=int, default=0, help="multi-fault tasks (T3)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--no-tasks", action="store_true",
                    help="only classify mutants and write results/gen_<design>.csv (training data)")
    a = ap.parse_args(argv)

    d = load_design(a.design)
    ref_texts = {rel: (d.DIR / rel).read_text() for rel in d.RTL}
    work = Path(tempfile.mkdtemp(prefix="rtlgym_gen_"))
    ref_files = stage(d, ref_texts, work / "ref")
    suite = build_tests(d, work, ref_files)

    base = evaluate(d, ref_files, work, suite, ref_files, full=True)
    assert base["compiles"] and base["vis_err"] == 0 and base["hid_err"] == 0 \
        and (base["equiv"] is True or (a.no_tasks and base["equiv"] is None)) \
        and base["props_hold"] is not False and base["cdc_ok"] is not False, \
        f"reference design fails its own harness: {base}"

    rows, kept = [], []
    for rel in getattr(d, "MUTATE", d.RTL):
        for m in enumerate_mutants(ref_texts[rel]):
            files = dict(ref_texts)
            files[rel] = m.text
            mdir = work / "mut"
            shutil.rmtree(mdir, ignore_errors=True)
            r = evaluate(d, stage(d, files, mdir), work, suite, ref_files, mutated=rel)
            status = classify(d, r)
            tier = tier_of(r) if status == "killed" else ""
            rows.append({"design": d.NAME, "file": rel, "mutant_id": m.mid,
                         "operator": m.site.operator, "bug_class": m.site.bug_class,
                         "line": m.line, "note": m.site.note, "status": status, "tier": tier,
                         "caught_by": caught_by(r) if r["compiles"] else "",
                         "visible_errors": r["vis_err"], "hidden_errors": r["hid_err"],
                         "equivalent": r["equiv"], "properties_hold": r["props_hold"],
                         "cdc_ok": r["cdc_ok"], "visible_log": clean_log(r["vis_log"])[:2000],
                         "hidden_log": clean_log(r["hid_log"])[:2000],
                         "cdc_violations": ";".join(r["cdc_violations"][:5])})
            if status == "killed":
                kept.append({"mut": m, "file": rel, "r": r, "tier": tier})
            print(f"{status:12s} {tier:3s}{rows[-1]['caught_by']:20s} {rel.split('/')[-1]}:{m.line:<4d} "
                  f"{m.site.operator:16s} {m.site.note}", flush=True)

    RESULTS.mkdir(exist_ok=True)
    with open(RESULTS / f"gen_{d.NAME}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    if a.no_tasks:
        shutil.rmtree(work)
        print(f"\n{len(rows)} mutants: {dict(Counter(r['status'] for r in rows))}; no tasks emitted")
        return
    prefix = PREFIX.get(d.NAME, d.NAME)
    for p in list(TASKS.glob(f"{prefix}_bf_*")) + list(HIDDEN.glob(f"{prefix}_bf_*")) + \
            list(TASKS.glob(f"{prefix}_mf_*")) + list(HIDDEN.glob(f"{prefix}_mf_*")):
        shutil.rmtree(p)
    tids = []
    for i, k in enumerate(select(kept, a.n, a.seed)):
        files = dict(ref_texts)
        files[k["file"]] = k["mut"].text
        tids.append(emit_task(d, f"{prefix}_bf_{i+1:04d}", k["tier"], [(k["file"], k["mut"])],
                              files, k["r"], ref_texts, work, suite))
    for i, mm in enumerate(make_multi(d, kept, ref_texts, work, suite, ref_files, a.multi, a.seed)):
        tids.append(emit_task(d, f"{prefix}_mf_{i+1:04d}", "T3",
                              [(p["file"], p["mut"]) for p in mm["faults"]],
                              mm["files"], mm["r"], ref_texts, work, suite))
    shutil.rmtree(work)
    tiers = Counter(json.loads((TASKS / t / "task.json").read_text())["tier"] for t in tids)
    print(f"\n{len(rows)} mutants: {dict(Counter(r['status'] for r in rows))}; "
          f"emitted {len(tids)} tasks {dict(tiers)} -> tasks/, hidden/")


if __name__ == "__main__":
    main()
