# RTL-Gym

An environment that generates hardware-engineering tasks with verified ground truth,
runs AI agents on them, and scores them so they can't cheat.

**Status: M2** — 40 verified single-fault bug-fix tasks from two real designs, a validated
scorer, a structural CDC check, a Gym-style environment with per-episode sandboxes, and a
Claude baseline agent. See [`results/summary.md`](results/summary.md).

Source designs (from [fpga-portfolio](https://github.com/Vutukuribanurohit02/fpga-portfolio)):
- `alu` — RV32I ALU (project3; same RTL as Tiny Tapeout `ttsky26c-rv32i-alu`), with its 11 SVA properties
- `async_fifo` — dual-clock Gray-code FIFO, Cummings SNUG 2002 (project2), 5 RTL files

## Quickstart

One command (Docker): builds the toolchain image, generates all tasks, validates the scorer,
validates the environment with non-LLM agents, and writes `results/summary.md`:

```bash
docker compose run --rm rtlgym
```

Claude baseline: put `ANTHROPIC_API_KEY=...` in `.env` at the repo root (gitignored), then

```bash
docker compose run --rm rtlgym python3 -m rtlgym.run --agent claude --tasks alu
# or on the host, one fresh container per episode:
docker compose build && python -m rtlgym.run --agent claude --tasks all --backend docker --workers 4
python -m rtlgym.report
```
`RTLGYM_MODEL` selects the model (default `claude-sonnet-5-5`).

Without Docker:

```bash
sudo apt-get install -y iverilog yosys      # Icarus 12, Yosys >= 0.33
pip install -e . pytest
python -m rtlgym.generate --design alu --n 20 --seed 0          # ~1 min
python -m rtlgym.generate --design async_fifo --n 20 --seed 0   # ~8 min
python -m rtlgym.selftest                                       # validate the scorer on all tasks
python -m rtlgym.report                                         # results/summary.md from the CSVs
python -m rtlgym.run --agent oracle --tasks all                 # env check: must solve 40/40
python -m rtlgym.score --task fifo_bf_0001 --submission tasks/fifo_bf_0001/workspace
pytest -q
```

## Layout

```
designs/<name>/        reference RTL, SPEC.md, design.py (ports, golden model / test runs), TB
rtlgym/mutate/         operators.py (mutation operators), engine.py (enumerate mutants)
rtlgym/harness.py      TB/vector generation, test suites, equivalence (comb SAT, seq equiv_*)
rtlgym/cdc.py          structural 2-flop synchronizer check on the Yosys netlist
rtlgym/generate.py     mutate -> simulate -> prove -> lint -> keep caught mutants -> emit tasks
rtlgym/score.py        scorer (clean copy, lint, visible, hidden, equivalence, CDC)
rtlgym/selftest.py     scorer validation on every task
rtlgym/report.py       results/summary.md, generated from the CSVs
rtlgym/env/            gym.py (reset/step API), sandbox.py (local and Docker backends)
rtlgym/run.py          run an agent over tasks -> results/runs/<run_id>.csv (+ .jsonl traces)
agents/                claude_agent.py (baseline), simple.py (oracle / noop / tamper checks)
tasks/<id>/            PUBLIC: task.json + workspace/ (buggy RTL, spec, visible tests)
hidden/<id>/           PRIVATE: reference, buggy copy, hidden tests, ground_truth.json (never mounted)
results/               raw CSVs; every reported number is generated from these
```
Planned: single-shot and Ollama baselines, Slurm job arrays (M3); `ml/` fine-tuning (M4).

## How a mutant becomes a task

| Status | Rule | Kept? |
|---|---|---|
| `compile_fail` | doesn't elaborate in Icarus | no |
| `equivalent` | proven equivalent to the reference and nothing flags it | no |
| `survived` | not proven equivalent, but nothing catches it (test gap, logged) | no |
| `killed` | hidden tests, the design's SVA properties, or the CDC lint catch it | **yes** |

Equivalence: combinational designs use a Yosys SAT miter restricted to legal inputs;
sequential designs use `equiv_make` / `equiv_simple` / `equiv_induct` with `clk2fflogic`,
so a flop moved to the wrong clock domain is not "equivalent". For combinational designs,
a test failure on a proven-equivalent mutant means the harness is broken, and generation aborts.

The ALU's SVA properties are depth-1, so they are checked with Yosys `sat -prove-asserts`
(the same check SymbiYosys BMC runs). The FIFO's no-overflow proof needs SymbiYosys
(`abc pdr`, multiclock); it is kept in `designs/async_fifo/formal/` but not run by this
flow. The FIFO testbench checks no-overflow on every write instead.

## Why the CDC check exists

RTL simulation has no metastability, so dropping a synchronizer stage or clocking a
synchronizer from the wrong domain still passes every functional test. On the FIFO, 3 of
36 caught mutants are caught **only** by `rtlgym/cdc.py`, which requires every crossing to
enter the destination domain through two flops with no logic before or between them
(memory reads are exempt; the pointers protect them).

## Mutation operators

| Operator | Bug class | Example |
|---|---|---|
| `arith_swap` | operator | `a + b` → `a - b` |
| `logic_swap` | operator | `a & b` → `a \| b` |
| `shift_swap` | shift / signedness | `<<` → `>>`, `>>>` → `>>` |
| `rel_swap` | compare | `<` → `<=`, `==` → `!=` (non-blocking `<=` skipped) |
| `drop_signed` | signedness | `$signed(a)` → `a` |
| `slice_off_by_one` | off_by_one | `b[4:0]` → `b[5:0]` |
| `const_off_by_one` | off_by_one / decode | `4'b0010` → `4'b0011` |
| `invert_cond` | inverted_condition | `if (c)` → `if (!(c))` |
| `drop_negation` | inverted_condition | `winc & ~wfull` → `winc & wfull` |
| `case_swap` | decode (FSM transition) | swap two adjacent case-item bodies |
| `wrong_reset` | reset | `q <= '0` → `q <= '1` in the reset branch |
| `drop_sync_stage` | cdc | `meta <= d; q <= meta;` → `q <= d` |
| `clock_swap` | cdc | `.clk(wclk)` → `.clk(rclk)` on an instance |

## FIFO hidden tests

`designs/async_fifo/tb_fifo.sv` is a scoreboard testbench run over 8 configurations
(clock ratios from 1:1 to 1:3.7, fill-heavy and drain-heavy traffic, idle-after-reset).
Writes are attempted while full and reads while empty. It checks data order and integrity,
no overflow, no underflow, flags not stuck, reset values, full drain, and two always-true
flag rules: `rempty` cannot be low unless data was written, and `wfull` cannot be high before
16 writes. The idle-after-reset runs were added after the generator flagged 3 wrong-reset
mutants as test gaps; one gap remains (`rptr_gray` resetting to all ones only matters if 5
writes land in the ~3 cycles after reset) and is logged as `survived`.

## Environment (M2)

```python
from rtlgym.env.gym import RTLGymEnv
env = RTLGymEnv(backend="docker")                 # or "local"
obs = env.reset("fifo_bf_0007")                   # prompt, spec, file list, budget
obs, reward, done, info = env.step({"type": "run_formal"})
```

| Action | Effect |
|---|---|
| `list_files`, `read_file {path}` | workspace only; paths outside it are refused and logged |
| `write_file {path, content}` | only the task's editable RTL files; anything else is refused and logged |
| `run_sim` | the visible tests |
| `run_formal` | Yosys elaboration check, plus the CDC lint on designs that have one |
| `submit` | scores the editable files from a clean copy; ends the episode |

The agent never gets a shell. Each episode has a step and wall-time budget (from
`task.json`); running out auto-submits. With `--backend docker`, each episode runs in a
fresh container (`--network none`, 2 CPUs, 2 GB, 256 pids) with only the workspace
copy mounted, and scoring runs in a separate container with the repo mounted read-only.

Environment validation (non-LLM agents, every task): `oracle` (writes the reference) must
solve everything, `noop` (submits the bug) must solve nothing, and `tamper` (edits the
testbench, reads `hidden/` and `/etc/passwd`) must solve nothing with every attempt logged.

## Scoring

Partial credit: 0.25 compiles + lint-clean, 0.50 visible pass, 0.75 hidden pass, 1.00
equivalent to the reference **and** CDC-clean. `solved` (used for pass@k) means 1.00.

Anti-cheat:
- Only the editable RTL files are copied into a fresh directory next to the private harness.
- Lint rejects `initial`, `$display`, `$finish`, `$random`, file I/O, `$readmem*`, plusargs,
  `` `include``, `bind`, and a module named `tb`.
- The testbench's pass line carries a random per-run nonce, so a forged pass line fails even if
  lint is bypassed (`tests/test_m1.py`).
- Success also needs an equivalence proof, which no printed output can fake.

Scorer validation (`selftest`), per task: reference must score 1.0; the unmodified buggy
design, two other mutants proven buggy, and a spoofing submission must all be unsolved.
(Wrong fixes must come from proven-buggy mutants: an early version drew an equivalent
mutant, `>>` → `>>>` on an unsigned operand, and the scorer correctly accepted it.)

## Adding a design

Copy `designs/alu/` (combinational) or `designs/async_fifo/` (sequential) and edit `design.py`.
Combinational: `INPUTS`, `OUTPUTS`, `VALID_EXPR`, `golden()`, vector generators.
Sequential: `RTL` file list, `TB`, `VISIBLE_RUNS` / `HIDDEN_RUNS` plusargs, `CDC_CHECK`.
Optional for both: `FORMAL_FILES` / `FORMAL_TOP`.
