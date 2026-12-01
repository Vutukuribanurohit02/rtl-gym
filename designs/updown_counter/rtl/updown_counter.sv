// 8-bit up/down counter with synchronous load and enable (RTL-Gym spec-to-RTL reference).
module updown_counter (
    input  logic       clk,
    input  logic       rst_n,
    input  logic       en,
    input  logic       up,
    input  logic       load,
    input  logic [7:0] d,
    output logic [7:0] q,
    output logic       tc
);
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n)      q <= 8'd0;
        else if (load)   q <= d;
        else if (en)     q <= up ? q + 8'd1 : q - 8'd1;
    end
    assign tc = en && (up ? (q == 8'hFF) : (q == 8'h00));
endmodule
