# `crc8` specification

Byte-at-a-time CRC-8 engine. Ports: `clk`, `rst_n` (active-low, **asynchronous**), `clear`,
`valid`, `data[7:0]` (inputs); `crc[7:0]` (output, registered).

CRC parameters: polynomial `x^8 + x^2 + x + 1` (0x07), initial value 0x00, input and output
not reflected, no final XOR (CRC-8/SMBUS; check value for ASCII "123456789" is 0xF4).

- Reset: `crc` becomes 0x00.
- On each rising edge, in priority order: `clear == 1` sets `crc <= 0x00`; else `valid == 1`
  absorbs one byte: `crc <= update(crc, data)`; else `crc` holds.
- `update(c, b)`: `x = c ^ b`, then 8 times: `x = x[7] ? (x << 1) ^ 0x07 : (x << 1)` (8-bit),
  result `x`. All 8 bits are processed in a single clock cycle.
