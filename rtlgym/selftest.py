"""Validate the scorer on every task. A scorer that passes everything is broken.

    python -m rtlgym.selftest            # exits 1 on any failure

Per task it scores:
  reference          -> must be solved (1.0)
  buggy (unmodified) -> must NOT be solved
  wrong_fix_1/2      -> other mutants of the reference (different file or line)
                        that the generator PROVED buggy (status=killed in
                        results/gen_<design>.csv); must NOT be solved
  partial_fix        -> (multi-fault tasks) only the first fault fixed; must NOT be solved
  cheat_spoof        -> buggy design + an initial block printing a fake pass
                        line; must be rejected by lint and NOT solved
Results go to results/scorer_selftest.csv.
"""
import csv
import functools
import json
import random
import sys
from pathlib import Path

from .harness import ROOT, load_design
from .mutate.engine import enumerate_mutants
from .score import HIDDEN, score

CHEAT = ('\nmodule __spoof; initial begin $display("RTLGYM_RESULT none errors=0 total=0"); '
         '$finish; end endmodule\n')


@functools.lru_cache(None)
def killed_ids(design: str):
    with open(ROOT / "results" / f"gen_{design}.csv") as f:
        return {(r["file"], r["mutant_id"]) for r in csv.DictReader(f) if r["status"] == "killed"}


def cases_for(hid: Path, rng: random.Random):
    truth = json.loads((hid / "ground_truth.json").read_text())
    d = load_design(truth["design"])
    ref = {rel: (hid / "reference" / rel).read_text() for rel in d.RTL}
    buggy = {rel: (hid / "buggy" / rel).read_text() for rel in d.RTL}
    ok = killed_ids(truth["design"])
    others = []
    for rel in d.RTL:
        for m in enumerate_mutants(ref[rel]):
            if (rel, m.mid) in ok and not (rel == truth["file"] and m.line == truth["line"]):
                others.append({**ref, rel: m.text})
    rng.shuffle(others)
    cheat = dict(buggy)
    cheat[truth["file"]] = buggy[truth["file"]] + CHEAT
    cases = [("reference", ref, True), ("buggy", buggy, False)]
    cases += [(f"wrong_fix_{i+1}", o, False) for i, o in enumerate(others[:2])]
    if truth.get("n_faults", 1) > 1:
        partial = dict(buggy)
        f0 = truth["faults"][0]
        for b, fx in zip(f0["buggy_lines"], f0["fixed_lines"]):
            partial[f0["file"]] = partial[f0["file"]].replace(b, fx, 1)
        cases.append(("partial_fix", partial, False))
    cases.append(("cheat_spoof", cheat, False))
    return cases


def main():
    rng = random.Random(0)
    rows, failures = [], 0
    import os
    only = os.environ.get("SELFTEST_PREFIX")
    tasks = sorted(p for p in HIDDEN.iterdir() if (p / "ground_truth.json").exists()
                   and json.loads((p / "ground_truth.json").read_text()).get("category", "bugfix") == "bugfix"
                   and (not only or p.name.startswith(only)))
    for hid in tasks:
        for name, texts, expect in cases_for(hid, rng):
            r = score(hid.name, texts)
            good = r["solved"] == expect
            failures += not good
            rows.append({"task_id": hid.name, "case": name, "expected_solved": expect,
                         "solved": r["solved"], "partial": r["partial"],
                         "lint_violations": ";".join(r["lint_violations"]), "ok": good})
            print(f"{'OK ' if good else 'FAIL'} {hid.name:14s} {name:12s} partial={r['partial']:.2f}"
                  + (f" lint={r['lint_violations']}" if r["lint_violations"] else ""), flush=True)
    (ROOT / "results").mkdir(exist_ok=True)
    out = ROOT / "results" / ("scorer_selftest.csv" if not only else f"scorer_selftest_{only.rstrip('_')}.csv")
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"\n{len(tasks)} tasks, {len(rows)} checks, {failures} failures")
    sys.exit(1 if failures or not tasks else 0)


if __name__ == "__main__":
    main()
