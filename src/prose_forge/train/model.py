"""Run config, 4-bit model loading, and prompt rendering shared by fit and eval."""

from __future__ import annotations

from pathlib import Path

import yaml

RESULTS_PATH = Path("data/results.csv")


def load_run(path: str | Path) -> dict:
    """One YAML per run. Keys: name, base_model, adapter (optional), train, eval."""
    run = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    run.setdefault("adapter", None)
    run.setdefault("train", {})
    run.setdefault("eval", {})
    return run


def render(tok, messages: list[dict], generation: bool) -> str:
    """Chat template when the tokenizer has one, else a plain fallback (base models)."""
    if generation:
        messages = [m for m in messages if m["role"] != "assistant"]
    if tok.chat_template:
        kw = {"enable_thinking": False}  # ignored by templates that don't know it
        return tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=generation, **kw
        )
    text = "\n\n".join(m["content"] for m in messages)
    return text + ("\n\n" if generation else tok.eos_token)


def load(base_model: str, adapter: str | None = None, train: bool = False):
    """Base model in 4-bit NF4 (QLoRA), optionally with a saved adapter on top."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    tok = AutoTokenizer.from_pretrained(base_model)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    model = AutoModelForCausalLM.from_pretrained(
        base_model,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
            bnb_4bit_use_double_quant=True,
        ),
        dtype=torch.bfloat16,
        device_map={"": 0},
        attn_implementation="sdpa",
    )
    if adapter:
        from peft import PeftModel

        model = PeftModel.from_pretrained(model, adapter, is_trainable=train)
    # Loading leaves ~0.4 GB reserved but unused. On a nearly full card Windows pages GPU
    # memory out instead of failing, and generation slows tenfold.
    torch.cuda.empty_cache()
    return model, tok
