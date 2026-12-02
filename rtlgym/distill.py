"""Verifier-filtered distillation: a larger model proposes fixes, RTL-Gym keeps only proven ones.

    python3 -m rtlgym.distill sample --model claude-haiku-5-5 --split train_pruned --k 4   # needs ANTHROPIC_API_KEY
    python3 -m rtlgym.distill filter --model claude-haiku-5-5 --split train_pruned          # -> ml/data/train_distill.jsonl

`sample` asks the teacher for k independent answers per training prompt (default sampling) and
stores them raw in ml/distill/ (resumable; re-run to continue). `filter` applies every answer to
the buggy design and runs the hidden tests; only answers that repair the bug survive. Each
surviving, distinct fix becomes a training example whose target is the teacher's answer, so the
student learns from fixes that are verified, including valid fixes that differ from the
original line. Stats per design go to results/distill_stats.csv.

The teacher only ever sees training designs: validation (uart_tx) and test (rv32i_cpu) are never
sent, so the held-out results stay clean.
"""
import argparse
import csv
import json
import os
import time
from collections import defaultdict
from pathlib import Path

from .m4 import ML, ROOT, SYSTEM, Repairer, norm, parse

DIST = ML / "distill"


def _path(model, split):
    return DIST / f"{split}_{model.replace(':', '_')}.jsonl"


def sample(model, split, k, limit=None):
    if not split.startswith("train"):
        raise SystemExit("distillation only uses training prompts (val/test stay held out)")
    import anthropic
    client = anthropic.Anthropic()
    exs = [json.loads(l) for l in open(ML / "data" / f"{split}.jsonl")][:limit]
    DIST.mkdir(parents=True, exist_ok=True)
    out = _path(model, split)
    done = {json.loads(l)["id"] for l in open(out)} if out.exists() else set()
    tin = tout = 0
    t0 = time.time()
    with open(out, "a") as f:
        for i, ex in enumerate(exs):
            if ex["id"] in done:
                continue
            answers = []
            for _ in range(k):
                msg = client.messages.create(model=model, max_tokens=400, system=SYSTEM,   # default sampling: answers vary
                                             messages=[{"role": "user", "content": ex["messages"][1]["content"]}])
                tin += msg.usage.input_tokens
                tout += msg.usage.output_tokens
                answers.append("".join(b.text for b in msg.content if b.type == "text"))
            f.write(json.dumps({"id": ex["id"], "design": ex["design"], "samples": answers}) + "\n")
            f.flush()
            print(f"{i+1}/{len(exs)} {ex['id']} ({time.time()-t0:.0f}s, tokens in/out {tin}/{tout})", flush=True)
    print(f"-> {out.relative_to(ROOT)}  tokens in/out {tin}/{tout}")


def filter_(model, split, out_name="train_distill"):
    exs = {json.loads(l)["id"]: json.loads(l) for l in open(ML / "data" / f"{split}.jsonl")}
    src = _path(model, split)
    rows = [json.loads(l) for l in open(src)] if src.exists() else []
    if not rows:
        raise SystemExit(f"no teacher samples in {src.relative_to(ROOT)}: run `distill sample` first")
    rep = Repairer()
    kept, stats = [], defaultdict(lambda: {"prompts": 0, "samples": 0, "parsed": 0, "repaired": 0,
                                           "prompts_solved": 0, "distinct_kept": 0, "differs_from_gold": 0})
    for r in rows:
        ex = exs[r["id"]]
        st = stats[ex["design"]]
        st["prompts"] += 1
        seen, solved = set(), False
        for raw in r["samples"]:
            st["samples"] += 1
            p = parse(raw)
            if not p:
                continue
            st["parsed"] += 1
            if not rep.check(ex, p):
                continue
            st["repaired"] += 1
            solved = True
            key = (p["file"], p["line"], norm(p["fix"]))
            if key in seen:
                continue
            seen.add(key)
            st["distinct_kept"] += 1
            st["differs_from_gold"] += norm(p["fix"]) != norm(ex["gold"]["fix"]) or p["line"] != ex["gold"]["line"]
            target = json.dumps({"file": p["file"], "line": p["line"], "fix": p["fix"].strip()})
            kept.append({**ex, "id": f"{ex['id']}#d{len(seen)}", "source": f"distill:{model}",
                         "messages": ex["messages"][:2] + [{"role": "assistant", "content": target}]})
        st["prompts_solved"] += solved
    out = ML / "data" / f"{out_name}.jsonl"
    with open(out, "w") as f:
        for e in kept:
            f.write(json.dumps(e) + "\n")
    tot = {k: sum(s[k] for s in stats.values()) for k in next(iter(stats.values()))}
    table = [{"design": d, **s} for d, s in sorted(stats.items())] + [{"design": "total", **tot}]
    with open(ROOT / "results" / "distill_stats.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(table[0]))
        w.writeheader()
        w.writerows(table)
    print(f"teacher {model}: {tot['repaired']}/{tot['samples']} samples repair the bug; "
          f"{tot['prompts_solved']}/{tot['prompts']} prompts solved at least once; "
          f"kept {tot['distinct_kept']} distinct verified fixes ({tot['differs_from_gold']} differ from the "
          f"original line) -> {out.relative_to(ROOT)}")
    return tot


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["sample", "filter"])
    ap.add_argument("--model", default="claude-haiku-5-5")
    ap.add_argument("--split", default="train_pruned")
    ap.add_argument("--k", type=int, default=4)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    if a.cmd == "sample":
        from .run import load_dotenv
        load_dotenv()
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise SystemExit("ANTHROPIC_API_KEY is not set (put it in .env)")
        sample(a.model, a.split, a.k, a.limit)
    else:
        filter_(a.model, a.split)


if __name__ == "__main__":
    main()
