"""Loss is masked over the prompt and truncation drops the prompt's left side first."""

import pytest

pytest.importorskip("transformers")


class Tok:  # minimal stand-in: one token per character, no chat template
    chat_template = None
    eos_token = "|"
    all_special_ids = [ord("|")]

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

    mid = encode(Tok(), msgs, max_len=100, ends_chapter=False)  # stop token kept, not trained
    assert mid["input_ids"] == full["input_ids"] and mid["labels"][-4:] == target[:3] + [-100]


def test_target_regex_skips_encoders():
    import re

    from prose_forge.train.lora import target_regex

    rx = re.compile(target_regex(["q_proj", "down_proj"]))
    assert rx.fullmatch("model.language_model.layers.0.self_attn.q_proj")
    assert rx.fullmatch("model.layers.3.mlp.down_proj")
    assert not rx.fullmatch("model.vision_tower.encoder.layers.0.self_attn.q_proj")
    assert not rx.fullmatch("model.audio_tower.layers.0.self_attn.q_proj")
    assert not rx.fullmatch("model.layers.0.self_attn.q_proj_extra")


def test_fused_loss_matches_model_loss():
    torch = pytest.importorskip("torch")
    pytest.importorskip("liger_kernel")
    if not torch.cuda.is_available():
        pytest.skip("Liger kernels need CUDA")
    from transformers import Gemma2Config, Gemma2ForCausalLM

    from prose_forge.train.lora import fused_loss

    torch.manual_seed(0)
    cfg = Gemma2Config(vocab_size=512, hidden_size=64, intermediate_size=128, num_hidden_layers=2,
                       num_attention_heads=4, num_key_value_heads=2, head_dim=16,
                       final_logit_softcapping=30.0)
    model = Gemma2ForCausalLM(cfg).cuda().float()
    ids = torch.randint(0, 512, (2, 24), device="cuda")
    labels = ids.clone()
    labels[:, :10] = -100
    batch = {"input_ids": ids, "labels": labels, "attention_mask": torch.ones_like(ids)}
    expected = model(**batch).loss
    assert torch.allclose(fused_loss(model, batch), expected, atol=1e-4)
    n = int((labels[:, 1:] != -100).sum())
    assert torch.allclose(fused_loss(model, batch, n), expected, atol=1e-4)
