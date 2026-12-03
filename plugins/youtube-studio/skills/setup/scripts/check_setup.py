"""youtube-studio setup check: everything the agents need on the client's PC.

Checks Python, ffmpeg/ffprobe, the Noto Sans Ethiopic font, pip packages, the .env
file and its keys, and (if a key is present) that ElevenLabs accepts it.
Prints plain-English results with numbered Windows fixes.

  python check_setup.py [--data-dir DIR] [--create-env] [--install-packages]
                        [--offline] [--json]

Exit code 0 = nothing blocking, 1 = at least one problem must be fixed.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from importlib import metadata
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

from common import config, ffmpeg, utf8_console  # noqa: E402

MIN_PYTHON = (3, 10)
REQUIREMENTS = PLUGIN_ROOT / "requirements.txt"
PACKAGES = {"python-dotenv": "python-dotenv", "requests": "requests", "Pillow": "Pillow"}
IS_WINDOWS = os.name == "nt"

OK, WARN, FAIL = "ok", "warn", "fail"
ICON = {OK: "✅", WARN: "⚠️ ", FAIL: "❌"}


@dataclass
class Check:
    name: str
    status: str
    detail: str
    fix: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- checks
def check_python() -> Check:
    v = sys.version_info
    text = f"Python {v.major}.{v.minor}.{v.micro}"
    if (v.major, v.minor) >= MIN_PYTHON:
        return Check("Python", OK, text)
    return Check("Python", FAIL, f"{text} is too old (need 3.10 or newer).", [
        "Open the Start menu, type PowerShell and open it.",
        "Paste: winget install -e --id Python.Python.3.12  and press Enter.",
        "Close and reopen Claude, then run /youtube-studio:setup again.",
    ])


def check_ffmpeg() -> Check:
    missing = [t for t in ("ffmpeg", "ffprobe") if not ffmpeg.which(t)]
    if not missing:
        ver = (ffmpeg.version() or "").replace("ffmpeg version ", "").split(" ")[0]
        return Check("ffmpeg", OK, f"ffmpeg {ver} found")
    return Check("ffmpeg", FAIL, f"Not found: {', '.join(missing)} (needed to cut and edit video).", [
        "Open the Start menu, type PowerShell and open it.",
        "Paste: winget install -e --id Gyan.FFmpeg  and press Enter. Wait until it says Successfully installed.",
        "Close Claude completely and open it again (so it sees ffmpeg), then run /youtube-studio:setup again.",
    ])


def _font_dirs() -> list[Path]:
    dirs = []
    if IS_WINDOWS:
        dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    else:
        home = Path.home()
        dirs += [home / "Library/Fonts", Path("/Library/Fonts"), Path("/usr/share/fonts"),
                 Path("/usr/local/share/fonts"), home / ".local/share/fonts", home / ".fonts"]
    return dirs


def find_ethiopic_fonts() -> list[Path]:
    found = []
    for d in _font_dirs():
        if not d.is_dir():
            continue
        for p in d.rglob("*"):
            key = p.name.lower().replace(" ", "").replace("-", "").replace("_", "")
            if p.suffix.lower() in {".ttf", ".otf"} and "notosansethiopic" in key:
                found.append(p)
    return found


def check_font() -> Check:
    fonts = find_ethiopic_fonts()
    if fonts:
        return Check("Noto Sans Ethiopic font", OK, f"Installed ({len(fonts)} file(s), e.g. {fonts[0].name})")
    from common.fonts import find_geez_font
    fallback = find_geez_font()
    status = WARN if fallback else FAIL
    detail = (f"Not installed. Using the Windows font {fallback.family} for Tigrinya for now; "
              "Noto Sans Ethiopic looks better on Shorts and thumbnails." if fallback else
              "Not installed. Without it, Tigrinya text on Shorts and thumbnails shows as boxes.")
    return Check("Noto Sans Ethiopic font", status, detail, [
        "Open this page in your browser: https://fonts.google.com/noto/specimen/Noto+Sans+Ethiopic",
        "Click 'Get font', then 'Download all'. Open the downloaded .zip file.",
        "Open the 'static' folder, select all the .ttf files, right-click and choose 'Install for all users'.",
        "Run /youtube-studio:setup again.",
    ])


def check_packages() -> Check:
    missing = []
    for dist in PACKAGES:
        try:
            metadata.version(dist)
        except metadata.PackageNotFoundError:
            missing.append(dist)
    if not missing:
        return Check("Python packages", OK, ", ".join(f"{d} {metadata.version(d)}" for d in PACKAGES))
    return Check("Python packages", FAIL, f"Missing: {', '.join(missing)}", [
        "Say 'yes' when Claude offers to install them for you, or:",
        f'Open PowerShell and paste: "{sys.executable}" -m pip install -r "{REQUIREMENTS}"',
    ])


def check_env(data_dir: str | None) -> tuple[Check, config.Config]:
    cfg = config.load(data_dir)
    target = config.default_env_path(data_dir)
    if not cfg.env_file:
        return Check("Settings file (.env)", FAIL, f"Not created yet. It should be at: {target}", [
            "Say 'yes' when Claude offers to create it for you.",
            f'Then open it with Notepad: notepad "{target}"',
            "Paste your keys after the = signs, save (Ctrl+S) and close Notepad.",
            "Run /youtube-studio:setup again.",
        ]), cfg

    missing = cfg.missing_required()
    later = cfg.missing_later()
    langs = ", ".join(config.language_name(c) for c in cfg.languages)
    detail = f"{cfg.env_file}  |  languages: {langs}"
    if missing:
        return Check("Settings file (.env)", FAIL, f"{detail}  |  missing: {', '.join(missing)}", [
            f'Open the file with Notepad: notepad "{cfg.env_file}"',
            "ELEVENLABS_API_KEY: open elevenlabs.io/app/settings/api-keys, create a key "
            "and paste it after the = sign.",
            "Save (Ctrl+S), close Notepad and run /youtube-studio:setup again.",
        ]), cfg
    new_keys = missing_template_keys(cfg.env_file)
    if new_keys:
        return Check("Settings file (.env)", WARN,
                     f"{detail}  |  {len(new_keys)} new settings from an update are not in your file yet", [
            "Say 'yes' when Claude offers to add them (your existing values are kept).",
        ]), cfg
    if later:
        notes = "; ".join(f"{k} ({why})" for k, why in later.items())
        return Check("Settings file (.env)", WARN, f"{detail}  |  not filled yet: {notes}"), cfg
    return Check("Settings file (.env)", OK, detail), cfg


def _template_blocks() -> list[tuple[str, list[str]]]:
    """(KEY, lines incl. the comment lines just above it) from .env.example."""
    blocks, comments = [], []
    for line in config.ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s.startswith("#") or not s:
            comments = comments + [line] if s else []
            continue
        if "=" in s:
            blocks.append((s.split("=", 1)[0].strip(), comments + [line]))
        comments = []
    return blocks


def _keys_in(path: Path) -> set[str]:
    keys = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            keys.add(s.split("=", 1)[0].replace("export ", "").strip())
    return keys


def missing_template_keys(env_file: Path | None) -> list[str]:
    if not env_file or not env_file.is_file():
        return []
    have = _keys_in(env_file)
    return [k for k, _ in _template_blocks() if k not in have]


def check_elevenlabs(cfg: config.Config) -> Check:
    try:
        from common.elevenlabs import ElevenLabs, ElevenLabsError
    except ImportError:
        return Check("ElevenLabs account", WARN, "Skipped: install the Python packages first.")
    try:
        client = ElevenLabs(cfg.require("ELEVENLABS_API_KEY"), timeout=20, retries=1)
        sub = client.subscription()
    except ElevenLabsError as exc:
        return Check("ElevenLabs account", FAIL, str(exc), [
            "On elevenlabs.io open your profile, then 'API Keys'.",
            "Create a new key (allow Text to Speech, Voices and User read access) and paste it into the .env file.",
        ])
    except Exception as exc:  # network etc.
        return Check("ElevenLabs account", WARN, f"Could not reach ElevenLabs: {exc}")

    tier = sub.get("tier", "unknown")
    used, limit = sub.get("character_count"), sub.get("character_limit")
    detail = f"Plan: {tier}"
    if isinstance(used, int) and isinstance(limit, int):
        detail += f"  |  characters used this month: {used:,} of {limit:,}"
    can_clone = sub.get("can_use_instant_voice_cloning") or sub.get("can_use_professional_voice_cloning")
    voice_id = cfg.get("ELEVENLABS_VOICE_ID")
    if voice_id:
        try:
            if not client.voice_exists(voice_id):
                return Check("ElevenLabs account", FAIL, f"{detail}  |  voice ID not found in this account", [
                    "On elevenlabs.io open 'Voices', click your cloned voice, copy its Voice ID "
                    "and paste it after ELEVENLABS_VOICE_ID= in the .env file.",
                ])
            detail += "  |  cloned voice found"
        except Exception as exc:
            return Check("ElevenLabs account", WARN, f"{detail}  |  could not check the voice: {exc}")
    if can_clone is False:
        return Check("ElevenLabs account", WARN, f"{detail}  |  this plan cannot clone voices yet", [
            "Wait for Hassam to confirm which ElevenLabs plan you need before upgrading.",
        ])
    return Check("ElevenLabs account", OK, detail)


def check_voices(cfg: config.Config) -> Check | None:
    """Does every dubbing language use a voice from this account, on a model it is trained on?"""
    name = "Voice for each language"
    try:
        from common.elevenlabs import ElevenLabs
        client = ElevenLabs(cfg.require("ELEVENLABS_API_KEY"), timeout=20, retries=1)
        everything = {v.get("voice_id"): v for v in client.voices()}
        own = client.own_voices()
    except Exception:  # a key or network problem is already reported by check_elevenlabs
        return None
    used = {lang: cfg.voice_for(lang) for lang in cfg.languages}
    if not any(used.values()) and not own:
        return None  # no voice made yet: check_env already says so
    parts, problems = [], []
    for lang, voice_id in used.items():
        label, model = config.language_name(lang), cfg.model_for(lang)
        voice = everything.get(voice_id)
        if not voice:
            problems.append(f"{label}: " + ("its voice is not in this ElevenLabs account" if voice_id
                                            else "no voice connected"))
        elif not client.trained_on(voice, model):
            problems.append(f"{label}: '{voice.get('name')}' is not trained on {model}")
        else:
            strength = (cfg.voice_settings_for(lang, model) or {}).get("clone_strength")
            extra = f", Clone Strength {strength:g}" if strength is not None else ""
            parts.append(f"{label}: {voice.get('name')} ({model}{extra})")
    fix = ["In Claude, type /youtube-studio:voice and say: connect my existing voices."]
    if problems:
        return Check(name, FAIL, "; ".join(problems), fix)
    unused = [v.get("name") for v in own if v.get("category") == "professional"
              and v.get("voice_id") not in used.values()]
    if unused:
        return Check(name, WARN, f"{'; '.join(parts)}  |  Professional voice not used yet: "
                                 f"{', '.join(unused)}", fix)
    return Check(name, OK, "; ".join(parts))


# --------------------------------------------------------------------------- actions
def create_env(data_dir: str | None) -> Path:
    """Create the .env from the template, or add settings that are new in the template.

    Existing values are never changed.
    """
    target = config.default_env_path(data_dir)
    if target.exists():
        have = _keys_in(target)
        added = [lines for key, lines in _template_blocks() if key not in have]
        if added:
            text = target.read_text(encoding="utf-8").rstrip("\n")
            text += "\n\n# --- Added by setup (new settings from a plugin update) ---\n"
            text += "\n".join("\n".join(b) for b in added) + "\n"
            target.write_text(text, encoding="utf-8")
            print(f"Added {len(added)} new settings to your file (existing values kept).")
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(config.ENV_EXAMPLE, target)
    return target


def install_packages() -> int:
    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "-r", str(REQUIREMENTS)]
    print("Installing Python packages ...", flush=True)
    return subprocess.run(cmd).returncode


# --------------------------------------------------------------------------- output
def run_checks(data_dir: str | None, offline: bool) -> list[Check]:
    checks = [check_python(), check_ffmpeg(), check_font(), check_packages()]
    env_check, cfg = check_env(data_dir)
    checks.append(env_check)
    if not offline and cfg.get("ELEVENLABS_API_KEY"):
        checks.append(check_elevenlabs(cfg))
        voices = check_voices(cfg)
        if voices:
            checks.append(voices)
    return checks


def print_report(checks: list[Check]) -> None:
    print(f"YouTube Studio setup check ({platform.system()} {platform.release()})\n")
    for c in checks:
        print(f"{ICON[c.status]} {c.name}: {c.detail}")
    problems = [c for c in checks if c.fix and c.status != OK]
    if problems:
        print("\nHow to fix:")
        for c in problems:
            print(f"\n{c.name}")
            for i, step in enumerate(c.fix, 1):
                print(f"  {i}. {step}")
    fails = sum(c.status == FAIL for c in checks)
    warns = sum(c.status == WARN for c in checks)
    print()
    if fails:
        print(f"Result: {fails} thing(s) to fix before the agents can run.")
    elif warns:
        print("Result: ready. The warnings above can be fixed later.")
    else:
        print("Result: everything is ready.")


def main(argv: list[str] | None = None) -> int:
    utf8_console()
    ap = argparse.ArgumentParser(description="Check the youtube-studio setup.")
    ap.add_argument("--data-dir", help="plugin data folder (pass ${CLAUDE_PLUGIN_DATA})")
    ap.add_argument("--create-env", action="store_true", help="create .env from .env.example if missing")
    ap.add_argument("--install-packages", action="store_true", help="pip install requirements.txt")
    ap.add_argument("--offline", action="store_true", help="don't contact ElevenLabs")
    ap.add_argument("--json", action="store_true", help="print results as JSON")
    args = ap.parse_args(argv)

    if args.install_packages and install_packages() != 0:
        print("Package install failed. See the messages above.")
    if args.create_env:
        print(f"Settings file: {create_env(args.data_dir)}\n")

    checks = run_checks(args.data_dir, args.offline)
    if args.json:
        print(json.dumps([asdict(c) for c in checks], ensure_ascii=False, indent=2))
    else:
        print_report(checks)
    return 1 if any(c.status == FAIL for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
