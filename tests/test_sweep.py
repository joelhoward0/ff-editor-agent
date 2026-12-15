import importlib.util
from pathlib import Path

SCRIPTS = Path(__file__).parent.parent / "plugin/skills/write-in-my-voice/scripts"
spec = importlib.util.spec_from_file_location("sweep", SCRIPTS / "sweep.py")
sweep = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sweep)

DRAFT = """Mr. Morrison picks her up. Courtney makes a noise that might be a laugh.

"Just go," she says. He can hear the ship. Courtney laughs.
"""


def test_every_sentence_listed_in_order_with_flags():
    lines = list(sweep.sentences(DRAFT))
    ids = [line[:9] for line in lines]
    assert ids == ["0001 p001", "0002 p001", "0003 p002", "0004 p002", "0005 p002"]
    assert lines[0].endswith("Mr. Morrison picks her up.")  # title doesn't split
    assert "[a noise that, might]" in lines[1]
    assert "[just]" in lines[2]
    assert "[can hear]" in lines[3]
    assert "[" not in lines[4]  # the plain version is clean
