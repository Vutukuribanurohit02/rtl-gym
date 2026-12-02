// Clock-enable prescaler: tick pulses for one cycle every (div + 1) cycles.
module prescaler (
    input  logic       clk,
    input  logic       rst,
    input  logic [3:0] div,
    output logic       tick
);
    logic [3:0] cnt;
    always_ff @(posedge clk) begin
        if (rst) begin
            cnt  <= 4'd0;
            tick <= 1'b0;
        end else if (cnt >= div) begin
            cnt  <= 4'd0;
            tick <= 1'b1;
        end else begin
            cnt  <= cnt + 4'd1;
            tick <= 1'b0;
        end
    end
endmodule
