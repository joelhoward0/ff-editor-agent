"""Each chunk becomes one example whose context is the chapter text before it."""

from prose_forge.corpus import chunk_text
from prose_forge.train.dataset import chapter_examples


def test_chapter_examples():
    text = "\n\n".join(f"Para {i} " + "word " * 200 for i in range(12))
    chunks = chunk_text(text)
    exs = chapter_examples(text, context_words=300)
    assert len(exs) == len(chunks) > 1
    assert exs[0]["messages"][1]["content"] == "Begin a new chapter."
    assert [e["messages"][2]["content"] for e in exs] == chunks
    second = exs[1]["messages"][1]["content"]
    assert chunks[0].endswith(second.split("\n\n")[-1]) and len(second.split()) <= 303
