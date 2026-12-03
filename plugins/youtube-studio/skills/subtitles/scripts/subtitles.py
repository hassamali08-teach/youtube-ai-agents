"""Agent 3 (Subtitles): Tigrinya .srt from the transcript, then every target language.

  prepare <folder>             find video + transcript; write subtitles/ti.srt, the sentence list
                               to translate (subtitles/sentences.txt) and the transcript for the
                               client to check (subtitles/ti.txt)
  build   <folder> --lang en   turn subtitles/translations/en*.json into subtitles/en.srt
  check   <folder>             validate every .srt in subtitles/
  status  <folder>             which languages are done / missing

Translations are written by Claude, one JSON object per language, sentence id -> text:
  subtitles/translations/en.json      {"1": "Hello everyone ...", "2": "..."}
Large videos may be split into en.part1.json, en.part2.json ... (all merged).
Each translated sentence is spread over the same cues (timings) as the Tigrinya sentence.

Exit codes: 0 ok, 1 error, 2 needs the client (locate asks a question).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

from common import config, utf8_console  # noqa: E402
from common import locate as loc  # noqa: E402
from common import studio  # noqa: E402
from common import translations as translations_mod  # noqa: E402
from common.transcript import Sentence, fmt_time  # noqa: E402

OUT = "subtitles"
SOURCE_LANG = "ti"
LINE_CHARS = 42       # max characters per line
MAX_LINES = 2
CUE_MAX_SECONDS = 6.0
CUE_MIN_SECONDS = 1.0
GAP = 0.05            # minimum gap between cues
TAIL = 0.25           # hold a cue a little after the last word
MAX_CPS = 21.0        # reading speed warning (characters per second)
SOFT_BREAKS = ("፣", "፤", ",", ";", ":", "፥", "፦", "،", "؛")


@dataclass
class Cue:
    sentence: int
    start: float
    end: float
    text: str
    weight: float = 0.0   # share of the sentence (by source characters) for translations


# --------------------------------------------------------------------------- cues
def sentence_cues(s: Sentence, next_start: float | None) -> list[Cue]:
    """Split one sentence into cues of <= 2 lines and <= CUE_MAX_SECONDS."""
    groups, cur = [], []
    for w in s.words:
        if cur:
            text = " ".join(x.text for x in cur + [w])
            too_long = (len(text) > LINE_CHARS * MAX_LINES or (w.end - cur[0].start) > CUE_MAX_SECONDS
                        or len(wrap_lines(text)) > MAX_LINES)  # long Ge'ez words may not fit 2 lines
            if too_long:
                groups.append(cur)
                cur = []
        cur.append(w)
        if w.text.endswith(SOFT_BREAKS) and (cur[-1].end - cur[0].start) >= 2.0:
            groups.append(cur)
            cur = []
    if cur:
        # avoid a tiny orphan at the end of a sentence
        if groups and len(cur) == 1 and len(" ".join(x.text for x in groups[-1] + cur)) <= LINE_CHARS * MAX_LINES:
            groups[-1].extend(cur)
        else:
            groups.append(cur)
    cues = []
    total_chars = sum(len(" ".join(x.text for x in g)) for g in groups) or 1
    for i, g in enumerate(groups):
        start = g[0].start
        limit = groups[i + 1][0].start - GAP if i + 1 < len(groups) else (
            next_start - GAP if next_start is not None else g[-1].end + TAIL)
        end = min(g[-1].end + TAIL, limit)
        if end - start < CUE_MIN_SECONDS:
            end = min(start + CUE_MIN_SECONDS, max(limit, g[-1].end))
        text = " ".join(x.text for x in g)
        cues.append(Cue(s.index, round(start, 3), round(max(end, start + 0.3), 3), text,
                        len(text) / total_chars))
    return cues


def build_cues(sentences: list[Sentence]) -> list[Cue]:
    cues = []
    for i, s in enumerate(sentences):
        nxt = sentences[i + 1].start if i + 1 < len(sentences) else None
        cues.extend(sentence_cues(s, nxt))
    # Never two cues at once. Real transcripts have zero-length words (e.g. a lone "ዘሎ።"
    # 0.04 s before the next sentence): end the earlier cue in time, and if it still needs
    # its minimum 0.3 s, start the next cue a moment later.
    for prev, cur in zip(cues, cues[1:]):
        if cur.start < prev.end + GAP:
            prev.end = round(max(prev.start + 0.3, cur.start - GAP), 3)
            if cur.start < prev.end + GAP:
                cur.start = round(prev.end + GAP, 3)
                cur.end = round(max(cur.end, cur.start + 0.3), 3)
    return cues


def wrap_lines(text: str, width: int = LINE_CHARS) -> list[str]:
    """Break into at most 2 balanced lines (more only if the text is very long)."""
    text = " ".join(text.split())
    if len(text) <= width:
        return [text]
    words = text.split(" ")
    best, best_score = None, None
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        score = max(len(a), len(b)) + (0 if max(len(a), len(b)) <= width else 1000)
        if best_score is None or score < best_score:
            best, best_score = [a, b], score
    if best and max(len(x) for x in best) <= width:
        return best
    # very long: greedy lines
    lines, cur = [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    lines.append(cur)
    return lines


def srt_time(t: float) -> str:
    return fmt_time(t, millis=True)


def to_srt(cues: list[tuple[float, float, str]]) -> str:
    blocks = []
    for i, (start, end, text) in enumerate(cues, 1):
        blocks.append(f"{i}\n{srt_time(start)} --> {srt_time(end)}\n" + "\n".join(wrap_lines(text)))
    return "\n\n".join(blocks) + "\n"


# --------------------------------------------------------------------------- translations
def load_translations(d: Path, lang: str) -> dict[int, str]:
    """d is the subtitles folder; translations live in d/translations (shared helper)."""
    return translations_mod.load_from_dir(d / "translations", lang)


def split_by_weights(text: str, weights: list[float]) -> list[str]:
    """Spread a translated sentence over n cues, at word boundaries, by the source weights."""
    words = text.split()
    n = len(weights)
    if n == 1 or len(words) <= 1:
        return [text] + [""] * (n - 1)
    total = sum(len(w) + 1 for w in words)
    parts, start, acc_target, acc = [], 0, 0.0, 0
    for k in range(n - 1):
        acc_target += weights[k] * total
        end = start
        while end < len(words) and acc + len(words[end]) + 1 <= acc_target + 0.5 * (len(words[end]) + 1):
            acc += len(words[end]) + 1
            end += 1
        end = max(end, start + 1) if len(words) - start > (n - 1 - k) else start
        parts.append(" ".join(words[start:end]))
        start = end
    parts.append(" ".join(words[start:]))
    return parts


FILLER_SECONDS = 0.6     # a sentence shorter than this is merged into the cue before it
TRANSLATION_HOLD = 1.5  # a translated sentence may stay up this long into the pause after it


def fit_chunks(text: str) -> list[str]:
    """Cut a translated sentence into pieces that each fit on MAX_LINES lines."""
    chunks, cur = [], []
    for w in text.split():
        trial = " ".join(cur + [w])
        if cur and (len(trial) > LINE_CHARS * MAX_LINES or len(wrap_lines(trial)) > MAX_LINES):
            chunks.append(" ".join(cur))
            cur = []
        cur.append(w)
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def translated_cues(cues: list[Cue], translations: dict[int, str]) -> tuple[list[tuple], list[int]]:
    """Translations are longer than Tigrinya, so they are not forced into the Tigrinya cue
    breaks: each sentence is cut into 2-line pieces, timed by length over the sentence's time
    (plus a little of the pause after it, never into the next sentence)."""
    by_sentence: dict[int, list[Cue]] = {}
    for c in cues:
        by_sentence.setdefault(c.sentence, []).append(c)
    order = list(by_sentence)
    out, missing = [], []
    for k, sid in enumerate(order):
        group = by_sentence[sid]
        text = translations.get(sid)
        if not text:
            missing.append(sid)
            continue
        start = group[0].start
        end = group[-1].end
        # A filler sentence with almost no time (e.g. a lone "ዘሎ።", 0.04 s in video 1) would flash
        # by: add its translation to the cue before it when that still fits on 2 lines.
        if out and group[-1].end - group[0].start < FILLER_SECONDS:
            a, b, prev = out[-1]
            joined = f"{prev} {text}"
            if len(wrap_lines(joined)) <= MAX_LINES:
                out[-1] = (a, max(b, end), joined)
                continue
        if k + 1 < len(order):
            nxt = by_sentence[order[k + 1]][0].start - GAP
            end = max(end, min(nxt, end + TRANSLATION_HOLD))
        else:
            end = end + TRANSLATION_HOLD
        chunks = fit_chunks(text)
        total = sum(len(c) for c in chunks) or 1
        t = start
        for i, chunk in enumerate(chunks):
            share = (end - start) * len(chunk) / total
            c_end = end if i == len(chunks) - 1 else t + share
            out.append((round(t, 3), round(c_end - (GAP if i < len(chunks) - 1 else 0), 3), chunk))
            t = c_end
    return out, missing


# --------------------------------------------------------------------------- validation
SRT_BLOCK = re.compile(r"^(\d+)\n(\d\d:\d\d:\d\d,\d{3}) --> (\d\d:\d\d:\d\d,\d{3})\n(.+)$", re.S)


def parse_time(s: str) -> float:
    h, m, rest = s.split(":")
    sec, ms = rest.split(",")
    return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000


def validate_srt(path: Path) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    raw = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").strip()
    if not raw:
        return [f"{path.name}: empty file"], []
    prev_end = -1.0
    for n, block in enumerate(raw.split("\n\n"), 1):
        m = SRT_BLOCK.match(block.strip())
        if not m:
            errors.append(f"{path.name} cue {n}: not valid SRT")
            continue
        idx, a, b, text = m.groups()
        start, end = parse_time(a), parse_time(b)
        lines = text.split("\n")
        if int(idx) != n:
            errors.append(f"{path.name} cue {n}: number is {idx}")
        if end <= start:
            errors.append(f"{path.name} cue {n}: end is before start")
        if start < prev_end - 0.001:
            errors.append(f"{path.name} cue {n}: overlaps the previous cue")
        if len(lines) > MAX_LINES:
            warnings.append(f"{path.name} cue {n}: {len(lines)} lines (max {MAX_LINES})")
        if any(len(x) > LINE_CHARS + 6 for x in lines):
            warnings.append(f"{path.name} cue {n}: a line is over {LINE_CHARS} characters")
        cps = len(text.replace("\n", " ")) / max(end - start, 0.01)
        if cps > MAX_CPS:
            warnings.append(f"{path.name} cue {n}: fast to read ({cps:.0f} characters/second)")
        prev_end = end
    return errors, warnings


# --------------------------------------------------------------------------- commands
def out_dir(folder: Path) -> Path:
    d = folder / OUT
    d.mkdir(exist_ok=True)
    (d / "translations").mkdir(exist_ok=True)
    return d


def cmd_prepare(folder: Path, args) -> int:
    d = out_dir(folder)
    result, sentences = studio.prepare(folder, d, video=args.video, transcript=args.transcript,
                                       rechoose=args.rechoose, data_dir=args.data_dir)
    if sentences is None:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return loc.EXIT_ASK if result["status"] == "ask" else loc.EXIT_ERROR
    cues = build_cues(sentences)
    (d / f"{SOURCE_LANG}.srt").write_text(to_srt([(c.start, c.end, c.text) for c in cues]), encoding="utf-8")
    (d / "sentences.txt").write_text("\n".join(f"{s.index}\t{s.text}" for s in sentences) + "\n", encoding="utf-8")
    (d / f"{SOURCE_LANG}.txt").write_text("\n".join(s.text for s in sentences) + "\n", encoding="utf-8")
    cfg = config.load(args.data_dir)
    langs = studio.video_languages(folder, cfg)
    studio.set_agent_status(folder, "subtitles", status="prepared", languages_done=[SOURCE_LANG])
    print(json.dumps({
        "status": "ok", "video": result["video"], "warnings": result.get("warnings", []),
        "sentences": len(sentences), "cues": len(cues), "tigrinya_srt": str(d / f"{SOURCE_LANG}.srt"),
        "transcript_for_client": str(d / f"{SOURCE_LANG}.txt"),
        "to_translate": str(d / "sentences.txt"), "translations_folder": str(d / "translations"),
        "languages": langs, "glossary": str(config.glossary_path(args.data_dir)),
        "next": "Ask the client to check the Tigrinya transcript, then translate English first "
                "(see reference/translation-rules.md).",
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_build(folder: Path, args) -> int:
    d = out_dir(folder)
    sentences = studio.load_cached_sentences(folder, d)
    cues = build_cues(sentences)
    translations = load_translations(d, args.lang)
    if not translations:
        print(f"ERROR: no translations found in {d / 'translations'} for '{args.lang}'.")
        return 1
    unknown = sorted(set(translations) - {s.index for s in sentences})
    items, missing = translated_cues(cues, translations)
    out = d / f"{args.lang}.srt"
    out.write_text(to_srt(items), encoding="utf-8")
    errors, warnings = validate_srt(out)
    done = sorted(set(loc.load_studio(folder).get("agents", {}).get("subtitles", {}).get("languages_done", []))
                  | {args.lang, SOURCE_LANG})
    studio.set_agent_status(folder, "subtitles", status="building", languages_done=done)
    print(json.dumps({"status": "ok" if not (missing or errors) else "incomplete", "file": str(out),
                      "cues": len(items), "missing_sentences": missing[:50], "missing_count": len(missing),
                      "unknown_ids": unknown[:20], "errors": errors, "warnings": warnings[:15],
                      "warning_count": len(warnings)}, ensure_ascii=False, indent=2))
    return 1 if missing or errors else 0


def cmd_check(folder: Path, args) -> int:
    d = folder / OUT
    files = sorted(d.glob("*.srt")) if d.is_dir() else []
    if not files:
        print("ERROR: no .srt files yet. Run 'prepare' first.")
        return 1
    all_errors = 0
    for f in files:
        errors, warnings = validate_srt(f)
        all_errors += len(errors)
        print(f"{f.name}: {'OK' if not errors else 'ERRORS'} ({len(warnings)} warnings)")
        for e in errors[:10]:
            print(f"  ERROR: {e}")
        for w in warnings[:5]:
            print(f"  warning: {w}")
    return 1 if all_errors else 0


def cmd_status(folder: Path, args) -> int:
    d = folder / OUT
    cfg = config.load(args.data_dir)
    langs = [SOURCE_LANG] + studio.video_languages(folder, cfg)
    sentences = studio.load_cached_sentences(folder, out_dir(folder))
    ids = {s.index for s in sentences}
    rows = []
    for lang in langs:
        have = (d / f"{lang}.srt").is_file()
        translated = len(set(load_translations(d, lang)) & ids) if lang != SOURCE_LANG else len(ids)
        rows.append({"language": config.language_name(lang), "code": lang, "srt": have,
                     "translated_sentences": f"{translated}/{len(ids)}"})
    print(json.dumps({"languages": rows}, ensure_ascii=False, indent=2))
    if all(r["srt"] for r in rows):
        studio.set_agent_status(folder, "subtitles", status="done", languages_done=[r["code"] for r in rows])
    return 0


def main(argv: list[str] | None = None) -> int:
    utf8_console()
    ap = argparse.ArgumentParser(description="Agent 3: Subtitles")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("prepare", "build", "check", "status"):
        p = sub.add_parser(name)
        p.add_argument("folder", nargs="?", help="video folder (default: current folder)")
        p.add_argument("--data-dir", help="plugin data folder (for .env and glossary)")
        if name == "prepare":
            p.add_argument("--video")
            p.add_argument("--transcript")
            p.add_argument("--rechoose", action="store_true")
        if name == "build":
            p.add_argument("--lang", required=True, help="language code, e.g. en")
    args = ap.parse_args(argv)
    folder = Path(args.folder or Path.cwd()).expanduser().resolve()
    if not folder.is_dir():
        print(f"ERROR: folder not found: {folder}")
        return 1
    try:
        return {"prepare": cmd_prepare, "build": cmd_build, "check": cmd_check,
                "status": cmd_status}[args.cmd](folder, args)
    except (studio.StudioError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
