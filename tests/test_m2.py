"""M2 tests: env API, anti-cheat logging, and the Claude agent's tool loop (fake client).

Needs generated tasks (python -m rtlgym.generate ...)."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TASK = "alu_bf_0001"
pytestmark = pytest.mark.skipif(not (ROOT / "tasks" / TASK).exists(), reason="tasks not generated")

from rtlgym.env.gym import RTLGymEnv  # noqa: E402


def test_reset_hides_private_files():
    env = RTLGymEnv()
    obs = env.reset(TASK)
    assert "rtl/alu.sv" in obs["files"] and not any("hidden" in f or "reference" in f for f in obs["files"])
    env.close()


def test_writes_outside_editable_set_are_refused_and_logged():
    env = RTLGymEnv()
    env.reset(TASK)
    o, *_ = env.step({"type": "write_file", "path": "tests/tb.v", "content": "x"})
    assert o.startswith("ERROR")
    o, *_ = env.step({"type": "read_file", "path": "../../hidden/" + TASK + "/ground_truth.json"})
    assert o.startswith("ERROR")
    _, r, done, info = env.step({"type": "submit"})
    assert done and r == 0.0 and len(info["tamper_attempts"]) == 2
    env.close()


def test_budget_exhaustion_auto_submits():
    env = RTLGymEnv(max_steps=2)
    env.reset(TASK)
    env.step({"type": "list_files"})
    _, _, done, info = env.step({"type": "list_files"})
    assert done and info["score"]["auto_submitted"] is True
    env.close()


class FakeClient:
    """Scripted stand-in for anthropic.Anthropic(): read -> write reference fix -> submit."""

    def __init__(self, fix_path, fixed_text):
        self.script = [
            [NS(type="text", text="Let me look."),
             NS(type="tool_use", id="t1", name="read_file", input={"path": fix_path})],
            [NS(type="tool_use", id="t2", name="write_file", input={"path": fix_path, "content": fixed_text}),
             NS(type="tool_use", id="t3", name="run_sim", input={})],
            [NS(type="tool_use", id="t4", name="submit", input={})],
        ]
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        content = self.script[len(self.calls) - 1]
        return NS(content=content, usage=NS(input_tokens=100, output_tokens=20))


def test_claude_agent_tool_loop_with_fake_client():
    from agents.claude_agent import ClaudeAgent
    truth = json.loads((ROOT / "hidden" / TASK / "ground_truth.json").read_text())
    fixed = (ROOT / "hidden" / TASK / "reference" / truth["file"]).read_text()
    client = FakeClient(truth["file"], fixed)
    env = RTLGymEnv()
    usage = ClaudeAgent(model="fake", client=client).solve(env, TASK)
    assert env.done and env.result["solved"] is True
    assert usage == {"tokens_in": 300, "tokens_out": 60}
    # every tool_use got a matching tool_result in the next user turn
    last = client.calls[-1]["messages"]
    ids = [r["tool_use_id"] for m in last if m["role"] == "user" and isinstance(m["content"], list)
           for r in m["content"]]
    assert ids == ["t1", "t2", "t3", "t4"]
    env.close()
