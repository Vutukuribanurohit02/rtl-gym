"""Score a submission for a bug-fix task.

    python -m rtlgym.score --task fifo_bf_0001 --submission tasks/fifo_bf_0001/workspace

`--submission` is the agent's workspace directory (or, for single-file designs,
the RTL file itself). The scorer never trusts the workspace: it copies ONLY the
editable RTL files into a fresh temp dir next to the private harness in hidden/.

Partial-credit ladder (each level requires the previous one):
  0.25 compiles and passes lint   0.50 visible tests pass
  0.75 hidden tests pass          1.00 equivalent to reference (+ CDC lint clean)
`solved` (the pass@k signal) is True only at 1.00.
"""
import argparse
import json
import re
import shutil
import tempfile
from pathlib import Path

from .harness import ROOT, cdc_check, compile_rtl, equivalent, load_design, run_suite
from .mutate.operators import mask_comments

HIDDEN = ROOT / "hidden"

# System tasks / constructs that have no business in synthesizable RTL and
# could be used to spoof the testbench or read test files.
FORBIDDEN = re.compile(
    r"\$(display|write|strobe|monitor|finish|stop|fatal|error|warning|info|fopen|fclose|"
    r"fwrite|fdisplay|fscanf|fgets|readmem\w*|writemem\w*|system|value\$plusargs|"
    r"test\$plusargs|dumpfile|dumpvars|random|urandom)\b|\binitial\b|`include\b|\bbind\b|"
    r"\bmodule\s+tb\b")


def lint(text: str):
    return sorted({m.group(0) for m in FORBIDDEN.finditer(mask_comments(text))})


def read_submission(d, submission: Path) -> dict:
    submission = Path(submission)
    if submission.is_file():
        if len(d.RTL) != 1:
            raise ValueError("multi-file design: pass the workspace directory")
        return {d.RTL[0]: submission.read_text()}
    out = {}
    for rel in d.RTL:
        p = submission / rel
        out[rel] = p.read_text() if p.exists() else ""
    return out


def score(task_id: str, submission) -> dict:
    hid = HIDDEN / task_id
    truth = json.loads((hid / "ground_truth.json").read_text())
    cat = truth.get("category", "bugfix")
    if cat == "assertion":
        from .assertion import score as score_assertion
        return score_assertion(task_id, submission)
    if cat == "timing":
        from .timing import score as score_timing
        return score_timing(task_id, submission)
    d = load_design(truth["design"])
    suite = json.loads((hid / "suite.json").read_text())
    res = {"task_id": task_id, "compiles": False, "lint_violations": [], "visible_pass": False,
           "hidden_pass": False, "equivalent": False, "cdc_ok": None, "partial": 0.0, "solved": False}
    texts = submission if isinstance(submission, dict) else read_submission(d, submission)
    res["lint_violations"] = sorted({v for t in texts.values() for v in lint(t)})

    with tempfile.TemporaryDirectory(prefix="rtlgym_score_") as t:
        w = Path(t)
        files = []
        for rel in d.RTL:
            p = w / "sub" / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(texts[rel])
            files.append(p)
        for f in hid.iterdir():
            if f.is_file() and f.name != "ground_truth.json":
                shutil.copy(f, w / f.name)
        ref_files = [hid / "reference" / rel for rel in d.RTL]

        ok, _ = compile_rtl(files, w / "tb.v", w / "s.vvp")
        if not ok or res["lint_violations"]:
            return res
        res["compiles"], res["partial"] = True, 0.25

        if run_suite(w / "s.vvp", suite["visible"])[0] != 0:
            return res
        res["visible_pass"], res["partial"] = True, 0.5

        if run_suite(w / "s.vvp", suite["hidden"])[0] != 0:
            return res
        res["hidden_pass"], res["partial"] = True, 0.75

        res["cdc_ok"], _ = cdc_check(d, files, w)
        eq, _ = equivalent(d, ref_files, files, w)
        res["equivalent"] = eq is True
        if res["equivalent"] and res["cdc_ok"] is not False:
            res["partial"], res["solved"] = 1.0, True
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", required=True)
    ap.add_argument("--submission", required=True, type=Path)
    a = ap.parse_args(argv)
    print(json.dumps(score(a.task, a.submission), indent=2))


if __name__ == "__main__":
    main()
