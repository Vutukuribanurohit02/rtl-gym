module uart_apb #(
    parameter int ADDR_WIDTH  = 5,
    parameter int FIFO_DEPTH  = 16,
    parameter int DEFAULT_DIV = 54
)(
    input  logic                  PCLK,
    input  logic                  PRESETn,
    input  logic [ADDR_WIDTH-1:0] PADDR,
    input  logic                  PWRITE,
    input  logic                  PSEL,
    input  logic                  PENABLE,
    input  logic [31:0]           PWDATA,
    output logic [31:0]           PRDATA,
    output logic                  PREADY,
    output logic                  tx,
    input  logic                  rx,
    output logic                  irq
);

    // ---- Register map (v2: 5-bit offsets) ----
    localparam logic [4:0] ADDR_TXDATA  = 5'h00;
    localparam logic [4:0] ADDR_RXDATA  = 5'h04;
    localparam logic [4:0] ADDR_STATUS  = 5'h08;
    localparam logic [4:0] ADDR_BAUDDIV = 5'h0C;
    localparam logic [4:0] ADDR_CTRL    = 5'h10;
    localparam logic [4:0] ADDR_ID      = 5'h14;
    localparam logic [31:0] ID_VALUE    = 32'h5541_0002;   // "UA" v2
    localparam int          CW          = $clog2(FIFO_DEPTH + 1);

    // ---- APB decode ----
    logic apb_write, apb_read;
    assign apb_write = PSEL && PENABLE && PWRITE;
    assign apb_read  = PSEL && PENABLE && !PWRITE;
    assign PREADY    = 1'b1;     // no wait states

    // ---- Configuration registers ----
    logic [15:0] baud_div;
    logic [3:0]  ctrl_lo;        // [0] RX_IE [1] TX_IE [2] ERR_IE [3] LOOPBACK
    logic [4:0]  ctrl_thresh;    // RX_THRESH

    // ---- Sticky error flags (write 1 to clear via STATUS) ----
    logic rx_ovr, tx_ovf, ferr;

    // ---- CTRL fields ----
    logic rx_ie, tx_ie, err_ie, loopback;
    assign {loopback, err_ie, tx_ie, rx_ie} = ctrl_lo;

    // ---- TX path: APB -> TX FIFO -> uart_tx ----
    logic          tx_push, tx_pop, tx_full, tx_empty;
    logic [7:0]    tx_dout, tx_data_reg;
    logic [CW-1:0] tx_count;
    logic          start_tx, tx_busy, tx_idle;
    logic          tx_line;                                         // uart_tx output before the pin mux

    assign tx_push = apb_write && (PADDR == ADDR_TXDATA);          // FIFO ignores it when full
    // Start the next byte when there is one and the shifter is free. The !start_tx term
    // matters: uart_tx raises tx_busy one cycle AFTER it sees start_tx.
    assign tx_pop  = !tx_empty && !tx_busy && !start_tx;
    assign tx_idle = tx_empty && !tx_busy && !start_tx;

    sync_fifo #(.WIDTH(8), .DEPTH(FIFO_DEPTH)) u_tx_fifo (
        .clk(PCLK), .rst_n(PRESETn),
        .push(tx_push), .din(PWDATA[7:0]),
        .pop(tx_pop),   .dout(tx_dout),
        .full(tx_full), .empty(tx_empty), .count(tx_count)
    );

    // ---- RX path: uart_rx -> RX FIFO -> APB ----
    logic          rx_valid, rx_pop, rx_full, rx_empty, rx_frame_err;
    logic          rx_line;                                         // uart_rx input after the loopback mux
    logic [7:0]    rx_data_reg, rx_dout;
    logic [CW-1:0] rx_count;

    assign rx_pop = apb_read && (PADDR == ADDR_RXDATA) && !rx_empty;

    sync_fifo #(.WIDTH(8), .DEPTH(FIFO_DEPTH)) u_rx_fifo (
        .clk(PCLK), .rst_n(PRESETn),
        .push(rx_valid), .din(rx_data_reg),                           // rx_valid is a 1-cycle pulse
        .pop(rx_pop),    .dout(rx_dout),
        .full(rx_full),  .empty(rx_empty), .count(rx_count)
    );

    // ---- Registers ----
    always_ff @(posedge PCLK or negedge PRESETn) begin
        if (!PRESETn) begin
            baud_div    <= 16'(DEFAULT_DIV);
            ctrl_lo     <= 4'h0;
            ctrl_thresh <= 5'h0;
            rx_ovr      <= 1'b0;
            tx_ovf      <= 1'b0;
            ferr        <= 1'b0;
            start_tx    <= 1'b0;
            tx_data_reg <= 8'h0;
        end else begin
            // TX: move one byte from the FIFO into the shifter
            start_tx <= 1'b0;
            if (tx_pop) begin
                tx_data_reg <= tx_dout;
                start_tx    <= 1'b1;
            end

            // Sticky errors: set by hardware ...
            if (tx_push && tx_full)  tx_ovf <= 1'b1;
            if (rx_valid && rx_full) rx_ovr <= 1'b1;
            if (rx_frame_err)        ferr   <= 1'b1;

            // ... cleared by software (W1C), and normal register writes
            if (apb_write) begin
                case (PADDR)
                    ADDR_STATUS: begin
                        if (PWDATA[4]) rx_ovr <= 1'b0;
                        if (PWDATA[5]) tx_ovf <= 1'b0;
                        if (PWDATA[6]) ferr   <= 1'b0;
                    end
                    ADDR_BAUDDIV: baud_div <= PWDATA[15:0];
                    ADDR_CTRL: begin
                        ctrl_lo     <= PWDATA[3:0];
                        ctrl_thresh <= PWDATA[12:8];
                    end
                    default: ;     // TXDATA handled by the FIFO; RXDATA/ID read-only
                endcase
            end
        end
    end

    // ---- Interrupt (level): RX at/above threshold, TX fully idle, any sticky error ----
    logic [CW-1:0] rx_thresh_eff;
    assign rx_thresh_eff = (ctrl_thresh == 5'd0) ? CW'(1) : CW'(ctrl_thresh);
    assign irq = (rx_ie  && (rx_count >= rx_thresh_eff))
              || (tx_ie  && tx_idle)
              || (err_ie && (rx_ovr || tx_ovf || ferr));

    // ---- Loopback: TX feeds RX inside the block, pin held idle, external rx ignored ----
    assign tx      = loopback ? 1'b1    : tx_line;
    assign rx_line = loopback ? tx_line : rx;

    // ---- Read mux ----
    logic [31:0] status;
    assign status = {8'h0, 8'(tx_count), 8'(rx_count),
                     1'b0,          // [7]
                     ferr,          // [6] FRAME_ERR
                     tx_ovf,        // [5]
                     rx_ovr,        // [4]
                     tx_idle,       // [3]
                     tx_full,       // [2]
                     !rx_empty,     // [1] RX_AVAIL
                     tx_busy};      // [0]

    always_comb begin
        PRDATA = 32'h0;
        if (apb_read) begin
            case (PADDR)
                ADDR_TXDATA:  PRDATA = 32'h0;
                ADDR_RXDATA:  PRDATA = rx_empty ? 32'h8000_0000 : {24'h0, rx_dout};
                ADDR_STATUS:  PRDATA = status;
                ADDR_BAUDDIV: PRDATA = {16'h0, baud_div};
                ADDR_CTRL:    PRDATA = {19'h0, ctrl_thresh, 4'h0, ctrl_lo};
                ADDR_ID:      PRDATA = ID_VALUE;
                default:      PRDATA = 32'h0;
            endcase
        end
    end

    // ---- Baud generator and serial cores ----
    logic baud_tick;

    baud_gen u_baud_gen (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .div       (baud_div),
        .baud_tick (baud_tick)
    );

    uart_tx u_uart_tx (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .baud_tick (baud_tick),
        .tx_data   (tx_data_reg),
        .start_tx  (start_tx),
        .tx        (tx_line),
        .tx_busy   (tx_busy)
    );

    uart_rx u_uart_rx (
        .clk       (PCLK),
        .rst_n     (PRESETn),
        .baud_tick (baud_tick),
        .rx        (rx_line),
        .rx_data   (rx_data_reg),
        .rx_valid  (rx_valid),
        .frame_err (rx_frame_err)
    );

endmodule
