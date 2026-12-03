"""Agent 1 (Shorts): cut the strongest moments into vertical Shorts with Ge'ez captions.

Steps (the SKILL.md drives them; Claude chooses the moments):
  prepare <folder>          find video + transcript, write shorts/transcript.txt (one sentence per line)
  check   <folder>          validate shorts/plan.json, snap to sentence edges, print the approval table
  approve <folder> [--keep 1,3,4]   mark the plan approved (only after the client says yes)
  render  <folder> [--only 2]       render approved Shorts to shorts/short-NN.mp4 + shorts/shorts.json
  preview <folder>          save one still per Short in shorts/preview/ for a visual caption check

plan.json (written by Claude):
  {"shorts": [{"id": 1, "start_sentence": 12, "end_sentence": 18, "title": "...", "hook": "...",
               "reason": "...", "description": "...", "hashtags": ["#Shorts"]}]}

Exit codes: 0 ok, 1 error, 2 needs the client (locate asks a question, or plan not approved).
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

from common import config, ffmpeg, utf8_console  # noqa: E402
from common import locate as loc  # noqa: E402
from common import studio  # noqa: E402
from common.fixes import FIXES_FILE  # noqa: E402
from common.fonts import find_geez_font  # noqa: E402
from common.transcript import (Sentence, compact, fmt_time, load_sentences,  # noqa: E402
                               sentences_from_json, sentences_to_json)

OUT_DIR = "shorts"
W, H = 1080, 1920
LEAD_IN = 0.15        # seconds before the first word
TAIL = 0.35           # seconds after the last word
MIN_SECONDS = 15.0    # hard minimum; 30+ is the target (see reference/moment-rules.md)
TARGET_MIN = 30.0
CTA_SECONDS = 2.5
CAPTION_MAX_CHARS = 18
CAPTION_MAX_WORDS = 4


class StudioError(RuntimeError):
    pass


# --------------------------------------------------------------------------- helpers
def out_dir(folder: Path) -> Path:
    d = folder / OUT_DIR
    d.mkdir(exist_ok=True)
    return d


def read_json(path: Path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_inputs(folder: Path) -> tuple[Path, Path]:
    studio = loc.load_studio(folder)
    inputs = studio.get("inputs", {})
    if not inputs.get("video") or not inputs.get("transcript"):
        raise StudioError("Run 'prepare' first: no video/transcript chosen yet in studio.json.")
    return folder / inputs["video"], folder / inputs["transcript"]


def load_cached_sentences(folder: Path) -> list[Sentence]:
    cached = read_json(folder / OUT_DIR / "sentences.json")
    if cached:
        return sentences_from_json(cached)
    # Same loading as every other agent (applies cuts.json for raw-recording transcripts).
    return studio.load_cached_sentences(folder, folder / OUT_DIR)


def set_agent_status(folder: Path, **fields) -> None:
    studio = loc.load_studio(folder)
    agents = studio.setdefault("agents", {})
    agents["shorts"] = {**agents.get("shorts", {}), **fields,
                        "updated": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    loc.save_studio(folder, studio)


# --------------------------------------------------------------------------- prepare
def cmd_prepare(folder: Path, args) -> int:
    result = loc.locate(folder, video=args.video, transcript=args.transcript,
                        rechoose=args.rechoose, data_dir=args.data_dir)
    if result["status"] != "ok":
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return loc.EXIT_ASK if result["status"] == "ask" else loc.EXIT_ERROR
    sentences = load_sentences(result["transcript"], cuts_path=result.get("cuts"),
                               fixes_path=folder / FIXES_FILE)
    if not sentences:
        raise StudioError("The transcript has no words.")
    d = out_dir(folder)
    write_json(d / "sentences.json", sentences_to_json(sentences))
    (d / "transcript.txt").write_text(compact(sentences) + "\n", encoding="utf-8")
    total = sentences[-1].end
    print(json.dumps({
        "status": "ok", "video": result["video"], "transcript": result["transcript"],
        "warnings": result.get("warnings", []), "sentences": len(sentences),
        "minutes": round(total / 60, 1), "transcript_txt": str(d / "transcript.txt"),
        "plan_path": str(d / "plan.json"),
        "next": "Ask the client to confirm the transcript is correct, then read transcript.txt "
                "and write plan.json (see reference/moment-rules.md).",
    }, ensure_ascii=False, indent=2))
    return 0


# --------------------------------------------------------------------------- check
def snap(sentences: list[Sentence], first: int, last: int) -> tuple[float, float]:
    """Cut times for sentences first..last (1-based, inclusive): never inside a word."""
    by_index = {s.index: s for s in sentences}
    a, b = by_index[first], by_index[last]
    prev_end = by_index[first - 1].end if first - 1 in by_index else 0.0
    next_start = by_index[last + 1].start if last + 1 in by_index else b.end + TAIL
    start = max(prev_end, a.start - LEAD_IN, 0.0)
    end = min(next_start, b.end + TAIL)
    return round(start, 3), round(end, 3)


def check_plan(folder: Path, max_seconds: float) -> tuple[dict, list[str], list[str]]:
    plan_path = folder / OUT_DIR / "plan.json"
    plan = read_json(plan_path)
    if not plan or not plan.get("shorts"):
        raise StudioError(f"No plan found. Write {plan_path} first.")
    sentences = load_cached_sentences(folder)
    last_index = sentences[-1].index
    errors, warnings = [], []
    seen_ids = set()
    for s in plan["shorts"]:
        sid = s.get("id")
        if sid in seen_ids or not isinstance(sid, int):
            errors.append(f"Short {sid}: id must be a unique number.")
        seen_ids.add(sid)
        a, b = s.get("start_sentence"), s.get("end_sentence")
        if not (isinstance(a, int) and isinstance(b, int) and 1 <= a <= b <= last_index):
            errors.append(f"Short {sid}: start_sentence/end_sentence must be 1..{last_index} with start <= end.")
            continue
        start, end = snap(sentences, a, b)
        s["start"], s["end"], s["duration"] = start, end, round(end - start, 2)
        s["text"] = " ".join(x.text for x in sentences if a <= x.index <= b)
        if s["duration"] > max_seconds:
            errors.append(f"Short {sid}: {s['duration']:.0f}s is longer than {max_seconds:.0f}s. "
                          "Drop a sentence at the start or end.")
        elif s["duration"] < MIN_SECONDS:
            errors.append(f"Short {sid}: {s['duration']:.0f}s is too short (min {MIN_SECONDS:.0f}s).")
        elif s["duration"] < TARGET_MIN:
            warnings.append(f"Short {sid}: {s['duration']:.0f}s is under {TARGET_MIN:.0f}s (OK, but 30-60s works best).")
        if not s.get("title"):
            errors.append(f"Short {sid}: missing title.")
        elif len(s["title"]) > 100:
            errors.append(f"Short {sid}: title is over 100 characters.")
    count = len(plan["shorts"])
    if count < 5:
        warnings.append(f"Only {count} Shorts planned (target 5-10).")
    if count > 10:
        warnings.append(f"{count} Shorts planned (target 5-10).")
    return plan, errors, warnings


def table(plan: dict) -> str:
    rows = ["| # | Time | Length | Title | Hook | Why |", "|---|---|---|---|---|---|"]
    for s in plan["shorts"]:
        if "start" not in s:
            continue
        rows.append(f"| {s['id']} | {fmt_time(s['start'])}-{fmt_time(s['end'])} | {s['duration']:.0f}s | "
                    f"{s.get('title', '')} | {s.get('hook', '')} | {s.get('reason', '')} |")
    return "\n".join(rows)


def cmd_check(folder: Path, args) -> int:
    cfg = config.load(args.data_dir)
    plan, errors, warnings = check_plan(folder, cfg.get_float("SHORTS_MAX_SECONDS", 60.0))
    if not errors:
        plan["approved"] = False  # any change needs a fresh approval
        write_json(folder / OUT_DIR / "plan.json", plan)
    print(table(plan))
    for w in warnings:
        print(f"WARNING: {w}")
    for e in errors:
        print(f"ERROR: {e}")
    if errors:
        return 1
    print("\nPlan is valid. Show this table to the client and ask which Shorts to keep or change.")
    return 0


def cmd_approve(folder: Path, args) -> int:
    cfg = config.load(args.data_dir)
    plan, errors, _ = check_plan(folder, cfg.get_float("SHORTS_MAX_SECONDS", 60.0))
    if errors:
        print("\n".join(f"ERROR: {e}" for e in errors))
        return 1
    if args.keep:
        keep = {int(x) for x in args.keep.split(",") if x.strip()}
        plan["shorts"] = [s for s in plan["shorts"] if s["id"] in keep]
    plan["approved"] = True
    plan["approved_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    write_json(folder / OUT_DIR / "plan.json", plan)
    set_agent_status(folder, status="approved", planned=len(plan["shorts"]))
    print(f"Approved {len(plan['shorts'])} Shorts: {', '.join(str(s['id']) for s in plan['shorts'])}")
    return 0


# --------------------------------------------------------------------------- captions
def ass_color(hex_rgb: str, alpha: str = "00") -> str:
    r, g, b = hex_rgb[0:2], hex_rgb[2:4], hex_rgb[4:6]
    return f"&H{alpha}{b}{g}{r}".upper()


def ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def ass_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")").replace("\n", " ")


def caption_groups(words, max_chars=CAPTION_MAX_CHARS, max_words=CAPTION_MAX_WORDS, gap=0.6):
    groups, cur = [], []
    for i, w in enumerate(words):
        if cur and (len(" ".join(x.text for x in cur + [w])) > max_chars or len(cur) >= max_words
                    or w.start - cur[-1].end > gap):
            groups.append(cur)
            cur = []
        cur.append(w)
        if w.text.endswith(("።", "፧", "?", "!", ".")):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    return groups


def build_ass(words, clip_start: float, clip_end: float, font_family: str, *,
              caption_hex: str, highlight_hex: str, layout: str, cta_text: str = "") -> str:
    """ASS subtitles: the current phrase at the bottom, the spoken word highlighted."""
    margin_v = 430 if layout == "crop" else 360
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font_family},86,{ass_color(caption_hex)},{ass_color(caption_hex)},&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,2,70,70,{margin_v},1
Style: CTA,{font_family},64,&H00FFFFFF,&H00FFFFFF,&H00000000,&HA0000000,-1,0,0,0,100,100,0,0,3,18,0,8,80,80,260,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    hi = ass_color(highlight_hex)
    base = ass_color(caption_hex)
    clip_words = [w for w in words if w.end > clip_start and w.start < clip_end]
    lines = []
    groups = caption_groups(clip_words)
    for gi, group in enumerate(groups):
        next_group_start = groups[gi + 1][0].start if gi + 1 < len(groups) else clip_end
        for i, w in enumerate(group):
            start = w.start - clip_start
            # hold the last word a moment, but never into the next phrase (no two captions at once)
            nxt = group[i + 1].start if i + 1 < len(group) else min(w.end + 0.45, next_group_start, clip_end)
            end = max(nxt - clip_start, start + 0.05)
            parts = []
            for j, x in enumerate(group):
                t = ass_escape(x.text)
                parts.append(f"{{\\c{hi}}}{t}{{\\c{base}}}" if j == i else t)
            lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Caption,,0,0,0,,{' '.join(parts)}")
    duration = clip_end - clip_start
    if cta_text.strip():
        lines.append(f"Dialogue: 1,{ass_time(max(0.0, duration - CTA_SECONDS))},{ass_time(duration)},"
                     f"CTA,,0,0,0,,{{\\fad(200,0)}}{ass_escape(cta_text.strip())}")
    return header + "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- render
def video_filter(layout: str, ass_name: str) -> str:
    subs = f"subtitles={ass_name}:fontsdir=fonts"
    if layout == "fit":
        return (f"split[a][b];[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
                f"boxblur=24:2[bg];[b]scale={W}:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,{subs}")
    return f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,{subs}"


DEFAULT_LOGO = Path("C:/Video Agent/raw/Logo.png")  # where his editing agent keeps it
LOGO_WIDTH = 190   # px on a 1080x1920 Short
LOGO_MARGIN_X = 56
LOGO_MARGIN_Y = 210  # below the YouTube app's top bar


def logo_of(cfg) -> Path | None:
    """The client's logo for Shorts, or None. SHORTS_LOGO wins; else his editing agent's logo."""
    if (cfg.get("SHORTS_LOGO_POSITION") or "top-left").lower() == "off":
        return None
    raw = (cfg.get("SHORTS_LOGO") or "").strip().strip('"')
    path = Path(raw).expanduser() if raw else DEFAULT_LOGO
    return path if path.is_file() else None


def logo_overlay(cfg) -> str:
    pos = (cfg.get("SHORTS_LOGO_POSITION") or "top-left").lower()
    x = f"W-w-{LOGO_MARGIN_X}" if pos == "top-right" else str(LOGO_MARGIN_X)
    return f"overlay={x}:{LOGO_MARGIN_Y}"


def layout_of(cfg) -> str:
    # fit is the default: his edits are full of on-screen text, photos and panels, and
    # cropping the middle of a wide frame cuts them (and often him) off.
    layout = (cfg.get("SHORTS_LAYOUT") or "fit").lower()
    return layout if layout in ("crop", "fit") else "fit"


RTL_LANGS = {"ar", "ur", "fa", "he"}
# \fe-1 lets libass use the text's own direction; the mark (U+200F) makes that right-to-left
# even if a phrase starts with a Latin word. Without it, full stops land on the wrong side.
RTL_PREFIX = "{\\fe-1}\u200f"
MIN_PHRASE = 0.3  # seconds a caption phrase should stay on screen


def phrase_items(items, clip_start: float, clip_end: float, max_chars: int) -> list[tuple[float, float, str]]:
    """Translated subtitle cues inside a clip, split into short phrases for a vertical screen.

    items: (start, end, text) on the original timeline. Returns times relative to clip_start.
    A cue that is mostly outside the clip (the tail of the sentence before, or the first moment
    of the one after) is left out. At the clip's start, phrases that were already over are left
    out; at its end, the last cue is fitted in so its final words are never lost.
    """
    out = []
    for a, b, text in items:
        if b <= clip_start or a >= clip_end:
            continue
        if min(b, clip_end) - max(a, clip_start) < (b - a) / 2:
            continue
        b = min(b, clip_end)
        words = text.split()
        chunks, cur = [], ""
        for w in words:
            if cur and len(cur) + 1 + len(w) > max_chars:
                chunks.append(cur)
                cur = w
            else:
                cur = (cur + " " + w).strip()
        if cur:
            chunks.append(cur)
        total = sum(len(c) for c in chunks) or 1
        t = a
        for c in chunks:
            span = (b - a) * len(c) / total
            s, e = max(t, clip_start), t + span
            # drop a phrase the clip's start cut down to a flash; keep naturally short ones
            if e > s and (e - s >= MIN_PHRASE or e - s >= span - 0.001):
                out.append((round(s - clip_start, 3), round(e - clip_start, 3), c))
            t += span
    return out


def build_ass_phrases(items, duration: float, font_family: str, *, caption_hex: str, layout: str,
                      cta_text: str = "", rtl: bool = False) -> str:
    """ASS for translated captions: one phrase at a time (no word timings in translations)."""
    base = build_ass([], 0.0, duration, font_family, caption_hex=caption_hex, highlight_hex=caption_hex,
                     layout=layout, cta_text=cta_text)
    # Phrases must never overlap: libass would stack them and push captions over the picture.
    items = sorted(items, key=lambda x: x[0])
    prefix = RTL_PREFIX if rtl else ""
    lines = []
    for n, (a, b, t) in enumerate(items):
        end = max(b, a + MIN_PHRASE)
        if n + 1 < len(items):
            end = min(end, items[n + 1][0])
        if end > a:
            lines.append(f"Dialogue: 0,{ass_time(a)},{ass_time(end)},Caption,,0,0,0,,"
                         f"{prefix}{ass_escape(t)}")
    return base + "\n".join(lines) + ("\n" if lines else "")


def render_one(video: Path, short: dict, words, work: Path, out: Path, font, cfg,
               ass_text: str | None = None, audio: Path | None = None) -> None:
    layout = layout_of(cfg)
    start, end = short["start"], short["end"]
    ass_name = f"short-{short['id']:02d}{'-' + out.parent.name if audio else ''}.ass"
    if ass_text is None:
        ass_text = build_ass(
            words, start, end, font.family,
            caption_hex=cfg.get_color("SHORTS_CAPTION_COLOR", "FFFFFF"),
            highlight_hex=cfg.get_color("SHORTS_HIGHLIGHT_COLOR", "FFD400"),
            layout=layout, cta_text=cfg.get("SHORTS_CTA_TEXT") or "")
    (work / ass_name).write_text(ass_text, encoding="utf-8")
    dur = end - start
    fade_out = max(0.0, dur - 0.08)
    # Run inside the work folder so the filter only sees simple relative names
    # (Windows drive letters and spaces break ffmpeg filter strings).
    inputs = ["-ss", f"{start:.3f}", "-i", str(video)]
    audio_map = "0:a:0"
    if audio:  # dubbed Short: same video slice, audio slice from the dubbed track (same timeline)
        inputs += ["-ss", f"{start:.3f}", "-i", str(audio)]
        audio_map = "1:a:0"
    graph = f"[0:v]{video_filter(layout, ass_name)}"
    logo = logo_of(cfg)
    if logo:
        shutil.copy2(logo, work / "logo.png")
        n = 2 if audio else 1
        inputs += ["-i", "logo.png"]
        graph += (f"[base];[{n}:v]scale={LOGO_WIDTH}:-1,format=rgba[lg];"
                  f"[base][lg]{logo_overlay(cfg)}")
    graph += "[vout]"
    cmd = [ffmpeg._require("ffmpeg"), "-hide_banner", "-y", "-loglevel", "error",
           *inputs, "-t", f"{dur:.3f}",
           "-filter_complex", graph, "-map", "[vout]", "-map", audio_map,
           # loudnorm: the client's edited videos are very quiet (about -36 LUFS); phones and
           # YouTube expect about -14, and YouTube never turns quiet videos up.
           "-af", f"afade=t=in:d=0.05,afade=t=out:st={fade_out:.3f}:d=0.08,"
                  f"loudnorm=I=-14:TP=-1.5:LRA=11",
           "-ar", "48000",
           "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    import subprocess
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=ffmpeg._CREATE_FLAGS)
    if proc.returncode != 0:
        raise ffmpeg.FFmpegError(f"Rendering Short {short['id']} failed: {proc.stderr.strip()[-1500:]}")


def translated_items(folder: Path, lang: str):
    """Translated subtitle cues (original timeline) from the subtitles agent's translations."""
    sys.path.insert(0, str(PLUGIN_ROOT / "skills" / "subtitles" / "scripts"))
    import subtitles as subs  # noqa: E402
    from common import translations as tr
    cues = subs.build_cues(load_cached_sentences(folder))
    items, missing = subs.translated_cues(cues, tr.load(folder, lang))
    return items, missing


def cmd_render_dubbed(folder: Path, args, cfg, plan) -> int:
    """Agent 4: dubbed Shorts in one language -> shorts/<lang>/short-NN.mp4."""
    lang = args.lang
    audio = folder / "audio" / f"{lang}.mp3"
    if not audio.is_file():
        raise StudioError(f"No dubbed audio for '{lang}' yet. Run the dubbing skill first (audio/{lang}.mp3).")
    items, missing = translated_items(folder, lang)
    if not items:
        raise StudioError(f"No translated captions for '{lang}'. Run the subtitles skill first.")
    from common.fonts import GEEZ_LANGS, find_font_for_language
    font = find_font_for_language(lang, bold=True, override=cfg.get("GEEZ_FONT") if lang in GEEZ_LANGS else None)
    if not font:
        raise StudioError(f"No font found for '{lang}' captions.")
    video, _ = load_inputs(folder)
    d = out_dir(folder) / lang
    d.mkdir(exist_ok=True)
    work = out_dir(folder) / ".work"
    (work / "fonts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(font.path, work / "fonts" / font.path.name)
    max_chars = 16 if lang in GEEZ_LANGS else 30
    only = {int(x) for x in args.only.split(",")} if args.only else None
    meta_path = d / "shorts.json"
    meta = {m["id"]: m for m in (read_json(meta_path) or {}).get("shorts", [])}
    rendered, no_caption = [], []
    for s in plan["shorts"]:
        if only and s["id"] not in only:
            continue
        phrases = phrase_items(items, s["start"], s["end"], max_chars)
        if not phrases:
            no_caption.append(s["id"])
        ass = build_ass_phrases(phrases, s["end"] - s["start"], font.family,
                                caption_hex=cfg.get_color("SHORTS_CAPTION_COLOR", "FFFFFF"),
                                layout=layout_of(cfg), cta_text=cfg.get("SHORTS_CTA_TEXT") or "",
                                rtl=lang.split("-")[0].lower() in RTL_LANGS)
        out = d / f"short-{s['id']:02d}.mp4"
        print(f"Rendering {lang} Short {s['id']} ({s['duration']:.0f}s)", flush=True)
        render_one(video, s, [], work, out, font, cfg, ass_text=ass, audio=audio)
        meta[s["id"]] = {
            "id": s["id"], "file": out.name, "language": lang,
            "title": (s.get("titles") or {}).get(lang, ""),
            "description": (s.get("descriptions") or {}).get(lang, ""),
            "hashtags": s.get("hashtags", []), "start": s["start"], "end": s["end"],
            "duration": round(ffmpeg.duration(out), 2), "caption_phrases": len(phrases),
        }
        rendered.append(s["id"])
    write_json(meta_path, {"language": lang, "font": font.family, "shorts": [meta[k] for k in sorted(meta)]})
    status = loc.load_studio(folder).get("agents", {}).get("shorts", {})
    langs = sorted(set(status.get("dubbed_languages", [])) | {lang})
    set_agent_status(folder, dubbed_languages=langs)
    print(json.dumps({"status": "ok", "language": lang, "rendered": rendered, "folder": str(d),
                      "font": font.family, "shorts_without_captions": no_caption,
                      "missing_titles": [k for k, v in meta.items() if not v["title"]],
                      "missing_translation_sentences": len(missing)}, ensure_ascii=False, indent=2))
    return 0


def cmd_render(folder: Path, args) -> int:
    cfg = config.load(args.data_dir)
    plan, errors, _ = check_plan(folder, cfg.get_float("SHORTS_MAX_SECONDS", 60.0))
    stored = read_json(folder / OUT_DIR / "plan.json") or {}
    if errors:
        print("\n".join(f"ERROR: {e}" for e in errors))
        return 1
    if not stored.get("approved"):
        print("The plan is not approved yet. Show the table to the client and run 'approve' after they agree.")
        return loc.EXIT_ASK
    for s in plan["shorts"]:  # keep translated titles the client added to plan.json
        stored_s = next((x for x in stored.get("shorts", []) if x.get("id") == s["id"]), {})
        for k in ("titles", "descriptions"):
            if k in stored_s:
                s[k] = stored_s[k]
    if getattr(args, "lang", None):
        return cmd_render_dubbed(folder, args, cfg, plan)
    font = find_geez_font(bold=True, override=cfg.get("GEEZ_FONT"))
    if not font:
        raise StudioError("No Ge'ez font found. Run /youtube-studio:setup to install Noto Sans Ethiopic.")
    video, _ = load_inputs(folder)
    words = [w for s in load_cached_sentences(folder) for w in s.words]
    d = out_dir(folder)
    work = d / ".work"
    (work / "fonts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(font.path, work / "fonts" / font.path.name)

    only = {int(x) for x in args.only.split(",")} if args.only else None
    meta_path = d / "shorts.json"
    meta = {m["id"]: m for m in (read_json(meta_path) or {}).get("shorts", [])}
    rendered = []
    for s in plan["shorts"]:
        if only and s["id"] not in only:
            continue
        out = d / f"short-{s['id']:02d}.mp4"
        print(f"Rendering Short {s['id']} ({s['duration']:.0f}s): {s.get('title', '')}", flush=True)
        render_one(video, s, words, work, out, font, cfg)
        size = ffmpeg.video_size(out)
        meta[s["id"]] = {
            "id": s["id"], "file": out.name, "title": s.get("title", ""), "hook": s.get("hook", ""),
            "description": s.get("description", ""), "hashtags": s.get("hashtags", []),
            "start": s["start"], "end": s["end"], "duration": round(ffmpeg.duration(out), 2),
            "size": list(size) if size else None, "sentences": [s["start_sentence"], s["end_sentence"]],
        }
        rendered.append(s["id"])
    write_json(meta_path, {"source_video": video.name, "font": font.family,
                           "font_is_noto": font.preferred,
                           "shorts": [meta[k] for k in sorted(meta)]})
    set_agent_status(folder, status="rendered", rendered=sorted(meta))
    print(json.dumps({"status": "ok", "rendered": rendered, "folder": str(d), "font": font.family,
                      "font_warning": None if font.preferred else
                      "Using a fallback Ge'ez font. Install Noto Sans Ethiopic for the final look."},
                     ensure_ascii=False, indent=2))
    return 0


# --------------------------------------------------------------------------- preview
def cmd_preview(folder: Path, args) -> int:
    d = folder / OUT_DIR / (args.lang or "")
    meta = read_json(d / "shorts.json")
    if not meta:
        raise StudioError("Nothing rendered yet.")
    prev = d / "preview"
    prev.mkdir(exist_ok=True)
    sentences = load_cached_sentences(folder)
    files = []
    for m in meta["shorts"]:
        if args.only and m["id"] not in {int(x) for x in args.only.split(",")}:
            continue
        words = [w for s in sentences for w in s.words if m["start"] <= w.start < m["end"]]
        # a moment when a caption is on screen: the middle of the 3rd word
        w = words[min(2, len(words) - 1)] if words else None
        t = ((w.start + w.end) / 2 - m["start"]) if w else m["duration"] / 2
        png = prev / f"short-{m['id']:02d}.png"
        ffmpeg.run(["-ss", f"{max(0.0, t):.2f}", "-i", d / m["file"], "-frames:v", "1",
                    "-vf", "scale=540:-2", png])
        files.append(str(png))
    print(json.dumps({"status": "ok", "previews": files,
                      "next": "Open each PNG and check the Ge'ez captions are readable (no empty boxes)."},
                     ensure_ascii=False, indent=2))
    return 0


# --------------------------------------------------------------------------- main
def main(argv: list[str] | None = None) -> int:
    utf8_console()
    ap = argparse.ArgumentParser(description="Agent 1: Shorts")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("prepare", "check", "approve", "render", "preview"):
        p = sub.add_parser(name)
        p.add_argument("folder", nargs="?", help="video folder (default: current folder)")
        p.add_argument("--data-dir", help="plugin data folder (for .env)")
        if name == "prepare":
            p.add_argument("--video")
            p.add_argument("--transcript")
            p.add_argument("--rechoose", action="store_true")
        if name == "approve":
            p.add_argument("--keep", help="comma-separated Short ids to keep, e.g. 1,3,4")
        if name in ("render", "preview"):
            p.add_argument("--only", help="comma-separated Short ids")
            p.add_argument("--lang", help="dubbed Shorts in this language (needs audio/<lang>.mp3 "
                                          "from the dubbing skill and translations from the subtitles skill)")
    args = ap.parse_args(argv)
    folder = Path(args.folder or Path.cwd()).expanduser().resolve()
    if not folder.is_dir():
        print(f"ERROR: folder not found: {folder}")
        return 1
    try:
        return {"prepare": cmd_prepare, "check": cmd_check, "approve": cmd_approve,
                "render": cmd_render, "preview": cmd_preview}[args.cmd](folder, args)
    except (StudioError, ffmpeg.FFmpegError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
