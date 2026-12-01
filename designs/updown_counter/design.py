"""Spec-to-RTL block `updown_counter`: the agent implements it from SPEC.md.
Hidden tests: cycle-accurate traces vs the reference under seeded random stimulus.
Equivalence: bounded (30 cycles from reset, any inputs), since the agent's design is
written independently and internal state cannot be matched by name."""
NAME = "updown_counter"
TOP = "updown_counter"
KIND = "trace"
EQUIV = "bmc"
RTL = ["rtl/updown_counter.sv"]
SPEC = "SPEC.md"
CLK, RST = "clk", "rst_n"
PORTS = [('en', 1, 'in'), ('up', 1, 'in'), ('load', 1, 'in'), ('d', 8, 'in'), ('q', 8, 'out'), ('tc', 1, 'out')]
DONT_CARE = {}
VISIBLE_TRACES = [(1, 200)]
HIDDEN_TRACES = [(101, 2000), (102, 2000), (103, 2000), (104, 2000)]
