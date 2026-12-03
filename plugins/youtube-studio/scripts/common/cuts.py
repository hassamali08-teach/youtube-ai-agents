"""Map a raw-recording transcript onto the edited video, using the editing agent's cuts.json.

The client's editing agent transcribes the RAW recording, then keeps only some pieces of it
(pauses and retakes removed) and writes which ones to cuts.json:

    {"fps": [24000, 1001], "keep_frames": [[0, 306], [313, 342], ...]}

Kept pieces are played one after another, so a word at raw time t inside piece i lands at
    edited_start_of_piece_i + (t - raw_start_of_piece_i)
Words inside removed parts are dropped (they were cut from the video).

We only READ cuts.json; we never change the editing agent's files (CLAUDE.md rule 1).
`speech_match` measures how well mapped words line up with speech in the edited video's
audio, so the mapping can be checked without listening.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

if __package__ in (None, ""):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common import ffmpeg  # type: ignore
else:
    from . import ffmpeg


@dataclass
class Piece:
    raw_start: float
    raw_end: float
    edit_start: float

    @property
    def length(self) -> float:
        return self.raw_end - self.raw_start


def is_cuts(data) -> bool:
    return (isinstance(data, dict) and isinstance(data.get("keep_frames"), list)
            and isinstance(data.get("fps"), list) and len(data["fps"]) == 2
            and all(isinstance(p, list) and len(p) == 2 for p in data["keep_frames"]))


def load_pieces(path: str | Path, *, inclusive_end: bool = False, offset: float = 0.0) -> list[Piece]:
    """Kept pieces in seconds. `offset` = seconds of extra material before the first piece."""
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not is_cuts(data):
        raise ValueError(f"{Path(path).name} is not a cuts file (fps + keep_frames).")
    fps = data["fps"][0] / data["fps"][1]
    pieces, t = [], offset
    for a, b in data["keep_frames"]:
        end = b + 1 if inclusive_end else b
        p = Piece(a / fps, end / fps, t)
        pieces.append(p)
        t += p.length
    return pieces


def map_time(t: float, pieces: list[Piece]) -> float | None:
    """Raw time -> edited time, or None if t was cut out."""
    lo, hi = 0, len(pieces) - 1
    while lo <= hi:  # pieces are sorted by raw_start
        mid = (lo + hi) // 2
        p = pieces[mid]
        if t < p.raw_start:
            hi = mid - 1
        elif t >= p.raw_end:
            lo = mid + 1
        else:
            return p.edit_start + (t - p.raw_start)
    return None


def map_words(words: list, pieces: list[Piece]) -> tuple[list, int]:
    """Map Word-like objects (text, start, end). Returns (kept_words, dropped_count).

    A word is kept if its middle survived the edit; its start/end are clamped to that piece.
    """
    kept, dropped = [], 0
    for w in words:
        mid = (w.start + w.end) / 2
        m = map_time(mid, pieces)
        if m is None:
            dropped += 1
            continue
        s = map_time(w.start, pieces)
        e = map_time(w.end - 1e-6, pieces)
        start = s if s is not None and s <= m else m - min(mid - w.start, 0.05)
        end = e if e is not None and e >= m else m + min(w.end - mid, 0.05)
        kept.append(type(w)(w.text, round(start, 3), round(end, 3)))
    return kept, dropped


def find_cuts(folder: Path) -> Path | None:
    """A cuts.json next to the transcript/video (searched like other inputs, newest first)."""
    found = []
    for p in folder.rglob("*.json"):
        if any(part.lower() in {"shorts", "audio", "subtitles", "thumbnails", "metadata", "dubbing"}
               for part in p.relative_to(folder).parts[:-1]):
            continue
        try:
            if p.stat().st_size < 5_000_000 and is_cuts(json.loads(p.read_text(encoding="utf-8-sig"))):
                found.append(p)
        except (OSError, ValueError, UnicodeDecodeError):
            continue
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found[0] if found else None


# -- checking --------------------------------------------------------------------------
def speech_regions(video: str | Path, noise_db: float = -35.0, min_silence: float = 0.25) -> tuple[list[tuple[float, float]], float]:
    """Non-silent parts of the video's audio: ([(start, end)], duration)."""
    dur = ffmpeg.duration(video)
    err = ffmpeg.run(["-i", video, "-vn", "-af", f"silencedetect=noise={noise_db}dB:d={min_silence}",
                      "-f", "null", "-"], quiet=False).stderr
    starts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", err)]
    silences = list(zip(starts, ends + [dur] * (len(starts) - len(ends))))
    speech, t = [], 0.0
    for s, e in silences:
        if s > t:
            speech.append((t, s))
        t = max(t, e)
    if t < dur:
        speech.append((t, dur))
    return speech, dur


def speech_match(words: list, speech: list[tuple[float, float]]) -> float:
    """Share of word midpoints that fall inside speech (1.0 = every word on speech)."""
    if not words:
        return 0.0
    import bisect
    starts = [s for s, _ in speech]
    hits = 0
    for w in words:
        mid = (w.start + w.end) / 2
        i = bisect.bisect_right(starts, mid) - 1
        if i >= 0 and speech[i][0] <= mid <= speech[i][1]:
            hits += 1
    return hits / len(words)


def map_sentences(sentences: list, pieces: list[Piece]) -> tuple[list, int]:
    """Map Sentence-like objects word by word; sentences that were cut out completely vanish.

    Sentences are split on the RAW timings first (his natural pauses still exist there),
    then moved onto the edited video. Returns (sentences renumbered from 1, dropped words).
    """
    out, dropped = [], 0
    for s in sentences:
        words, gone = map_words(s.words, pieces)
        dropped += gone
        if not words:
            continue
        out.append(type(s)(len(out) + 1, words[0].start, words[-1].end,
                           " ".join(w.text for w in words), words))
    return out, dropped
