"""Build chat-format SFT data from the approved split: data/sft_{train,val,test}.jsonl.

Each example: the chapter so far (last ``context_words``) -> the next corpus.py
chunk, so the adapter learns to continue in the voice. Only a chapter's last
chunk is trained to stop (see lora.encode), so the model keeps writing mid-chapter.
Model-agnostic: the trainer applies the base model's own chat template.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .. import stats
from ..config import load_config
from ..corpus import chunk_text
from .inventory import SPLIT_PATH

SYSTEM = "You are a fiction writer. Continue the story in the author's voice."
CONTEXT_WORDS = 800


def tail_words(text: str, n: int) -> str:
    """Last ~n words of text, cut at a paragraph boundary when possible."""
    starts = [m.start() for m in re.finditer(r"\S+", text)]
    if len(starts) <= n:
        return text
    cut = text[starts[-n]:]
    para = cut.find("\n\n")
    return cut[para + 2 :] if 0 <= para < len(cut) // 2 else cut


def chapter_examples(text: str, context_words: int = CONTEXT_WORDS) -> list[dict]:
    chunks = chunk_text(text)
    out = []
    for i, chunk in enumerate(chunks):
        context = tail_words("\n\n".join(chunks[:i]), context_words)
        user = f"Continue the chapter:\n\n{context}" if context else "Begin a new chapter."
        out.append({"messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": user},
            {"role": "assistant", "content": chunk},
        ], "ends_chapter": i == len(chunks) - 1})
    return out


def build(context_words: int = CONTEXT_WORDS) -> dict[str, dict[str, int]]:
    split = json.loads(SPLIT_PATH.read_text())
    corpus = Path(load_config().paths.corpus)
    summary = {}
    for name, ids in split.items():
        rows = [ex for cid in ids
                for ex in chapter_examples((corpus / f"{cid}.md").read_text(encoding="utf-8"),
                                           context_words)]
        with Path(f"data/sft_{name}.jsonl").open("w", encoding="utf-8") as f:
            f.writelines(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
        summary[name] = {
            "chapters": len(ids),
            "examples": len(rows),
            "target_words": sum(stats.word_count(r["messages"][2]["content"]) for r in rows),
        }
    return summary
