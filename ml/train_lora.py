"""QLoRA / LoRA fine-tuning for RTL bug localization + repair (RTL-Gym M4).

    python ml/train_lora.py --data ml/data --out ml/out/lora --qlora
    python ml/train_lora.py --max-steps 2 --limit 8 --out /tmp/smoke --qlora     # smoke test

Loss is computed on the assistant answer only (the JSON with file/line/fix); the prompt
(system + failing log + numbered source) is masked out. Train/val come from
`python -m rtlgym.m4 export`, which splits by design (the test design is never seen here).
"""
import argparse
import inspect
import json
import math
import time
from pathlib import Path

import torch
from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
from transformers import (AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, Trainer,
                          TrainingArguments)


def load(path, limit=None):
    rows = [json.loads(l) for l in open(path)]
    return rows[:limit] if limit else rows


def encode(tok, ex, max_len):
    prompt = tok.apply_chat_template(ex["messages"][:-1], tokenize=False, add_generation_prompt=True)
    answer = ex["messages"][-1]["content"] + tok.eos_token
    p = tok(prompt, add_special_tokens=False)["input_ids"]
    a = tok(answer, add_special_tokens=False)["input_ids"]
    if len(p) + len(a) > max_len:
        return None
    return {"input_ids": p + a, "labels": [-100] * len(p) + a}


class Collator:
    def __init__(self, pad_id):
        self.pad_id = pad_id

    def __call__(self, batch):
        n = max(len(b["input_ids"]) for b in batch)
        ids = torch.full((len(batch), n), self.pad_id, dtype=torch.long)
        lab = torch.full((len(batch), n), -100, dtype=torch.long)
        att = torch.zeros((len(batch), n), dtype=torch.long)
        for i, b in enumerate(batch):
            k = len(b["input_ids"])
            ids[i, :k] = torch.tensor(b["input_ids"])
            lab[i, :k] = torch.tensor(b["labels"])
            att[i, :k] = 1
        return {"input_ids": ids, "labels": lab, "attention_mask": att}


def load_model(name, quant, dtype):
    """`dtype=` on newer transformers, `torch_dtype=` on older ones."""
    try:
        return AutoModelForCausalLM.from_pretrained(name, quantization_config=quant, dtype=dtype, device_map="auto")
    except TypeError:
        return AutoModelForCausalLM.from_pretrained(name, quantization_config=quant, torch_dtype=dtype,
                                                    device_map="auto")


def lib_versions():
    """Exact library versions, so a run can be reproduced (Kaggle images change without notice)."""
    from importlib.metadata import PackageNotFoundError, version
    out = {}
    for pkg in ("torch", "transformers", "peft", "accelerate", "bitsandbytes", "torchao"):
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:
            out[pkg] = None
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-Coder-1.5B-Instruct")
    ap.add_argument("--data", default="ml/data")
    ap.add_argument("--out", default="ml/out/lora")
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--max-len", type=int, default=4096)
    ap.add_argument("--r", type=int, default=16)
    ap.add_argument("--alpha", type=int, default=32)
    ap.add_argument("--bs", type=int, default=1)
    ap.add_argument("--grad-accum", type=int, default=8)
    ap.add_argument("--max-steps", type=int, default=-1)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--qlora", action="store_true", help="4-bit base weights (fits a 16 GB T4)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--train-split", default="train",
                    help="comma list of ml/data/<name>.jsonl files, e.g. train_pruned,train_distill")
    ap.add_argument("--val-split", default="val")
    a = ap.parse_args()

    bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if bf16 else torch.float16
    tok = AutoTokenizer.from_pretrained(a.model)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    def prep(splits):
        rows = [r for sp in splits.split(",") if sp for r in load(Path(a.data) / f"{sp}.jsonl")]
        rows = rows[:a.limit] if a.limit else rows
        enc = [e for e in (encode(tok, r, a.max_len) for r in rows) if e]
        print(f"{splits}: {len(enc)}/{len(rows)} examples fit in {a.max_len} tokens")
        return enc

    train, val = prep(a.train_split), prep(a.val_split)
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                               bnb_4bit_compute_dtype=dtype) if a.qlora else None
    model = load_model(a.model, quant, dtype)
    if a.qlora:
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    else:
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
    model = get_peft_model(model, LoraConfig(
        r=a.r, lora_alpha=a.alpha, lora_dropout=0.05, bias="none", task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    model.print_trainable_parameters()

    steps = a.max_steps if a.max_steps > 0 else \
        math.ceil(len(train) / (a.bs * a.grad_accum)) * math.ceil(a.epochs)
    kw = dict(output_dir=a.out, per_device_train_batch_size=a.bs, per_device_eval_batch_size=1,
              gradient_accumulation_steps=a.grad_accum, num_train_epochs=a.epochs, max_steps=a.max_steps,
              learning_rate=a.lr, lr_scheduler_type="cosine", warmup_steps=max(1, int(0.05 * steps)),
              logging_steps=5, save_strategy="no", bf16=bf16, fp16=not bf16, report_to="none", seed=a.seed,
              gradient_checkpointing=True, remove_unused_columns=False,
              optim="paged_adamw_8bit" if a.qlora else "adamw_torch")
    # TrainingArguments names change across transformers versions: keep only what this one accepts
    accepted = inspect.signature(TrainingArguments.__init__).parameters
    for name in ("eval_strategy", "evaluation_strategy"):
        if name in accepted:
            kw[name] = "epoch" if val else "no"
            break
    dropped = sorted(k for k in kw if k not in accepted)
    if dropped:
        print(f"note: this transformers version does not accept {dropped}; skipping them")
    args = TrainingArguments(**{k: v for k, v in kw.items() if k in accepted})
    trainer = Trainer(model=model, args=args, train_dataset=train, eval_dataset=val or None,
                      data_collator=Collator(tok.pad_token_id))
    t0 = time.time()
    trainer.train()
    Path(a.out).mkdir(parents=True, exist_ok=True)
    model.save_pretrained(a.out)
    tok.save_pretrained(a.out)
    meta = {"base_model": a.model, "train_examples": len(train), "val_examples": len(val),
            "train_seconds": round(time.time() - t0), "args": vars(a),
            "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
            "versions": lib_versions(),
            "log_history": trainer.state.log_history}
    (Path(a.out) / "train_meta.json").write_text(json.dumps(meta, indent=2))
    print(f"saved adapter to {a.out} ({meta['train_seconds']} s)")


if __name__ == "__main__":
    main()
