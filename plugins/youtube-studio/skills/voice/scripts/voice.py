"""Voice clone helper: turn the client's own recording into his ElevenLabs voice clone.

  check   <file> [<file> ...]           check the recording(s): length, loudness, pauses
  prepare <file> [<file> ...]           make one clean sample: shorter pauses, even loudness,
                                        max 170 s, MP3 192 kbps -> <data>/voice/sample.mp3
  account                               can this ElevenLabs plan clone a voice? free voice slots?
  clone   --own-voice [--yes]           upload the sample, save ELEVENLABS_VOICE_ID in .env,
                                        keep a consent record in <data>/voice/consent.json
  sample  [--lang en,ar,am] [--yes]     speak a short test line per language in the new voice
                                        -> <data>/voice/test-<lang>.mp3 to listen to
  list                                  his own voices in ElevenLabs + which languages use them
  connect --voice ID [--for-lang en] [--model M] [--clone-strength 0.5] [--yes]
                                        use a voice that already exists (e.g. on a new PC)

Files can be audio (mp3, m4a, wav) or video (mp4, mov): only the sound is used.
Recording guidance (ElevenLabs docs, checked 2026-11-28): 1-2 minutes of clean speech, one
speaker, no music or echo; more than 3 minutes does not help. Upload: POST /v1/voices/add.

Every command prints JSON. Exit codes: 0 ok, 1 error, 2 needs the client (a question or a yes).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

from common import config, ffmpeg, utf8_console  # noqa: E402

MIN_TOTAL = 60.0      # ElevenLabs: at least 1 minute
GOOD_TOTAL = 90.0     # 1-2 minutes is the sweet spot
MAX_SAMPLE = 170.0    # more than ~3 minutes does not help and can hurt stability
MIN_FILE = 5.0        # each file at least 5 s
QUIET_DB = -35.0      # mean volume below this: very quiet (we even it out, but noise rises too)
CLIP_DB = -0.1        # max volume at 0 dB: probably distorted
PAUSE_SHARE = 0.30    # more than 30 % silence: long pauses (we shorten them)

SAMPLE_TEXT = {
    "en": "Hello, and welcome back to the channel. Today we talk about how to start a small "
          "business with very little money.",
    "ar": "مرحبًا بكم من جديد في القناة. اليوم نتحدث عن كيفية بدء مشروع صغير بمال قليل جدًا.",
    "am": "ሰላም፣ እንኳን ወደ ቻናሉ በድጋሚ በደህና መጡ። ዛሬ በጣም ትንሽ ገንዘብ ትንሽ ንግድ እንዴት "
          "መጀመር እንደሚቻል እንነጋገራለን።",
}


def emit(data: dict, code: int = 0) -> int:
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return code


def voice_dir(data_dir: str | None) -> Path:
    if data_dir and "${" not in str(data_dir):
        base = Path(data_dir).expanduser()
    else:
        base = config.default_env_path(data_dir).parent
    return base / "voice"


def lang_suffix(args) -> str:
    """'' for the main voice, '-en' for a language-specific voice (e.g. English in his own accent)."""
    lang = (getattr(args, "lang_voice", None) or "").strip().lower()
    return f"-{lang}" if lang else ""


def voice_key(args) -> str:
    lang = (getattr(args, "lang_voice", None) or "").strip().upper()
    return f"ELEVENLABS_VOICE_ID_{lang}" if lang else "ELEVENLABS_VOICE_ID"


def make_client(cfg):
    """ElevenLabs client (tests replace this function with a fake)."""
    from common.elevenlabs import ElevenLabs
    return ElevenLabs.from_config(cfg)


# -- check ------------------------------------------------------------------------------
def analyse(path: Path) -> dict:
    seconds = ffmpeg.duration(path)
    vol = ffmpeg.run(["-i", path, "-vn", "-af", "volumedetect", "-f", "null", "-"], quiet=False).stderr
    mean = re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", vol)
    peak = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", vol)
    sil = ffmpeg.run(["-i", path, "-vn", "-af", "silencedetect=noise=-40dB:d=1", "-f", "null", "-"],
                     quiet=False).stderr
    silence = sum(float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", sil))
    to_db = lambda m: float(m.group(1)) if m and m.group(1) != "-inf" else -99.0  # noqa: E731
    return {"file": str(path), "seconds": round(seconds, 1), "mean_db": to_db(mean),
            "peak_db": to_db(peak), "pause_share": round(silence / seconds, 2) if seconds else 1.0}


def problems(files: list[dict]) -> tuple[list[str], list[str]]:
    """(must_fix, notes) in plain words for the client."""
    must, notes = [], []
    total = sum(f["seconds"] for f in files)
    if total < MIN_TOTAL:
        must.append(f"The recording is {total:.0f} seconds. ElevenLabs needs at least 1 minute "
                    "(1 to 2 minutes is best). Please record a little more.")
    elif total < GOOD_TOTAL:
        notes.append(f"{total:.0f} seconds is enough. 1.5 to 2 minutes gives an even better clone.")
    if total > MAX_SAMPLE:
        notes.append(f"{total / 60:.1f} minutes recorded: only the first {MAX_SAMPLE / 60:.1f} "
                     "minutes of speech are used (more does not help).")
    for f in files:
        name = Path(f["file"]).name
        if f["seconds"] < MIN_FILE:
            must.append(f"{name} is shorter than 5 seconds. Leave it out or record it again.")
        if f["mean_db"] < QUIET_DB:
            notes.append(f"{name} is very quiet. It will be made louder, but please record close "
                         "to the microphone next time.")
        if f["peak_db"] >= CLIP_DB:
            notes.append(f"{name} reaches full volume and may sound distorted. If it crackles, "
                         "record again a little further from the microphone.")
        if f["pause_share"] > PAUSE_SHARE:
            notes.append(f"{name} has long pauses ({f['pause_share']:.0%} silence). They will be "
                         "shortened automatically.")
    return must, notes


def input_files(names: list[str]) -> list[Path]:
    paths = [Path(n).expanduser().resolve() for n in names]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        raise FileNotFoundError("File not found: " + ", ".join(missing))
    return paths


def cmd_check(args) -> int:
    files = [analyse(p) for p in input_files(args.files)]
    must, notes = problems(files)
    return emit({"status": "fix" if must else "ok",
                 "total_seconds": round(sum(f["seconds"] for f in files), 1),
                 "files": files, "must_fix": must, "notes": notes,
                 "listen_check": "Ask the client: is it only your voice, with no music, TV, "
                                 "echo or other people talking?"}, 2 if must else 0)


# -- prepare ----------------------------------------------------------------------------
def cmd_prepare(args) -> int:
    paths = input_files(args.files)
    files = [analyse(p) for p in paths]
    must, notes = problems(files)
    if must:
        return emit({"status": "fix", "must_fix": must, "notes": notes}, 2)
    out = voice_dir(args.data_dir) / f"sample{lang_suffix(args)}.mp3"
    out.parent.mkdir(parents=True, exist_ok=True)
    chains = "".join(f"[{i}:a:0]aformat=sample_rates=44100:channel_layouts=mono[a{i}];"
                     for i in range(len(paths)))
    joined = "".join(f"[a{i}]" for i in range(len(paths)))
    graph = (chains + f"{joined}concat=n={len(paths)}:v=0:a=1[c];"
             # Even out loudness first, so pauses are found the same way in quiet recordings.
             # silenceremove + loudnorm leave broken timestamps: renumber them, then cut.
             "[c]loudnorm=I=-20:TP=-3:LRA=11,aresample=44100,asetpts=N/SR/TB,"
             "silenceremove=start_periods=1:start_threshold=-50dB:"
             "stop_periods=-1:stop_duration=0.7:stop_threshold=-50dB:stop_silence=0.4,"
             f"asetpts=N/SR/TB,atrim=end={MAX_SAMPLE}[out]")
    cmd: list = []
    for p in paths:
        cmd += ["-i", p]
    cmd += ["-filter_complex", graph, "-map", "[out]", "-ac", "1", "-c:a", "libmp3lame",
            "-b:a", "192k", out]
    ffmpeg.run(cmd)
    if not out.is_file() or out.stat().st_size < 10_000:
        return emit({"status": "fix", "must_fix": ["Nothing was left after removing the silence. "
                     "The recording seems empty or far too quiet. Please record again."]}, 2)
    final = analyse(out)
    return emit({"status": "ok", "sample": str(out), "sample_seconds": final["seconds"],
                 "sample_mean_db": final["mean_db"], "notes": notes,
                 "next": "Let the client listen to the sample. If it sounds clean, run: account, "
                         "then clone."})


# -- account ----------------------------------------------------------------------------
def account_info(client) -> dict:
    sub = client.subscription()
    used, limit = sub.get("voice_slots_used"), sub.get("voice_limit")
    return {"plan": sub.get("tier"),
            "can_clone": bool(sub.get("can_use_instant_voice_cloning")),
            "voice_slots_used": used, "voice_limit": limit,
            "slots_full": used is not None and limit is not None and used >= limit,
            "credits_left": (sub.get("character_limit") or 0) - (sub.get("character_count") or 0)}


def cmd_account(args) -> int:
    cfg = config.load(args.data_dir)
    info = account_info(make_client(cfg))
    msg = []
    if not info["can_clone"]:
        msg.append("This ElevenLabs plan cannot clone a voice. The Starter plan or higher can.")
    if info["slots_full"]:
        msg.append("All voice slots are used. Delete a voice you don't need in ElevenLabs first.")
    return emit({"status": "fix" if msg else "ok", **info, "must_fix": msg}, 2 if msg else 0)


# -- clone ------------------------------------------------------------------------------
def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cmd_clone(args) -> int:
    cfg = config.load(args.data_dir)
    sample = voice_dir(args.data_dir) / f"sample{lang_suffix(args)}.mp3"
    key = voice_key(args)
    if not sample.is_file():
        return emit({"status": "ask", "message": "No voice sample yet. Run prepare with the "
                                                 "client's recording first."}, 2)
    if cfg.get(key) and not args.replace:
        return emit({"status": "ask", "voice_id": cfg.get(key),
                     "message": "A voice is already connected. Only make a new one if the client "
                                "asks (then add --replace)."}, 2)
    if not args.own_voice:
        return emit({"status": "ask", "message": "Ask the client to confirm in his own words: "
                     "'This is my own voice and I agree to clone it for my YouTube videos.' "
                     "Then run clone again with --own-voice."}, 2)
    client = make_client(cfg)
    info = account_info(client)
    if not info["can_clone"] or info["slots_full"]:
        return emit({"status": "fix", **info, "message": "Fix the ElevenLabs plan first "
                     "(see the account command)."}, 2)
    if not args.yes:
        return emit({"status": "confirm", "sample": str(sample), "name": args.name,
                     "message": "This uploads the sample to the client's ElevenLabs account and "
                                "creates his voice. It uses no speech credits. Run again with "
                                "--yes after he agrees."}, 2)
    result = client.add_voice(args.name, [sample],
                              description="Voice for dubbing his YouTube videos (youtube-studio)",
                              remove_background_noise=args.remove_noise)
    voice_id = result.get("voice_id")
    if not voice_id:
        return emit({"status": "error", "message": f"ElevenLabs gave no voice id: {result}"}, 1)
    env_file = cfg.env_file or config.default_env_path(args.data_dir)
    config.set_env_value(env_file, key, voice_id)
    record = {"date": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "voice_name": args.name, "voice_id": voice_id,
              "statement": "Client confirmed this is his own voice and agreed to clone it "
                           "for his YouTube videos.",
              "sample_sha256": sha256(sample), "remove_background_noise": args.remove_noise}
    (sample.parent / f"consent{lang_suffix(args)}.json").write_text(json.dumps(record, indent=2),
                                                                   encoding="utf-8")
    out = {"status": "ok", "voice_id": voice_id, "saved_as": key, "saved_in": str(env_file),
           "requires_verification": bool(result.get("requires_verification"))}
    if out["requires_verification"]:
        out["message"] = ("ElevenLabs wants to verify the voice. Open elevenlabs.io → Voices, "
                          "find the new voice and follow the verify steps (read a short text).")
    return emit(out)


# -- list / connect ---------------------------------------------------------------------
def cmd_list(args) -> int:
    cfg = config.load(args.data_dir)
    client = make_client(cfg)
    rows = []
    for v in client.own_voices():
        vid = v.get("voice_id")
        row = {"name": v.get("name"), "voice_id": vid, "type": v.get("category"),
               "used_for": [lang for lang in cfg.languages if cfg.voice_for(lang) == vid]}
        if v.get("category") == "professional":
            state = (v.get("fine_tuning") or {}).get("state") or {}
            row["trained_on"] = sorted(m for m, s in state.items() if s == "fine_tuned")
        rows.append(row)
    return emit({"status": "ok", "voices": rows,
                 "languages": {lang: {"voice": cfg.voice_for(lang) or None, "model": cfg.model_for(lang)}
                               for lang in cfg.languages}})


def cmd_connect(args) -> int:
    cfg = config.load(args.data_dir)
    lang = (args.lang_voice or "").strip().lower()
    if (args.model or args.clone_strength is not None) and not lang:
        return emit({"status": "ask", "message": "--model and --clone-strength need --for-lang. The main "
                     "model must also speak the other languages (Multilingual v2 does not speak Amharic)."}, 2)
    client = make_client(cfg)
    found = next((v for v in client.own_voices() if v.get("voice_id") == args.voice), None)
    if not found:
        return emit({"status": "fix", "message": "That voice is not one of the voices made in this "
                     "ElevenLabs account. Run list, and check the key is from the right account."}, 2)
    model = args.model or cfg.model_for(lang or None)
    if not client.trained_on(found, model):
        return emit({"status": "fix", "voice": found.get("name"), "model": model,
                     "message": f"This Professional voice is not trained on {model}. Run list and "
                                "choose a model from its trained_on."}, 2)
    changes = {voice_key(args): args.voice}
    if args.model:
        changes[f"ELEVENLABS_MODEL_ID_{lang.upper()}"] = args.model
    if args.clone_strength is not None:
        if not model.startswith("eleven_v4") or found.get("category") != "professional":
            return emit({"status": "fix", "message": "Clone Strength only works with a Professional voice "
                         "on eleven_v4."}, 2)
        changes[f"ELEVENLABS_CLONE_STRENGTH_{lang.upper()}"] = f"{max(0.0, min(1.0, args.clone_strength)):g}"
    before = {k: cfg.get(k) for k in changes}
    info = {"voice": found.get("name"), "for": lang or "main voice", "model": model,
            "changes": changes, "before": before}
    if all(before[k] == v for k, v in changes.items()):
        return emit({"status": "ok", **info, "message": "Already connected. Nothing changed."})
    if not args.yes:
        return emit({"status": "confirm", **info, "message": "This only changes his settings file: "
                     "nothing in ElevenLabs changes and no credits are used. Run again with --yes "
                     "after he agrees."}, 2)
    env_file = cfg.env_file or config.default_env_path(args.data_dir)
    for key, value in changes.items():
        config.set_env_value(env_file, key, value)
    return emit({"status": "ok", **info, "saved_in": str(env_file)})


# -- sample -----------------------------------------------------------------------------
def cmd_sample(args) -> int:
    cfg = config.load(args.data_dir)
    voice_id = cfg.get("ELEVENLABS_VOICE_ID")
    if not voice_id:
        return emit({"status": "ask", "message": "No voice connected yet. Run clone first."}, 2)
    langs = config.parse_languages(args.lang) if args.lang else cfg.languages
    if args.text and len(langs) != 1:
        return emit({"status": "ask", "message": "--text needs exactly one language (--lang)."}, 2)
    texts = {lang: args.text or SAMPLE_TEXT.get(lang, SAMPLE_TEXT["en"]) for lang in langs}
    credits = sum(len(t) for t in texts.values())
    if not args.yes:
        return emit({"status": "confirm", "languages": langs, "estimated_credits": credits,
                     "message": f"A short test line per language uses about {credits} credits."}, 2)
    from common.elevenlabs import DEFAULT_MODEL
    client = make_client(cfg)
    made, used = {}, {}
    for lang, text in texts.items():
        # per language (e.g. an English Professional clone); --voice/--model override for tests
        voice = args.voice or cfg.voice_for(lang)
        model = args.model or cfg.model_for(lang, DEFAULT_MODEL)
        settings = cfg.voice_settings_for(lang, model)
        if args.clone_strength is not None:
            settings = {"clone_strength": max(0.0, min(1.0, args.clone_strength))}
        if not model.startswith("eleven_v4"):
            settings = None  # Clone Strength only exists on v4
        tag = f"-{args.tag}" if args.tag else ""
        out = voice_dir(args.data_dir) / f"test-{lang}{tag}.mp3"
        client.tts(text, voice, out, model_id=model, language_code=lang, voice_settings=settings)
        made[lang] = str(out)
        used[lang] = {"voice": voice, "model": model, "settings": settings}
    return emit({"status": "ok", "files": made, "used": used, "credits_used": credits,
                 "listen_check": "Ask the client: does this sound like you?"})


def main(argv: list[str] | None = None) -> int:
    utf8_console()
    ap = argparse.ArgumentParser(description="Voice clone from the client's own recording")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "prepare", "account", "clone", "sample", "list", "connect"):
        p = sub.add_parser(name)
        p.add_argument("--data-dir", help="plugin data folder (.env, voice/)")
        if name in ("check", "prepare"):
            p.add_argument("files", nargs="+", help="recording(s): audio or video files")
        if name in ("prepare", "clone", "connect"):
            p.add_argument("--for-lang", dest="lang_voice",
                           help="make a separate voice for one language, e.g. en (from his English "
                                "speech, so English keeps his own accent); saved as ELEVENLABS_VOICE_ID_EN")
        if name == "clone":
            p.add_argument("--name", default="Aklilu (YouTube Studio)")
            p.add_argument("--own-voice", action="store_true",
                           help="the client confirmed it is his own voice and agrees")
            p.add_argument("--replace", action="store_true")
            p.add_argument("--remove-noise", action="store_true",
                           help="let ElevenLabs remove background hum/noise (only if you hear some)")
            p.add_argument("--yes", action="store_true")
        if name == "connect":
            p.add_argument("--voice", required=True, help="voice id from the list command")
            p.add_argument("--model", help="model for this language, e.g. eleven_v4")
            p.add_argument("--clone-strength", type=float,
                           help="0-1, Professional voice on eleven_v4 only (Accent 1 = 0.5)")
            p.add_argument("--yes", action="store_true")
        if name == "sample":
            p.add_argument("--lang", help="comma-separated, default: TARGET_LANGUAGES")
            p.add_argument("--voice", help="test another voice id (e.g. a new English clone)")
            p.add_argument("--model", help="test another model (e.g. eleven_v3)")
            p.add_argument("--text", help="say this instead of the standard line (one language)")
            p.add_argument("--clone-strength", type=float, help="0-1, Professional clones on v4")
            p.add_argument("--tag", help="added to the file name, e.g. v4-cs50")
            p.add_argument("--yes", action="store_true")
    args = ap.parse_args(argv)
    try:
        return {"check": cmd_check, "prepare": cmd_prepare, "account": cmd_account,
                "clone": cmd_clone, "sample": cmd_sample,
                "list": cmd_list, "connect": cmd_connect}[args.cmd](args)
    except (ffmpeg.FFmpegError, FileNotFoundError, ValueError, KeyError) as exc:
        return emit({"status": "error", "message": str(exc)}, 1)
    except Exception as exc:  # ElevenLabsError and friends: show plainly, no traceback
        if type(exc).__name__ == "ElevenLabsError":
            return emit({"status": "error", "message": str(exc)}, 1)
        raise


if __name__ == "__main__":
    sys.exit(main())
