// 4-requester round-robin arbiter with registered one-hot grant (RTL-Gym spec-to-RTL reference).
module rr_arbiter (
    input  logic       clk,
    input  logic       rst_n,
    input  logic [3:0] req,
    output logic [3:0] grant
);
    logic [1:0] last;                 // index of the most recent grant
    logic [3:0] next_grant;
    logic [1:0] next_idx;
    always_comb begin
        next_grant = 4'b0000;
        next_idx   = last;
        for (int k = 1; k <= 4; k++) begin
            if (next_grant == 4'b0000 && req[(last + k) % 4]) begin
                next_grant[(last + k) % 4] = 1'b1;
                next_idx = (last + k) % 4;
            end
        end
    end
    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            grant <= 4'b0000;
            last  <= 2'd3;
        end else begin
            grant <= next_grant;
            last  <= next_idx;
        end
    end
endmodule
