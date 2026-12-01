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
        env.reset(task_id)
        truth = json.loads((ROOT / "hidden" / task_id / "ground_truth.json").read_text())
        obs, *_ = env.step({"type": "read_file", "path": truth["file"]})
        fixed = (ROOT / "hidden" / task_id / "reference" / truth["file"]).read_text()
        env.step({"type": "write_file", "path": truth["file"], "content": fixed})
        env.step({"type": "run_sim"})
        _, reward, done, info = env.step({"type": "submit"})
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
