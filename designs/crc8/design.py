"""Spec-to-RTL block `crc8`: the agent implements it from SPEC.md.
Hidden tests: cycle-accurate traces vs the reference under seeded random stimulus.
Equivalence: bounded (30 cycles from reset, any inputs), since the agent's design is
written independently and internal state cannot be matched by name."""
NAME = "crc8"
TOP = "crc8"
KIND = "trace"
EQUIV = "bmc"
RTL = ["rtl/crc8.sv"]
SPEC = "SPEC.md"
CLK, RST = "clk", "rst_n"
PORTS = [('clear', 1, 'in'), ('valid', 1, 'in'), ('data', 8, 'in'), ('crc', 8, 'out')]
DONT_CARE = {}
VISIBLE_TRACES = [(1, 200)]
HIDDEN_TRACES = [(101, 2000), (102, 2000), (103, 2000), (104, 2000)]
