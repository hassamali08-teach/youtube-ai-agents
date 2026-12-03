"""Professional Voice Clone (PVC): a closer copy of the client's voice, from 30+ minutes of speech.

  prepare --for-lang en <file> [...]   level each recording (never cut or joined), MP3 192 kbps
                                       -> <data>/voice/pro-en/NN.mp3 and pro-en.json; counts minutes
  create  --for-lang en --own-voice [--yes]   create the voice in his account and upload the files
                                       (safe to run again: it continues where it stopped)
  status  --for-lang en                verified? trained? on which models?
  train   --for-lang en [--model eleven_v4] [--yes]   start training (after HE verified the voice)
  use     --for-lang en [--model eleven_v4] [--yes]   switch that language to the new voice, only
                                       once it is trained and he approved the samples

Facts (ElevenLabs docs, checked 2026-11-30): 30 minutes is the recommended minimum, 2-3 hours is
best; one speaker, one style, no music or noise (v4 also copies flaws). Creator has 1 PVC slot and
the accent cannot be changed later. The owner verifies it himself on elevenlabs.io (reads a short
text). It can be deleted any time before verification starts. Training takes about 3-24 hours.

Every command prints JSON. Exit codes: 0 ok, 1 error, 2 needs the client (a question or a yes).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import voice as base  # noqa: E402
from common import config, ffmpeg, utf8_console  # noqa: E402

MIN_MINUTES = 30.0    # recommended minimum
GOOD_MINUTES = 60.0
TARGET_DB = -20.5     # middle of the recommended -23..-18 dB RMS
PEAK_LIMIT = 0.708    # -3 dB peak
DEFAULT_MODEL = "eleven_v4"

emit = base.emit


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def state_path(args) -> Path:
    return base.voice_dir(args.data_dir) / f"pro-{args.lang}.json"


def load_state(args) -> dict:
    p = state_path(args)
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def save_state(args, state: dict) -> None:
    p = state_path(args)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def make_client(cfg):
    """ElevenLabs client (tests replace this function with a fake)."""
    return base.make_client(cfg)


# -- prepare ----------------------------------------------------------------------------
def cmd_prepare(args) -> int:
    state = load_state(args)
    if state.get("voice_id"):
        return emit({"status": "ask", "voice_id": state["voice_id"],
                     "message": "A Professional voice was already created from the earlier files. "
                                "Changing them now would mix two sets. Ask Hassam first."}, 2)
    paths = base.input_files(args.files)
    hashes = [base.sha256(p) for p in paths]
    if len(set(hashes)) != len(hashes):
        return emit({"status": "fix", "must_fix": ["The same recording is listed twice."]}, 2)
    folder = base.voice_dir(args.data_dir) / f"pro-{args.lang}"
    folder.mkdir(parents=True, exist_ok=True)
    files = []
    for n, (src, digest) in enumerate(zip(paths, hashes), 1):
        out = folder / f"{n:02d}.mp3"
        # Mono first (32-bit float, so nothing clips), then measure: mixing stereo down after
        # the volume step would add about 3 dB behind the limiter's back.
        mono = folder / f"{n:02d}-mono.wav"
        ffmpeg.run(["-i", src, "-vn", "-ac", "1", "-ar", "44100", "-c:a", "pcm_f32le", mono])
        before = base.analyse(mono)
        # One fixed volume change + a peak limiter: unlike loudnorm it keeps his natural
        # dynamics, and his natural pauses stay in.
        gain = TARGET_DB - before["mean_db"]
        ffmpeg.run(["-i", mono, "-af",
                    f"volume={gain:.2f}dB,alimiter=limit={PEAK_LIMIT}:level=disabled",
                    "-c:a", "libmp3lame", "-b:a", "192k", out])
        mono.unlink()
        after = base.analyse(out)
        files.append({"file": out.name, "source": src.name, "source_sha256": digest,
                      "sha256": base.sha256(out), "seconds": after["seconds"],
                      "mean_db": after["mean_db"], "peak_db": after["peak_db"], "uploaded": False})
    minutes = round(sum(f["seconds"] for f in files) / 60, 1)
    save_state(args, {"language": args.lang, "prepared": now(), "minutes": minutes, "files": files})
    out = {"status": "ok" if minutes >= MIN_MINUTES else "short", "minutes": minutes,
           "minutes_missing": round(max(0.0, MIN_MINUTES - minutes), 1), "folder": str(folder),
           "files": files,
           "listen_check": "Someone must listen: only his voice, only this language, no music, "
                           "noise or echo, and the same speaking style in every file."}
    if minutes < MIN_MINUTES:
        out["message"] = (f"{minutes} minutes is under the recommended minimum of "
                          f"{MIN_MINUTES:.0f}. Ask him to record more.")
    elif minutes < GOOD_MINUTES:
        out["message"] = "Enough to start. 2-3 hours gives the best result."
    return emit(out, 0 if minutes >= MIN_MINUTES else 2)


# -- create + upload --------------------------------------------------------------------
def cmd_create(args) -> int:
    state = load_state(args)
    if not state.get("files"):
        return emit({"status": "ask", "message": "Run prepare with his recordings first."}, 2)
    if state["minutes"] < MIN_MINUTES and not args.allow_short:
        return emit({"status": "short", "minutes": state["minutes"],
                     "message": f"Only {state['minutes']} minutes; {MIN_MINUTES:.0f} is the "
                                "recommended minimum. His plan may have only one Professional "
                                "slot, so record more first."}, 2)
    if not args.own_voice:
        return emit({"status": "ask", "message": "Ask him to confirm in his own words: 'This is my "
                     "own voice and I agree to make a Professional clone of it.' Then add "
                     "--own-voice."}, 2)
    folder = base.voice_dir(args.data_dir) / f"pro-{args.lang}"
    for f in state["files"]:
        path = folder / f["file"]
        if not path.is_file() or base.sha256(path) != f["sha256"]:
            return emit({"status": "fix", "message": f"{f['file']} is missing or was changed "
                                                     "after prepare. Run prepare again."}, 2)
    if state.get("create_started") and not state.get("voice_id"):
        return emit({"status": "ask", "message": "An earlier create stopped before ElevenLabs "
                     "answered, so the voice may already exist. Look in elevenlabs.io -> Voices. "
                     "Do not create a second one; ask Hassam."}, 2)
    uploading = [f["file"] for f in state["files"] if f.get("upload_started") and not f["uploaded"]]
    if uploading:
        return emit({"status": "ask", "files": uploading, "voice_id": state.get("voice_id"),
                     "message": "An earlier upload stopped before ElevenLabs answered, so these "
                                "files may already be there. Check the voice's samples on "
                                "elevenlabs.io before uploading again; ask Hassam."}, 2)
    cfg = config.load(args.data_dir)
    client = make_client(cfg)
    if not state.get("voice_id") and not client.subscription().get("can_use_professional_voice_cloning"):
        return emit({"status": "fix", "message": "This ElevenLabs plan has no Professional voice "
                                                 "cloning. Creator or higher has it."}, 2)
    if not args.yes:
        return emit({"status": "confirm", "minutes": state["minutes"], "name": args.name,
                     "message": "This creates a Professional voice in his ElevenLabs account and "
                                "uploads the recordings. It does not start training. Run again "
                                "with --yes after he agrees."}, 2)
    if not state.get("voice_id"):
        state.update(create_started=now(), name=args.name)
        save_state(args, state)  # saved first: a lost answer must never lead to a second voice
        try:
            voice_id = client.create_pvc(args.name, args.lang,
                                         description="Voice for dubbing his YouTube videos "
                                                     "(youtube-studio)").get("voice_id")
        except Exception as exc:
            if getattr(exc, "rejected", False):  # ElevenLabs said no, so nothing was created
                state.pop("create_started")
                save_state(args, state)
            raise
        if not voice_id:
            return emit({"status": "error", "message": "ElevenLabs gave no voice id. Check "
                                                       "elevenlabs.io -> Voices."}, 1)
        state.update(voice_id=voice_id, created=now(),
                     consent="Client confirmed this is his own voice and agreed to a "
                             "Professional clone of it.")
        save_state(args, state)
    for f in state["files"]:
        if f["uploaded"]:
            continue
        f["upload_started"] = now()
        save_state(args, state)
        try:
            client.add_pvc_samples(state["voice_id"], [folder / f["file"]])
        except Exception as exc:
            if getattr(exc, "rejected", False):
                f.pop("upload_started")
                save_state(args, state)
            raise
        f["uploaded"] = True
        save_state(args, state)
    return emit({"status": "ok", "voice_id": state["voice_id"], "minutes": state["minutes"],
                 "next": "HE must verify it himself on a computer: elevenlabs.io -> Voices -> My "
                         "Voices -> the tick icon next to this draft voice (not Play). If there "
                         "is no tick: three dots -> Edit voice. Then run status, then train."})


# -- status / train / use ---------------------------------------------------------------
def fetch(args) -> tuple[dict, dict, object]:
    state = load_state(args)
    if not state.get("voice_id"):
        return state, {}, None
    client = make_client(config.load(args.data_dir))
    v = client.voice(state["voice_id"])
    tuning = v.get("fine_tuning") or {}
    # For Professional voices is_verified can stay false after he passes (seen live, 2026-11-30);
    # ElevenLabs then sets is_allowed_to_fine_tune.
    verified = bool((v.get("voice_verification") or {}).get("is_verified")
                    or tuning.get("is_allowed_to_fine_tune"))
    info = {"voice_id": state["voice_id"], "name": v.get("name"), "verified": verified,
            "training": tuning.get("state") or {}, "progress": tuning.get("progress") or {},
            "uploaded_all": all(f["uploaded"] for f in state["files"])}
    return state, info, client


NO_VOICE = {"status": "ask", "message": "No Professional voice created yet. Run create first."}


def cmd_status(args) -> int:
    _, info, client = fetch(args)
    return emit({"status": "ok", **info}) if client else emit(NO_VOICE, 2)


def cmd_train(args) -> int:
    state, info, client = fetch(args)
    if not client:
        return emit(NO_VOICE, 2)
    if not info["uploaded_all"]:
        return emit({"status": "fix", **info, "message": "Not every recording is uploaded. Run "
                                                         "create again first."}, 2)
    if not info["verified"]:
        return emit({"status": "ask", **info, "message": "He must verify the voice first: "
                     "My Voices -> the tick icon next to this draft voice."}, 2)
    current = info["training"].get(args.model, "not_started")
    if current not in ("not_started", "failed"):
        return emit({"status": "ok", **info, "message": f"Training on {args.model}: {current}."})
    if not args.yes:
        return emit({"status": "confirm", **info, "message": f"Start training on {args.model}? It "
                     "takes about 3-24 hours. Run again with --yes."}, 2)
    client.train_pvc(state["voice_id"], args.model)
    state.setdefault("training_started", {})[args.model] = now()
    save_state(args, state)
    return emit({"status": "ok", "voice_id": state["voice_id"], "model": args.model,
                 "next": "Check with status later. When it says fine_tuned, make samples with "
                         "voice.py sample --voice <id> and let him choose."})


def cmd_use(args) -> int:
    state, info, client = fetch(args)
    if not client:
        return emit(NO_VOICE, 2)
    if info["training"].get(args.model) != "fine_tuned":
        return emit({"status": "ask", **info, "message": f"Not trained on {args.model} yet. The "
                                                         "current voice stays in use."}, 2)
    cfg = config.load(args.data_dir)
    code = args.lang.upper()
    if not args.yes:
        return emit({"status": "confirm", "new_voice": state["voice_id"], "model": args.model,
                     "current_voice": cfg.voice_for(args.lang),
                     "message": "Has he listened to the samples and approved this voice? Then run "
                                "again with --yes."}, 2)
    env_file = cfg.env_file or config.default_env_path(args.data_dir)
    state["previous_voice"] = {"voice_id": cfg.voice_for(args.lang),
                               "model": cfg.model_for(args.lang), "replaced": now()}
    save_state(args, state)
    config.set_env_value(env_file, f"ELEVENLABS_VOICE_ID_{code}", state["voice_id"])
    config.set_env_value(env_file, f"ELEVENLABS_MODEL_ID_{code}", args.model)
    return emit({"status": "ok", "voice_id": state["voice_id"], "model": args.model,
                 "language": args.lang, "previous_voice": state["previous_voice"]})


def main(argv: list[str] | None = None) -> int:
    utf8_console()
    ap = argparse.ArgumentParser(description="Professional Voice Clone from 30+ minutes of speech")
    sub = ap.add_subparsers(dest="cmd", required=True)
    commands = {"prepare": cmd_prepare, "create": cmd_create, "status": cmd_status,
                "train": cmd_train, "use": cmd_use}
    for name in commands:
        p = sub.add_parser(name)
        p.add_argument("--data-dir", help="plugin data folder (.env, voice/)")
        p.add_argument("--for-lang", dest="lang", required=True,
                       type=lambda s: s.strip().lower(), help="language he speaks, e.g. en")
        if name == "prepare":
            p.add_argument("files", nargs="+", help="recordings (audio or video)")
        if name == "create":
            p.add_argument("--name", default="Aklilu Professional (YouTube Studio)")
            p.add_argument("--own-voice", action="store_true",
                           help="he confirmed it is his own voice and agrees")
            p.add_argument("--allow-short", action="store_true",
                           help="Hassam only: continue under 30 minutes")
        if name in ("train", "use"):
            p.add_argument("--model", default=DEFAULT_MODEL)
        if name in ("create", "train", "use"):
            p.add_argument("--yes", action="store_true")
    args = ap.parse_args(argv)
    try:
        return commands[args.cmd](args)
    except (ffmpeg.FFmpegError, OSError, ValueError, KeyError) as exc:
        return emit({"status": "error", "message": str(exc)}, 1)
    except Exception as exc:  # ElevenLabsError: show plainly, no traceback
        if type(exc).__name__ == "ElevenLabsError":
            return emit({"status": "error", "message": str(exc)}, 1)
        raise


if __name__ == "__main__":
    sys.exit(main())
