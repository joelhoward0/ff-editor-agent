"""Generate continuations for held-out examples and score them with voice.py.

Profile: built from the train-split chapters (never the eval split). Reference
row: the author's real continuations for the same prompts, scored the same way,
so model numbers have a ceiling to compare against. Generations are kept in
data/gen/<run>.jsonl for judge.py / evalx.py.
"""

from __future__ import annotations

import csv
import json
import statistics
import time
from pathlib import Path

from .. import stats, voice
from ..config import load_config
from .inventory import SPLIT_PATH
from .model import RESULTS_PATH, load, render

GEN_DIR = Path("data/gen")
FIELDS = ["time", "run", "kind", "base_model", "adapter", "split", "n", "words_mean",
          "delta_mean", "claude_score_mean", "train_loss", "eval_loss", "seconds"]


def voice_profile() -> dict:
    corpus = Path(load_config().paths.corpus)
    ids = json.loads(SPLIT_PATH.read_text())["train"]
    return voice.build_profile([(corpus / f"{c}.md").read_text(encoding="utf-8") for c in ids])


def eval_examples(split: str, limit: int) -> list[dict]:
    rows = [json.loads(line) for line in Path(f"data/sft_{split}.jsonl").open(encoding="utf-8")]
    step = max(1, len(rows) // limit) if limit else 1
    return rows[::step][:limit] if limit else rows  # spread over the split, deterministic


def score(texts: list[str], profile: dict) -> dict:
    cs = [s for t in texts if (s := voice.claude_score(t, profile)) is not None]
    return {
        "n": len(texts),
        "words_mean": round(statistics.mean(stats.word_count(t) for t in texts)),
        "delta_mean": round(statistics.mean(voice.delta(t, profile) for t in texts), 4),
        "claude_score_mean": round(statistics.mean(cs), 4) if cs else "",
    }


def append_result(row: dict) -> None:
    new = not RESULTS_PATH.exists()
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS_PATH.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow({"time": time.strftime("%Y-%m-%d %H:%M"), **row})


def generate(model, tok, prompts: list[str], cfg: dict) -> list[str]:
    import torch

    tok.padding_side = "left"
    out: list[str] = []
    bs = cfg.get("batch_size", 4)
    for i in range(0, len(prompts), bs):
        enc = tok(prompts[i : i + bs], return_tensors="pt", padding=True,
                  add_special_tokens=False).to(model.device)
        with torch.no_grad():
            gen = model.generate(
                **enc,
                max_new_tokens=cfg.get("max_new_tokens", 1024),
                min_new_tokens=cfg.get("min_new_tokens", 0),
                do_sample=True,
                temperature=cfg.get("temperature", 0.8),
                top_p=cfg.get("top_p", 0.95),
                repetition_penalty=cfg.get("repetition_penalty", 1.05),
                pad_token_id=tok.pad_token_id,
                cache_implementation="static",  # allocated once, so memory can't creep up
            )
        out += tok.batch_decode(gen[:, enc["input_ids"].shape[1] :], skip_special_tokens=True)
        if len(prompts) > bs:
            print(f"  generated {len(out)}/{len(prompts)}", flush=True)
    return [t.strip() for t in out]


def evaluate(run: dict, model=None, tok=None, extra: dict | None = None) -> dict:
    cfg = run["eval"]
    split = cfg.get("split", "val")
    examples = eval_examples(split, cfg.get("limit", 24))
    profile = voice_profile()
    t0 = time.time()
    if model is None:
        model, tok = load(run["base_model"], run["adapter"])
    model.eval()
    if getattr(model, "is_gradient_checkpointing", False):
        model.gradient_checkpointing_disable()
    model.config.use_cache = True
    texts = generate(model, tok, [render(tok, e["messages"], True) for e in examples], cfg)
    GEN_DIR.mkdir(parents=True, exist_ok=True)
    with (GEN_DIR / f"{run['name']}.jsonl").open("w", encoding="utf-8") as f:
        for e, t in zip(examples, texts, strict=True):
            f.write(json.dumps({"prompt": e["messages"][1]["content"], "reference":
                                e["messages"][2]["content"], "generated": t},
                               ensure_ascii=False) + "\n")
    base = {"run": run["name"], "base_model": run["base_model"], "adapter": run["adapter"] or "",
            "split": split, **(extra or {})}
    result = {**base, "kind": "model", **score(texts, profile), "seconds": round(time.time() - t0)}
    ref = {**base, "kind": "reference", **score([e["messages"][2]["content"] for e in examples],
                                                 profile)}
    append_result(ref)
    append_result(result)
    return {"model": result, "reference": ref}
