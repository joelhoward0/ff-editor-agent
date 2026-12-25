"""Write with a trained adapter: continue a chapter file in place, a section at a time.

The adapter learned one move: (the chapter's last ~800 words) -> the next chunk. Writing
a chapter is that move repeated until the target length. The file is saved after every
section, so an interrupted run keeps what it wrote, and editing the file between runs
(a beat, a line of dialogue) is how you steer it.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from .. import stats, voice
from .dataset import prompt_messages
from .evaluate import generate, voice_profile
from .model import load, render


def adapter_path(run: dict) -> str | None:
    """A fit run's adapter lives at adapters/<name>; eval-only runs name theirs."""
    if run.get("adapter"):
        return run["adapter"]
    trained = Path("adapters") / run["name"]
    return str(trained) if (trained / "adapter_config.json").exists() else None


def whole_sentences(new: str) -> str:
    """Drop a sentence the token cap cut off: the next section starts a new paragraph."""
    new = new.rstrip()
    if re.search(r"""[.!?…—*_]["”’'*_)]*$""", new):
        return new
    done = re.match(r""".*[.!?…]["”’'*_)]*(?=\s)""", new, re.S)
    return done[0] if done else new


def join(text: str, new: str) -> str:
    return f"{text.rstrip()}\n\n{new}" if text.strip() else new


def write_chapter(path: str | Path, run: dict, words: int = 3000,
                  on_section: Callable[[int, int, str], None] | None = None) -> dict:
    """Append ~words to the chapter at path (created if missing). Generation settings come
    from the run's eval block. on_section(section, words_so_far, text) reports progress."""
    path = Path(path)
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    cfg = {**run.get("eval", {}), "batch_size": 1}
    model, tok = load(run["base_model"], adapter_path(run))
    model.eval()
    model.config.use_cache = True
    new_parts: list[str] = []
    written = 0
    while written < words:
        new = generate(model, tok, [render(tok, prompt_messages(text), True)], cfg)[0]
        new = whole_sentences(new)
        if not new:
            break  # nothing more to say; don't spin
        new_parts.append(new)
        written += stats.word_count(new)
        text = join(text, new)
        path.write_text(text + "\n", encoding="utf-8")
        if on_section:
            on_section(len(new_parts), written, new)
    generated = "\n\n".join(new_parts)
    return {
        "path": str(path),
        "words_written": written,
        "sections": len(new_parts),
        "chapter_words": stats.word_count(text),
        "voice_delta": round(voice.delta(generated, voice_profile()), 4) if generated else None,
    }
