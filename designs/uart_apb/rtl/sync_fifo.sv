// Synchronous FIFO, show-ahead output. Used for the UART v2 TX and RX paths.
module sync_fifo #(
    parameter int WIDTH = 8,
    parameter int DEPTH = 16                    // power of two
)(
    input  logic                       clk,
    input  logic                       rst_n,
    input  logic                       push,    // ignored when full
    input  logic [WIDTH-1:0]           din,
    input  logic                       pop,     // ignored when empty
    output logic [WIDTH-1:0]           dout,    // oldest entry, valid when !empty
    output logic                       full,
    output logic                       empty,
    output logic [$clog2(DEPTH+1)-1:0] count
);
    localparam int PW = $clog2(DEPTH);

    logic [WIDTH-1:0] mem [DEPTH];
    logic [PW-1:0]    wr_ptr, rd_ptr;

    logic do_push, do_pop;
    assign do_push = push && !full;
    assign do_pop  = pop  && !empty;

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            wr_ptr <= '0;
            rd_ptr <= '0;
            count  <= '0;
        end else begin
            if (do_push) begin
                mem[wr_ptr] <= din;
                wr_ptr      <= wr_ptr + 1'b1;          // blank 1: next write position
            end
            if (do_pop) begin
                rd_ptr      <= rd_ptr + 1'b1;          // blank 2: next read position
            end
            if (do_push && !do_pop)      count <= count + 1'b1;   // blank 3
            else if (do_pop && !do_push) count <= count - 1'b1;   // blank 4
        end
    end

    assign full  = (count == DEPTH);
    assign empty = (count == 0);
    assign dout  = mem[rd_ptr];
endmodule
