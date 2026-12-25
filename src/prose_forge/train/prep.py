"""Cut a co-written manuscript into single-author chapters under ``corpus/``.

Reads ``train.prep`` from the workspace ``config.yaml``::

    train:
      prep:
        raw: raw/                 # exported .md files, one per part, sorted by name
        include: [ALICE]          # section heads written by this voice
        exclude: [BOB]            # section heads written by anyone else

A heading whose first word is in ``include`` or ``exclude`` starts a section;
only ``include`` sections are written, one file per section (= one chapter).
Other headings are dropped and reported so nothing is silently misfiled.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from ..config import CONFIG_FILE, load_config

_HEADING = re.compile(r"^#{1,6}\s*(.*?)\s*$")
_MD_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!<>|~])")
_RULE = re.compile(r"^-{3,}$")


def train_settings() -> dict:
    """The ``train:`` block of the workspace config.yaml (cwd)."""
    return (yaml.safe_load(Path(CONFIG_FILE).read_text(encoding="utf-8")) or {}).get("train", {})


def _plain(s: str) -> str:
    return _MD_ESCAPE.sub(r"\1", s).replace("**", "").replace("__", "").strip()


def head_key(heading: str) -> str:
    """First word of a heading, letters only, upper-cased: '**James again??**' -> 'JAMES'."""
    m = re.match(r"[^\W\d_]+", _plain(heading).strip("*_ "))
    return m.group(0).upper() if m else ""


def split_sections(md: str, heads: set[str]) -> tuple[list[tuple[str, str]], list[str]]:
    """Return ([(head, body)], [unrecognised headings]). Text before the first head is dropped."""
    sections: list[tuple[str, list[str]]] = []
    stray: list[str] = []
    for line in md.splitlines():
        m = _HEADING.match(line)
        if m:
            text = _plain(m.group(1))
            if not text or _RULE.match(text):
                line = "---" if text else ""  # '### ---' is a scene break; '#' alone is nothing
            elif (key := head_key(text)) in heads:
                sections.append((key, []))
                continue
            else:  # an in-section title: keep it as a scene break, report it
                stray.append(f"{text} (in {sections[-1][0] if sections else 'preamble'})")
                line = "---"
        elif (key := head_key(line)) in heads and _plain(line).strip("*_ ").upper() == key:
            sections.append((key, []))  # a bare '**NAME**' line also starts a section
            continue
        if sections:
            sections[-1][1].append(_plain(line) if line.strip() else "")
    return [(k, "\n".join(b).strip()) for k, b in sections], stray


def prep() -> dict:
    """Write included sections to corpus/ as pNN-cMMM.md; return a summary."""
    cfg = train_settings()["prep"]
    include = {h.upper() for h in cfg["include"]}
    exclude = {h.upper() for h in cfg["exclude"]}
    out = Path(load_config().paths.corpus)
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("p*-c*.md"):
        old.unlink()
    summary = {"chapters": 0, "excluded_sections": 0, "stray_headings": []}
    for part, path in enumerate(sorted(Path(cfg["raw"]).glob("*.md")), start=1):
        sections, stray = split_sections(path.read_text(encoding="utf-8"), include | exclude)
        summary["stray_headings"] += [f"p{part}: {s}" for s in stray]
        n = 0
        for key, body in sections:
            if key in exclude or not body:
                summary["excluded_sections"] += key in exclude
                continue
            n += 1
            (out / f"p{part:02d}-c{n:03d}.md").write_text(body + "\n", encoding="utf-8")
        summary["chapters"] += n
    return summary
