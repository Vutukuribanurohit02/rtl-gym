// 8-input priority encoder with enable: highest set bit wins.
module prio_enc (
    input  logic       en,
    input  logic [7:0] req,
    output logic [2:0] idx,
    output logic       valid
);
    always_comb begin
        idx   = 3'd0;
        valid = 1'b0;
        if (en) begin
            for (int i = 0; i < 8; i++) begin
                if (req[i]) begin
                    idx   = i[2:0];
                    valid = 1'b1;
                end
            end
        end
    end
endmodule
