"""Training-data design (UART project, fpga-portfolio project1): .
Mutated for the M4 localization/repair dataset only; no benchmark tasks are emitted.
Hidden tests: cycle-accurate traces vs the reference under seeded random stimulus."""
NAME = "uart_tx"
TOP = "uart_tx"
KIND = "trace"
EQUIV = "bmc"
RTL = ['rtl/uart_tx.sv']
MUTATE = ['rtl/uart_tx.sv']
SPEC = "SPEC.md"
CLK, RST = "clk", "rst_n"
PORTS = [('baud_tick', 1, 'in'), ('tx_data', 8, 'in'), ('start_tx', 1, 'in'), ('tx', 1, 'out'), ('tx_busy', 1, 'out')]
VISIBLE_TRACES = [(1, 300)]
HIDDEN_TRACES = [(101, 3000), (102, 3000), (103, 3000)]
