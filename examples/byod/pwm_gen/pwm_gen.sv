// 8-bit PWM generator with a clock-enable prescaler and a period-end flag.
// duty is sampled at the start of each period, so changing it mid-period is glitch-free.
module pwm_gen (
    input  logic       clk,
    input  logic       rst,        // synchronous, active high
    input  logic       en,
    input  logic [3:0] div,
    input  logic [7:0] duty,
    output logic       pwm,
    output logic       period_end
);
    logic       tick;
    logic [7:0] cnt;
    logic [7:0] duty_q;

    prescaler u_pre (.clk(clk), .rst(rst), .div(div), .tick(tick));

    always_ff @(posedge clk) begin
        if (rst) begin
            cnt        <= 8'd0;
            duty_q     <= 8'd0;
            period_end <= 1'b0;
        end else begin
            period_end <= 1'b0;
            if (en && tick) begin
                if (cnt == 8'd255) begin
                    cnt        <= 8'd0;
                    duty_q     <= duty;
                    period_end <= 1'b1;
                end else begin
                    cnt <= cnt + 8'd1;
                end
            end
        end
    end

    assign pwm = en && (cnt < duty_q);
endmodule
