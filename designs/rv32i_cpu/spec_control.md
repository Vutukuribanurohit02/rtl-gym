# `control` specification (RV32I control unit, combinational)

Inputs `opcode[6:0]`, `funct3[2:0]`, `funct7[6:0]`. Outputs default to 0 (and `alu_op` to ADD)
unless listed. ALU op encoding: ADD=0, SUB=1, AND=2, OR=3, XOR=4, SLT=5, SLTU=6, SLL=7, SRL=8, SRA=9.

| opcode | Class | Outputs that are 1 | alu_op |
|---|---|---|---|
| 0110011 | OP (R-type) | reg_write | from {funct7[5], funct3}: 0_000 ADD, 1_000 SUB, 0_001 SLL, 0_010 SLT, 0_011 SLTU, 0_100 XOR, 0_101 SRL, 1_101 SRA, 0_110 OR, 0_111 AND, any other combination ADD |
| 0010011 | OP-IMM | reg_write, alu_src_b | funct3: 000 ADD, 010 SLT, 011 SLTU, 100 XOR, 110 OR, 111 AND, 001 SLL, 101 SRA if funct7[5] else SRL |
| 0000011 | LOAD | reg_write, alu_src_b, mem_read, mem_to_reg | ADD |
| 0100011 | STORE | alu_src_b, mem_write | ADD |
| 1100011 | BRANCH | branch | funct3 000/001 SUB, 100/101 SLT, 110/111 SLTU, others SUB |
| 1101111 | JAL | reg_write, jump | ADD |
| 1100111 | JALR | reg_write, alu_src_b, jump, jalr | ADD |
| 0110111 | LUI | reg_write, is_lui | ADD |
| 0010111 | AUIPC | reg_write, is_auipc | ADD |
| any other | — | (none) | ADD |
