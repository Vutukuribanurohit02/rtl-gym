"""Design config: dual-clock async FIFO (Cummings SNUG 2002), DATA_WIDTH=8, ADDR_WIDTH=4.

Source RTL: Vutukuribanurohit02/fpga-portfolio project2-async-fifo.
Hidden tests: scoreboard testbench (tb_fifo.sv) over several clock ratios and
traffic mixes. Static check: structural 2-flop CDC lint (rtlgym/cdc.py).
The original no-overflow SVA proof (formal/fifo.sby, abc pdr, multiclock) needs
SymbiYosys; it is recorded here but not run by the default flow.
"""
NAME = "async_fifo"
TOP = "async_fifo"
KIND = "seq"
RTL = ["rtl/sync_2ff.sv", "rtl/wptr_full.sv", "rtl/rptr_empty.sv",
       "rtl/fifo_mem.sv", "rtl/async_fifo.sv"]
SPEC = "SPEC.md"
TB = "tb_fifo.sv"
CDC_CHECK = True

FORMAL_FILES = ["formal/fifo_bind.sv", "formal/fifo_formal.sv"]
FORMAL_TOP = "fifo_formal_top"
FORMAL_ENGINE = "sby"          # not run by the default (Yosys-only) flow

VISIBLE_RUNS = [{"SEED": 1, "WHALF": 5, "RHALF": 7, "N": 60, "WPROB": 70, "RPROB": 70}]

HIDDEN_RUNS = [
    {"SEED": 11, "WHALF": 5,  "RHALF": 7,  "N": 300, "WPROB": 70, "RPROB": 70},
    {"SEED": 12, "WHALF": 7,  "RHALF": 5,  "N": 300, "WPROB": 70, "RPROB": 70},
    {"SEED": 13, "WHALF": 5,  "RHALF": 13, "N": 300, "WPROB": 90, "RPROB": 40},   # slow reader: full often
    {"SEED": 14, "WHALF": 13, "RHALF": 5,  "N": 300, "WPROB": 40, "RPROB": 90},   # slow writer: empty often
    {"SEED": 15, "WHALF": 5,  "RHALF": 5,  "N": 300, "WPROB": 50, "RPROB": 50, "ROFF": 3},
    {"SEED": 16, "WHALF": 3,  "RHALF": 11, "N": 300, "WPROB": 95, "RPROB": 95},
    # idle after reset: flags must hold their reset values until real traffic arrives
    {"SEED": 17, "WHALF": 5,  "RHALF": 7,  "N": 100, "WPROB": 70, "RPROB": 70, "WDELAY": 20},
    {"SEED": 18, "WHALF": 7,  "RHALF": 3,  "N": 100, "WPROB": 70, "RPROB": 70, "WDELAY": 20},
]
