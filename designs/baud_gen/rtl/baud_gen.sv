module baud_gen (
    input  logic        clk,
    input  logic        rst_n,
    input  logic [15:0] div,       // tick_div value from APB register
    output logic         baud_tick // pulses high for 1 cycle, 16x per bit period
);

    logic [15:0] counter;
    logic [15:0] div_eff;
    assign div_eff = (div == 16'h0) ? 16'h1 : div;    // spec: 0 behaves as 1

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            counter   <= 16'h0;
            baud_tick <= 1'b0;
        end else if (counter >= div_eff - 1'b1) begin   // >= : safe when div is lowered mid-count
            counter   <= 16'h0;
            baud_tick <= 1'b1;   // fire the tick
        end else begin
            counter   <= counter + 1'b1;
            baud_tick <= 1'b0;
        end
    end

endmodule