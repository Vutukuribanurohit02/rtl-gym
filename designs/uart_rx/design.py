"""Training-data design (UART project, fpga-portfolio project1): .
Mutated for the M4 localization/repair dataset only; no benchmark tasks are emitted.
Hidden tests: cycle-accurate traces vs the reference under seeded random stimulus."""
NAME = "uart_rx"
TOP = "uart_rx"
KIND = "trace"
EQUIV = "bmc"
RTL = ['rtl/uart_rx.sv']
MUTATE = ['rtl/uart_rx.sv']
SPEC = "SPEC.md"
CLK, RST = "clk", "rst_n"
PORTS = [('baud_tick', 1, 'in'), ('rx', 1, 'in'), ('rx_data', 8, 'out'), ('rx_valid', 1, 'out'), ('frame_err', 1, 'out')]
VISIBLE_TRACES = [(1, 300)]
HIDDEN_TRACES = [(101, 3000), (102, 3000), (103, 3000)]
