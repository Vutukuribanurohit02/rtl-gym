# RV32I ALU specification

Module `alu` (parameter `WIDTH` = 32), purely combinational.

| Port | Dir | Width | Meaning |
|---|---|---|---|
| `alu_op` | in | 4 | Operation select (see table) |
| `a` | in | 32 | Operand A (rs1) |
| `b` | in | 32 | Operand B (rs2 or immediate) |
| `result` | out | 32 | Result |
| `zero` | out | 1 | 1 when `result == 0` |

| Op | `alu_op` | `result` |
|---|---|---|
| ADD | 0000 | `a + b` (mod 2^32) |
| SUB | 0001 | `a - b` (mod 2^32) |
| SLL | 0111 | `a << b[4:0]` |
| SLT | 0101 | 1 if signed(a) < signed(b), else 0 |
| SLTU | 0110 | 1 if unsigned(a) < unsigned(b), else 0 |
| XOR | 0100 | `a ^ b` |
| SRL | 1000 | logical right shift of `a` by `b[4:0]` |
| SRA | 1001 | arithmetic right shift of `a` by `b[4:0]` |
| OR | 0011 | `a \| b` |
| AND | 0010 | `a & b` |

Only the low 5 bits of `b` are used as the shift amount. Other `alu_op` values are undefined.
