// CRC-8 (poly 0x07, init 0x00, MSB first, no reflection, no final XOR), one byte per cycle.
module crc8 (
    input  logic       clk,
    input  logic       rst_n,
    input  logic       clear,
    input  logic       valid,
    input  logic [7:0] data,
    output logic [7:0] crc
);
    function automatic logic [7:0] crc8_byte(input logic [7:0] c, input logic [7:0] b);
        logic [7:0] x;
        x = c ^ b;
        for (int i = 0; i < 8; i++)
            x = x[7] ? ((x << 1) ^ 8'h07) : (x << 1);
        crc8_byte = x;
    endfunction
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n)      crc <= 8'h00;
        else if (clear)  crc <= 8'h00;
        else if (valid)  crc <= crc8_byte(crc, data);
    end
endmodule
