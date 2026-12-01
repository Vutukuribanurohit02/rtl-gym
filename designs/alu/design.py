"""Design config for the RV32I ALU: ports, opcode encodings, golden model, vectors.

Source RTL: Vutukuribanurohit02/fpga-portfolio project3-rv32i-alu (identical to
ttsky26c-rv32i-alu/src/alu.sv). Formal properties: that project's alu_bind.sv
(11 assertions), checked here with Yosys SAT since they are depth-1.
"""
import random

NAME = "alu"
TOP = "alu"
RTL = "rtl/alu.sv"           # relative to this folder
SPEC = "SPEC.md"
KIND = "comb"                 # combinational: vector testbench + SAT equivalence

INPUTS = [("alu_op", 4), ("a", 32), ("b", 32)]
OUTPUTS = [("result", 32), ("zero", 1)]

# Your SVA properties: files read with -formal, and the top that binds them to the DUT.
FORMAL_FILES = ["formal/alu_bind.sv", "formal/alu_formal.sv"]
FORMAL_TOP = "alu_formal_top"

OPS = {
    "ADD": 0, "SUB": 1, "AND": 2, "OR": 3, "XOR": 4,
    "SLT": 5, "SLTU": 6, "SLL": 7, "SRL": 8, "SRA": 9,
}

# Equivalence is only required on legal opcodes (spec leaves others undefined).
VALID_EXPR = " || ".join(f"(alu_op == 4'd{v})" for v in OPS.values())

M = 0xFFFFFFFF


def _s(x):
    return x - (1 << 32) if x & 0x80000000 else x


def golden(alu_op, a, b):
    sh = b & 31
    op = {v: k for k, v in OPS.items()}[alu_op]
    y = {
        "ADD": (a + b) & M,
        "SUB": (a - b) & M,
        "SLL": (a << sh) & M,
        "SLT": int(_s(a) < _s(b)),
        "SLTU": int(a < b),
        "XOR": a ^ b,
        "SRL": a >> sh,
        "SRA": (_s(a) >> sh) & M,
        "OR": a | b,
        "AND": a & b,
    }[op]
    return {"result": y, "zero": int(y == 0)}


def _vec(op, a, b):
    out = golden(op, a, b)
    return {"alu_op": op, "a": a, "b": b, **out}


def visible_vectors():
    """Small, friendly directed set the agent can see and run."""
    pairs = [(5, 3), (3, 5), (0xF0F0F0F0, 4)]
    return [_vec(op, a, b) for op in OPS.values() for a, b in pairs]


def hidden_vectors(seed=1234):
    """Corner cross-product + random. Never shown to the agent."""
    corners = [0, 1, 2, 31, 32, 33, 0x7FFFFFFF, 0x80000000, 0xFFFFFFFF,
               0xFFFFFFFE, 0xAAAAAAAA, 0x55555555, 0x0000FFFF, 0x80000001]
    vecs = [_vec(op, a, b) for op in OPS.values() for a in corners for b in corners]
    rng = random.Random(seed)
    for _ in range(3000):
        op = rng.choice(list(OPS.values()))
        vecs.append(_vec(op, rng.getrandbits(32), rng.getrandbits(32)))
    return vecs
