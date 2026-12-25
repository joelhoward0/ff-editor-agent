"""Corpus inventory and a proposed chapter split. Writes data/inventory.csv only."""

from __future__ import annotations

import csv
import statistics
from collections.abc import Callable
from pathlib import Path

from .. import stats
from ..banlist import PROMPTS_DIR
from ..config import load_config
from ..corpus import iter_corpus_files, split_scene_blocks

INVENTORY_PATH = Path("data/inventory.csv")
SPLIT_PATH = Path("data/split.json")


def chapter_row(path: Path, count_tokens: Callable[[str], int]) -> dict:
    text = path.read_text(encoding="utf-8")
    scenes = [stats.word_count(s) for s in split_scene_blocks(text)]
    return {
        "chapter": path.stem,
        "words": stats.word_count(text),
        "tokens": count_tokens(text),
        "scenes": len(scenes),
        "scene_words": " ".join(map(str, scenes)),
        "has_prompt": (PROMPTS_DIR / f"{path.stem}.md").exists(),
    }


def propose_split(chapters: list[str], every: int = 10) -> dict[str, list[str]]:
    """Deterministic ~80/10/10 by chapter, spread through the story (no time-slice bias)."""
    split: dict[str, list[str]] = {"train": [], "val": [], "test": []}
    for i, ch in enumerate(chapters):
        slot = i % every
        bucket = "val" if slot == every // 2 - 1 else "test" if slot == every - 1 else "train"
        split[bucket].append(ch)
    return split


def percentiles(values: list[int]) -> dict[str, int]:
    if len(values) < 2:
        return {}
    q = statistics.quantiles(values, n=20)
    return {"min": min(values), "p10": round(q[1]), "p25": round(q[4]), "median": round(q[9]),
            "p75": round(q[14]), "p90": round(q[17]), "max": max(values)}


def inventory(count_tokens: Callable[[str], int]) -> dict:
    rows = [chapter_row(p, count_tokens) for p in iter_corpus_files(load_config())]
    INVENTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    with INVENTORY_PATH.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["chapter"])
        w.writeheader()
        w.writerows(rows)
    scenes = [int(n) for r in rows for n in r["scene_words"].split()]
    split = propose_split([r["chapter"] for r in rows])
    by = {r["chapter"]: r for r in rows}
    return {
        "chapters": len(rows),
        "words": sum(r["words"] for r in rows),
        "tokens": sum(r["tokens"] for r in rows),
        "scenes": len(scenes),
        "scene_words": percentiles(scenes),
        "chapter_words": percentiles([r["words"] for r in rows]),
        "with_prompt": sum(r["has_prompt"] for r in rows),
        "split": {k: {"chapters": len(v), "words": sum(by[c]["words"] for c in v), "ids": v}
                  for k, v in split.items()},
    }


def hf_token_counter(model_id: str) -> Callable[[str], int]:
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(model_id)
    return lambda text: len(tok(text, add_special_tokens=False)["input_ids"])
