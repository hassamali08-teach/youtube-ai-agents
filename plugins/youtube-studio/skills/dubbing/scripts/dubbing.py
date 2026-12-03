"""Agent 2 (Multi-language audio): a full-length dubbed audio track per language in the
client's cloned voice, kept in sync with the original video.

  prepare  <folder>                      find video + transcript, check which languages have
                                         translations (made by the subtitles agent)
  tts      <folder> --lang en [--yes]    speak every sentence (cached: unchanged lines are never
                                         generated or paid for twice). Prints the credit cost
                                         first; needs --yes to spend ElevenLabs credits.
  fit      <folder> --lang en            measure every line against its time slot and list the
                                         lines that must be rewritten shorter
  assemble <folder> --lang en            speed up slightly where needed (max 1.20x), place every
                                         line on the original timeline -> audio/<lang>.mp3
  status   <folder>

Timing (CLAUDE.md section 7): translate -> speak -> measure -> if longer than the slot, Claude
rewrites the line shorter (dubbing/<lang>/rewrites.json) -> only then time-stretch with
atempo, never above 1.20x -> assemble with silence padding. Drift must stay under 0.5 s.

--provider test makes silent-ish test tones instead of calling ElevenLabs (no key, no cost).
Exit codes: 0 ok, 1 error, 2 needs the client (approval / missing inputs).
"""

from __future__ import annotations

import argparse
import array
import hashlib
import json
import re
import subprocess
import sys
import wave
from dataclasses import asdict, dataclass, field
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

from common import config, ffmpeg, utf8_console  # noqa: E402
from common import locate as loc  # noqa: E402
from common import studio, translations  # noqa: E402
from common.transcript import Sentence, fmt_time  # noqa: E402

OUT = "dubbing"
AUDIO_OUT = "audio"
RATE = 44100
MAX_TEMPO = 1.20          # never faster than this (no "chipmunk" voices)
MIN_TEMPO = 0.85          # never slower than this (CLAUDE.md: keep atempo within 0.85-1.20)
FLOW_PAUSE = 0.8          # a pause longer than this between dubbed lines sounds like a stop
EARLY_MAX = 0.5           # a line may start this much early to close a long pause before it
SPREAD_MAX = 0.4          # ...or start this much late to split a long silence around it
SLOT_GAP = 0.12           # keep this much silence before the next sentence
JOIN_GAP = 1.5            # a line that ends mid-sentence is spoken together with the next one...
JOIN_MAX = 25.0           # ...unless his pause between them is longer, or the joined slot gets this long
SENTENCE_END = ".?!\"'”’)]»。።፧؟"  # incl. Ethiopic ። ፧ and Arabic ؟
FADE = 0.012              # seconds of fade at each clip edge, so no line starts or stops with a click
MIN_GAP = 0.05            # minimum silence between two dubbed lines
MAX_DRIFT = 0.5           # acceptance: a line may start at most this late
LONG_PAUSE = 1.5          # longer silences in the finished track are listed
EDGE_DB = -45.0           # quieter than this at a clip's edges counts as silence
KEEP_LEAD = 0.05          # ...but keep this much before the first sound
KEEP_TAIL = 0.12          # ...and after the last one, so soft word endings are not cut
TEST_SECONDS_PER_CHAR = {"en": 0.062, "ar": 0.07, "am": 0.085}


@dataclass
class Segment:
    id: int
    start: float          # original sentence start
    slot_end: float       # latest end before the next sentence
    text: str
    source: str           # "translation" or "rewrite"
    file: str = ""
    seconds: float = 0.0
    joined: list = field(default_factory=list)   # the other sentence ids spoken in this line

    @property
    def slot(self) -> float:
        return max(self.slot_end - self.start, 0.3)

    @property
    def ratio(self) -> float:
        return self.seconds / self.slot if self.seconds else 0.0


# --------------------------------------------------------------------------- paths & data
def work_dir(folder: Path, lang: str) -> Path:
    d = folder / OUT / lang
    d.mkdir(parents=True, exist_ok=True)
    return d


def rewrites(folder: Path, lang: str) -> dict:
    """{id: text}; a joined line can be reworded as a whole with a key like "79-80".

    An empty rewrite ("") means: say nothing for this line (e.g. a filler word with no time).
    """
    p = work_dir(folder, lang) / "rewrites.json"
    if not p.is_file():
        return {}
    out = {}
    for k, v in json.loads(p.read_text(encoding="utf-8")).items():
        out[int(k) if str(k).strip().isdigit() else str(k).strip()] = str(v).strip()
    return out


def ends_mid_sentence(text: str) -> bool:
    t = text.strip()
    return bool(t) and t[-1] not in SENTENCE_END


def join_text(a: str, b: str) -> str:
    """Two halves of one sentence. If both repeat the word where they meet (e.g. "... or" + "or ..."),
    say it once."""
    a, b = a.strip(), b.strip()
    last, first = (a.split() or [""])[-1], (b.split() or [""])[0]
    if last and last.strip(",;:،፣").lower() == first.strip(",;:،፣").lower():
        a = a[: len(a) - len(last)].rstrip()
    return f"{a} {b}".strip()


def join_split_sentences(segs: list[Segment], rw: dict) -> list[Segment]:
    """Speak a line that stops mid-sentence together with the next one (client feedback 2026-12-03:
    "his voice stops sometimes suddenly"). His transcript splits a sentence where he paused, and
    speaking each half alone made the dub stop in the middle of a thought."""
    out: list[Segment] = []
    for s in segs:
        prev = out[-1] if out else None
        last_id = (prev.joined or [prev.id])[-1] if prev else None
        if (prev and ends_mid_sentence(prev.text) and s.id == last_id + 1
                and s.start - prev.slot_end <= JOIN_GAP and s.slot_end - prev.start <= JOIN_MAX):
            parts = (prev.joined or [prev.id]) + [s.id]
            key = f"{parts[0]}-{parts[-1]}"
            prev.text = rw.get(key) or join_text(prev.text, s.text)
            prev.source = "rewrite" if key in rw else prev.source
            prev.joined, prev.slot_end = parts, s.slot_end
            continue
        out.append(s)
    return out


def video_seconds(folder: Path) -> float:
    inputs = loc.load_studio(folder).get("inputs", {})
    if inputs.get("video_seconds"):
        return float(inputs["video_seconds"])
    return ffmpeg.duration(folder / inputs["video"])


def build_segments(folder: Path, lang: str, sentences: list[Sentence], total: float) -> tuple[list[Segment], list[int]]:
    trans = translations.load(folder, lang)
    rw = rewrites(folder, lang)
    segs, missing = [], []
    for i, s in enumerate(sentences):
        if rw.get(s.index) == "":
            continue  # left silent on purpose
        text, source = (rw[s.index], "rewrite") if s.index in rw else (trans.get(s.index), "translation")
        if not text:
            missing.append(s.index)
            continue
        nxt = sentences[i + 1].start if i + 1 < len(sentences) else total
        segs.append(Segment(s.index, s.start, max(nxt - SLOT_GAP, s.end), text, source))
    return join_split_sentences(segs, rw), missing


def seg_key(seg: Segment, lang: str, provider: str, voice: str, model: str) -> str:
    h = hashlib.sha1(f"{provider}|{model}|{voice}|{lang}|{seg.text}".encode("utf-8")).hexdigest()[:10]
    return f"seg-{seg.id:04d}-{h}"


def load_manifest(folder: Path, lang: str) -> dict:
    p = work_dir(folder, lang) / "segments.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def save_manifest(folder: Path, lang: str, data: dict) -> None:
    studio.write_json(work_dir(folder, lang) / "segments.json", data)


# --------------------------------------------------------------------------- speech
def speak_test(text: str, lang: str, out: Path) -> None:
    secs = 0.25 + len(text) * TEST_SECONDS_PER_CHAR.get(lang, 0.065)
    ffmpeg.run(["-f", "lavfi", "-i", f"sine=frequency=220:sample_rate={RATE}:duration={secs:.3f}",
                "-af", "volume=0.08", "-ac", "1", out])


def speak_elevenlabs(client, text: str, lang: str, out: Path, voice: str, model: str,
                     prev_text: str | None, next_text: str | None, settings: dict | None = None) -> None:
    from common.elevenlabs import ElevenLabsError
    try:
        client.tts(text, voice, out, model_id=model, language_code=lang, voice_settings=settings,
                   previous_text=prev_text, next_text=next_text)
    except ElevenLabsError as exc:
        if "language" in str(exc).lower():  # some models reject language_code: retry without it
            client.tts(text, voice, out, model_id=model, voice_settings=settings,
                       previous_text=prev_text, next_text=next_text)
        else:
            raise


# --------------------------------------------------------------------------- commands
def cmd_prepare(folder: Path, args) -> int:
    d = folder / OUT
    d.mkdir(exist_ok=True)
    result, sentences = studio.prepare(folder, d, video=args.video, transcript=args.transcript,
                                       rechoose=args.rechoose, data_dir=args.data_dir)
    if sentences is None:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return loc.EXIT_ASK if result["status"] == "ask" else loc.EXIT_ERROR
    cfg = config.load(args.data_dir)
    langs = studio.video_languages(folder, cfg)
    ids = {s.index for s in sentences}
    ready = {lang: f"{len(set(translations.load(folder, lang)) & ids)}/{len(ids)}" for lang in langs}
    chars = {lang: sum(len(t) for t in translations.load(folder, lang).values()) for lang in langs}
    studio.set_agent_status(folder, "dubbing", status="prepared")
    incomplete = [lang for lang, r in ready.items() if r.split("/")[0] != r.split("/")[1]]
    print(json.dumps({
        "status": "ok", "video": result["video"], "minutes": round(sentences[-1].end / 60, 1),
        "languages": langs, "translated_sentences": ready, "estimated_credits": chars,
        "voice_id_set": bool(cfg.get("ELEVENLABS_VOICE_ID")),
        "voices": {lang: cfg.voice_for(lang) for lang in langs},
        "models": {lang: cfg.model_for(lang) for lang in langs},
        "next": (f"Not fully translated yet: {', '.join(incomplete)}. Run the subtitles agent for "
                 "them first (dubbing speaks the same translations)." if incomplete else
                 "All languages are translated. Tell the client the credit cost, then run tts."),
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_tts(folder: Path, args) -> int:
    cfg = config.load(args.data_dir)
    sentences = studio.load_cached_sentences(folder, folder / OUT)
    segs, missing = build_segments(folder, args.lang, sentences, video_seconds(folder))
    if missing:
        print(json.dumps({"status": "missing_translations", "missing_sentences": missing[:50],
                          "count": len(missing), "next": "Translate these with the subtitles agent first."},
                         ensure_ascii=False, indent=2))
        return 1
    provider = args.provider
    # Per language: an English Professional clone keeps his own accent (ELEVENLABS_VOICE_ID_EN).
    voice = args.voice or cfg.voice_for(args.lang)
    model = cfg.model_for(args.lang)
    settings = cfg.voice_settings_for(args.lang, model)
    model_key = model + (f"|{json.dumps(settings, sort_keys=True)}" if settings else "")  # cache key
    if provider == "elevenlabs" and not voice:
        print("ERROR: no voice. Set ELEVENLABS_VOICE_ID (the client's cloned voice) in the settings, "
              "or pass --voice <voice id> to test with another voice.")
        return 1
    d = work_dir(folder, args.lang)
    only = {int(x) for x in args.only.split(",")} if args.only else None
    redo = {int(x) for x in args.redo.split(",")} if args.redo else set()
    todo = []
    for s in segs:
        name = seg_key(s, args.lang, provider, voice, model_key) + (".wav" if provider == "test" else ".mp3")
        s.file = name
        if (only is None or s.id in only) and (s.id in redo or not (d / name).is_file()):
            todo.append(s)
    credits = sum(len(s.text) for s in todo)
    if provider == "elevenlabs" and todo and not args.yes:
        print(json.dumps({"status": "needs_ok", "lines_to_generate": len(todo), "estimated_credits": credits,
                          "next": "Tell the client the cost in plain words and run again with --yes after he agrees."},
                         ensure_ascii=False, indent=2))
        return loc.EXIT_ASK
    client = None
    if provider == "elevenlabs" and todo:
        from common.elevenlabs import ElevenLabs
        client = ElevenLabs.from_config(cfg)
    by_id = {s.id: s for s in segs}
    order = [s.id for s in segs]
    for n, s in enumerate(todo, 1):
        if provider == "test":
            speak_test(s.text, args.lang, d / s.file)
        else:
            i = order.index(s.id)
            prev_t = by_id[order[i - 1]].text if i > 0 else None
            next_t = by_id[order[i + 1]].text if i + 1 < len(order) else None
            speak_elevenlabs(client, s.text, args.lang, d / s.file, voice, model, prev_t, next_t,
                             settings)
        if n % 25 == 0:
            print(f"  {n}/{len(todo)} lines spoken", flush=True)
    for s in segs:
        if (d / s.file).is_file():
            s.seconds = round(ffmpeg.duration(d / s.file), 3)
    save_manifest(folder, args.lang, {"provider": provider, "voice": voice, "model": model,
                                      "segments": [asdict(s) for s in segs]})
    studio.set_agent_status(folder, "dubbing", **{f"tts_{args.lang}": provider})
    print(json.dumps({"status": "ok", "generated": len(todo), "reused": len(segs) - len(todo),
                      "credits_used": credits if provider == "elevenlabs" else 0,
                      "next": f"Run: fit --lang {args.lang}"}, ensure_ascii=False, indent=2))
    return 0


def fit_report(segs: list[Segment]) -> dict:
    needs, sped, short = [], 0, []
    for s in segs:
        if not s.seconds:
            continue
        if s.ratio > MAX_TEMPO:
            target = int(len(s.text) * MAX_TEMPO / s.ratio * 0.95)
            needs.append({"id": s.id, "slot_seconds": round(s.slot, 2), "spoken_seconds": s.seconds,
                          "too_long_by": f"{(s.ratio - 1) * 100:.0f}%", "characters": len(s.text),
                          "target_characters": max(target, 1), "text": s.text})
        elif s.ratio > 1.0:
            sped += 1
        elif s.ratio < MIN_TEMPO - 0.1 and s.slot - s.seconds / MIN_TEMPO > 1.2:
            # even slowed to MIN_TEMPO it leaves a long stop: a fuller wording flows better
            short.append({"id": s.id, "slot_seconds": round(s.slot, 2), "spoken_seconds": s.seconds,
                          "characters": len(s.text),
                          "target_characters": int(len(s.text) * MIN_TEMPO / max(s.ratio, 0.05) * 0.95),
                          "text": s.text})
    return {"lines": len(segs), "fit_without_change": len(segs) - sped - len(needs),
            "sped_up_slightly": sped, "need_shorter_rewrite": len(needs), "rewrite": needs,
            "could_be_fuller": len(short), "fuller": short}


def speech_bounds(samples: array.array, rate: int = RATE) -> tuple[int, int]:
    """First and last sample to keep: the speech plus a small margin at each end."""
    peak = max(max(samples, default=0), -min(samples, default=0))
    if not peak:
        return 0, len(samples)
    # relative to the clip's own level too, so a quiet recording is never cut
    limit = min(32768 * 10 ** (EDGE_DB / 20), peak * 0.02)
    step = rate // 100
    loud = [i for i in range(0, len(samples), step)
            if max(max(samples[i:i + step]), -min(samples[i:i + step])) > limit]
    first, last = loud[0], loud[-1] + step
    return (max(0, first - int(KEEP_LEAD * rate)),
            min(len(samples), last + int(KEEP_TAIL * rate)))


def trimmed_clip(clip: Path) -> Path:
    """The clip without the silence ElevenLabs leaves at its edges (often 0.3-0.8 s at the end).

    That hidden silence made pauses longer than they looked and lines faster than needed.
    The original clip is never changed; the trimmed copy is cached next to it.
    """
    out = clip.parent / "trim" / "v2" / f"{clip.stem}.wav"   # v2: with fades
    if out.is_file() and out.stat().st_mtime >= clip.stat().st_mtime:
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.stem + "-full.wav")
    ffmpeg.run(["-i", clip, "-ac", "1", "-ar", str(RATE), "-sample_fmt", "s16", tmp])
    with wave.open(str(tmp), "rb") as w:
        samples = array.array("h", w.readframes(w.getnframes()))
    tmp.unlink()
    a, b = speech_bounds(samples)
    samples = samples[a:b]
    n = min(int(FADE * RATE), len(samples) // 2)
    for i in range(n):  # short fades: a clip that ElevenLabs ends while still loud no longer clicks
        g = i / n
        samples[i] = int(samples[i] * g)
        samples[-1 - i] = int(samples[-1 - i] * g)
    a, b = 0, len(samples)
    part = out.with_name(out.stem + "-part.wav")
    with wave.open(str(part), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(samples[a:b].tobytes())
    part.replace(out)
    return out


def wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / w.getframerate()


def manifest_segments(folder: Path, lang: str) -> list[Segment]:
    m = load_manifest(folder, lang)
    if not m:
        raise studio.StudioError(f"No speech yet for '{lang}'. Run: tts --lang {lang}")
    segs = [Segment(**x) for x in m["segments"]]
    d = work_dir(folder, lang)
    for s in segs:
        if s.file and (d / s.file).is_file():  # time the speech itself, not the silence around it
            s.seconds = round(wav_seconds(trimmed_clip(d / s.file)), 3)
    return segs


def parse_silences(log: str, total: float) -> list[tuple[float, float]]:
    """(start, seconds) of each silence in ffmpeg's silencedetect output."""
    found, start = [], None
    for kind, value in re.findall(r"silence_(start|end): (-?[0-9.]+)", log):
        if kind == "start":
            start = max(0.0, float(value))
        elif start is not None:
            found.append((start, float(value) - start))
            start = None
    if start is not None:
        found.append((start, total - start))
    return found


def finished_pauses(mp3: Path, first: float, last: float, total: float) -> list[tuple[float, float]]:
    """Silences you can really hear in the finished track, between the first and last line."""
    proc = subprocess.run([ffmpeg._require("ffmpeg"), "-hide_banner", "-nostats", "-i", str(mp3), "-af",
                           "silencedetect=noise=-40dB:d=0.3", "-f", "null", "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          creationflags=ffmpeg._CREATE_FLAGS)
    if proc.returncode != 0:
        raise ffmpeg.FFmpegError(f"Could not check the finished track: {proc.stderr.strip()[-500:]}")
    return [(a, n) for a, n in parse_silences(proc.stderr, total) if a + n > first + 0.3 and a < last - 0.3]


def cmd_fit(folder: Path, args) -> int:
    segs = manifest_segments(folder, args.lang)
    rep = fit_report(segs)
    studio.write_json(work_dir(folder, args.lang) / "fit.json", rep)
    rep["next"] = ("All lines fit. Run: assemble" if not rep["need_shorter_rewrite"] else
                   f"Rewrite these lines shorter in dubbing/{args.lang}/rewrites.json "
                   "({\"id\": \"shorter text\"}), then run tts and fit again.")
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


def assemble_track(folder: Path, lang: str, segs: list[Segment], total: float) -> dict:
    d = work_dir(folder, lang)
    fitdir = d / "fit"
    fitdir.mkdir(exist_ok=True)
    frames = bytearray(int(total * RATE) * 2)
    cursor = 0.0
    max_drift, sped, over = 0.0, 0, []
    first = None
    for s in segs:
        # Client feedback (video 1): English often runs shorter than his Tigrinya and left long
        # stops. Short lines are slowed a little (down to MIN_TEMPO) to fill their slot.
        tempo = min(max(s.ratio, MIN_TEMPO), MAX_TEMPO) if s.seconds else 1.0
        if s.ratio > MAX_TEMPO:
            over.append(s.id)
        if abs(tempo - 1.0) > 0.001:
            sped += 1
        clip = trimmed_clip(d / s.file)
        wav = fitdir / f"{clip.stem}-trim-{tempo:.3f}.wav"
        if not wav.is_file() or wav.stat().st_mtime < clip.stat().st_mtime:
            af = ["-af", ffmpeg.atempo_chain(tempo)] if abs(tempo - 1.0) > 0.001 else []
            ffmpeg.run(["-i", clip, *af, "-ac", "1", "-ar", str(RATE), "-sample_fmt", "s16", wav])
        with wave.open(str(wav), "rb") as w:
            data = w.readframes(w.getnframes())
        dur = len(data) / 2 / RATE
        start = s.start
        leftover = s.slot - dur
        if leftover > 2 * FLOW_PAUSE:        # split a long silence: some before, some after
            start = s.start + min((leftover - FLOW_PAUSE) * 0.5, SPREAD_MAX)
        if cursor and start - cursor > FLOW_PAUSE:   # close a long stop before this line
            start = max(start - EARLY_MAX, cursor + FLOW_PAUSE, s.start - EARLY_MAX)
        start = max(start, cursor + MIN_GAP if cursor else start)
        first = start if first is None else first
        max_drift = max(max_drift, abs(start - s.start))
        off = int(start * RATE) * 2
        end = min(off + len(data), len(frames))
        frames[off:end] = data[: end - off]
        cursor = start + dur
    full = d / f"{lang}-full.wav"
    with wave.open(str(full), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(bytes(frames))
    out_dir = folder / AUDIO_OUT
    out_dir.mkdir(exist_ok=True)
    mp3 = out_dir / f"{lang}.mp3"
    ffmpeg.run(["-i", full, "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", str(RATE),
                "-c:a", "libmp3lame", "-b:a", "192k", mp3])
    # Measured on the finished track, so it matches what the viewer hears.
    pauses = finished_pauses(mp3, first or 0.0, cursor, total)
    long = [(a, n) for a, n in pauses if n > LONG_PAUSE]
    return {"file": str(mp3), "lines": len(segs), "sped_up": sped, "max_tempo": MAX_TEMPO,
            "max_drift_seconds": round(max_drift, 2), "drift_ok": max_drift <= MAX_DRIFT,
            "still_too_long": over, "pauses_over_1_5s": len(long),
            "long_pauses": [{"at": fmt_time(a), "seconds": round(n, 2)} for a, n in long],
            "longest_pause": round(max((n for _, n in pauses), default=0.0), 2),
            "seconds": round(ffmpeg.duration(mp3), 1), "video_seconds": round(total, 1),
            "wav": str(full)}


def cmd_assemble(folder: Path, args) -> int:
    segs = manifest_segments(folder, args.lang)
    rep = fit_report(segs)
    if rep["need_shorter_rewrite"] and not args.force:
        print(json.dumps({"status": "needs_rewrite", "count": rep["need_shorter_rewrite"],
                          "ids": [x["id"] for x in rep["rewrite"]],
                          "next": "Rewrite them shorter first (see fit), or use --force to speed them "
                                  "to the 1.20x limit and let them run late."}, ensure_ascii=False, indent=2))
        return 1
    res = assemble_track(folder, args.lang, segs, video_seconds(folder))
    if not args.keep_wav:
        Path(res["wav"]).unlink(missing_ok=True)
        res["wav"] = None
    done = sorted(set(loc.load_studio(folder).get("agents", {}).get("dubbing", {}).get("languages_done", []))
                  | {args.lang})
    studio.set_agent_status(folder, "dubbing", status="assembled", languages_done=done)
    # Sync is what matters: lines over their slot (at the 1.20x limit) just run into the short
    # pause after them. OK as long as no line starts more than MAX_DRIFT late (real video 1).
    res["ran_into_next_pause"] = res.pop("still_too_long")
    res["status"] = "ok" if res["drift_ok"] else "check"
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["status"] == "ok" else 1


def cmd_status(folder: Path, args) -> int:
    cfg = config.load(args.data_dir)
    rows = {}
    for lang in studio.video_languages(folder, cfg):
        m = load_manifest(folder, lang) if (folder / OUT / lang).is_dir() else {}
        rows[config.language_name(lang)] = {
            "translated": len(translations.load(folder, lang)),
            "speech": m.get("provider", "not yet"),
            "audio_track": (folder / AUDIO_OUT / f"{lang}.mp3").is_file(),
        }
    print(json.dumps(rows, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    utf8_console()
    ap = argparse.ArgumentParser(description="Agent 2: dubbed audio tracks")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("prepare", "tts", "fit", "assemble", "status"):
        p = sub.add_parser(name)
        p.add_argument("folder", nargs="?", help="video folder (default: current folder)")
        p.add_argument("--data-dir", help="plugin data folder (for .env)")
        if name == "prepare":
            p.add_argument("--video")
            p.add_argument("--transcript")
            p.add_argument("--rechoose", action="store_true")
        if name in ("tts", "fit", "assemble"):
            p.add_argument("--lang", required=True)
        if name == "tts":
            p.add_argument("--provider", choices=["elevenlabs", "test"], default="elevenlabs")
            p.add_argument("--voice", help="voice id to use instead of ELEVENLABS_VOICE_ID (testing)")
            p.add_argument("--only", help="comma-separated sentence ids")
            p.add_argument("--redo", help="comma-separated line ids to speak again even if saved "
                                          "(e.g. a clip that ends abruptly); costs credits")
            p.add_argument("--yes", action="store_true", help="the client agreed to the credit cost")
        if name == "assemble":
            p.add_argument("--force", action="store_true")
            p.add_argument("--keep-wav", action="store_true")
    args = ap.parse_args(argv)
    folder = Path(args.folder or Path.cwd()).expanduser().resolve()
    if not folder.is_dir():
        print(f"ERROR: folder not found: {folder}")
        return 1
    try:
        return {"prepare": cmd_prepare, "tts": cmd_tts, "fit": cmd_fit, "assemble": cmd_assemble,
                "status": cmd_status}[args.cmd](folder, args)
    except (studio.StudioError, ffmpeg.FFmpegError, ValueError, KeyError) as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
