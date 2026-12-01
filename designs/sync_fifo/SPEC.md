# `sync_fifo` specification

Single-clock FIFO, 8-bit data, depth 16, show-ahead output. Ports: `clk`, `rst_n`
(active-low, **asynchronous**), `push`, `din[7:0]`, `pop` (inputs); `dout[7:0]`, `full`,
`empty`, `count[4:0]` (outputs).

- Reset: FIFO empty (`count = 0`). Stored data need not be cleared.
- A push happens on a rising edge when `push == 1 && !full`; a pop when `pop == 1 && !empty`.
  Push while full and pop while empty are ignored. Push and pop may happen in the same cycle.
- `count` is the number of stored entries (0..16), registered.
- `full = (count == 16)`, `empty = (count == 0)` (combinational from `count`).
- `dout` is combinational and always shows the oldest stored entry (show-ahead, no read
  latency). It is only defined while `empty == 0`.
