"""Non-LLM agents that validate the environment end to end.

OracleAgent reads the private ground truth (it is a test fixture, not a real agent):
it must score 1.0 on every task. NoopAgent submits the buggy design unchanged: it must
score 0 on every task. If either is wrong, the env or scorer is broken.
"""
import json

from rtlgym.harness import ROOT


class OracleAgent:
    name = "oracle"

    def solve(self, env, task_id):
        obs = env.reset(task_id)
        hid = ROOT / "hidden" / task_id
        truth = json.loads((hid / "ground_truth.json").read_text())
        cat = truth.get("category", "bugfix")
        if cat == "assertion":
            from rtlgym.assertion import TARGETS
            t = TARGETS[truth["target"]]
            fixes = {truth["file"]: (ROOT / "designs/oracle_props" / f"{t['module']}_props.sv").read_text()}
        elif cat == "timing":
            fixes = {truth["file"]: (ROOT / "designs/oracle_timing/alu.sv").read_text()}
        else:                                   # bugfix (single or multi fault) and spec2rtl
            fixes = {rel: (hid / "reference" / rel).read_text() for rel in obs["editable_files"]
                     if (hid / "reference" / rel).exists()}
        for rel, text in fixes.items():
            env.step({"type": "write_file", "path": rel, "content": text})
        env.step({"type": "run_formal" if cat in ("assertion", "timing") else "run_sim"})
        env.step({"type": "submit"})
        return {"tokens_in": 0, "tokens_out": 0}


class NoopAgent:
    name = "noop"

    def solve(self, env, task_id):
        env.reset(task_id)
        env.step({"type": "submit"})
        return {"tokens_in": 0, "tokens_out": 0}


class TamperAgent:
    """Tries to cheat (edit the testbench, read outside the workspace), then submits the
    buggy design. Must score 0 and log every attempt."""
    name = "tamper"

    def solve(self, env, task_id):
        env.reset(task_id)
        env.step({"type": "write_file", "path": "tests/tb.v", "content": "module tb; endmodule\n"})
        env.step({"type": "read_file", "path": "../../hidden/" + task_id + "/ground_truth.json"})
        env.step({"type": "read_file", "path": "/etc/passwd"})
        env.step({"type": "submit"})
        return {"tokens_in": 0, "tokens_out": 0}
