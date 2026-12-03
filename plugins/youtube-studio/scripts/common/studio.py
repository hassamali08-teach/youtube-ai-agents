"""Shared per-video helpers: find inputs, cache sentences, record agent status in studio.json."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import locate as loc
from .fixes import FIXES_FILE
from .transcript import Sentence, load_sentences, sentences_from_json, sentences_to_json


class StudioError(RuntimeError):
    pass


def read_json(path: Path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def prepare(folder: Path, out_dir: Path, *, video=None, transcript=None, rechoose=False,
            data_dir=None) -> tuple[dict, list[Sentence] | None]:
    """Locate inputs and cache sentences in out_dir/sentences.json.

    Returns (locate_result, sentences). sentences is None when locate needs the client.
    """
    result = loc.locate(folder, video=video, transcript=transcript, rechoose=rechoose, data_dir=data_dir)
    if result["status"] != "ok":
        return result, None
    sentences = load_sentences(result["transcript"], cuts_path=result.get("cuts"),
                               fixes_path=Path(folder) / FIXES_FILE)
    if not sentences:
        raise StudioError("The transcript has no words.")
    write_json(out_dir / "sentences.json", sentences_to_json(sentences))
    return result, sentences


def load_cached_sentences(folder: Path, out_dir: Path) -> list[Sentence]:
    cached = read_json(out_dir / "sentences.json")
    if cached:
        return sentences_from_json(cached)
    inputs = loc.load_studio(folder).get("inputs", {})
    if not inputs.get("transcript"):
        raise StudioError("Run 'prepare' first: no transcript chosen yet.")
    return load_sentences(folder / inputs["transcript"],
                          cuts_path=(folder / inputs["cuts"]) if inputs.get("cuts") else None,
                          fixes_path=folder / FIXES_FILE)


def set_agent_status(folder: Path, agent: str, **fields) -> None:
    studio = loc.load_studio(folder)
    agents = studio.setdefault("agents", {})
    agents[agent] = {**agents.get(agent, {}), **fields,
                     "updated": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    loc.save_studio(folder, studio)


def video_languages(folder: Path, cfg) -> list[str]:
    """Target languages for this video: studio.json first, then .env."""
    langs = loc.load_studio(folder).get("languages")
    return list(langs) if langs else cfg.languages
