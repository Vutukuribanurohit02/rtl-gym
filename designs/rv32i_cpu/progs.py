"""Random RV32I test-program generator (straight-line code with forward control flow).

Layout: code at 0x0, data region at DATA_BASE (x31 holds it and is never overwritten).
Every program ends in `jal x0, 0` (spin), so after enough cycles the architectural
state is final and can be compared register-for-register with the reference CPU.
Covers: all R-type and I-type ALU ops, LUI, AUIPC, LB/LH/LW/LBU/LHU, SB/SH/SW,
all six branches (taken and not taken), JAL, JALR.
"""
import random

DATA_BASE = 0x1000
DATA_WORDS = 64
M = 0xFFFFFFFF


def r_type(f7, rs2, rs1, f3, rd, op=0b0110011):
    return (f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op


def i_type(imm, rs1, f3, rd, op):
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op


def s_type(imm, rs2, rs1, f3, op=0b0100011):
    imm &= 0xFFF
    return ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | ((imm & 0x1F) << 7) | op


def b_type(imm, rs2, rs1, f3, op=0b1100011):
    imm &= 0x1FFF
    return (((imm >> 12) & 1) << 31) | (((imm >> 5) & 0x3F) << 25) | (rs2 << 20) | (rs1 << 15) | \
           (f3 << 12) | (((imm >> 1) & 0xF) << 8) | (((imm >> 11) & 1) << 7) | op


def u_type(imm20, rd, op):
    return ((imm20 & 0xFFFFF) << 12) | (rd << 7) | op


def j_type(imm, rd, op=0b1101111):
    imm &= 0x1FFFFF
    return (((imm >> 20) & 1) << 31) | (((imm >> 1) & 0x3FF) << 21) | (((imm >> 11) & 1) << 20) | \
           (((imm >> 12) & 0xFF) << 12) | (rd << 7) | op


R_OPS = [(0, 0), (0x20, 0), (0, 1), (0, 2), (0, 3), (0, 4), (0, 5), (0x20, 5), (0, 6), (0, 7)]
I_OPS = [0, 2, 3, 4, 6, 7]          # ADDI SLTI SLTIU XORI ORI ANDI
LOADS = [(0, 1), (1, 2), (2, 4), (4, 1), (5, 2)]   # (funct3, alignment)
STORES = [(0, 1), (1, 2), (2, 4)]
BASE = 31


def li(rd, val):
    """lui+addi pair that loads a 32-bit constant."""
    val &= M
    lo = val & 0xFFF
    if lo & 0x800:
        lo -= 0x1000
    hi = ((val - lo) >> 12) & 0xFFFFF
    return [u_type(hi, rd, 0b0110111), i_type(lo, rd, 0, rd, 0b0010011)]


def program(seed, n=60):
    rng = random.Random(seed)
    corner = [0, 1, 2, 31, 0x7FFFFFFF, 0x80000000, M, 0x80000001, 0x55555555]
    code = li(BASE, DATA_BASE)
    for r in range(1, 31):
        code += li(r, rng.choice(corner) if rng.random() < 0.4 else rng.getrandbits(32))
    reg = lambda: rng.randint(1, 30)
    src = lambda: rng.randint(0, 31)

    def pair():
        """(rs2, rs1); 15% of the time the same register, to hit a == b corner cases."""
        a = src()
        return (a, a) if rng.random() < 0.15 else (src(), a)
    body = []
    while len(body) < n:
        k = rng.random()
        if k < 0.30:
            f7, f3 = rng.choice(R_OPS)
            body.append(r_type(f7, *pair(), f3, reg()))
        elif k < 0.48:
            body.append(i_type(rng.randint(-2048, 2047), src(), rng.choice(I_OPS), reg(), 0b0010011))
        elif k < 0.55:
            f3 = rng.choice([1, 5, 5])
            f7 = 0x20 if (f3 == 5 and rng.random() < 0.5) else 0
            body.append(i_type((f7 << 5) | rng.randint(0, 31), src(), f3, reg(), 0b0010011))
        elif k < 0.60:
            body.append(u_type(rng.getrandbits(20), reg(), rng.choice([0b0110111, 0b0010111])))
        elif k < 0.70:
            f3, al = rng.choice(LOADS)
            off = rng.randrange(0, DATA_WORDS * 4, al)
            body.append(i_type(off, BASE, f3, reg(), 0b0000011))
        elif k < 0.80:
            f3, al = rng.choice(STORES)
            off = rng.randrange(0, DATA_WORDS * 4, al)
            body.append(s_type(off, src(), BASE, f3))
        elif k < 0.92:
            skip = rng.randint(1, 3)
            body.append(b_type(4 * (skip + 1), *pair(), rng.choice([0, 1, 4, 5, 6, 7])))
            body += [r_type(0, src(), src(), 0, reg()) for _ in range(skip)]
        elif k < 0.96:
            skip = rng.randint(1, 2)
            body.append(j_type(4 * (skip + 1), reg()))
            body += [i_type(rng.randint(-50, 50), src(), 0, reg(), 0b0010011) for _ in range(skip)]
        else:
            t = reg()                                    # auipc t,0 ; jalr rd, t, 12 -> skip 1
            body += [u_type(0, t, 0b0010111), i_type(12, t, 0, reg(), 0b1100111),
                     i_type(7, src(), 0, reg(), 0b0010011)]
    code += body + [j_type(0, 0)]
    data = [rng.getrandbits(32) for _ in range(DATA_WORDS)]
    return code, data


def to_hex(code, data):
    """Byte-wise $readmemh image (matches mem.sv's byte array)."""
    lines = ["@00000000"]
    for w in code:
        lines.append(" ".join(f"{(w >> (8 * b)) & 0xFF:02X}" for b in range(4)))
    lines.append(f"@{DATA_BASE:08X}")
    for w in data:
        lines.append(" ".join(f"{(w >> (8 * b)) & 0xFF:02X}" for b in range(4)))
    return "\n".join(lines) + "\n"
