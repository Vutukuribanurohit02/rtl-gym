# `updown_counter` specification

8-bit up/down counter. Ports: `clk`, `rst_n` (active-low, **asynchronous**), `en`, `up`, `load`,
`d[7:0]` (inputs); `q[7:0]`, `tc` (outputs).

- Reset (`rst_n == 0`): `q` becomes 0 immediately.
- On each rising `clk` edge (not in reset), in priority order:
  1. `load == 1`: `q <= d`
  2. else `en == 1`: `q <= q + 1` if `up == 1`, else `q <= q - 1` (8-bit wrap-around)
  3. else `q` holds.
- `tc` (terminal count) is combinational: `tc = en && (up ? q == 8'hFF : q == 8'h00)`.
