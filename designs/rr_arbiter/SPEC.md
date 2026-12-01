# `rr_arbiter` specification

4-requester round-robin arbiter. Ports: `clk`, `rst_n` (active-low, **asynchronous**),
`req[3:0]` (input), `grant[3:0]` (output, registered, one-hot or zero).

- State: `last`, the index (0..3) of the most recently granted requester. Reset sets
  `grant = 0` and `last = 3` (so requester 0 has top priority after reset).
- On each rising edge: search requesters in the order `last+1, last+2, last+3, last+4`
  (mod 4) and grant the first one whose `req` bit is 1: `grant <= one-hot(i)`, `last <= i`.
- If no `req` bit is set: `grant <= 0` and `last` is unchanged.
- Note `last+4 == last`: the previous winner may be granted again if it is the only requester.
