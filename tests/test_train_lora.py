"""Loss is masked over the prompt and truncation drops the prompt's left side first."""

import pytest

pytest.importorskip("transformers")


class Tok:  # minimal stand-in: one token per character, no chat template
    chat_template = None
    eos_token = "|"

    def __call__(self, text, add_special_tokens=False):
        return {"input_ids": [ord(c) for c in text]}


def test_encode_masks_prompt_and_truncates_left():
    from prose_forge.train.lora import encode

    msgs = [{"role": "user", "content": "abcdef"}, {"role": "assistant", "content": "XYZ"}]
    full = encode(Tok(), msgs, max_len=100)
    target = [ord(c) for c in "XYZ|"]
    assert full["input_ids"][-4:] == target and full["labels"][-4:] == target
    assert set(full["labels"][:-4]) == {-100}

    short = encode(Tok(), msgs, max_len=7)
    assert len(short["input_ids"]) == 7 and short["labels"][-4:] == target
    assert short["input_ids"][:3] == [ord(c) for c in "f\n\n"]  # prompt's left side dropped
