"""Turn an ElevenLabs Scribe transcript into words and sentences with timestamps.

Shared by shorts, subtitles, dubbing and seo (chapters). Scribe gives a flat list of
tokens: {"text", "start", "end", "type": "word" | "spacing" | "audio_event"}.
Tigrinya sentence ends are the Ge'ez full stop and question mark; Scribe does not always
punctuate, so long pauses also end a sentence.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path

if __package__ in (None, ""):
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.locate import load_transcript, scribe_words  # type: ignore
else:
    from .locate import load_transcript, scribe_words

# ። Ge'ez full stop, ፧ Ge'ez question mark, ፨ paragraph separator, plus Latin marks.
SENTENCE_END = ("።", "፧", "፨", "?", "!", ".", "؟")
PAUSE_SPLIT = 0.9     # seconds of silence that end a sentence
MAX_WORDS = 40        # force a split in very long run-on sentences
MAX_SECONDS = 15.0


@dataclass
class Word:
    text: str
    start: float
    end: float


@dataclass
class Sentence:
    index: int
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.end - self.start


def words_from_data(data: dict) -> list[Word]:
    out = []
    for w in scribe_words(data) or []:
        if w.get("type", "word") != "word":
            continue
        text = str(w.get("text", "")).strip()
        if text:
            out.append(Word(text, float(w["start"]), float(w["end"])))
    out.sort(key=lambda w: w.start)
    return out


def load_words(path: str | Path) -> list[Word]:
    return words_from_data(load_transcript(path))


def split_sentences(words: list[Word], pause: float = PAUSE_SPLIT,
                    max_words: int = MAX_WORDS, max_seconds: float = MAX_SECONDS) -> list[Sentence]:
    sentences: list[Sentence] = []
    current: list[Word] = []

    def flush():
        if current:
            sentences.append(Sentence(len(sentences) + 1, current[0].start, current[-1].end,
                                      " ".join(w.text for w in current), list(current)))
            current.clear()

    for i, w in enumerate(words):
        current.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        ends = w.text.endswith(SENTENCE_END)
        long_pause = nxt is not None and nxt.start - w.end >= pause
        too_long = len(current) >= max_words or (w.end - current[0].start) >= max_seconds
        if ends or long_pause or too_long or nxt is None:
            flush()
    return sentences


def load_sentences(path: str | Path, cuts_path: str | Path | None = None,
                   cuts_offset: float = 0.0, fixes_path: str | Path | None = None) -> list[Sentence]:
    """Sentences with timings on the video. If the transcript belongs to the raw recording,
    pass the editing agent's cuts.json to move every word onto the edited video. Corrections
    in transcript-fixes.json (numbers, names) are applied last, keeping the timings."""
    sentences = split_sentences(load_words(path))
    if __package__ in (None, ""):
        from common import cuts, fixes  # type: ignore
    else:
        from . import cuts, fixes
    if cuts_path:
        sentences, _ = cuts.map_sentences(sentences, cuts.load_pieces(cuts_path, offset=cuts_offset))
    if fixes_path:
        sentences, _ = fixes.apply_fixes(sentences, fixes.load_fixes(fixes_path))
    return sentences


def fmt_time(seconds: float, millis: bool = False) -> str:
    seconds = max(0.0, seconds)
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    if millis:
        ms = int(round((seconds - int(seconds)) * 1000))
        if ms == 1000:
            ms = 999
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"
    base = f"{m:02d}:{s:02d}" if h == 0 else f"{h}:{m:02d}:{s:02d}"
    return f"{base}.{int((seconds - int(seconds)) * 10)}"


def compact(sentences: list[Sentence]) -> str:
    """One line per sentence: '12 [00:41.2-00:45.9] text' (what Claude reads)."""
    return "\n".join(f"{s.index} [{fmt_time(s.start)}-{fmt_time(s.end)}] {s.text}" for s in sentences)


def sentences_to_json(sentences: list[Sentence]) -> list[dict]:
    return [{**asdict(s), "words": [asdict(w) for w in s.words]} for s in sentences]


def sentences_from_json(items: list[dict]) -> list[Sentence]:
    return [Sentence(d["index"], d["start"], d["end"], d["text"],
                     [Word(**w) for w in d.get("words", [])]) for d in items]
