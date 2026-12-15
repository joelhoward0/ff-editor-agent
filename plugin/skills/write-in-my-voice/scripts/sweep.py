#!/usr/bin/env python3
"""List every sentence of a draft, numbered, with hedge/filter/softener flags.

Usage: sweep.py DRAFT.txt [OUT.txt]
One line per sentence: NNN pPPP [flags] sentence. Read all of them, not only the flagged.
"""
import re
import sys

FLAGS = re.compile(
    r"\b(might|maybe|probably|seems?|seemed|sort of|kind of|almost|nearly|a little|a bit|"
    r"somehow|something like|as if|as though|can (?:feel|hear|see|watch)|could (?:feel|hear|see)|"
    r"watche[sd]|notice[sd]?|a (?:noise|sound) (?:that|like|with)|pretty sure|honestly|actually|"
    r"just|really|very|for once|turns out|for a moment)\b", re.I)

SPLIT = re.compile(
    r"(?<!\bMr\.)(?<!\bMrs\.)(?<!\bMs\.)(?<!\bDr\.)"
    r'(?<=[.!?…—"”])\s+(?=["“A-Z])'
)


def sentences(text):
    paras = [p for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()) if p.strip()]
    n = 0
    for pi, p in enumerate(paras, 1):
        # ponytail: regex splitter, only guards a few titles; swap for a tokenizer if exact
        # counts matter
        for s in SPLIT.split(" ".join(p.split())):
            n += 1
            f = sorted({m.group(0).lower() for m in FLAGS.finditer(s)})
            yield f"{n:04d} p{pi:03d} {'[' + ', '.join(f) + '] ' if f else ''}{s}"


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    lines = list(sentences(open(sys.argv[1], encoding="utf-8-sig").read()))
    out = "\n".join(lines) + "\n"
    if len(sys.argv) > 2:
        open(sys.argv[2], "w", encoding="utf-8").write(out)
    else:
        sys.stdout.write(out)
    flagged = sum("[" in line[10:60] for line in lines)
    print(f"{len(lines)} sentences, {flagged} flagged", file=sys.stderr)
