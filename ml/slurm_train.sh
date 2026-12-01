#!/bin/bash
# RTL-Gym M4 on a Slurm GPU cluster. Edit the partition/module lines for your site.
#SBATCH --job-name=rtlgym-m4
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=04:00:00
#SBATCH --output=ml/slurm-%j.out
set -e
cd "$SLURM_SUBMIT_DIR"
# module load cuda python   # site-specific
pip install --user -q -r ml/requirements.txt
python -m rtlgym.m4 export
python ml/predict.py --split test --out ml/preds/base_test.jsonl
python ml/train_lora.py --out ml/out/lora          # full-precision LoRA on a big GPU; add --qlora on <24 GB
python ml/predict.py --split test --adapter ml/out/lora --out ml/preds/lora_test.jsonl
