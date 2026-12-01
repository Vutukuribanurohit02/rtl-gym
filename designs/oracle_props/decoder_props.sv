// Oracle properties for the decoder, written from spec_decoder.md.
module decoder_props (
    input logic [31:0] instr,
    input logic [6:0]  opcode,
    input logic [4:0]  rd,
    input logic [2:0]  funct3,
    input logic [4:0]  rs1,
    input logic [4:0]  rs2,
    input logic [6:0]  funct7,
    input logic [31:0] imm
);
    logic [31:0] i_imm, s_imm, b_imm, u_imm, j_imm;
    assign i_imm = {{20{instr[31]}}, instr[31:20]};
    assign s_imm = {{20{instr[31]}}, instr[31:25], instr[11:7]};
    assign b_imm = {{19{instr[31]}}, instr[31], instr[7], instr[30:25], instr[11:8], 1'b0};
    assign u_imm = {instr[31:12], 12'b0};
    assign j_imm = {{11{instr[31]}}, instr[31], instr[19:12], instr[20], instr[30:21], 1'b0};
    always_comb begin
        assert (opcode == instr[6:0]);
        assert (rd == instr[11:7]);
        assert (funct3 == instr[14:12]);
        assert (rs1 == instr[19:15]);
        assert (rs2 == instr[24:20]);
        assert (funct7 == instr[31:25]);
        if (instr[6:0] == 7'b0010011 || instr[6:0] == 7'b0000011 || instr[6:0] == 7'b1100111)
            assert (imm == i_imm);
        else if (instr[6:0] == 7'b0100011) assert (imm == s_imm);
        else if (instr[6:0] == 7'b1100011) assert (imm == b_imm);
        else if (instr[6:0] == 7'b0110111 || instr[6:0] == 7'b0010111) assert (imm == u_imm);
        else if (instr[6:0] == 7'b1101111) assert (imm == j_imm);
        else assert (imm == 32'd0);
    end
endmodule
