"""Find the edited video and its ElevenLabs Scribe transcript in a video folder.

This is the ONLY link to the client's Video Editing Agent: we read its files and never
change them. Rules (CLAUDE.md section 4):
  1. Look in the given folder (or the current folder), including sub-folders,
     but never inside our own output folders.
  2. Edited video = .mp4/.mov. Transcript = .json in ElevenLabs Scribe format
     (a "words" list with start/end timestamps).
  3. Exactly one candidate -> use it. More than one, or none -> status "ask":
     the skill must ask the client and re-run with --video / --transcript.
  4. The choice is saved in <folder>/studio.json so later agents reuse it.

Command line (prints one JSON object; exit code 0 = ok, 2 = ask the client, 1 = error):
  python locate.py "<video folder>" [--video FILE] [--transcript FILE] [--rechoose]
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

if __package__ in (None, ""):  # run as a script: make 'common' importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common import config, cuts, ffmpeg, utf8_console  # type: ignore
else:
    from . import config, cuts, ffmpeg, utf8_console

VIDEO_EXTS = {".mp4", ".mov"}
OUR_FOLDERS = {"shorts", "audio", "subtitles", "thumbnails", "metadata"}
MANIFEST = "studio.json"
MAX_DEPTH = 3                       # how deep to look below the video folder
MAX_JSON_BYTES = 200 * 1024 * 1024  # skip giant JSON files
DURATION_TOLERANCE = 2.0            # seconds the transcript may run past the video

EXIT_OK, EXIT_ERROR, EXIT_ASK = 0, 1, 2


# --------------------------------------------------------------------------- scanning
def _walk(folder: Path, depth: int = 0):
    try:
        entries = sorted(folder.iterdir(), key=lambda p: p.name.lower())
    except (PermissionError, OSError):
        return
    for entry in entries:
        if entry.name.startswith("."):
            continue
        if entry.is_dir():
            if depth < MAX_DEPTH and entry.name.lower() not in OUR_FOLDERS:
                yield from _walk(entry, depth + 1)
        elif entry.is_file():
            yield entry


def _newest_first(paths: list[Path]) -> list[Path]:
    return sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True)


def find_videos(folder: Path) -> list[Path]:
    return _newest_first([p for p in _walk(folder) if p.suffix.lower() in VIDEO_EXTS])


def scribe_words(data) -> list[dict] | None:
    """Return the word list if `data` looks like an ElevenLabs Scribe transcript."""
    if isinstance(data, dict) and isinstance(data.get("words"), list):
        words = data["words"]
    elif isinstance(data, dict) and isinstance(data.get("transcripts"), list):  # multichannel
        words = [w for t in data["transcripts"] if isinstance(t, dict)
                 for w in (t.get("words") or []) if isinstance(w, dict)]
    else:
        return None
    timed = [w for w in words if isinstance(w, dict)
             and isinstance(w.get("start"), (int, float))
             and isinstance(w.get("end"), (int, float))
             and w["end"] >= w["start"]]
    spoken = [w for w in timed if w.get("type", "word") == "word" and str(w.get("text", "")).strip()]
    if not spoken or len(timed) < 0.9 * len(words):
        return None
    return timed


def load_transcript(path: str | Path) -> dict:
    """Load and validate a Scribe transcript. Raises ValueError if it isn't one."""
    path = Path(path)
    with path.open(encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if scribe_words(data) is None:
        raise ValueError(f"{path.name} is not an ElevenLabs Scribe transcript (no timed 'words').")
    return data


def transcript_end(data: dict) -> float:
    words = scribe_words(data) or []
    return max((w["end"] for w in words), default=0.0)


def find_transcripts(folder: Path) -> list[Path]:
    found = []
    for p in _walk(folder):
        if p.suffix.lower() != ".json" or p.name == MANIFEST:
            continue
        try:
            if p.stat().st_size > MAX_JSON_BYTES:
                continue
            load_transcript(p)
        except (ValueError, OSError, UnicodeDecodeError):
            continue
        found.append(p)
    return _newest_first(found)


# --------------------------------------------------------------------------- manifest
def manifest_path(folder: Path) -> Path:
    return folder / MANIFEST


def load_studio(folder: str | Path) -> dict:
    path = manifest_path(Path(folder))
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_studio(folder: str | Path, data: dict) -> Path:
    path = manifest_path(Path(folder))
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
    return path


def _rel(path: Path, folder: Path) -> str:
    try:
        return path.resolve().relative_to(folder.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())  # outside the folder: keep the absolute path


def _abs(stored: str, folder: Path) -> Path:
    p = Path(stored)
    return p if p.is_absolute() else folder / p


# --------------------------------------------------------------------------- main logic
def _describe(path: Path, folder: Path) -> dict:
    st = path.stat()
    return {
        "path": _rel(path, folder),
        "size_mb": round(st.st_size / 1_048_576, 1),
        "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
    }


def _check_pair(video: Path, transcript: Path) -> tuple[float | None, float, list[str]]:
    warnings: list[str] = []
    vid_dur = None
    try:
        vid_dur = ffmpeg.duration(video)
    except ffmpeg.FFmpegError as exc:
        warnings.append(f"Could not read the video length ({exc}).")
    t_end = transcript_end(load_transcript(transcript))
    if vid_dur is not None and t_end > vid_dur + DURATION_TOLERANCE:
        warnings.append(
            f"The transcript runs to {t_end:.1f}s but the video is only {vid_dur:.1f}s long. "
            "It may belong to the raw (unedited) recording. Ask the client to confirm."
        )
    return vid_dur, t_end, warnings


def locate(folder: str | Path | None = None, *, video: str | Path | None = None,
           transcript: str | Path | None = None, rechoose: bool = False,
           write: bool = True, data_dir: str | None = None) -> dict:
    folder = Path(folder or Path.cwd()).expanduser().resolve()
    result: dict = {"folder": str(folder)}
    if not folder.is_dir():
        return {**result, "status": "error", "message": f"Folder not found: {folder}"}

    studio = load_studio(folder)
    chosen = studio.get("inputs", {})

    # 1. Reuse an earlier choice unless told otherwise.
    if not rechoose and not video and not transcript and chosen:
        v, t = _abs(chosen.get("video", ""), folder), _abs(chosen.get("transcript", ""), folder)
        if chosen.get("video") and chosen.get("transcript") and v.is_file() and t.is_file():
            reuse = {**result, "status": "ok", "source": MANIFEST,
                     "video": str(v), "transcript": str(t), "warnings": [],
                     "message": "Using the files chosen earlier (studio.json)."}
            if chosen.get("cuts") and _abs(chosen["cuts"], folder).is_file():
                reuse["cuts"] = str(_abs(chosen["cuts"], folder))
            return reuse

    # 2. Video.
    if video:
        v = _abs(str(video), folder)
        if not v.is_file():
            return {**result, "status": "error", "message": f"Video not found: {v}"}
        videos = [v]
    else:
        videos = find_videos(folder)

    # 3. Transcript.
    if transcript:
        t = _abs(str(transcript), folder)
        try:
            load_transcript(t)
        except (ValueError, OSError, json.JSONDecodeError) as exc:
            return {**result, "status": "error", "message": f"Transcript problem: {exc}"}
        transcripts = [t]
    else:
        transcripts = find_transcripts(folder)

    questions = []
    if len(videos) != 1:
        questions.append({
            "field": "video",
            "question": ("I found more than one video. Which one is the final edited video?"
                         if videos else "I could not find an .mp4 or .mov video in this folder. "
                         "Where is the edited video?"),
            "candidates": [_describe(p, folder) for p in videos],
        })
    if len(transcripts) != 1:
        questions.append({
            "field": "transcript",
            "question": ("I found more than one transcript. Which one belongs to the edited video?"
                         if transcripts else "I could not find the ElevenLabs transcript (.json) "
                         "from the editing agent. Where is it?"),
            "candidates": [_describe(p, folder) for p in transcripts],
        })
    if questions:
        return {**result, "status": "ask", "questions": questions,
                "message": "Ask the client, then run again with --video and/or --transcript."}

    v, t = videos[0], transcripts[0]
    vid_dur, t_end, warnings = _check_pair(v, t)

    out = {**result, "status": "ok", "source": "found", "video": str(v),
           "transcript": str(t), "video_seconds": vid_dur, "transcript_seconds": t_end,
           "warnings": warnings, "message": "Found the edited video and transcript."}

    # A transcript longer than the video belongs to the raw recording. If the editing agent
    # left its cuts.json, every word can be moved onto the edited video (common/cuts.py).
    cuts_file = None
    if vid_dur is not None and t_end > vid_dur + DURATION_TOLERANCE:
        cuts_file = cuts.find_cuts(folder)
        if cuts_file:
            out["cuts"] = str(cuts_file)
            out["warnings"] = []
            out["message"] = ("Found the edited video and the transcript of the raw recording. "
                              f"The timings are moved onto the edited video with {cuts_file.name}.")

    if write:
        cfg = config.load(data_dir)
        studio.setdefault("version", 1)
        studio["inputs"] = {
            "video": _rel(v, folder),
            "transcript": _rel(t, folder),
            "chosen_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "video_seconds": vid_dur,
            "transcript_seconds": t_end,
        }
        if cuts_file:
            studio["inputs"]["cuts"] = _rel(cuts_file, folder)
        studio.setdefault("source_language", cfg.source_language)
        studio.setdefault("languages", cfg.languages)
        studio.setdefault("agents", {})
        out["studio_json"] = str(save_studio(folder, studio))
    return out


def main(argv: list[str] | None = None) -> int:
    utf8_console()
    ap = argparse.ArgumentParser(description="Find the edited video + Scribe transcript.")
    ap.add_argument("folder", nargs="?", help="video folder (default: current folder)")
    ap.add_argument("--video", help="use this video file (path or name inside the folder)")
    ap.add_argument("--transcript", help="use this transcript .json")
    ap.add_argument("--rechoose", action="store_true", help="ignore the earlier choice in studio.json")
    ap.add_argument("--no-write", action="store_true", help="don't write studio.json")
    ap.add_argument("--data-dir", help="plugin data folder (for .env)")
    args = ap.parse_args(argv)

    result = locate(args.folder, video=args.video, transcript=args.transcript,
                    rechoose=args.rechoose, write=not args.no_write, data_dir=args.data_dir)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return {"ok": EXIT_OK, "ask": EXIT_ASK}.get(result["status"], EXIT_ERROR)


if __name__ == "__main__":
    sys.exit(main())
