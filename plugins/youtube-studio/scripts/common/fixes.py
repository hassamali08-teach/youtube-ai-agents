"""Corrections to the transcript text, kept apart from the editing agent's files.

The speech-to-text often gets Tigrinya numbers and names wrong ("ሓሙሽተ" -> "50", 2022 -> "ክልተሸን 20").
Corrections live in <video folder>/transcript-fixes.json (our file, never the editing agent's):

    {"note": "...", "fixes": {"41": "corrected sentence text", "100": "..."}}

Keys are sentence numbers as shown in transcript.txt / ti.txt. Every agent loads sentences
through transcript.load_sentences, so one fix reaches subtitles, Short captions and dubbing.

Timing: corrected words keep the timings of the words they replace. Unchanged words keep
their own timing; a changed block (e.g. "ክልተሸን 20" -> "2022") is spread over the time of the
words it replaces, so captions stay in sync.
"""

from __future__ import annotations

import json
from difflib import SequenceMatcher
from pathlib import Path

FIXES_FILE = "transcript-fixes.json"


def load_fixes(path: str | Path | None) -> dict[int, str]:
    if not path or not Path(path).is_file():
        return {}
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    raw = data.get("fixes", data) if isinstance(data, dict) else {}
    out = {}
    for k, v in raw.items():
        if str(k).isdigit() and isinstance(v, str) and v.strip():
            out[int(k)] = " ".join(v.split())
    return out


def retime(words: list, new_text: str) -> list:
    """New Word-like objects for new_text, reusing the timings of `words`."""
    if not words:
        return []
    WordT = type(words[0])
    old = [w.text for w in words]
    new = new_text.split()
    if not new:
        return []
    out = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
        if tag == "equal":
            out += [WordT(new[j1 + k], words[i1 + k].start, words[i1 + k].end) for k in range(i2 - i1)]
            continue
        if j1 == j2:          # words deleted: their time simply goes unused
            continue
        if i1 == i2:          # words inserted: squeeze them in at the neighbouring word's time
            anchor = words[i1 - 1] if i1 > 0 else words[0]
            span_start, span_end = (anchor.end, anchor.end) if i1 > 0 else (anchor.start, anchor.start)
        else:
            span_start, span_end = words[i1].start, words[i2 - 1].end
        block = new[j1:j2]
        total = sum(len(t) for t in block) or 1
        t = span_start
        for tok in block:
            share = (span_end - span_start) * len(tok) / total
            out.append(WordT(tok, round(t, 3), round(t + share, 3)))
            t += share
    # keep times increasing even after inserts
    for a, b in zip(out, out[1:]):
        if b.start < a.start:
            b.start = a.start
        if b.end < b.start:
            b.end = b.start
    return out


def apply_fixes(sentences: list, fixes: dict[int, str]) -> tuple[list, list[int]]:
    """Return (sentences with fixes applied, ids that were fixed). Unknown ids are ignored."""
    if not fixes:
        return sentences, []
    done = []
    out = []
    for s in sentences:
        text = fixes.get(s.index)
        if text is None or text == s.text:
            out.append(s)
            continue
        words = retime(s.words, text)
        if not words:
            out.append(s)
            continue
        out.append(type(s)(s.index, words[0].start, words[-1].end, text, words))
        done.append(s.index)
    return out, done
