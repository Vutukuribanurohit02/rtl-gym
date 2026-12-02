# Fine-tuning a 1.5B model to repair RTL bugs, verified by simulation

**RTL-Gym, Milestone 4.** Banu Rohit Vutukuri · December 2026

## Summary

A small open code model (Qwen2.5-Coder-1.5B-Instruct) was fine-tuned with QLoRA on 269 verified
single-line RTL bug fixes drawn from 9 designs, then asked to locate and repair bugs in two designs it
had never seen. A repair counts only if the predicted line replacement, applied to the buggy design,
passes the design's **hidden simulation tests**.

| Model | Unseen design | Bugs | Right file | Right line | **Repaired** |
|---|---|---|---|---|---|
| Base | uart_tx (validation) | 34 | 88% | 0% | **0%** |
| **QLoRA** | uart_tx (validation) | 34 | 100% | 76.5% | **76.5%** |
| Base | rv32i_cpu (test) | 100 | 26% | 0% | **0%** |
| **QLoRA** | rv32i_cpu (test) | 100 | 19% | 9% | **5%** |

Fine-tuning turns a model that cannot produce a usable fix into one that repairs three quarters of
bugs in a new design of similar size. It does **not** transfer to a 7-file CPU whose prompts are
about 4× longer than anything in training. There, the model falls back to one repeated guess.

All numbers come from `results/m4_*.csv` and are reproduced by the commands at the end.

## 1. Task

Each example shows the model the full RTL of a design (line-numbered), plus the log of a failing
test. The model must answer with one JSON object:

```json
{"file": "rtl/uart_tx.sv", "line": 47, "fix": "if (tick_count == 4'd15) begin"}
```

Four metrics are reported, each stricter than the last:

| Metric | Meaning |
|---|---|
| parsed | The answer is valid JSON with the three fields |
| file@1 / line@1 | The predicted file / line is the one the bug was injected into |
| exact fix | The predicted line matches the original line (whitespace-normalized) |
| **repaired** | The predicted line is substituted, the design compiles, and **visible + hidden tests pass** |

`repaired` is the headline metric: it accepts any functionally correct fix, not only the original text.

**Scorer checks** (on all 274 test examples): substituting the gold line scores 100% repaired;
"echoing" the buggy line back scores 100% line@1 and **0% repaired**. The scorer rewards fixing the
bug, not finding the line.

## 2. Data

Bugs come from RTL-Gym's mutation engine (13 operators: off-by-one constants, flipped conditions,
swapped operators, wrong resets, dropped synchronizer stages, …). A mutant is kept only if the
design's tests catch it and it is not formally equivalent to the original. Mutants whose fix spans
more than one line, or that have no failing-test log, are skipped (alu 9, rv32i_cpu 41, uart_apb 5).

The split is **by design**, so no design appears in more than one split:

| Split | Designs | Examples | Prompt length (chars, mean / max) |
|---|---|---|---|
| train | alu, async_fifo, baud_gen, crc8, rr_arbiter, sync_fifo, uart_apb, uart_rx, updown_counter | 269 | 5,346 / 10,213 |
| val | uart_tx | 34 | 3,884 / 3,923 |
| test | rv32i_cpu (7 RTL files) | 274 | 23,422 / 23,598 |

The CPU test set is dominated by one bug type: 195 of 274 (71%) are off-by-one constants. The
evaluated subset (the first 100, limited by T4 time at ~27 s/example) has the same mix (69%).

## 3. Training

| Setting | Value |
|---|---|
| Base model | Qwen/Qwen2.5-Coder-1.5B-Instruct |
| Method | QLoRA (4-bit NF4 base), LoRA r=16, α=32, all attention + MLP projections |
| Trainable parameters | 18.5M of 1.56B (1.18%) |
| Loss | Answer tokens only (prompt masked) |
| Schedule | 3 epochs, lr 2e-4, batch 1 × grad-accum 8 (102 steps), max length 4,096 tokens |
| Hardware / time | 1× Tesla T4 (Kaggle), 2 h 37 min |
| Decoding | Greedy, 200 new tokens |

Loss on the held-out validation design, measured after each epoch:

| Epoch | Train loss (last log) | Val loss (uart_tx) |
|---|---|---|
| 1 | 0.139 | 0.130 |
| 2 | 0.071 | **0.049** |
| 3 | 0.027 | 0.063 |

Validation loss is lowest after epoch 2 and rises in epoch 3 while training loss keeps falling: mild
overfitting. The reported results use the epoch-3 adapter. Stopping at epoch 2 is a cheap follow-up.

## 4. Results

### 4.1 Validation: a new, similar-sized design

The base model never produced a usable fix. It wrapped answers in markdown and wrote instructions
("Change the `if (tick_count…` condition") instead of code, so nothing could be substituted. The
fine-tuned model produced valid JSON for all 34 bugs, picked 20 distinct lines across 22 distinct
buggy lines, and repaired 26.

| Bug type (uart_tx) | Repaired |
|---|---|
| flipped condition (`invert_cond`) | 9 / 9 |
| swapped arithmetic operator | 4 / 4 |
| swapped comparison (`rel_swap`) | 4 / 5 |
| off-by-one constant | 9 / 15 |
| wrong reset value | 0 / 1 |
| **Total** | **26 / 34 (76.5%)** |

Every repair the model found at the right line also passed the hidden tests (line@1 = repaired =
76.5%). The misses are wrong lines, mostly off-by-one constants, where several plausible constants
exist in the file.

### 4.2 Test: the RV32I CPU

| Where the bug really was | Bugs | Repaired |
|---|---|---|
| rtl/rv32i_alu.sv | 14 | 4 |
| rtl/rv32i_cpu.sv | 26 | 1 |
| rtl/control.sv | 38 | 0 |
| rtl/decoder.sv | 19 | 0 |
| rtl/regfile.sv | 3 | 0 |
| **Total** | **100** | **5** |

**Mode collapse.** The fine-tuned model answered `rtl/rv32i_alu.sv`, line 39 for **73 of 100** bugs.
That line holds the ALU opcode constants. The base model collapsed too, onto five lines of
`rv32i_cpu.sv` (113, 117, 213, 215, 241) for every answer.

**Why.** Three causes, in order of how strongly the data supports them:
1. **Length shift.** CPU prompts average 23.4K characters, against 5.3K in training (max 10.2K). The
   model never learned to search a context that long.
2. **Prior from training.** Training includes an ALU design (39 examples). When unsure, the model
   falls back to "the bug is in the ALU constants". This is also where 4 of its 5 repairs came from:
   it repaired 4 of 14 (29%) bugs that really were in the ALU, against 1 of 86 elsewhere.
3. **No CPU-like control logic in training.** `control.sv` and `decoder.sv` (57 of the 100 bugs) are
   large case statements of opcode encodings. Nothing similar appears in the training designs.

For context, Claude Haiku 5.5 on RTL-Gym's localization task (a related but different setup: rank
the buggy line, 20 sampled CPU bugs) put the right line first in 90% of cases. The gap is model size
and context handling, not the task being impossible.

## 5. Limitations

- **Small evaluation sets**: 34 validation bugs and 100 of 274 test bugs. The validation result
  (26/34) has a wide 95% confidence interval, about ±14 points (62–91%).
- **Single-line bugs only**: multi-line fixes were excluded from the data.
- **One seed, one run**: no variance across training runs was measured.
- **Epoch choice**: the epoch-3 adapter was evaluated, although validation loss was lower at epoch 2.

## 6. Next steps

Items 1–3 are implemented (`rtlgym/prune.py`, `rtlgym/distill.py`, best-of-N in `ml/predict.py` and
`rtlgym.m4 score`) and run in `ml/kaggle_m4b.ipynb`. Measured so far, without a GPU: at 80 lines ±2
of context, pruned CPU prompts average 9.4K characters (from 23.4K) and keep the buggy line for 76.3%
of the 274 CPU bugs (84 of the first 100), which bounds what the pruned run can repair.

1. **Shrink the CPU prompt with the localizer**: send only the top-k suspicious regions (RTL-Gym's
   bug-localization ranker or a larger model) instead of all 7 files. This targets cause 1 directly.
2. **Verifier-filtered distillation**: sample several fixes per training bug from a larger model, keep
   only those RTL-Gym proves correct, and train on them. That gives more, and more varied, data.
3. **Best-of-N with the verifier**: sample N fixes and accept the first that passes the hidden tests.
4. **Train on long, multi-file designs**, including control/decoder-style logic.

## Reproduce

GPU side (Kaggle, ~4.5 h on a T4): run `ml/kaggle_m4.ipynb` top to bottom and download
`m4_results.zip`. Scoring (local, Docker):

```bash
python3 -m rtlgym.m4 export                       # rebuild ml/data (inside the rtlgym container)
unzip -o -j m4_results.zip "m4/*" -d ml/preds/
for f in base_val lora_val;  do python3 -m rtlgym.m4 score ml/preds/$f.jsonl --split val;  done
for f in base_test lora_test; do python3 -m rtlgym.m4 score ml/preds/$f.jsonl --split test; done
python3 -m rtlgym.report                          # M4 table in results/summary.md
```

The predictions used for this write-up are committed in `ml/preds/`, so the scoring step can be
rerun without a GPU.
