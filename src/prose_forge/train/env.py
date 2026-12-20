"""GPU environment report and a generation smoke test."""

from __future__ import annotations

import platform
import time
from typing import Any

SMOKE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"  # open weights, ~3 GB in bf16


def report() -> dict[str, Any]:
    """Torch, CUDA and GPU facts; ``cuda`` False means training can't run here."""
    import torch

    info: dict[str, Any] = {
        "python": platform.python_version(),
        "torch": torch.__version__,
        "cuda": torch.cuda.is_available(),
        "cuda_version": torch.version.cuda,
    }
    if info["cuda"]:
        props = torch.cuda.get_device_properties(0)
        info["gpu"] = props.name
        info["vram_gb"] = round(props.total_memory / 2**30, 1)
        info["bf16"] = torch.cuda.is_bf16_supported()
    return info


def smoke(model_id: str = SMOKE_MODEL, new_tokens: int = 50) -> dict[str, Any]:
    """Load ``model_id`` on the GPU and generate exactly ``new_tokens`` tokens."""
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    if not torch.cuda.is_available():
        raise RuntimeError("PyTorch does not see a CUDA GPU")
    start = time.perf_counter()
    tok = AutoTokenizer.from_pretrained(model_id)
    model = AutoModelForCausalLM.from_pretrained(model_id, dtype=torch.bfloat16).to("cuda")
    load_s = time.perf_counter() - start

    messages = [{"role": "user", "content": "Write the opening of a short story."}]
    inputs = tok.apply_chat_template(
        messages, add_generation_prompt=True, return_tensors="pt", return_dict=True
    ).to("cuda")
    torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    out = model.generate(
        **inputs, max_new_tokens=new_tokens, min_new_tokens=new_tokens, do_sample=False,
        pad_token_id=tok.pad_token_id or tok.eos_token_id,
    )
    gen_s = time.perf_counter() - start
    new = out[0, inputs["input_ids"].shape[1]:]
    return {
        "model": model_id,
        "device": str(next(model.parameters()).device),
        "new_tokens": int(new.shape[0]),
        "load_s": round(load_s, 1),
        "tokens_per_s": round(new.shape[0] / gen_s, 1),
        "peak_vram_gb": round(torch.cuda.max_memory_allocated() / 2**30, 2),
        "text": tok.decode(new, skip_special_tokens=True),
    }
