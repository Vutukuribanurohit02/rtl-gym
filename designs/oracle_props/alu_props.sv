// Oracle properties for the ALU: Rohit's 11 SVA properties (project3 formal/alu_bind.sv),
// re-wrapped in the RTL-Gym props-module interface.
module alu_props (
    input logic [31:0] a,
    input logic [31:0] b,
    input logic [3:0]  alu_op,
    input logic [31:0] result,
    input logic [0:0]  zero
);
    logic [4:0] shamt;
    assign shamt = b[4:0];
    logic [31:0] sra_expected;
    assign sra_expected = ({{32{a[31]}}, a} >> shamt);
    always_comb begin
        if (alu_op == 4'd0) assert (result == a + b);
        if (alu_op == 4'd1) assert (result == a - b);
        if (alu_op == 4'd2) assert (result == (a & b));
        if (alu_op == 4'd3) assert (result == (a | b));
        if (alu_op == 4'd4) assert (result == (a ^ b));
        if (alu_op == 4'd5) assert (result == {31'b0, ($signed(a) < $signed(b))});
        if (alu_op == 4'd6) assert (result == {31'b0, (a < b)});
        if (alu_op == 4'd7) assert (result == (a << shamt));
        if (alu_op == 4'd8) assert (result == (a >> shamt));
        if (alu_op == 4'd9) assert (result == sra_expected);
        assert (zero == (result == 32'd0));
    end
endmodule
