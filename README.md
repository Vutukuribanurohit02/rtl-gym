# RTL-Gym

An environment that generates hardware-engineering tasks with verified ground truth,
runs AI agents on them, and scores them so they can't cheat.

**Status: M1–M4 complete.** 128 tasks in five categories from three real designs (ALU, async FIFO,
single-cycle RV32I CPU) and four spec blocks; a Gym-style environment with a Docker sandbox;
Claude baselines; a bug-localization model; and a fine-tuned 1.5B repair model.
Every number below is generated from the CSVs in [`results/`](results/) ([`results/summary.md`](results/summary.md)).

## Results at a glance

| What was measured | Result |
|---|---|
| Scorer validation (reference must pass; buggy, wrong-fix, partial-fix and spoofed submissions must fail) | **679 / 679** checks correct |
| Environment validation: oracle / no-op / tamper agents (73 tasks) | 73 / 0 / 0 solved; all 219 tamper attempts blocked and logged |
| Claude Sonnet 5.5, all 128 tasks (pass@1) | **0.99** (127 / 128) |
| Claude Haiku 5.5, all 128 tasks (pass@1) | **0.98** (126 / 128) |
| Bug localization, top-1 line on the unseen CPU: random / learned ranker / Haiku | 0.003 / 0.023 / 0.90 |
| **M4:** QLoRA Qwen2.5-Coder-1.5B, verified repair on an unseen UART design | **0% → 76.5%** (base → fine-tuned, 34 bugs) |
| **M4:** same model on the unseen 7-file RV32I CPU | 0% → 5% (100 bugs; prompts ~4× longer than training) |

M4 write-up, including why the CPU result is low: [`docs/m4_writeup.md`](docs/m4_writeup.md).

## How it works

```mermaid
flowchart LR
    A["Reference RTL<br/>+ SPEC.md"] --> B["Mutation engine<br/>13 operators"]
    B --> C{"Simulate<br/>(Icarus)"}
    C --> D{"Prove<br/>(Yosys / ABC)"}
    D --> E{"CDC lint"}
    E -->|"caught, not equivalent"| F["Task<br/>public workspace"]
    E -->|"equivalent / survived"| X["Logged,<br/>not a task"]
    F --> G["Agent<br/>(Claude, LoRA model, ...)"]
    G -->|"gym actions only:<br/>read, write, run_sim, run_formal"| H["Sandbox<br/>(Docker, no network)"]
    H -->|submit| I["Scorer: clean copy, lint,<br/>visible + hidden tests,<br/>equivalence, CDC"]
    I --> J["results/*.csv<br/>→ summary.md"]
```

Hidden tests and the reference never enter the agent's sandbox. A run counts only if the
testbench prints a pass line carrying a per-run random nonce, and a task is solved only with a
formal equivalence proof, which no printed output can fake.

## Tools

| Tool | What it does | Command |
|---|---|---|
| **Dashboard** | One self-contained HTML page: results, charts, and a **replay of every agent episode** (each action, what the agent saw, the score ladder). The default page leaves out fixes and diffs so it can't leak the benchmark's answers; `--full` adds them for local use. | `python3 -m rtlgym.dashboard` → `results/dashboard/index.html` |
| **Bring your own design** | Point it at any RTL folder: finds top, ports, clock and reset (with polarity), writes the design config, and self-checks the reference. Then `generate` builds verified tasks from it. Demo on two new designs: [`examples/byod/`](examples/byod/). | `python3 -m rtlgym.init --name my_block --rtl path/to/rtl` |
| **CI triage bot** | On a pull request that touches RTL: re-runs the hidden suite with the base branch as golden reference, proves equivalence, checks CDC, and when something broke, searches for a fix that **passes every test and is proven equivalent**, then comments it on the PR. Four simulated PRs: [`examples/triage/`](examples/triage/). | `.github/workflows/triage.yml`, or `python3 -m rtlgym.triage --base origin/main` |

| Category | What the agent does | Scored by |
|---|---|---|
| `bugfix` T1 | fix one bug; visible tests expose it | hidden tests + equivalence (+ CDC lint) |
| `bugfix` T2 | fix one bug; visible tests pass | same |
| `bugfix` T3 | fix 2-3 bugs, count not disclosed, CDC hint withheld | same |
| `assertion` | write SVA for a black-box module from its spec | mutation score on held-out mutants |
| `spec2rtl` | implement a block from SPEC.md | hidden traces + PDR/BMC equivalence |
| `timing` | cut the ALU critical path (sky130 HD) | equivalence + ABC static timing vs target |

Source designs (from [fpga-portfolio](https://github.com/Vutukuribanurohit02/fpga-portfolio)):
- `alu` — RV32I ALU (project3; same RTL as Tiny Tapeout `ttsky26c-rv32i-alu`), with its 11 SVA properties
- `async_fifo` — dual-clock Gray-code FIFO, Cummings SNUG 2002 (project2), 5 RTL files
- `rv32i_cpu` — single-cycle RV32I CPU (project4), 7 RTL files; hidden tests run the compiled
  bubble-sort program plus random RV32I programs (`designs/rv32i_cpu/progs.py`), comparing
  x1..x31, PC and data memory against the reference. The random programs were cross-checked
  against the project's spec-derived Python model (`dii/model.py`): 30/30 agree.
- spec blocks `updown_counter`, `rr_arbiter`, `crc8`, and `sync_fifo` (UART project)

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
python3 -m rtlgym.report
```
`RTLGYM_MODEL` selects the model (default `claude-sonnet-5-5`).

All commands below run inside Ubuntu/WSL or the Docker image (`docker compose run --rm rtlgym <command>`),
not in Windows PowerShell. On Ubuntu the interpreter is `python3`.

Without Docker:

```bash
sudo apt-get install -y iverilog yosys      # Icarus 12, Yosys >= 0.33
pip install -e . pytest
sh scripts/fetch_sky130.sh                                      # sky130 HD liberty (timing task)
python3 -m rtlgym.generate --design alu --n 20 --multi 10 --seed 0          # ~1 min
python3 -m rtlgym.generate --design async_fifo --n 20 --multi 10 --seed 0   # ~10 min
python3 -m rtlgym.generate --design rv32i_cpu --n 40 --multi 20 --seed 0    # ~1 h
python3 -m rtlgym.assertion generate && python -m rtlgym.spec2rtl generate && python -m rtlgym.timing generate
python3 -m rtlgym.selftest           # bug-fix scorer on every bug-fix task
python3 -m rtlgym.assertion selftest && python -m rtlgym.spec2rtl selftest && python -m rtlgym.timing selftest
python3 -m rtlgym.localize dataset && python -m rtlgym.localize eval
python3 -m rtlgym.report                                         # results/summary.md from the CSVs
python3 -m rtlgym.run --agent oracle --tasks all                 # env check: must solve 40/40
python3 -m rtlgym.score --task fifo_bf_0001 --submission tasks/fifo_bf_0001/workspace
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

## Harder tiers

`generate.py` labels each single-fault task T1 (visible tests fail) or T2 (visible tests pass;
only hidden tests or static checks catch it) and selects all T2 tasks first. `--multi N` adds T3
tasks: 2-3 proven-buggy faults at distinct, non-overlapping sites, re-verified as a combination;
the prompt says "one or more bugs" and `run_formal` withholds the CDC lint. The self-test adds a
`partial_fix` case (only one fault fixed) that must not count as solved.

## Assertion tasks (`rtlgym/assertion.py`)

The agent writes immediate SVA for a **black-box** module (spec + port list only, so the RTL
cannot be copied into the properties). Properties must hold on the real module (Yosys
`sat -prove-asserts`); the score is the fraction of held-out proven-buggy mutants they catch
(solved at >= 0.9). Lint rejects `assume`/`restrict` (vacuity), module instances, hierarchical
references and system tasks. Targets: ALU, CPU decoder, CPU control unit. Oracles in
`designs/oracle_props/` (the ALU oracle is project3's own 11 properties).

## Spec-to-RTL tasks (`rtlgym/spec2rtl.py`)

The agent implements a block from SPEC.md starting from a port-only stub. Hidden tests compare
every output on every cycle against the reference under seeded random stimulus with mid-run
resets (generated testbench, `make_trace_tb`); outputs may be don't-care where the spec says so
(e.g. a FIFO's `dout` while empty). Equivalence: an AIG miter checked with ABC PDR (unbounded
proof) and, if PDR is inconclusive, BMC to a fixed depth; the result says which.

## Timing task (`rtlgym/timing.py`)

Start: the ALU with an explicit ripple-carry adder and separate comparators. Goal: critical
path <= 95% of what Yosys achieves on the behavioral `a + b` ALU (Yosys already builds a
lookahead adder there, so pasting `+` back in does not pass). Flow: Yosys synth -> ABC map with
buffering and sizing on sky130 HD tt_025C_1v80 -> ABC static timing (pre-layout estimate).
Oracle: Kogge-Stone prefix adder shared by ADD/SUB/SLT/SLTU (`designs/oracle_timing/alu.sv`).

## Bug localization (`rtlgym/localize.py`)

Predict the faulty (file, line) from a failing log and the buggy RTL. Dataset: every caught
mutant of the three designs (sim mismatch lines, or CDC-lint messages). Leave-one-design-out:
train on two designs, test on the third. Compared: a log/line identifier-overlap heuristic, a
logistic-regression line ranker, and an LLM prompt (`localize llm --model ...`, needs an API key).

## M4: fine-tuning for localization + repair (`rtlgym/m4.py`, `ml/`)

Task: from a failing log and the buggy design's numbered source, output
`{"file", "line", "fix"}`. Data: every caught single-line mutant of 11 designs, **split by design**:
train = ALU, async FIFO, 4 spec blocks, UART baud/RX/APB (269 examples); val = UART TX (34);
test = the RV32I CPU (274), never seen in training. The UART modules and spec blocks are mutated
for data only (`generate --no-tasks`), so they add no benchmark tasks.

Metrics: parsed, file@1, line@1, exact fix, and **repaired**: the predicted replacement is applied
and the design is re-run against its hidden tests, so valid alternative fixes count and pointing
at the right line with a wrong fix does not. Scorer checks: gold answers score 1.0; echoing the
buggy line scores 1.0 on line@1 but 0.0 on repaired.

```bash
python3 -m rtlgym.m4 export                                    # ml/data/{train,val,test}.jsonl
# GPU (Kaggle notebook ml/kaggle_m4.ipynb, Colab, or Slurm: ml/slurm_train.sh):
python ml/predict.py --split test --out ml/preds/base_test.jsonl
python ml/train_lora.py --qlora --out ml/out/lora                # Qwen2.5-Coder-1.5B-Instruct, QLoRA r=16
python ml/predict.py --split test --adapter ml/out/lora --out ml/preds/lora_test.jsonl
# scoring (needs Icarus; use the Docker image):
python3 -m rtlgym.m4 score ml/preds/lora_test.jsonl
python3 -m rtlgym.m4 predict-api --model claude-haiku-5-5 --split test   # API baseline, same prompt
```

Results (QLoRA r=16, 3 epochs, 1× T4, 2 h 37 min; test = first 100 of 274 CPU bugs):

| Model | Design | n | parsed | file@1 | line@1 | exact fix | repaired |
|---|---|---|---|---|---|---|---|
| base | uart_tx (val) | 34 | 0.88 | 0.88 | 0.00 | 0.00 | **0.00** |
| QLoRA | uart_tx (val) | 34 | 1.00 | 1.00 | 0.77 | 0.77 | **0.77** |
| base | rv32i_cpu (test) | 100 | 1.00 | 0.26 | 0.00 | 0.00 | **0.00** |
| QLoRA | rv32i_cpu (test) | 100 | 0.98 | 0.19 | 0.09 | 0.05 | **0.05** |

On the CPU the fine-tuned model answers the same ALU line for 73 of 100 bugs. Analysis and next
steps: [`docs/m4_writeup.md`](docs/m4_writeup.md). The predictions are committed in `ml/preds/`, so
scoring reproduces without a GPU (run `m4 export` first; `ml/data/` is not committed).

### M4b: follow-up experiments (code ready; GPU run in `ml/kaggle_m4b.ipynb`)

| # | Idea | Status |
|---|---|---|
| 6 | **Localizer-pruned prompts** (`rtlgym/prune.py`): the line ranker keeps the 80 most suspicious lines ±2 of context. On the CPU test set the prompt shrinks from 23.4K to 9.4K characters and still contains the buggy line for 76.3% of bugs (84 of the 100 evaluated). Full recall/size trade-off in `results/summary.md`. | recall measured; repair run pending |
| 7 | **Verifier-filtered distillation** (`rtlgym/distill.py`): a larger model proposes k fixes per *training* bug; only fixes that pass the hidden tests become training data. Val/test designs are never sent to the teacher. | code ready; needs an API key to run |
| 8 | **Best-of-N with the verifier**: `predict.py --n 5` (greedy + 4 samples); `m4 score` reports `repaired@1..N`, where the hidden tests pick the passing sample. | code ready; GPU run pending |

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

`results/runs/v1/` holds the M2 runs on the first 40-task set (single-fault ALU + FIFO only;
Claude Sonnet solved 40/40). Task IDs were reassigned when the tiers were added, so those runs
are kept separate from runs on the current task set.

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
