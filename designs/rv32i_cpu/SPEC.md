# Single-cycle RV32I CPU specification

Top `rv32i_soc` = core `rv32i_cpu` + unified 8 KB byte-addressable memory `mem`
(instruction fetch and data share one array). Reset (`rst_n` low, async) sets
`pc = 0` and clears x1..x31. One instruction retires per clock.

**ISA:** the full RV32I base integer set, per the RISC-V Unprivileged ISA spec:
- R-type: ADD SUB SLL SLT SLTU XOR SRL SRA OR AND
- I-type: ADDI SLTI SLTIU XORI ORI ANDI SLLI SRLI SRAI; loads LB LH LW LBU LHU; JALR
- S-type: SB SH SW; B-type: BEQ BNE BLT BGE BLTU BGEU (signed/unsigned as named)
- U-type: LUI AUIPC; J-type: JAL
- x0 always reads 0; writes to x0 are ignored.
- JALR target = (rs1 + imm) with bit 0 cleared; JAL/JALR write pc+4 to rd.
- Loads sign-extend (LB, LH) or zero-extend (LBU, LHU); stores write only the addressed bytes.
- Misaligned instruction targets, loads and stores trap: the instruction has no
  architectural effect (no register or memory write).

**Modules:** `alu` (`rv32i_alu.sv`, 10 operations, same encoding as the standalone ALU),
`decoder` (field split + immediates for all 6 formats), `control` (opcode/funct3/funct7
to datapath controls), `regfile` (32x32, x0 hardwired), `rv32i_cpu` (PC, branch/jump
resolution, load/store lanes, writeback), `mem`, `rv32i_soc`.
