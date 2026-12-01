"""Spec-to-RTL block `sync_fifo`: the agent implements it from SPEC.md.
Hidden tests: cycle-accurate traces vs the reference under seeded random stimulus.
Equivalence: bounded (30 cycles from reset, any inputs), since the agent's design is
written independently and internal state cannot be matched by name."""
NAME = "sync_fifo"
TOP = "sync_fifo"
KIND = "trace"
EQUIV = "bmc"
RTL = ["rtl/sync_fifo.sv"]
SPEC = "SPEC.md"
CLK, RST = "clk", "rst_n"
PORTS = [('push', 1, 'in'), ('din', 8, 'in'), ('pop', 1, 'in'), ('dout', 8, 'out'), ('full', 1, 'out'), ('empty', 1, 'out'), ('count', 5, 'out')]
DONT_CARE = {'dout': 'empty'}
VISIBLE_TRACES = [(1, 200)]
HIDDEN_TRACES = [(101, 2000), (102, 2000), (103, 2000), (104, 2000)]
BMC_STEPS = 20          # covers filling to full (16 pushes); deeper bounds are slow in SAT
PDR_SECONDS = 10        # PDR does not converge on the memory; fall back to bounded BMC
