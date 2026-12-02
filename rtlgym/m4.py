"""M4: fine-tuning data, LLM-API baseline, and scoring for bug localization + repair.

    python -m rtlgym.m4 export                       # ml/data/{train,val,test}.jsonl
    python -m rtlgym.m4 predict-api --model claude-haiku-5-5 --split test [--limit N]
    python -m rtlgym.m4 score ml/preds/<file>.jsonl [--split test]   # -> results/m4_*.csv

Task: given a failing log and the buggy design's source (numbered lines), output the faulty
file, the line number, and the corrected line, as JSON:
    {"file": "rtl/x.sv", "line": 42, "fix": "<the corrected line>"}

Split by DESIGN (test designs never appear in training):
    test  = rv32i_cpu (the largest, most different design)
    val   = uart_tx
    train = every other design with results/gen_<design>.csv
Only single-line mutants are used, so the target is one line.

Scoring (same for the base model, the LoRA model and API models):
    parsed        the answer is valid JSON with file/line/fix
    file@1        predicted file is the faulty file
    line@1        predicted (file, line) is the faulty line
    exact_fix     predicted fix equals the original line (whitespace-insensitive)
    repaired      VERIFIED: the predicted line replacement is applied to the buggy design and
                  the design then passes its hidden tests (counts valid alternative fixes)
"""
import argparse
import csv
import json
import random
import re
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from .harness import ROOT, build_tests, compile_rtl, load_design, run_suite
from .mutate.engine import enumerate_mutants

ML = ROOT / "ml"
TEST_DESIGNS = {"rv32i_cpu"}
VAL_DESIGNS = {"uart_tx"}
SYSTEM = ("You are a hardware verification engineer. A design has exactly one buggy line. "
          "Given the failing test log and the source files with line numbers, reply with ONLY a JSON "
          'object: {"file": "<path as shown after ===>", "line": <line number>, '
          '"fix": "<the corrected line, full text>"}')


def all_designs():
    return sorted(p.stem[4:] for p in (ROOT / "results").glob("gen_*.csv")
                  if (ROOT / "designs" / p.stem[4:] / "design.py").exists())


def split_of(design):
    return "test" if design in TEST_DESIGNS else "val" if design in VAL_DESIGNS else "train"


def render(files: dict):
    return "\n\n".join(f"=== {rel} ===\n" + "\n".join(f"{i:4d}| {l}" for i, l in enumerate(t.splitlines(), 1))
                       for rel, t in files.items())


def user_prompt(log, files):
    return f"FAILING LOG:\n{log.strip()[:4000]}\n\nSOURCE:\n{render(files)}"


def export(seed=0):
    out = defaultdict(list)
    skipped = defaultdict(int)
    for name in all_designs():
        d = load_design(name)
        mut_files = getattr(d, "MUTATE", d.RTL)
        ref = {r: (d.DIR / r).read_text() for r in mut_files}
        index = {(rel, m.mid): m for rel in mut_files for m in enumerate_mutants(ref[rel])}
        for r in csv.DictReader(open(ROOT / "results" / f"gen_{name}.csv")):
            if r["status"] != "killed":
                continue
            m = index.get((r["file"], r["mutant_id"]))
            log = (r.get("hidden_log") or r.get("visible_log") or "").strip()
            if not log and r.get("cdc_violations"):
                log = "CDC lint: " + r["cdc_violations"].replace(";", "\nCDC lint: ")
            if m is None or not log or len(m.orig_lines) != 1:
                skipped[name] += 1
                continue
            files = dict(ref)
            files[r["file"]] = m.text
            gold = {"file": r["file"], "line": m.line, "fix": m.orig_lines[0].strip()}
            out[split_of(name)].append({
                "id": f"{name}:{r['mutant_id']}", "design": name, "operator": r["operator"],
                "bug_class": r["bug_class"],
                "messages": [{"role": "system", "content": SYSTEM},
                             {"role": "user", "content": user_prompt(log, files)},
                             {"role": "assistant", "content": json.dumps(gold)}],
                "gold": gold})
    (ML / "data").mkdir(parents=True, exist_ok=True)
    for split in ("train", "val", "test"):
        random.Random(seed).shuffle(out[split])
        with open(ML / "data" / f"{split}.jsonl", "w") as f:
            for ex in out[split]:
                f.write(json.dumps(ex) + "\n")
        chars = [len(ex["messages"][1]["content"]) for ex in out[split]]
        designs = sorted({ex["design"] for ex in out[split]})
        print(f"{split:5s}: {len(out[split]):4d} examples, designs={designs}, "
              f"prompt chars mean={sum(chars)//max(1,len(chars))} max={max(chars, default=0)}")
    print(f"skipped (multi-line fix or no log): {dict(skipped)}")


# ------------------------------------------------------------------ parsing / scoring

def parse(text):
    """Last JSON object in the text that has file and line. Uses a real JSON decoder from
    every '{', so braces inside the fix string (e.g. Verilog concatenations) are fine."""
    text, dec, found = text or "", json.JSONDecoder(), None
    for i, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            j, _ = dec.raw_decode(text[i:])
        except Exception:
            continue
        if isinstance(j, dict) and "file" in j and "line" in j:
            try:
                found = {"file": str(j["file"]).strip().strip("=").strip(), "line": int(j["line"]),
                         "fix": str(j.get("fix", ""))}
            except Exception:
                pass
    return found


def norm(s):
    return re.sub(r"\s+", "", s or "")


class Repairer:
    """Applies a predicted line replacement and runs the design's hidden tests."""

    def __init__(self):
        self.cache = {}

    def _design(self, name):
        if name not in self.cache:
            d = load_design(name)
            work = Path(tempfile.mkdtemp(prefix=f"rtlgym_m4_{name}_"))
            ref = {r: (d.DIR / r).read_text() for r in d.RTL}
            ref_files = []
            for rel in d.RTL:
                p = work / "ref" / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(ref[rel])
                ref_files.append(p)
            suite = build_tests(d, work, ref_files)
            self.cache[name] = (d, ref, work, suite)
        return self.cache[name]

    def check(self, ex, pred):
        d, ref, work, suite = self._design(ex["design"])
        files = dict(ref)
        buggy_text = re.search(r"=== " + re.escape(ex["gold"]["file"]) + r" ===\n(.*?)(?=\n\n=== |\Z)",
                               ex.get("source_user") or ex["messages"][1]["content"], re.S).group(1)
        files[ex["gold"]["file"]] = "\n".join(re.sub(r"^\s*\d+\| ", "", l, count=1)
                                              for l in buggy_text.splitlines()) + "\n"
        target = pred["file"] if pred["file"] in files else next(
            (r for r in files if Path(r).name == Path(pred["file"]).name), None)
        if target is None:
            return False
        lines = files[target].splitlines()
        if not 1 <= pred["line"] <= len(lines):
            return False
        indent = re.match(r"\s*", lines[pred["line"] - 1]).group(0)
        lines[pred["line"] - 1] = indent + pred["fix"].strip()
        files[target] = "\n".join(lines) + "\n"
        mdir = work / "cand"
        shutil.rmtree(mdir, ignore_errors=True)
        paths = []
        for rel in d.RTL:
            p = mdir / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(files[rel])
            paths.append(p)
        ok, _ = compile_rtl(paths, work / "tb.v", work / "cand.vvp")
        if not ok:
            return False
        e1, _ = run_suite(work / "cand.vvp", suite["visible"])
        e2, _ = run_suite(work / "cand.vvp", suite["hidden"])
        return e1 == 0 and e2 == 0


def score(pred_path, split="test", verify=True):
    exs = {json.loads(l)["id"]: json.loads(l) for l in open(ML / "data" / f"{split}.jsonl")}
    preds = [json.loads(l) for l in open(pred_path)]
    rep = Repairer()
    rows = []
    for p in preds:
        ex = exs[p["id"]]
        g = ex["gold"]
        pr = parse(p.get("raw", ""))
        r = {"id": p["id"], "design": ex["design"], "operator": ex["operator"], "parsed": pr is not None,
             "file1": False, "line1": False, "exact_fix": False, "repaired": False}
        if pr:
            fmatch = pr["file"] == g["file"] or Path(pr["file"]).name == Path(g["file"]).name
            r["file1"] = fmatch
            r["line1"] = fmatch and pr["line"] == g["line"]
            r["exact_fix"] = r["line1"] and norm(pr["fix"]) == norm(g["fix"])
            r["repaired"] = rep.check(ex, pr) if verify else False
        rows.append(r)
    name = Path(pred_path).stem
    if any("samples" in p for p in preds):                   # best-of-N: the verifier picks a passing sample
        best_of_n(name, split, preds, exs, rep, verify)
    out = ROOT / "results" / f"m4_{name}.csv"
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    n = len(rows)
    summ = {k: round(sum(r[k] for r in rows) / n, 3) for k in ("parsed", "file1", "line1", "exact_fix", "repaired")}
    print(f"{name}: n={n} " + " ".join(f"{k}={v}" for k, v in summ.items()) + f" -> {out.relative_to(ROOT)}")
    summary = ROOT / "results" / "m4_summary.csv"
    old = [r for r in csv.DictReader(open(summary))] if summary.exists() else []
    old = [r for r in old if r["predictions"] != name]
    old.append({"predictions": name, "split": split, "n": n, **summ})
    with open(summary, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(old[-1]))
        w.writeheader()
        w.writerows(old)
    return summ


def best_of_n(name, split, preds, exs, rep, verify=True):
    """repaired@k for k = 1..N: at least one of the first k samples repairs the bug. Sample 0 is
    the greedy answer, so repaired@1 equals the greedy result. Selection needs no oracle: the
    same hidden tests a user would run pick the passing sample."""
    n = max(len(p.get("samples", [p.get("raw", "")])) for p in preds)
    hits = []
    for p in preds:
        ex = exs[p["id"]]
        samples = p.get("samples", [p.get("raw", "")])
        row, seen = [], {}
        for raw in samples:
            pr = parse(raw)
            key = None if not pr else (pr["file"], pr["line"], norm(pr["fix"]))
            if key not in seen:
                seen[key] = bool(pr) and verify and rep.check(ex, pr)
            row.append(seen[key])
        hits.append(row + [row[-1]] * (n - len(row)))
    res = {"predictions": name, "split": split, "n": len(preds), "samples": n}
    for k in range(1, n + 1):
        res[f"repaired@{k}"] = round(sum(any(h[:k]) for h in hits) / len(hits), 3)
    res["distinct_fixes_per_bug"] = round(sum(len({str(parse(r)) for r in p.get("samples", [])}) for p in preds)
                                          / len(preds), 2)
    print(f"{name}: " + " ".join(f"{k}={v}" for k, v in res.items() if k.startswith("repaired")))
    f = ROOT / "results" / "m4_bestofn.csv"
    old = [r for r in csv.DictReader(open(f))] if f.exists() else []
    old = [r for r in old if r["predictions"] != name] + [res]
    keys = list(dict.fromkeys(k for r in old for k in r))
    with open(f, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(old)
    return res


def predict_api(model, split, limit=None, client=None):
    exs = [json.loads(l) for l in open(ML / "data" / f"{split}.jsonl")][:limit]
    if client is None:
        import anthropic
        client = anthropic.Anthropic()
    (ML / "preds").mkdir(parents=True, exist_ok=True)
    out = ML / "preds" / f"api_{model.replace(':', '_')}_{split}.jsonl"
    tin = tout = 0
    with open(out, "w") as f:
        for i, ex in enumerate(exs):
            msg = client.messages.create(model=model, max_tokens=512, system=SYSTEM,
                                         messages=[{"role": "user", "content": ex["messages"][1]["content"]}])
            tin += msg.usage.input_tokens
            tout += msg.usage.output_tokens
            raw = "".join(b.text for b in msg.content if b.type == "text")
            f.write(json.dumps({"id": ex["id"], "raw": raw}) + "\n")
            print(f"{i+1}/{len(exs)} {ex['id']}", flush=True)
    print(f"tokens in/out {tin}/{tout} -> {out.relative_to(ROOT)}")
    return out


def write_reference_preds(split="test"):
    """Pipeline checks: gold answers (must score ~1.0) and 'echo the buggy line' (must score 0)."""
    exs = [json.loads(l) for l in open(ML / "data" / f"{split}.jsonl")]
    (ML / "preds").mkdir(parents=True, exist_ok=True)
    gold, echo = ML / "preds" / f"check_gold_{split}.jsonl", ML / "preds" / f"check_echo_{split}.jsonl"
    with open(gold, "w") as fg, open(echo, "w") as fe:
        for ex in exs:
            fg.write(json.dumps({"id": ex["id"], "raw": json.dumps(ex["gold"])}) + "\n")
            src = ex["messages"][1]["content"]
            m = re.search(r"=== " + re.escape(ex["gold"]["file"]) + r" ===\n(.*?)(?=\n\n=== |\Z)", src, re.S)
            line = m.group(1).splitlines()[ex["gold"]["line"] - 1].split("| ", 1)[1]
            fe.write(json.dumps({"id": ex["id"], "raw": json.dumps({**ex["gold"], "fix": line})}) + "\n")
    return gold, echo


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["export", "predict-api", "score", "check"])
    ap.add_argument("preds", nargs="?")
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--split", default="test")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--no-verify", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "export":
        export()
    elif a.cmd == "predict-api":
        from .run import load_dotenv
        load_dotenv()
        score(predict_api(a.model, a.split, a.limit), a.split, not a.no_verify)
    elif a.cmd == "score":
        score(a.preds, a.split, not a.no_verify)
    else:
        for p in write_reference_preds(a.split):
            score(p, a.split, not a.no_verify)


if __name__ == "__main__":
    main()
