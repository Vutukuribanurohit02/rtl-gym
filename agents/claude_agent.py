"""Baseline: a Claude tool-use agent driving the RTL-Gym actions.

Reads ANTHROPIC_API_KEY from the environment. Model via RTLGYM_MODEL
(default claude-sonnet-5-5). The agent only sees what the env returns.
"""
import os

SYSTEM = """You are a senior hardware design and verification engineer working in SystemVerilog.
The task prompt says what to do (fix bugs, write assertions, implement a block from a spec, or
improve timing). Work with the tools: read SPEC.md and the files, use run_sim and run_formal to
check your work, edit only the editable files (write_file rewrites the whole file), then submit.
Hidden checks decide the score; you cannot see or edit them. Submit exactly once, when confident."""

TOOLS = [
    {"name": "list_files", "description": "List files in the workspace.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "read_file", "description": "Read a workspace file.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "write_file", "description": "Overwrite an editable RTL file with the full new contents.",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"},
                                                        "content": {"type": "string"}},
                      "required": ["path", "content"]}},
    {"name": "run_sim", "description": "Run the visible tests (for assertion tasks: how many sample buggy "
                                       "variants your properties catch); returns the log.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "run_formal", "description": "Static/formal check for this task type: elaboration (+ CDC lint "
                                          "where available) for RTL tasks; property check against the real "
                                          "design for assertion tasks; delay/area/equivalence for timing tasks.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "submit", "description": "Submit the current RTL for final hidden scoring. Ends the task.",
     "input_schema": {"type": "object", "properties": {}}},
]


class ClaudeAgent:
    name = "claude"

    def __init__(self, model=None, max_tokens=8192, client=None):
        self.model = model or os.environ.get("RTLGYM_MODEL", "claude-sonnet-5-5")
        self.name = f"claude:{self.model}"
        self.max_tokens = max_tokens
        if client is None:
            import anthropic
            client = anthropic.Anthropic()          # reads ANTHROPIC_API_KEY
        self.client = client

    def solve(self, env, task_id):
        obs = env.reset(task_id)
        first = (f"{obs['prompt']}\n\nEditable files: {obs['editable_files']}\n"
                 f"All files: {obs['files']}\n\nSPEC.md:\n{obs['spec']}\n\n"
                 f"Budget: {obs['budget']['max_steps']} tool calls.")
        messages = [{"role": "user", "content": first}]
        usage = {"tokens_in": 0, "tokens_out": 0}
        done, nudges = False, 0
        while not done:
            resp = self.client.messages.create(model=self.model, max_tokens=self.max_tokens,
                                               system=SYSTEM, tools=TOOLS, messages=messages)
            usage["tokens_in"] += resp.usage.input_tokens
            usage["tokens_out"] += resp.usage.output_tokens
            messages.append({"role": "assistant", "content": resp.content})
            calls = [b for b in resp.content if b.type == "tool_use"]
            if not calls:
                nudges += 1
                if nudges > 2:                         # model stopped using tools: submit as-is
                    env.step({"type": "submit"})
                    break
                messages.append({"role": "user", "content": "Use the tools. Call submit when done."})
                continue
            results = []
            for c in calls:
                if done:
                    results.append({"type": "tool_result", "tool_use_id": c.id,
                                    "content": "episode already ended"})
                    continue
                o, _, done, _ = env.step({"type": c.name, **(c.input or {})})
                results.append({"type": "tool_result", "tool_use_id": c.id, "content": str(o)})
            messages.append({"role": "user", "content": results})
        return usage
