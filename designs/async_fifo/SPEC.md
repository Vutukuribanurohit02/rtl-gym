# Asynchronous FIFO specification

Dual-clock FIFO, `DATA_WIDTH = 8`, `ADDR_WIDTH = 4` (depth 16). Top module `async_fifo`.

**Write domain (`wclk`, active-low async reset `wrst_n`)**
- On a rising `wclk` edge with `winc = 1` and `wfull = 0`, `wdata` is stored.
- With `wfull = 1`, writes are ignored (no overflow, no data corruption).
- `wfull` is 0 during reset and asserts as soon as 16 entries are held. Seen from the
  write domain it may stay set a few cycles after a read (synchronizer latency), but it
  must not stay set indefinitely while there is room.

**Read domain (`rclk`, active-low async reset `rrst_n`)**
- `rempty` is 1 during reset and while no data is available.
- On a rising `rclk` edge with `rinc = 1` and `rempty = 0`, the oldest entry is popped and
  appears on `rdata` after that edge (registered read).
- With `rempty = 1`, reads are ignored (no underflow).

**Clock-domain crossing**
- Pointers cross domains Gray-coded, each through a 2-flop synchronizer (`sync_2ff`)
  clocked by the destination domain. No combinational logic between the source register
  and the first synchronizer flop, and the first stage drives only the second stage.

**Ordering:** data is delivered in write order with nothing lost or duplicated.
Both resets are asserted together. Ports ending in `_dbg` are debug outputs.
