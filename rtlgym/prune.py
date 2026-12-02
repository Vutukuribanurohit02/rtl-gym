"""Localizer-pruned prompts for M4: show the repair model only the lines most likely to matter.

    python3 -m rtlgym.prune recall                  # gold-line recall vs prompt size, per K / window
    python3 -m rtlgym.prune export --k 30 --window 2  # ml/data/{train,val,test}_pruned.jsonl

The CPU prompts (~23K chars, 7 files) are ~4x longer than anything in training, and the
fine-tuned 1.5B model collapses to one guess on them (docs/m4_writeup.md). This module ranks
every code line with the learned line ranker from rtlgym.localize (logistic regression over
log/line identifier overlap, line kind and mutability features), keeps the top-K lines plus
`window` lines of context on each side, and renders only those, with their original line numbers
so a predicted line still maps onto the real file.

The ranker is trained on the M4 train designs only. Train-split prompts are pruned with
cross-fitting (leave-one-design-out), so the model trains on prompts whose recall looks like
what it will see at test time. A pruned prompt can miss the buggy line; `recall` reports how
often, and the repair metric counts those as failures.
"""
import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

import numpy as np

from .localize import featurize
from .m4 import ML, SYSTEM
from .mutate.operators import mask_comments

ROOT = Path(__file__).resolve().parent.parent
SKIP = re.compile(r"\s*(end\w*|begin|\);|\)|module\b)")


def parse(ex):
    """(log, {file: text}) from an M4 example's prompt."""
    u = ex["messages"][1]["content"]
    log = u.split("FAILING LOG:\n", 1)[1].split("\n\nSOURCE:\n", 1)[0]
    files = {}
    for m in re.finditer(r"=== (.+?) ===\n(.*?)(?=\n\n=== |\Z)", u.split("\n\nSOURCE:\n", 1)[1], re.S):
        files[m.group(1)] = "\n".join(re.sub(r"^\s*\d+\| ", "", l, count=1) for l in m.group(2).splitlines())
    return log, files


def cands(files):
    out = []
    for rel, text in files.items():
        for i, mk in enumerate(mask_comments(text).splitlines(), 1):
            if mk.strip() and not SKIP.match(mk.strip()):
                out.append((rel, i, mk, text))
    return out


def load(split):
    return [json.loads(l) for l in open(ML / "data" / f"{split}.jsonl")]


def prepare(exs):
    rows = []
    for ex in exs:
        log, files = parse(ex)
        c = cands(files)
        f = featurize({"log": log}, c)
        y = np.array([float(rel == ex["gold"]["file"] and i == ex["gold"]["line"]) for rel, i, _, _ in c])
        rows.append((ex, log, files, c, f, y))
    return rows


def fit(rows):
    from sklearn.linear_model import LogisticRegression
    X = np.vstack([r[4] for r in rows])
    y = np.concatenate([r[5] for r in rows])
    mu, sd = X.mean(0), X.std(0) + 1e-9
    clf = LogisticRegression(max_iter=3000, class_weight="balanced").fit((X - mu) / sd, y)
    return lambda f: clf.decision_function((f - mu) / sd)


def keep_lines(row, score, k, window):
    ex, log, files, c, f, y = row
    order = np.argsort(-score(f), kind="stable")[:k]
    keep = defaultdict(set)
    for j in order:
        rel, i = c[j][0], c[j][1]
        n = len(files[rel].splitlines())
        keep[rel].update(range(max(1, i - window), min(n, i + window) + 1))
    return keep


def render(files, keep):
    out = []
    for rel, text in files.items():
        if rel not in keep:
            continue
        lines, prev, body = text.splitlines(), 0, []
        for i in sorted(keep[rel]):
            if i != prev + 1:
                body.append("    | ...")
            body.append(f"{i:4d}| {lines[i - 1]}")
            prev = i
        if prev < len(lines):
            body.append("    | ...")
        out.append(f"=== {rel} ===\n" + "\n".join(body))
    return "\n\n".join(out)


def pruned_example(row, keep):
    ex, log, files = row[0], row[1], row[2]
    total = sum(len(t.splitlines()) for t in files.values())
    shown = sum(len(v) for v in keep.values())
    user = (f"FAILING LOG:\n{log.strip()[:4000]}\n\nSOURCE (the {shown} of {total} lines most related to the "
            f"failure, original line numbers; '...' = lines omitted):\n{render(files, keep)}")
    return {**ex, "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user},
                               ex["messages"][2]],
            "source_user": ex.get("source_user", ex["messages"][1]["content"]),   # full prompt, for the scorer
            "pruned": {"k": None, "shown": shown, "total": total,
                       "gold_kept": ex["gold"]["line"] in keep.get(ex["gold"]["file"], set())}}


def scorers(train_rows):
    """Full-train scorer for val/test, and leave-one-design-out scorers for each train design."""
    full = fit(train_rows)
    loo = {d: fit([r for r in train_rows if r[0]["design"] != d]) for d in {r[0]["design"] for r in train_rows}}
    return full, loo


def recall(ks=(10, 20, 40, 60, 80, 100, 120), windows=(0, 2, 4)):
    tr = prepare(load("train"))
    full, loo = scorers(tr)
    out = []
    for split in ("train", "val", "test"):
        rows = tr if split == "train" else prepare(load(split))
        for k in ks:
            for w in windows:
                kept, chars, full_chars = [], [], []
                for r in rows:
                    s = loo[r[0]["design"]] if split == "train" else full
                    keep = keep_lines(r, s, k, w)
                    p = pruned_example(r, keep)
                    kept.append(p["pruned"]["gold_kept"])
                    chars.append(len(p["messages"][1]["content"]))
                    full_chars.append(len(r[0]["messages"][1]["content"]))
                out.append({"split": split, "k": k, "window": w, "n": len(rows),
                            "gold_recall": round(float(np.mean(kept)), 3),
                            "prompt_chars": int(np.mean(chars)), "full_prompt_chars": int(np.mean(full_chars))})
                print(f"{split:5s} k={k:<3} w={w} recall={out[-1]['gold_recall']:.3f} "
                      f"chars={out[-1]['prompt_chars']:>6} (full {out[-1]['full_prompt_chars']})")
    with open(ROOT / "results" / "prune_recall.csv", "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(out[0]))
        wr.writeheader()
        wr.writerows(out)
    return out


def export(k, window):
    tr = prepare(load("train"))
    full, loo = scorers(tr)
    stats = {}
    for split in ("train", "val", "test"):
        rows = tr if split == "train" else prepare(load(split))
        exs = []
        for r in rows:
            s = loo[r[0]["design"]] if split == "train" else full
            p = pruned_example(r, keep_lines(r, s, k, window))
            p["pruned"]["k"], p["pruned"]["window"] = k, window
            exs.append(p)
        with open(ML / "data" / f"{split}_pruned.jsonl", "w") as f:
            for e in exs:
                f.write(json.dumps(e) + "\n")
        stats[split] = (len(exs), round(float(np.mean([e["pruned"]["gold_kept"] for e in exs])), 3),
                        int(np.mean([len(e["messages"][1]["content"]) for e in exs])))
        print(f"{split:5s} n={stats[split][0]} gold kept={stats[split][1]} prompt chars~{stats[split][2]}"
              f" -> ml/data/{split}_pruned.jsonl")
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["recall", "export"])
    ap.add_argument("--k", type=int, default=30)
    ap.add_argument("--window", type=int, default=2)
    a = ap.parse_args(argv)
    recall() if a.cmd == "recall" else export(a.k, a.window)


if __name__ == "__main__":
    main()
