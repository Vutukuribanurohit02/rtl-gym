# Bring your own design

Two small designs that were never part of RTL-Gym, onboarded with one command each. They show
that the pipeline is not tied to the built-in ALU / FIFO / CPU.

| Design | What it is | Clock / reset |
|---|---|---|
| `pwm_gen/` | 8-bit PWM generator + clock-enable prescaler, 2 files, 2 modules | `clk`, synchronous **active-high** `rst` |
| `prio_enc/` | 8-input priority encoder | none (combinational) |

## Commands

```bash
python3 -m rtlgym.init --name pwm_gen  --rtl examples/byod/pwm_gen  --spec examples/byod/pwm_gen/SPEC.md \
    --cycles 20000 --reset-every 20000        # the PWM counter needs >4K cycles to wrap once
python3 -m rtlgym.init --name prio_enc --rtl examples/byod/prio_enc --spec examples/byod/prio_enc/SPEC.md
python3 -m rtlgym.generate --design pwm_gen  --n 12 --multi 4 --seed 0
python3 -m rtlgym.generate --design prio_enc --n 12 --multi 4 --seed 0
SELFTEST_PREFIX=pwm_gen_  python3 -m rtlgym.selftest
SELFTEST_PREFIX=prio_enc_ python3 -m rtlgym.selftest
python3 -m rtlgym.run --agent oracle --tasks pwm_gen,prio_enc      # also: noop, tamper
```

`init` reads the RTL with Yosys, finds the top module, ports, clock and reset (with polarity),
copies the RTL into `designs/<name>/`, writes `design.py`, and checks that the reference passes its
own hidden suite twice with identical traces and is proven equivalent to itself.

## Results (files in `results/`)

| | pwm_gen | prio_enc |
|---|---|---|
| Mutants | 27 | 9 |
| Killed / equivalent / survived | 27 / 0 / 0 | 7 / 2 / 0 |
| Tasks emitted | 16 (T2 12, T3 4) | 11 (T1 7, T3 4) |
| Scorer self-test checks correct | 84 / 84 | 59 / 59 |
| oracle / noop / tamper agents, solved | 16 / 0 / 0 | 11 / 0 / 0 |

**A test gap, found and fixed.** With the default stimulus (a random reset every ~400 cycles,
2,000-cycle traces), 15 of the 27 PWM mutants *survived*: the 8-bit counter never got to wrap
before the next reset, so bugs in the wrap logic and the sampled duty value were never exercised.
The generator logs survivors instead of silently dropping them; raising `--reset-every` and
`--cycles` to 20,000 brought every mutant into reach (27 / 27 killed).

These tasks are not added to the main benchmark (its 128-task numbers are unchanged); run the
commands above to add them to your own copy.
