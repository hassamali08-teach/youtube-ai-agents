"""Per-sentence translations shared by subtitles, dubbing and dubbed Shorts.

Claude writes them once (subtitles agent): <video>/subtitles/translations/<lang>.json
or <lang>.part1.json, <lang>.part2.json ... as {"<sentence id>": "text"}.
"""

from __future__ import annotations

import json
from pathlib import Path

FOLDER = Path("subtitles") / "translations"


def translations_dir(video_folder: Path) -> Path:
    return video_folder / FOLDER


def load_from_dir(d: Path, lang: str) -> dict[int, str]:
    merged: dict[int, str] = {}
    files = sorted(d.glob(f"{lang}.json")) + sorted(d.glob(f"{lang}.part*.json"))
    for f in files:
        data = json.loads(f.read_text(encoding="utf-8"))
        if isinstance(data, dict) and "sentences" in data:
            data = data["sentences"]
        for k, v in data.items():
            merged[int(k)] = str(v).strip()
    return merged


def load(video_folder: Path, lang: str) -> dict[int, str]:
    return load_from_dir(translations_dir(video_folder), lang)
