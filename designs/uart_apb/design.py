"""Training-data design (UART project, fpga-portfolio project1): .
Mutated for the M4 localization/repair dataset only; no benchmark tasks are emitted.
Hidden tests: cycle-accurate traces vs the reference under seeded random stimulus."""
NAME = "uart_apb"
TOP = "uart_apb"
KIND = "trace"
EQUIV = "bmc"
RTL = ['rtl/baud_gen.sv', 'rtl/sync_fifo.sv', 'rtl/uart_tx.sv', 'rtl/uart_rx.sv', 'rtl/uart_apb.sv']
MUTATE = ['rtl/uart_apb.sv']
SPEC = "SPEC.md"
CLK, RST = "PCLK", "PRESETn"
PORTS = [('PADDR', 5, 'in'), ('PWRITE', 1, 'in'), ('PSEL', 1, 'in'), ('PENABLE', 1, 'in'), ('PWDATA', 32, 'in'), ('rx', 1, 'in'), ('PRDATA', 32, 'out'), ('PREADY', 1, 'out'), ('tx', 1, 'out'), ('irq', 1, 'out')]
VISIBLE_TRACES = [(1, 300)]
HIDDEN_TRACES = [(101, 3000), (102, 3000), (103, 3000)]
