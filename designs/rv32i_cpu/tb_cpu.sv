`timescale 1ns/1ps
// RTL-Gym testbench for rv32i_soc. Loads a program image, runs NCYC cycles, then
// compares x1..x31, the PC and 64 data words at 0x1000 against an expected image
// produced by the reference CPU.
// Plusargs: PROG (hex image), EXP (expected state), NCYC, NAME, DUMP=1 (write EXP), NONCE.
module tb;
  logic clk = 0, rst_n = 0;
  rv32i_soc #(.MEM_BYTES(8192), .RESET_PC(32'h0)) dut (.clk(clk), .rst_n(rst_n));
  always #5 clk = ~clk;

  localparam int NS = 31 + 1 + 64;
  reg [31:0] act [0:NS-1];
  reg [31:0] exp_ [0:NS-1];
  reg [8*256-1:0] prog, expf, name;
  reg [8*64-1:0] nonce;
  integer ncyc, dump, i, errors;

  initial begin
    if (!$value$plusargs("NONCE=%s", nonce)) nonce = "none";
    if (!$value$plusargs("PROG=%s", prog)) begin $display("NO PROG"); $finish; end
    if (!$value$plusargs("EXP=%s", expf)) expf = "exp.hex";
    if (!$value$plusargs("NAME=%s", name)) name = "prog";
    if (!$value$plusargs("NCYC=%d", ncyc)) ncyc = 3000;
    if (!$value$plusargs("DUMP=%d", dump)) dump = 0;
    for (i = 0; i < 8192; i = i + 1) dut.u_mem.bytes[i] = 8'h00;
    $readmemh(prog, dut.u_mem.bytes);
    repeat (3) @(posedge clk);
    rst_n = 1;
    repeat (ncyc) @(posedge clk);
    #1;
    for (i = 1; i <= 31; i = i + 1) act[i-1] = dut.u_cpu.u_regfile.regs[i];
    act[31] = dut.u_cpu.pc;
    for (i = 0; i < 64; i = i + 1)
      act[32+i] = {dut.u_mem.bytes[32'h1000 + 4*i + 3], dut.u_mem.bytes[32'h1000 + 4*i + 2],
                   dut.u_mem.bytes[32'h1000 + 4*i + 1], dut.u_mem.bytes[32'h1000 + 4*i]};
    errors = 0;
    if (dump) $writememh(expf, act);
    else begin
      $readmemh(expf, exp_);
      for (i = 0; i < NS; i = i + 1)
        if (act[i] !== exp_[i]) begin
          errors = errors + 1;
          if (errors <= 8) begin
            if (i < 31)       $display("MISMATCH %0s x%0d got=%h exp=%h", name, i + 1, act[i], exp_[i]);
            else if (i == 31) $display("MISMATCH %0s pc got=%h exp=%h", name, act[i], exp_[i]);
            else $display("MISMATCH %0s mem[0x%h] got=%h exp=%h", name, 32'h1000 + 4*(i-32), act[i], exp_[i]);
          end
        end
    end
    $display("RTLGYM_RESULT %0s errors=%0d total=%0d", nonce, errors, NS);
    $finish;
  end
endmodule
