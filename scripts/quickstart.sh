#!/bin/sh
# Generate every task category, validate every scorer, validate the env with non-LLM agents,
# run the localization experiment, and build results/summary.md.  ~1.5 h (the CPU dominates).
# Set QUICK=1 to skip the CPU design (~20 min).
set -e
sh scripts/fetch_sky130.sh
python3 -m rtlgym.generate --design alu --n 20 --multi 10 --seed 0
python3 -m rtlgym.generate --design async_fifo --n 20 --multi 10 --seed 0
[ "$QUICK" = "1" ] || python3 -m rtlgym.generate --design rv32i_cpu --n 40 --multi 20 --seed 0
python3 -m rtlgym.assertion generate
python3 -m rtlgym.spec2rtl generate
python3 -m rtlgym.timing generate
python3 -m rtlgym.selftest
python3 -m rtlgym.assertion selftest
python3 -m rtlgym.spec2rtl selftest
python3 -m rtlgym.timing selftest
for a in oracle noop tamper; do python3 -m rtlgym.run --agent $a --tasks all --workers 4; done
python3 -m rtlgym.localize dataset
python3 -m rtlgym.localize eval
python3 -m rtlgym.report
