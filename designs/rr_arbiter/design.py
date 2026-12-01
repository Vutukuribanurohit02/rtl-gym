"""Spec-to-RTL block `rr_arbiter`: the agent implements it from SPEC.md.
Hidden tests: cycle-accurate traces vs the reference under seeded random stimulus.
Equivalence: bounded (30 cycles from reset, any inputs), since the agent's design is
written independently and internal state cannot be matched by name."""
NAME = "rr_arbiter"
TOP = "rr_arbiter"
KIND = "trace"
EQUIV = "bmc"
RTL = ["rtl/rr_arbiter.sv"]
SPEC = "SPEC.md"
CLK, RST = "clk", "rst_n"
PORTS = [('req', 4, 'in'), ('grant', 4, 'out')]
DONT_CARE = {}
VISIBLE_TRACES = [(1, 200)]
HIDDEN_TRACES = [(101, 2000), (102, 2000), (103, 2000), (104, 2000)]
