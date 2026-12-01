// Oracle properties for the control unit, written from spec_control.md.
module control_props (
    input logic [6:0] opcode,
    input logic [2:0] funct3,
    input logic [6:0] funct7,
    input logic [3:0] alu_op,
    input logic [0:0] alu_src_b,
    input logic [0:0] reg_write,
    input logic [0:0] mem_read,
    input logic [0:0] mem_write,
    input logic [0:0] mem_to_reg,
    input logic [0:0] branch,
    input logic [0:0] jump,
    input logic [0:0] jalr,
    input logic [0:0] is_lui,
    input logic [0:0] is_auipc
);
    logic [10:0] f;                      // {reg_write, alu_src_b, mem_read, mem_write, mem_to_reg,
    assign f = {reg_write, alu_src_b, mem_read, mem_write, mem_to_reg,   //  branch, jump, jalr,
                branch, jump, jalr, is_lui, is_auipc, 1'b0};             //  is_lui, is_auipc, pad}
    logic [3:0] r_op, i_op, b_op;
    always_comb begin
        case ({funct7[5], funct3})
            4'b0000: r_op = 4'd0;  4'b1000: r_op = 4'd1;  4'b0001: r_op = 4'd7;
            4'b0010: r_op = 4'd5;  4'b0011: r_op = 4'd6;  4'b0100: r_op = 4'd4;
            4'b0101: r_op = 4'd8;  4'b1101: r_op = 4'd9;  4'b0110: r_op = 4'd3;
            4'b0111: r_op = 4'd2;  default: r_op = 4'd0;
        endcase
        case (funct3)
            3'b000: i_op = 4'd0;  3'b010: i_op = 4'd5;  3'b011: i_op = 4'd6;  3'b100: i_op = 4'd4;
            3'b110: i_op = 4'd3;  3'b111: i_op = 4'd2;  3'b001: i_op = 4'd7;
            default: i_op = funct7[5] ? 4'd9 : 4'd8;
        endcase
        case (funct3)
            3'b100, 3'b101: b_op = 4'd5;
            3'b110, 3'b111: b_op = 4'd6;
            default:        b_op = 4'd1;
        endcase
    end
    always_comb begin
        case (opcode)
            7'b0110011: begin assert (f == 11'b10000000000); assert (alu_op == r_op); end
            7'b0010011: begin assert (f == 11'b11000000000); assert (alu_op == i_op); end
            7'b0000011: begin assert (f == 11'b11101000000); assert (alu_op == 4'd0); end
            7'b0100011: begin assert (f == 11'b01010000000); assert (alu_op == 4'd0); end
            7'b1100011: begin assert (f == 11'b00000100000); assert (alu_op == b_op); end
            7'b1101111: begin assert (f == 11'b10000010000); assert (alu_op == 4'd0); end
            7'b1100111: begin assert (f == 11'b11000011000); assert (alu_op == 4'd0); end
            7'b0110111: begin assert (f == 11'b10000000100); assert (alu_op == 4'd0); end
            7'b0010111: begin assert (f == 11'b10000000010); assert (alu_op == 4'd0); end
            default:    begin assert (f == 11'b00000000000); assert (alu_op == 4'd0); end
        endcase
    end
endmodule
