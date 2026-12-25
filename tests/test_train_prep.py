"""prep keeps only included authors' sections; inventory splits by chapter."""

from prose_forge.train.inventory import propose_split
from prose_forge.train.prep import head_key, split_sections

RAW = """# **Part 1**

# **ALICE**

One \\- two\\!

### ---

Three.

# **BOB**

Not mine.

## Interlude

Still Bob, and ALICE is named mid-line.

**ALICE**

Mine.

# **Alice again???**

Four.
"""


def test_split_sections_and_split():
    sections, stray = split_sections(RAW, {"ALICE", "BOB"})
    assert [k for k, _ in sections] == ["ALICE", "BOB", "ALICE", "ALICE"]
    assert sections[0][1] == "One - two!\n\n---\n\nThree."
    assert sections[1][1] == "Not mine.\n\n---\n\nStill Bob, and ALICE is named mid-line."
    assert sections[2][1] == "Mine."
    assert stray == ["Part 1 (in preamble)", "Interlude (in BOB)"]
    assert head_key("**James — Fort**") == "JAMES"

    split = propose_split([f"c{i}" for i in range(20)])
    assert sorted(sum(split.values(), [])) == sorted(f"c{i}" for i in range(20))
    assert (len(split["train"]), len(split["val"]), len(split["test"])) == (16, 2, 2)
