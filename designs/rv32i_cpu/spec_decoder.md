# `decoder` specification (RV32I instruction decoder, combinational)

Input `instr[31:0]`. Field outputs are plain bit slices, for every instruction:
`opcode = instr[6:0]`, `rd = instr[11:7]`, `funct3 = instr[14:12]`,
`rs1 = instr[19:15]`, `rs2 = instr[24:20]`, `funct7 = instr[31:25]`.

`imm[31:0]` depends on `opcode` (RISC-V immediate formats, sign-extended from instr[31]):

| opcode | Instructions | imm |
|---|---|---|
| 0010011, 0000011, 1100111 | OP-IMM, LOAD, JALR (I-type) | sext(instr[31:20]) |
| 0100011 | STORE (S-type) | sext({instr[31:25], instr[11:7]}) |
| 1100011 | BRANCH (B-type) | sext({instr[31], instr[7], instr[30:25], instr[11:8], 1'b0}) |
| 0110111, 0010111 | LUI, AUIPC (U-type) | {instr[31:12], 12'b0} |
| 1101111 | JAL (J-type) | sext({instr[31], instr[19:12], instr[20], instr[30:21], 1'b0}) |
| anything else (incl. OP 0110011) | | 0 |
