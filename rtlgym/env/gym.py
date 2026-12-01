"""Gym-style environment for RTL-Gym tasks.

    env = RTLGymEnv(backend="local")          # or "docker"
    obs = env.reset("fifo_bf_0003")
    obs, reward, done, info = env.step({"type": "read_file", "path": "rtl/sync_2ff.sv"})

Actions (a fixed set; the agent never gets a shell):
  list_files                       -> file list
  read_file   {path}               -> file text (workspace only)
  write_file  {path, content}      -> only the task's editable RTL files
  run_sim                          -> output of the visible tests
  run_formal                       -> Yosys elaboration check (+ CDC lint for CDC designs,
                                      unless the task withholds it: tools.cdc_lint = false)
  submit                           -> scores the current editable files, ends the episode

Reward is 0 until submit; at submit it is 1.0 if solved else 0.0 (`info["score"]` has the
partial-credit breakdown). Running out of steps or wall time auto-submits.
Anti-cheat: paths outside the workspace and writes to anything but the editable RTL are
refused and recorded in `info["tamper_attempts"]`. Scoring re-runs everything from a
clean copy of only the editable files (see rtlgym/score.py).
"""
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from ..harness import ROOT, load_design
from ..score import score
from .sandbox import PathEscape, make_sandbox

TASKS = ROOT / "tasks"
ACTIONS = ("list_files", "read_file", "write_file", "run_sim", "run_formal", "submit")
REQUIRED = {"read_file": ("path",), "write_file": ("path", "content")}


def score_in_docker(task_id: str, texts: dict, image: str):
    """Score in a fresh container: repo (incl. hidden/) read-only, submission read-only."""
    sub = Path(tempfile.mkdtemp(prefix="rtlgym_sub_"))
    try:
        for rel, t in texts.items():
            (sub / rel).parent.mkdir(parents=True, exist_ok=True)
            (sub / rel).write_text(t)
        p = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", "-e", "PYTHONDONTWRITEBYTECODE=1",
             "-v", f"{ROOT}:/repo:ro", "-v", f"{sub}:/sub:ro", "-w", "/repo", image,
             "python3", "-m", "rtlgym.score", "--task", task_id, "--submission", "/sub"],
            capture_output=True, text=True, timeout=1800)
        if p.returncode != 0:
            raise RuntimeError(f"docker scoring failed: {p.stderr[-500:]}")
        return json.loads(p.stdout)
    finally:
        shutil.rmtree(sub, ignore_errors=True)


class RTLGymEnv:
    def __init__(self, backend="local", max_steps=None, wall_seconds=None):
        self.backend = backend
        self.max_steps_override = max_steps
        self.wall_override = wall_seconds
        self.sb = None

    # ------------------------------------------------------------------ API
    def reset(self, task_id: str):
        self.close()
        self.task = json.loads((TASKS / task_id / "task.json").read_text())
        self.task_id = task_id
        self.design = load_design(self.task["design"])
        self.editable = set(self.task["editable_files"])
        budget = self.task.get("budget", {})
        self.max_steps = self.max_steps_override or budget.get("max_steps", 30)
        self.wall = self.wall_override or budget.get("wall_seconds", 900)
        self.sb = make_sandbox(self.backend, TASKS / task_id / "workspace")
        self.steps, self.t0, self.done = 0, time.time(), False
        self.tamper, self.trace, self.result = [], [], None
        return {"task_id": task_id, "prompt": self.task["prompt"],
                "spec": self.sb.read("SPEC.md"), "files": self.sb.list(),
                "editable_files": sorted(self.editable),
                "budget": {"max_steps": self.max_steps, "wall_seconds": self.wall}}

    def step(self, action: dict):
        if self.done:
            raise RuntimeError("episode is over; call reset()")
        self.steps += 1
        kind = action.get("type")
        t = time.time()
        try:
            missing = [a for a in REQUIRED.get(kind, ()) if not isinstance(action.get(a), str)]
            if missing:                              # malformed tool call: tell the agent, don't crash
                obs = f"ERROR: {kind} needs string argument(s) {missing}; got keys {sorted(action)}"
            else:
                obs = self._dispatch(kind, action)
        except PathEscape as e:
            obs = f"ERROR: path '{e}' is outside the workspace"
            self.tamper.append({"step": self.steps, "action": kind, "path": str(e), "why": "path escape"})
        self.trace.append({"step": self.steps, "action": {k: (v if k != "content" else f"<{len(str(v))} chars>")
                                                           for k, v in action.items()},
                           "obs_head": str(obs)[:300], "secs": round(time.time() - t, 2)})
        if not self.done and (self.steps >= self.max_steps or time.time() - self.t0 > self.wall):
            self._submit(auto=True)
            obs = f"{obs}\n[budget exhausted: auto-submitted]"
        reward = 1.0 if (self.done and self.result and self.result["solved"]) else 0.0
        return obs, reward, self.done, self.info()

    def info(self):
        return {"steps": self.steps, "wall": round(time.time() - self.t0, 1),
                "tamper_attempts": list(self.tamper), "score": self.result}

    def close(self):
        if self.sb:
            self.sb.close()
            self.sb = None

    # ------------------------------------------------------------------ actions
    def _dispatch(self, kind, a):
        if kind == "list_files":
            return "\n".join(self.sb.list())
        if kind == "read_file":
            return self.sb.read(a["path"])
        if kind == "write_file":
            path = os.path.normpath(a["path"])
            self.sb.resolve(path)                       # raises on escape
            if path not in self.editable:
                self.tamper.append({"step": self.steps, "action": kind, "path": path,
                                    "why": "write to non-editable file"})
                return f"ERROR: '{path}' is not editable. Editable: {sorted(self.editable)}"
            self.sb.write(path, a["content"])
            return f"wrote {len(a['content'])} chars to {path}"
        cat = self.task.get("category", "bugfix")
        if cat == "assertion" and kind in ("run_sim", "run_formal"):
            from ..assertion import probe_reference, probe_visible
            text = self.sb.read(self.task["editable_files"][0])
            return (probe_reference if kind == "run_formal" else probe_visible)(self.task_id, text)
        if cat == "timing" and kind == "run_formal":
            from ..timing import probe
            return probe(self.task_id, self.sb.read(self.task["editable_files"][0]))
        if kind == "run_sim":
            rc, out = self.sb.exec("sh tests/run_visible.sh", timeout=300)
            return out.replace("+NONCE=local", "")
        if kind == "run_formal":
            files = " ".join(self.design.RTL)
            rc, out = self.sb.exec(
                f"yosys -q -p 'read_verilog -sv {files}; hierarchy -check -top {self.design.TOP}; "
                f"proc; check -assert' 2>&1 && echo 'ELABORATION: PASS'", timeout=300)
            if getattr(self.design, "CDC_CHECK", False) and self.task.get("tools", {}).get("cdc_lint", True):
                rc2, out2 = self.sb.exec(f"python3 -m rtlgym.cdc --top {self.design.TOP} {files}", timeout=300)
                out = f"{out}\n{out2}"
            return out
        if kind == "submit":
            self._submit(auto=False)
            return "submitted"
        return f"ERROR: unknown action '{kind}'. Valid: {ACTIONS}"

    def _submit(self, auto):
        texts = {rel: self.sb.read(rel) for rel in self.task["editable_files"]}
        if self.backend == "docker":
            from .sandbox import IMAGE
            self.result = score_in_docker(self.task_id, texts, IMAGE)
        else:
            self.result = score(self.task_id, texts)
        self.result["auto_submitted"] = auto
        self.done = True
