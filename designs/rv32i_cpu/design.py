"""Design config: single-cycle RV32I CPU (Vutukuribanurohit02/fpga-portfolio project4).

Hidden tests: the compiled bubble-sort program plus random RV32I programs (progs.py);
after N cycles, x1..x31, the PC and 64 data words must match the reference CPU.
The random programs were cross-checked against the project's spec-derived Python
model (dii/model.py): 30/30 programs agree with the reference RTL.
Equivalence is proven on the core (rv32i_cpu) without the 8 KB memory.
"""
import sys
from pathlib import Path

NAME = "rv32i_cpu"
TOP = "rv32i_soc"
EQUIV_TOP = "rv32i_cpu"
KIND = "seq"
RTL = ["rtl/rv32i_alu.sv", "rtl/decoder.sv", "rtl/control.sv", "rtl/regfile.sv",
       "rtl/rv32i_cpu.sv", "rtl/mem.sv", "rtl/rv32i_soc.sv"]
MUTATE = ["rtl/rv32i_alu.sv", "rtl/decoder.sv", "rtl/control.sv", "rtl/regfile.sv", "rtl/rv32i_cpu.sv"]
SPEC = "SPEC.md"
TB = "tb_cpu.sv"
CDC_CHECK = False
# Mutants in these combinational submodules are classified with a fast module-level SAT
# equivalence check (sufficient for whole-CPU equivalence) instead of the CPU-level proof.
EQUIV_MODULES = {"rtl/rv32i_alu.sv": "alu", "rtl/decoder.sv": "decoder", "rtl/control.sv": "control"}

VISIBLE_SEEDS = [1000]
HIDDEN_SEEDS = list(range(2000, 2012))


def make_suite(work: Path):
    sys.path.insert(0, str(Path(__file__).parent))
    from progs import program, to_hex
    here = Path(__file__).parent

    def runs(tag, seeds, n):
        out = []
        (work / f"{tag}_bubble.hex").write_text((here / "bubble_sort.hex").read_text())
        out.append({"PROG": f"{tag}_bubble.hex", "EXP": f"{tag}_bubble.exp", "NCYC": 3000, "NAME": "bubble_sort"})
        for s in seeds:
            code, data = program(s, n=n)
            (work / f"{tag}_p{s}.hex").write_text(to_hex(code, data))
            out.append({"PROG": f"{tag}_p{s}.hex", "EXP": f"{tag}_p{s}.exp",
                        "NCYC": len(code) + 50, "NAME": f"rand{s}"})
        return out

    return runs("vis", VISIBLE_SEEDS, 40), runs("hid", HIDDEN_SEEDS, 80)
