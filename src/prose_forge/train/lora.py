"""QLoRA fine-tune on data/sft_train.jsonl; loss only on the author's continuation.

Saves the adapter to adapters/<run>/, then runs evaluate() with it and logs
train/eval loss alongside the voice scores in data/results.csv.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from .model import load, render

DEFAULTS = {
    "max_len": 3584, "r": 16, "alpha": 32, "dropout": 0.05, "lr": 2e-4, "epochs": 2,
    "grad_accum": 16, "warmup_ratio": 0.05, "save_steps": 5, "seed": 0,
    "targets": ["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
}


def target_regex(targets: list[str]) -> str:
    """LoRA on language layers only: multimodal bases (Gemma 4) reuse q_proj etc. in encoders."""
    return rf"^(?!.*(vision|audio)).*\.({'|'.join(targets)})$"


def encode(tok, messages: list[dict], max_len: int) -> dict:
    """input_ids with labels masked (-100) over the prompt; truncates the prompt's left side."""
    prompt = tok(render(tok, messages, True), add_special_tokens=False)["input_ids"]
    full = tok(render(tok, messages, False), add_special_tokens=False)["input_ids"]
    assert full[: len(prompt)] == prompt, "chat template must extend the generation prompt"
    target = full[len(prompt) :]
    if len(full) > max_len:
        keep = max(0, max_len - len(target))
        prompt = prompt[len(prompt) - keep :]
    ids = (prompt + target)[:max_len]
    return {"input_ids": ids, "labels": ([-100] * len(prompt) + target)[:max_len]}


def collate(tok):
    import torch

    def fn(batch: list[dict]) -> dict:
        n = max(len(b["input_ids"]) for b in batch)
        pad = tok.pad_token_id
        ids = torch.tensor([b["input_ids"] + [pad] * (n - len(b["input_ids"])) for b in batch])
        labels = torch.tensor([b["labels"] + [-100] * (n - len(b["labels"])) for b in batch])
        mask = torch.tensor([[1] * len(b["input_ids"]) + [0] * (n - len(b["input_ids"]))
                             for b in batch])
        return {"input_ids": ids, "labels": labels, "attention_mask": mask}

    return fn


def fit(run: dict) -> dict:
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import Trainer, TrainingArguments
    from transformers.trainer_utils import get_last_checkpoint

    from .evaluate import evaluate

    cfg = {**DEFAULTS, **run["train"]}
    out = Path("adapters") / run["name"]
    model, tok = load(run["base_model"])
    tok.padding_side = "right"
    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    model = get_peft_model(model, LoraConfig(
        r=cfg["r"], lora_alpha=cfg["alpha"], lora_dropout=cfg["dropout"],
        target_modules=target_regex(cfg["targets"]), task_type="CAUSAL_LM"))

    def data(split: str) -> list[dict]:
        rows = Path(f"data/sft_{split}.jsonl").open(encoding="utf-8")
        return [encode(tok, json.loads(line)["messages"], cfg["max_len"]) for line in rows]

    train = data("train")
    steps = math.ceil(len(train) / cfg["grad_accum"] * cfg["epochs"])
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=str(out / "checkpoints"), per_device_train_batch_size=1,
            per_device_eval_batch_size=1, gradient_accumulation_steps=cfg["grad_accum"],
            num_train_epochs=cfg["epochs"], learning_rate=cfg["lr"],
            lr_scheduler_type="cosine", warmup_steps=int(cfg["warmup_ratio"] * steps), bf16=True,
            optim="paged_adamw_8bit", gradient_checkpointing=True,
            gradient_checkpointing_kwargs={"use_reentrant": False},
            eval_strategy="epoch", save_strategy="steps", save_steps=cfg["save_steps"],
            save_total_limit=2, logging_steps=5, report_to=[],
            seed=cfg["seed"], remove_unused_columns=False),
        train_dataset=train, eval_dataset=data("val"), data_collator=collate(tok),
    )
    # Interrupt any time; rerunning the same command resumes from the last checkpoint.
    ckpts = out / "checkpoints"
    last = get_last_checkpoint(str(ckpts)) if ckpts.is_dir() else None
    train_loss = trainer.train(resume_from_checkpoint=last).training_loss
    eval_loss = trainer.evaluate()["eval_loss"]
    model.save_pretrained(out)
    tok.save_pretrained(out)
    run = {**run, "adapter": str(out)}
    losses = {"train_loss": round(train_loss, 4), "eval_loss": round(eval_loss, 4)}
    return {**evaluate(run, model, tok, extra=losses), **losses}
