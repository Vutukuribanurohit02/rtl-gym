`timescale 1ns/1ps
// RTL-Gym scoreboard testbench for async_fifo (DATA_WIDTH=8, ADDR_WIDTH=4).
// Plusargs: SEED, WHALF, RHALF (clock half-periods, ns), ROFF (rclk phase offset), WDELAY,
//           N (items to transfer), WPROB, RPROB (percent), NONCE.
// Checks: data order/integrity, no overflow, no underflow, flags not stuck,
//         reset values, full drain. Writes are attempted even while full and
//         reads even while empty, so the protection logic is exercised.
module tb;
  localparam int DW = 8, AW = 4, DEPTH = 1 << AW, STUCK = 16;

  logic wclk = 0, rclk = 0, wrst_n = 0, rrst_n = 0, winc = 0, rinc = 0;
  logic [DW-1:0] wdata = 0;
  wire  [DW-1:0] rdata;
  wire  wfull, rempty;
  wire  [AW:0] d0, d1, d2, d3, d4, d5, d6, d7;

  async_fifo #(.DATA_WIDTH(DW), .ADDR_WIDTH(AW)) dut (
    .wclk(wclk), .wrst_n(wrst_n), .winc(winc), .wdata(wdata), .wfull(wfull),
    .wbin_dbg(d0), .wptr_gray_dbg(d1),
    .rclk(rclk), .rrst_n(rrst_n), .rinc(rinc), .rdata(rdata), .rempty(rempty),
    .rbin_dbg(d2), .rptr_gray_dbg(d3),
    .r2w_sync_meta_dbg(d4), .r2w_sync_q_dbg(d5), .w2r_sync_meta_dbg(d6), .w2r_sync_q_dbg(d7));

  integer wdelay, seed, wseed, rseed, dseed, whalf, rhalf, roff, n, wprob, rprob;
  reg [8*64-1:0] nonce;
  integer errors = 0, wr = 0, rd = 0, wcyc = 0, rcyc = 0, stuck_e = 0, stuck_f = 0;
  reg [DW-1:0] q [0:65535];
  reg check_pending = 0;
  reg [DW-1:0] expect_val;
  reg done_writing = 0, fill_phase = 1;

  task automatic err(input [8*120-1:0] msg);
    begin
      errors = errors + 1;
      if (errors <= 8) $display("MISMATCH t=%0t %0s (wr=%0d rd=%0d)", $time, msg, wr, rd);
    end
  endtask

  initial begin
    if (!$value$plusargs("NONCE=%s", nonce)) nonce = "none";
    if (!$value$plusargs("SEED=%d", seed)) seed = 1;
    wseed = seed; rseed = seed * 31 + 7; dseed = seed * 17 + 3;
    if (!$value$plusargs("WHALF=%d", whalf)) whalf = 5;
    if (!$value$plusargs("RHALF=%d", rhalf)) rhalf = 7;
    if (!$value$plusargs("ROFF=%d", roff)) roff = 2;
    if (!$value$plusargs("N=%d", n)) n = 60;
    if (!$value$plusargs("WDELAY=%d", wdelay)) wdelay = 0;   // idle cycles after reset
    if (!$value$plusargs("WPROB=%d", wprob)) wprob = 70;
    if (!$value$plusargs("RPROB=%d", rprob)) rprob = 70;
  end

  initial begin #1; forever #(whalf) wclk = ~wclk; end
  initial begin #(1 + roff); forever #(rhalf) rclk = ~rclk; end

  // Reset: both domains together (async FIFO requirement), held for several cycles.
  initial begin
    #(10 * (whalf + rhalf));
    if (rempty !== 1'b1) err("rempty not 1 during reset");
    if (wfull  !== 1'b0) err("wfull not 0 during reset");
    wrst_n = 1; rrst_n = 1;
  end

  // ---------------- write domain: drive on negedge, account on posedge
  always @(negedge wclk) if (wrst_n) begin
    wcyc = wcyc + 1;
    if (wcyc > 40 + wdelay) fill_phase = 0;
    winc  = !done_writing && (wcyc > wdelay) && (($unsigned($random(wseed)) % 100) < (fill_phase ? 100 : wprob));
    wdata = $random(dseed);
  end

  always @(posedge wclk) if (wrst_n) begin
    if (winc && !wfull) begin
      q[wr] = wdata;
      wr = wr + 1;
      if (wr >= n) done_writing = 1;
    end
    if (wr - rd > DEPTH) err("overflow: more than DEPTH entries accepted");
    // Sound invariant: cannot be full before DEPTH entries were ever written.
    if (wfull && wr < DEPTH) err("wfull high before DEPTH entries were written");
    // full flag must not stay set while there is room (allowing sync latency)
    if (wfull && (wr - rd) < DEPTH) stuck_f = stuck_f + 1; else stuck_f = 0;
    if (stuck_f == STUCK) err("wfull stuck while FIFO has room");
  end

  // ---------------- read domain
  always @(negedge rclk) if (rrst_n) begin
    if (check_pending) begin
      if (rdata !== expect_val) err("data mismatch");
      check_pending = 0;
    end
    rcyc = rcyc + 1;
    rinc = !fill_phase && (($unsigned($random(rseed)) % 100) < (done_writing ? 100 : rprob));
  end

  always @(posedge rclk) if (rrst_n) begin
    // Sound invariant (checked on pre-edge values, before this edge's pop):
    // empty can only deassert after the write was accepted.
    if (!rempty && wr <= rd) err("rempty low while FIFO holds no data");
    if (rinc && !rempty) begin
      if (rd >= wr) err("underflow: read with no data written");
      else begin expect_val = q[rd]; check_pending = 1; end
      rd = rd + 1;
    end
    if (rempty && wr > rd) stuck_e = stuck_e + 1; else stuck_e = 0;
    if (stuck_e == STUCK) err("rempty stuck while FIFO holds data");
  end

  // ---------------- end of test
  initial begin
    wait (done_writing);
    fork
      wait (rd >= wr && !check_pending);
      #(200 * (whalf + rhalf));
    join_any
    #(4 * (whalf + rhalf));
    if (rd != wr) err("FIFO did not drain: data lost or flags stuck");
    $display("RTLGYM_RESULT %0s errors=%0d total=%0d", nonce, errors, wr);
    $finish;
  end

  initial begin #(2000 * n * (whalf + rhalf)); err("global timeout");
    $display("RTLGYM_RESULT %0s errors=%0d total=%0d", nonce, errors, wr); $finish; end
endmodule
