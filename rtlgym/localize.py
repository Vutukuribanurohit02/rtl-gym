"""Bug localization: predict the faulty (file, line) from a failing log + the buggy RTL.

    python -m rtlgym.localize dataset         # results/localize_dataset.jsonl
    python -m rtlgym.localize eval            # heuristic vs learned ranker, leave-one-design-out
    python -m rtlgym.localize llm --model claude-haiku-5-5 [--limit 60]   # LLM-prompt baseline

Data: every mutant the generator classified `killed`, from results/gen_<design>.csv. Input =
the failing hidden-test log (MISMATCH lines) or, for bugs only the CDC lint catches, the lint
messages; plus the buggy design's source. Label = the mutated (file, line).
Candidates = every code line of the design's mutable files (comments and verification-only
`ifdef blocks excluded).

Split: leave-one-design-out (train on two designs, test on the third), so test designs are
never seen in training. Metrics: top-1 / top-5 line accuracy and top-1 file accuracy.

Methods:
  random     expected accuracy of a uniform random ranking (floor)
  heuristic  rank lines by overlap between identifiers in the log and identifiers on the line
             (ties broken toward assignment lines)
  ranker     logistic regression over per-line features (log/line identifier overlap, line kind,
             operator content, how many mutation-operator sites the line has, file-level overlap)
  llm        the model is shown the log and numbered buggy source and asked for its top-5 lines
Caveat: every bug here comes from the same mutation operators, so "how mutable a line looks" is a
strong learnable prior that would be weaker on real-world bugs.
"""
import argparse
import csv
import json
import os
import random
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

from .harness import ROOT, load_design
from .mutate.engine import enumerate_mutants
from .mutate.operators import OPERATORS, mask_comments

DESIGNS = ["alu", "async_fifo", "rv32i_cpu"]
DATA = ROOT / "results" / "localize_dataset.jsonl"
IDENT = re.compile(r"[A-Za-z_]\w*")
KEYWORDS = set("""module endmodule input output logic wire reg assign always always_ff always_comb begin end
if else case endcase default posedge negedge or and not localparam parameter int integer for genvar generate
endgenerate signed unsigned got exp mismatch vec cyc rtlgym_result errors total t wr rd x d b h""".split())


def idents(s):
    return {w.lower() for w in IDENT.findall(s) if w.lower() not in KEYWORDS and len(w) > 1}


def log_idents(log):
    """Signal names from MISMATCH / CDC lines, plus register names like x5 -> x5."""
    out = set()
    for l in log.splitlines():
        out |= idents(re.sub(r"=[0-9a-fx]+", " ", l))
    return out


# ------------------------------------------------------------------ dataset

def build_dataset():
    rows = []
    for name in DESIGNS:
        f = ROOT / "results" / f"gen_{name}.csv"
        if not f.exists():
            print(f"skip {name}: {f} missing")
            continue
        d = load_design(name)
        ref = {r: (d.DIR / r).read_text() for r in d.RTL}
        muts = {}
        for rel in getattr(d, "MUTATE", d.RTL):
            for m in enumerate_mutants(ref[rel]):
                muts[(rel, m.mid)] = m
        for r in csv.DictReader(open(f)):
            if r["status"] != "killed":
                continue
            log = r.get("hidden_log") or r.get("visible_log") or ""
            if not log.strip() and r.get("cdc_violations"):
                log = "CDC lint: " + r["cdc_violations"].replace(";", "\nCDC lint: ")
            if not log.strip():
                continue
            m = muts.get((r["file"], r["mutant_id"]))
            if m is None:
                continue
            rows.append({"design": name, "file": r["file"], "line": int(r["line"]), "operator": r["operator"],
                         "bug_class": r["bug_class"], "log": log, "buggy_file_text": m.text})
    DATA.parent.mkdir(exist_ok=True)
    with open(DATA, "w") as fh:
        for x in rows:
            fh.write(json.dumps(x) + "\n")
    by = defaultdict(int)
    for x in rows:
        by[x["design"]] += 1
    print(f"{len(rows)} examples: {dict(by)} -> {DATA.relative_to(ROOT)}")
    return rows


def candidates(ex, design_cache={}):
    """[(file, line_no, line_text, file_text)] for the buggy design of this example."""
    name = ex["design"]
    if name not in design_cache:
        d = load_design(name)
        design_cache[name] = (d, {r: (d.DIR / r).read_text() for r in getattr(d, "MUTATE", d.RTL)})
    d, ref = design_cache[name]
    out = []
    for rel, text in ref.items():
        if rel == ex["file"]:
            text = ex["buggy_file_text"]
        masked = mask_comments(text)
        for i, (raw, mk) in enumerate(zip(text.splitlines(), masked.splitlines()), 1):
            if mk.strip() and not re.match(r"\s*(end\w*|begin|\);|\)|module\b)", mk.strip()):
                out.append((rel, i, mk, text))
    return out


# ------------------------------------------------------------------ features

def mutable_sites(line):
    return sum(len(op(line)) for op in OPERATORS)


def featurize(ex, cands):
    li = log_idents(ex["log"])
    feats = []
    for rel, i, mk, text in cands:
        lid = idents(mk)
        stem = Path(rel).stem.lower()
        ov = len(li & lid)
        feats.append([
            ov, ov / (len(lid) + 1), float(ov > 0),
            float(bool(re.match(r"\s*assign\b", mk))), float("<=" in mk and "always" not in mk),
            float(bool(re.search(r"^\s*[\w']+(\s*,\s*[\w']+)*\s*:", mk))),       # case item
            float(bool(re.search(r"\bif\s*\(", mk))), float("localparam" in mk or "parameter" in mk),
            float(bool(re.match(r"\s*(input|output)\b", mk))),
            mutable_sites(mk), float(mutable_sites(mk) > 0),
            len(re.findall(r"[+\-&|^~!<>?]", mk)), len(re.findall(r"\d+'[bdh]", mk)),
            float(any(s in stem or stem in s for s in li)),
            float("cdc" in ex["log"].lower() and ("sync" in stem or "clk" in mk)),
            float("cdc" in ex["log"].lower()),
        ])
    return np.array(feats, dtype=float)


def heuristic_scores(ex, cands):
    li = log_idents(ex["log"])
    return np.array([len(li & idents(mk)) + 0.1 * float(bool(re.search(r"assign|<=|=", mk)))
                     for _, _, mk, _ in cands])


def rank_metrics(scores, cands, ex):
    order = np.argsort(-scores, kind="stable")
    ranked = [(cands[j][0], cands[j][1]) for j in order]
    gold = (ex["file"], ex["line"])
    return {"top1": ranked[0] == gold, "top5": gold in ranked[:5], "file1": ranked[0][0] == ex["file"]}


def evaluate(rows):
    from sklearn.linear_model import LogisticRegression
    cache = {}
    prepared = []
    for ex in rows:
        c = candidates(ex)
        if not any(rel == ex["file"] and i == ex["line"] for rel, i, _, _ in c):
            continue
        prepared.append((ex, c, featurize(ex, c)))
    results, out_rows = [], []
    for test in DESIGNS:
        tr = [p for p in prepared if p[0]["design"] != test]
        te = [p for p in prepared if p[0]["design"] == test]
        if not tr or not te:
            continue
        X = np.vstack([f for _, _, f in tr])
        y = np.concatenate([[float(rel == ex["file"] and i == ex["line"]) for rel, i, _, _ in c]
                            for ex, c, _ in tr])
        rnd = {"top1": [], "top5": [], "file1": []}
        for ex, c, _ in te:                       # expected accuracy of a uniform random ranking
            n = len(c)
            rnd["top1"].append(1 / n)
            rnd["top5"].append(min(5, n) / n)
            rnd["file1"].append(sum(rel == ex["file"] for rel, _, _, _ in c) / n)
        r = {"test_design": test, "method": "random", "n": len(te),
             "candidates_mean": round(float(np.mean([len(c) for _, c, _ in te])), 1),
             **{k: round(float(np.mean(v)), 3) for k, v in rnd.items()}}
        results.append(r)
        print(f"test={test:11s} random    n={r['n']:<4} cands~{r['candidates_mean']:<6} "
              f"top1={r['top1']:.3f} top5={r['top5']:.3f} file1={r['file1']:.3f}")
        mu, sd = X.mean(0), X.std(0) + 1e-9
        clf = LogisticRegression(max_iter=2000, class_weight="balanced").fit((X - mu) / sd, y)
        for method in ("heuristic", "ranker"):
            agg = defaultdict(list)
            for ex, c, f in te:
                s = heuristic_scores(ex, c) if method == "heuristic" else clf.decision_function((f - mu) / sd)
                m = rank_metrics(s, c, ex)
                for k, v in m.items():
                    agg[k].append(v)
                out_rows.append({"test_design": test, "method": method, "file": ex["file"], "line": ex["line"],
                                 "operator": ex["operator"], "n_candidates": len(c), **m})
            r = {"test_design": test, "method": method, "n": len(te),
                 "candidates_mean": round(float(np.mean([len(c) for _, c, _ in te])), 1),
                 **{k: round(float(np.mean(v)), 3) for k, v in agg.items()}}
            results.append(r)
            print(f"test={test:11s} {method:9s} n={r['n']:<4} cands~{r['candidates_mean']:<6} "
                  f"top1={r['top1']:.3f} top5={r['top5']:.3f} file1={r['file1']:.3f}")
    with open(ROOT / "results" / "localize_eval.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0]))
        w.writeheader()
        w.writerows(out_rows)
    with open(ROOT / "results" / "localize_summary.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]))
        w.writeheader()
        w.writerows(results)
    return results


# ------------------------------------------------------------------ LLM baseline

LLM_PROMPT = """A hardware design has exactly one bug. Below are the failing test log and the
design's source files with line numbers. Identify the 5 most likely buggy lines.
Answer with ONLY this JSON object, no explanation before or after it:
{{"predictions": [{{"file": "<path exactly as shown after ===>", "line": <int>}}, ...]}} (most likely first).

FAILING LOG:
{log}

SOURCE:
{source}"""


def llm_eval(model, limit, seed=0, client=None):
    rows = [json.loads(l) for l in open(DATA)]
    random.Random(seed).shuffle(rows)
    per = max(1, limit // len(DESIGNS))
    picked = []
    for dname in DESIGNS:
        picked += [r for r in rows if r["design"] == dname][:per]
    if client is None:
        import anthropic
        client = anthropic.Anthropic()
    out, usage = [], [0, 0]
    for ex in picked:
        cands = candidates(ex)
        files = {}
        for rel, _, _, text in cands:
            files[rel] = text
        source = "\n\n".join(f"=== {rel} ===\n" + "\n".join(f"{i:4d}| {l}" for i, l in
                                                         enumerate(t.splitlines(), 1)) for rel, t in files.items())
        msg = client.messages.create(model=model, max_tokens=2048, messages=[
            {"role": "user", "content": LLM_PROMPT.format(log=ex["log"][:3000], source=source)}])
        usage[0] += msg.usage.input_tokens
        usage[1] += msg.usage.output_tokens
        text = "".join(b.text for b in msg.content if b.type == "text")
        ranked, parse_ok = [], False
        for blob in reversed(re.findall(r"\{[^{}]*\"predictions\"\s*:\s*\[.*?\]\s*\}", text, re.S)
                            or re.findall(r"\{.*\}", text, re.S)):
            try:
                ranked = [(str(p["file"]), int(p["line"])) for p in json.loads(blob)["predictions"]]
                parse_ok = True
                break
            except Exception:
                continue
        gold = (ex["file"], ex["line"])

        def match(f):
            f = f.strip().strip("=").strip()
            if f in files:
                return f
            return next((r for r in files if Path(r).name == Path(f).name), f)
        norm = [(match(f), l) for f, l in ranked]
        out.append({"test_design": ex["design"], "method": f"llm:{model}", "file": ex["file"], "line": ex["line"],
                    "operator": ex["operator"], "n_candidates": len(cands), "top1": bool(norm) and norm[0] == gold,
                    "top5": gold in norm[:5], "file1": bool(norm) and norm[0][0] == ex["file"],
                    "parse_ok": parse_ok, "stop_reason": getattr(msg, "stop_reason", ""),
                    "answer_head": text[:300].replace("\n", " ")})
        print(f"{ex['design']:11s} {ex['file']}:{ex['line']:<4} parsed={parse_ok!s:5s} "
              f"top1={out[-1]['top1']!s:5s} top5={out[-1]['top5']}")
    path = ROOT / "results" / f"localize_llm_{model.replace(':', '_')}.csv"
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    for dname in DESIGNS:
        rs = [r for r in out if r["test_design"] == dname]
        if rs:
            print(f"{dname:11s} n={len(rs)} parsed={np.mean([r['parse_ok'] for r in rs]):.2f} "
                  f"top1={np.mean([r['top1'] for r in rs]):.3f} "
                  f"top5={np.mean([r['top5'] for r in rs]):.3f} file1={np.mean([r['file1'] for r in rs]):.3f}")
    print(f"tokens in/out: {usage[0]}/{usage[1]} -> {path.relative_to(ROOT)}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["dataset", "eval", "llm"])
    ap.add_argument("--model", default=os.environ.get("RTLGYM_MODEL", "claude-haiku-5-5"))
    ap.add_argument("--limit", type=int, default=60)
    a = ap.parse_args(argv)
    if a.cmd == "dataset":
        build_dataset()
    elif a.cmd == "eval":
        evaluate([json.loads(l) for l in open(DATA)])
    else:
        from .run import load_dotenv
        load_dotenv()
        llm_eval(a.model, a.limit)


if __name__ == "__main__":
    main()
