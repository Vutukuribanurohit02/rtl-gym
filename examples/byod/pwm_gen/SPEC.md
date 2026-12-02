# pwm_gen

8-bit PWM generator. All state updates on the rising edge of `clk`. `rst` is a synchronous,
active-high reset that clears every register (counters, sampled duty, flags) to 0.

| Port | Dir | Width | Meaning |
|---|---|---|---|
| `clk` | in | 1 | clock |
| `rst` | in | 1 | synchronous active-high reset |
| `en` | in | 1 | count enable; when 0 the counter holds and `pwm` is 0 |
| `div` | in | 4 | prescaler: the PWM counter advances once every `div + 1` clock cycles |
| `duty` | in | 8 | duty value, sampled into `duty_q` when a period ends |
| `pwm` | out | 1 | `en && (cnt < duty_q)` (combinational) |
| `period_end` | out | 1 | registered; 1 for one cycle after the counter wraps from 255 to 0 |

Prescaler (`prescaler.sv`): a 4-bit counter `cnt` counts 0..`div`; when `cnt >= div` it returns to
0 and `tick` is 1 for the next cycle, otherwise `tick` is 0. Reset clears `cnt` and `tick`.

PWM counter: on cycles where `en && tick`, the 8-bit counter increments; at 255 it wraps to 0,
loads `duty_q <= duty`, and sets `period_end` for one cycle. `period_end` is 0 on all other cycles.
