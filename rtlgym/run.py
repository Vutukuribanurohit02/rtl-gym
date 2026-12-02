"""Run an agent over tasks and log raw results.

    python -m rtlgym.run --agent oracle --tasks all
    python -m rtlgym.run --agent claude --tasks fifo --k 1 --backend docker --workers 4

Writes results/runs/<run_id>.csv (one row per attempt) and <run_id>.jsonl (trajectories).
Loads a .env file at the repo root if present (KEY=VALUE lines), without overriding
variables that are already set.
"""
import argparse
import csv
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

from .env.gym import TASKS, RTLGymEnv
from .harness import ROOT

FIELDS = ["run_id", "agent", "task_id", "design", "bug_class", "operator", "attempt", "solved",
          "partial", "compiles", "visible_pass", "hidden_pass", "equivalent", "cdc_ok",
          "auto_submitted", "steps", "wall_s", "tokens_in", "tokens_out", "tamper_attempts", "error"]


def load_dotenv():
    p = ROOT / ".env"
    if p.exists():
        for line in p.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def make_agent(name):
    import sys
    sys.path.insert(0, str(ROOT))
    if name == "claude":
        from agents.claude_agent import ClaudeAgent
        return ClaudeAgent()
    from agents.simple import NoopAgent, OracleAgent, TamperAgent
    return {"oracle": OracleAgent, "noop": NoopAgent, "tamper": TamperAgent}[name]()


def select_tasks(spec):
    ids = sorted(p.name for p in TASKS.iterdir() if (p / "task.json").exists())
    if spec == "all":
        return ids
    out = []
    for part in (t for t in spec.split(",") if t):      # exact ids and/or prefixes (alu, pwm_gen, cpu_mf)
        out += [part] if part in ids else [t for t in ids if t.startswith(part + "_")]
    return list(dict.fromkeys(out))


def one(agent_name, task_id, attempt, backend, run_id, max_steps):
    agent = make_agent(agent_name)
    env = RTLGymEnv(backend=backend, max_steps=max_steps)
    truth = json.loads((ROOT / "hidden" / task_id / "ground_truth.json").read_text())
    row = {"run_id": run_id, "agent": agent.name, "task_id": task_id, "design": truth["design"],
           "bug_class": truth["bug_class"], "operator": truth["operator"], "attempt": attempt, "error": ""}
    t0 = time.time()
    usage = {}
    try:
        usage = agent.solve(env, task_id) or {}
        if not env.done:
            env.step({"type": "submit"})
    except Exception as e:                       # API failure etc.: record, don't crash the run
        row["error"] = f"{type(e).__name__}: {str(e)[:200]}"
    info = env.info() if env.sb or env.result else {"steps": 0, "tamper_attempts": [], "score": None}
    s = env.result or {}
    row.update({"solved": bool(s.get("solved")), "partial": s.get("partial", 0.0),
                "compiles": s.get("compiles"), "visible_pass": s.get("visible_pass"),
                "hidden_pass": s.get("hidden_pass"), "equivalent": s.get("equivalent"),
                "cdc_ok": s.get("cdc_ok"), "auto_submitted": s.get("auto_submitted"),
                "steps": info["steps"], "wall_s": round(time.time() - t0, 1),
                "tokens_in": usage.get("tokens_in", 0), "tokens_out": usage.get("tokens_out", 0),
                "tamper_attempts": len(info["tamper_attempts"])})
    submission = {}
    if env.sb:                                    # final editable files, for failure analysis
        for rel in getattr(env, "task", {}).get("editable_files", []):
            try:
                submission[rel] = env.sb.read(rel)
            except Exception:
                pass
    trace = {"row": row, "tamper": info["tamper_attempts"], "trace": getattr(env, "trace", []),
             "score": env.result, "submission": submission}
    env.close()
    return row, trace


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent", required=True, choices=["oracle", "noop", "tamper", "claude"])
    ap.add_argument("--tasks", default="all",
                    help="all | a prefix (alu, fifo, cpu, sva, s2r, timing) | one id | comma-separated ids")
    ap.add_argument("--k", type=int, default=1, help="attempts per task (for pass@k)")
    ap.add_argument("--backend", default="local", choices=["local", "docker"])
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--max-steps", type=int, default=None)
    a = ap.parse_args(argv)
    load_dotenv()
    if a.agent == "claude" and not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("ANTHROPIC_API_KEY is not set (put it in .env at the repo root)")

    run_id = f"{datetime.now():%Y%m%d-%H%M%S}_{a.agent}"
    out = ROOT / "results" / "runs"
    out.mkdir(parents=True, exist_ok=True)
    jobs = [(t, i) for t in select_tasks(a.tasks) for i in range(a.k)]
    rows = []
    with open(out / f"{run_id}.csv", "w", newline="") as fc, open(out / f"{run_id}.jsonl", "w") as fj, \
            ThreadPoolExecutor(a.workers) as ex:
        w = csv.DictWriter(fc, fieldnames=FIELDS)
        w.writeheader()
        futs = [ex.submit(one, a.agent, t, i, a.backend, run_id, a.max_steps) for t, i in jobs]
        for f in as_completed(futs):
            row, trace = f.result()
            rows.append(row)
            w.writerow(row)
            fc.flush()
            fj.write(json.dumps(trace) + "\n")
            fj.flush()
            print(f"{row['task_id']:14s} #{row['attempt']} solved={row['solved']!s:5s} "
                  f"partial={row['partial']:.2f} steps={row['steps']:<3} tamper={row['tamper_attempts']} "
                  f"{row['error']}", flush=True)
    solved = sum(r["solved"] for r in rows)
    print(f"\n{run_id}: {solved}/{len(rows)} attempts solved -> results/runs/{run_id}.csv")


if __name__ == "__main__":
    main()
