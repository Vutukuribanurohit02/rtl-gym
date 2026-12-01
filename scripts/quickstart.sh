#!/bin/sh
# Generate tasks, validate the scorer, validate the env with non-LLM agents, build the report.
set -e
python3 -m rtlgym.generate --design alu --n 20 --seed 0
python3 -m rtlgym.generate --design async_fifo --n 20 --seed 0
python3 -m rtlgym.selftest
for a in oracle noop tamper; do python3 -m rtlgym.run --agent $a --tasks all --workers 4; done
python3 -m rtlgym.report
