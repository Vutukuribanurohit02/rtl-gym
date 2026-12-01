// alu.sv - RV32I Arithmetic Logic Unit
// Implements the 10 ALU operations needed by RV32I R-type and I-type
// instructions. Purely combinational -- no clock, no state.

module alu #(
    parameter int WIDTH = 32
)(
    input  logic [WIDTH-1:0] a,
    input  logic [WIDTH-1:0] b,
    input  logic [3:0]       alu_op,
    output logic [WIDTH-1:0] result,
    output logic             zero
);

    // Operation encoding (matches typical RV32I ALU control conventions)
    localparam logic [3:0]
        ALU_ADD  = 4'b0000,
        ALU_SUB  = 4'b0001,
        ALU_AND  = 4'b0010,
        ALU_OR   = 4'b0011,
        ALU_XOR  = 4'b0100,
        ALU_SLT  = 4'b0101,  // set less than, signed
        ALU_SLTU = 4'b0110,  // set less than, unsigned
        ALU_SLL  = 4'b0111,  // shift left logical
        ALU_SRL  = 4'b1000,  // shift right logical (zero-fill)
        ALU_SRA  = 4'b1001;  // shift right arithmetic (sign-extend)

    // Shift amount: RV32I only uses the low 5 bits of the shift operand
    logic [4:0] shamt;
    assign shamt = b[4:0];

    // Kogge-Stone parallel-prefix adder shared by ADD, SUB, SLT and SLTU (oracle solution).
    logic             sub;
    logic [WIDTH-1:0] bb, p0, g0, sum;
    assign sub = (alu_op == ALU_SUB) || (alu_op == ALU_SLT) || (alu_op == ALU_SLTU);
    assign bb  = sub ? ~b : b;
    assign p0  = a ^ bb;
    assign g0  = a & bb;
    logic [WIDTH-1:0] gs [0:5];
    logic [WIDTH-1:0] ps [0:5];
    assign gs[0] = g0;
    assign ps[0] = p0;
    genvar k, i;
    generate
        for (k = 0; k < 5; k = k + 1) begin : g_lvl
            for (i = 0; i < WIDTH; i = i + 1) begin : g_bit
                if (i >= (1 << k)) begin : g_op
                    assign gs[k+1][i] = gs[k][i] | (ps[k][i] & gs[k][i - (1 << k)]);
                    assign ps[k+1][i] = ps[k][i] & ps[k][i - (1 << k)];
                end else begin : g_pass
                    assign gs[k+1][i] = gs[k][i];
                    assign ps[k+1][i] = ps[k][i];
                end
            end
        end
    endgenerate
    // carry into bit i = G[i-1:0] with carry-in `sub`
    logic [WIDTH:0] c;
    assign c[0] = sub;
    generate
        for (i = 0; i < WIDTH; i = i + 1) begin : g_c
            assign c[i+1] = gs[5][i] | (ps[5][i] & sub);
        end
    endgenerate
    assign sum = p0 ^ c[WIDTH-1:0];
    logic ovf, slt_s, slt_u;
    assign ovf   = (a[WIDTH-1] ^ bb[WIDTH-1]) ? 1'b0 : (a[WIDTH-1] ^ sum[WIDTH-1]);
    assign slt_s = sum[WIDTH-1] ^ ovf;
    assign slt_u = ~c[WIDTH];

    always_comb begin
        case (alu_op)
            ALU_ADD:  result = sum;
            ALU_SUB:  result = sum;
            ALU_AND:  result = a & b;
            ALU_OR:   result = a | b;
            ALU_XOR:  result = a ^ b;
            ALU_SLT:  result = {{(WIDTH-1){1'b0}}, slt_s};
            ALU_SLTU: result = {{(WIDTH-1){1'b0}}, slt_u};
            ALU_SLL:  result = a << shamt;
            ALU_SRL:  result = a >> shamt;
            ALU_SRA:  result = $signed(a) >>> shamt;
            default:  result = '0;
        endcase
    end

    assign zero = (result == '0);

endmodule
