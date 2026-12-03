"""Read settings from the plugin's .env file.

Where the .env lives (first match wins):
  1. YOUTUBE_STUDIO_ENV environment variable (full path to the file)
  2. <data dir>/.env, where data dir is passed by the skill as ${CLAUDE_PLUGIN_DATA}
     (Claude Code keeps that folder across plugin updates)
  3. <plugin root>/.env (developer fallback inside the repo)

The installed plugin folder is replaced on every update, so the client's .env must
not live there; setup creates it in the data dir.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import PLUGIN_ROOT

try:
    from dotenv import dotenv_values
except ImportError:  # setup must still work before pip packages are installed
    def dotenv_values(path, encoding="utf-8"):  # type: ignore[no-redef]
        values: dict[str, str] = {}
        for line in Path(path).read_text(encoding=encoding).splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.removeprefix("export ").partition("=")
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            else:
                value = value.split(" #", 1)[0].strip()
            values[key.strip()] = value
        return values

ENV_EXAMPLE = PLUGIN_ROOT / ".env.example"

DEFAULT_LANGUAGES = ["en", "ar", "am"]  # client's choice (tracker row 27, 2026-11-27)
SOURCE_LANGUAGE_DEFAULT = "ti"  # Tigrinya

# Keys every install needs, and keys that can be filled in later.
REQUIRED_KEYS = ["ELEVENLABS_API_KEY"]
LATER_KEYS = {
    "ELEVENLABS_VOICE_ID": "the client's cloned voice (created once his voice recording arrives)",
}

LINK_KEYS = {
    "LINK_WEBSITE": "Website",
    "LINK_FREE_COURSE": "Free course",
    "LINK_FREE_WEBINAR": "Free webinar",
    "LINK_FREE_GUIDE": "Free guide",
    "LINK_EMPLOYEE_TO_OWNER": "From Employee to Owner",
    "LINK_LIVE_WITH_AKLILU": "Live with Aklilu",
}

LANGUAGE_NAMES = {
    "ti": "Tigrinya", "en": "English", "fr": "French", "de": "German", "ar": "Arabic",
    "ur": "Urdu", "am": "Amharic", "it": "Italian", "es": "Spanish", "sv": "Swedish",
    "nl": "Dutch", "no": "Norwegian", "pt": "Portuguese", "tr": "Turkish", "hi": "Hindi",
}


def candidate_env_paths(data_dir: str | os.PathLike | None = None) -> list[Path]:
    paths: list[Path] = []
    explicit = os.environ.get("YOUTUBE_STUDIO_ENV")
    if explicit:
        paths.append(Path(explicit).expanduser())
    data = data_dir or os.environ.get("CLAUDE_PLUGIN_DATA")
    if data and "${" not in str(data):  # ignore an unsubstituted ${CLAUDE_PLUGIN_DATA}
        paths.append(Path(data).expanduser() / ".env")
    paths.append(PLUGIN_ROOT / ".env")
    return paths


def find_env_file(data_dir: str | os.PathLike | None = None) -> Path | None:
    for path in candidate_env_paths(data_dir):
        if path.is_file():
            return path
    return None


def default_env_path(data_dir: str | os.PathLike | None = None) -> Path:
    """Where a new .env should be created."""
    return candidate_env_paths(data_dir)[0]


GLOSSARY_TEMPLATE = PLUGIN_ROOT / "reference" / "glossary-template.md"


def glossary_path(data_dir: str | os.PathLike | None = None, create: bool = True) -> Path:
    """The client's glossary (words that must never be translated wrongly).

    Lives next to the .env in the plugin data folder so it survives plugin updates.
    Created from the template the first time it's needed.
    """
    if data_dir and "${" not in str(data_dir):
        folder = Path(data_dir).expanduser()
    else:
        folder = default_env_path(data_dir).parent
    path = folder / "glossary.md"
    if create and not path.exists() and GLOSSARY_TEMPLATE.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(GLOSSARY_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def parse_languages(raw: str | None) -> list[str]:
    if not raw or not raw.strip():
        return list(DEFAULT_LANGUAGES)
    langs: list[str] = []
    for part in raw.replace(";", ",").split(","):
        code = part.strip().lower()
        if code and code not in langs:
            langs.append(code)
    return langs


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)


@dataclass
class Config:
    env_file: Path | None
    values: dict[str, str] = field(default_factory=dict)

    def get(self, key: str, default: str | None = None) -> str | None:
        # A real environment variable overrides the file (handy for tests).
        value = os.environ.get(key) or self.values.get(key)
        return value if value not in (None, "") else default

    def require(self, key: str) -> str:
        value = self.get(key)
        if not value:
            where = self.env_file or default_env_path()
            raise KeyError(f"{key} is missing. Add it to {where} (run /youtube-studio:setup for help).")
        return value

    def get_float(self, key: str, default: float) -> float:
        try:
            return float(self.get(key) or default)
        except ValueError:
            return default

    # -- per-language voice (e.g. an English Professional clone that keeps his own accent) --
    def _per_lang(self, key: str, lang: str | None) -> str | None:
        if lang:
            value = self.get(f"{key}_{lang.upper()}")
            if value:
                return value
        return self.get(key)

    def voice_for(self, lang: str | None) -> str:
        """ELEVENLABS_VOICE_ID_EN (etc.) if set, else ELEVENLABS_VOICE_ID."""
        return (self._per_lang("ELEVENLABS_VOICE_ID", lang) or "").strip()

    def model_for(self, lang: str | None, default: str = "eleven_v4") -> str:
        return (self._per_lang("ELEVENLABS_MODEL_ID", lang) or default).strip()

    def voice_settings_for(self, lang: str | None, model: str | None = None) -> dict | None:
        """clone_strength (0-1) if set for this language. Only for v4: other models don't have it."""
        if not (model or self.model_for(lang)).startswith("eleven_v4"):
            return None
        raw = self._per_lang("ELEVENLABS_CLONE_STRENGTH", lang)
        try:
            value = float(raw) if raw not in (None, "") else None
        except ValueError:
            value = None
        return {"clone_strength": max(0.0, min(1.0, value))} if value is not None else None

    def get_color(self, key: str, default: str) -> str:
        """A hex colour like FFD400 (a leading # is allowed)."""
        value = (self.get(key) or default).strip().lstrip("#").upper()
        return value if len(value) == 6 and all(c in "0123456789ABCDEF" for c in value) else default

    def links(self) -> dict[str, str]:
        """The client's links from .env (only the ones filled in), label -> URL."""
        out = {}
        for key, label in LINK_KEYS.items():
            url = self.get(key)
            if url:
                out[label] = url
        return out

    @property
    def languages(self) -> list[str]:
        return parse_languages(self.get("TARGET_LANGUAGES"))

    @property
    def source_language(self) -> str:
        return (self.get("SOURCE_LANGUAGE") or SOURCE_LANGUAGE_DEFAULT).lower()

    def missing_required(self) -> list[str]:
        return [k for k in REQUIRED_KEYS if not self.get(k)]

    def missing_later(self) -> dict[str, str]:
        return {k: why for k, why in LATER_KEYS.items() if not self.get(k)}


def load(data_dir: str | os.PathLike | None = None) -> Config:
    env_file = find_env_file(data_dir)
    values: dict[str, str] = {}
    if env_file:
        values = {k: (v or "").strip() for k, v in dotenv_values(env_file, encoding="utf-8").items()}
    return Config(env_file=env_file, values=values)


def set_env_value(env_file: str | os.PathLike, key: str, value: str) -> Path:
    """Set KEY=value in a .env file: replace the existing line, or add it at the end.

    Other lines (comments, other keys) are kept exactly as they are.
    """
    path = Path(env_file)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    new_line = f"{key}={value}"
    for i, line in enumerate(lines):
        if line.split("=", 1)[0].strip() == key and not line.lstrip().startswith("#"):
            lines[i] = new_line
            break
    else:
        lines.append(new_line)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
