"""write_chapter appends sections in place until the word target, and stops on silence."""

from types import SimpleNamespace

import pytest

pytest.importorskip("transformers")


def test_write_chapter_appends_until_target(tmp_path, monkeypatch):
    from prose_forge.train import write

    model = SimpleNamespace(eval=lambda: None, config=SimpleNamespace())
    monkeypatch.setattr(write, "load", lambda base, adapter: (model, None))
    monkeypatch.setattr(write, "render", lambda tok, msgs, gen: msgs[-1]["content"])
    monkeypatch.setattr(write, "voice_profile", lambda: {})
    monkeypatch.setattr(write.voice, "delta", lambda text, profile: 0.5)
    prompts, replies = [], iter(["one two three", "four five six", ""])
    monkeypatch.setattr(write, "generate",
                        lambda m, t, ps, cfg: prompts.append(ps[0]) or [next(replies)])

    chapter = tmp_path / "ch.md"
    chapter.write_text("He waits.\n")
    r = write.write_chapter(chapter, {"name": "x", "base_model": "b"}, words=5)
    assert chapter.read_text() == "He waits.\n\none two three\n\nfour five six\n"
    assert (r["words_written"], r["sections"], r["voice_delta"]) == (6, 2, 0.5)
    assert prompts[1].endswith("He waits.\n\none two three")  # each section sees the last

    new = tmp_path / "new.md"  # silence stops the loop instead of spinning
    r = write.write_chapter(new, {"name": "x", "base_model": "b"}, words=100)
    assert not new.exists()
    assert r["sections"] == 0 and r["voice_delta"] is None


def test_whole_sentences_drops_only_a_cut_off_ending():
    from prose_forge.train.write import whole_sentences

    assert whole_sentences('He reads.\n\n"She wants') == "He reads."
    assert whole_sentences('"Go," he says. "Now." She') == '"Go," he says. "Now."'
    assert whole_sentences("He stops. I haven'") == "He stops."
    for whole in ('"But—"', '"Go home."', "Ana: *yes*", "He leaves.\n\n* * *", "no stops here", ""):
        assert whole_sentences(whole) == whole
