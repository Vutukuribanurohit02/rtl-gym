"""Greedy predictions for the M4 split with the base model or base + LoRA adapter.

    python ml/predict.py --split test --out ml/preds/base_test.jsonl
    python ml/predict.py --split test --adapter ml/out/lora --out ml/preds/lora_test.jsonl

Resumable: ids already in --out are skipped (useful when a notebook session times out).
Score the file locally with:  python -m rtlgym.m4 score ml/preds/<file>.jsonl
"""
import argparse
import json
import time
from pathlib import Path

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="Qwen/Qwen2.5-Coder-1.5B-Instruct")
    ap.add_argument("--adapter", default=None)
    ap.add_argument("--data", default="ml/data")
    ap.add_argument("--split", default="test")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-new", type=int, default=200)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--qlora", action="store_true", help="load base weights in 4-bit")
    a = ap.parse_args()

    bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    dtype = torch.bfloat16 if bf16 else torch.float16
    tok = AutoTokenizer.from_pretrained(a.model)
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4",
                               bnb_4bit_compute_dtype=dtype) if a.qlora else None
    try:
        model = AutoModelForCausalLM.from_pretrained(a.model, quantization_config=quant, dtype=dtype,
                                                     device_map="auto")
    except TypeError:                                   # older transformers
        model = AutoModelForCausalLM.from_pretrained(a.model, quantization_config=quant, torch_dtype=dtype,
                                                     device_map="auto")
    if a.adapter:
        from peft import PeftModel
        model = PeftModel.from_pretrained(model, a.adapter)
    model.eval()

    rows = [json.loads(l) for l in open(Path(a.data) / f"{a.split}.jsonl")][:a.limit]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {json.loads(l)["id"] for l in open(out)} if out.exists() else set()
    t0 = time.time()
    with open(out, "a") as f:
        for i, ex in enumerate(rows):
            if ex["id"] in done:
                continue
            prompt = tok.apply_chat_template(ex["messages"][:-1], tokenize=False, add_generation_prompt=True)
            enc = tok(prompt, return_tensors="pt", add_special_tokens=False).to(model.device)
            with torch.inference_mode():
                gen = model.generate(**enc, max_new_tokens=a.max_new, do_sample=False,
                                     pad_token_id=tok.pad_token_id or tok.eos_token_id)
            raw = tok.decode(gen[0, enc["input_ids"].shape[1]:], skip_special_tokens=True)
            f.write(json.dumps({"id": ex["id"], "raw": raw, "prompt_tokens": int(enc["input_ids"].shape[1])}) + "\n")
            f.flush()
            print(f"{i+1}/{len(rows)} {ex['id']} ({time.time()-t0:.0f}s) {raw[:90]!r}", flush=True)


if __name__ == "__main__":
    main()
