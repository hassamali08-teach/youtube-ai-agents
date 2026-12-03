"""Agent 5 (Translated titles & descriptions) — first part of the SEO skill (Agent 9 adds more in M2).

  prepare <folder>   find video + transcript; write metadata/transcript.txt for Claude to read,
                     print the languages, the client's links and the glossary path
  check   <folder>   validate metadata/<lang>.json for Tigrinya + every target language
  export  <folder>   write metadata/youtube-studio.txt (copy-paste titles + descriptions)
  status  <folder>   which languages are done / missing

metadata/<lang>.json (written by Claude, Tigrinya first):
  {"language": "en", "title": "...", "description": "...", "tags": ["...", "..."]}

YouTube limits checked: title 1-100 characters, description up to 5000, no < or >, at most 15
hashtags (more makes YouTube ignore them all), tags 500 characters in total.
Exit codes: 0 ok, 1 error/missing, 2 needs the client (locate asks a question).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN_ROOT / "scripts"))

from common import config, utf8_console  # noqa: E402
from common import locate as loc  # noqa: E402
from common import studio  # noqa: E402
from common.transcript import compact  # noqa: E402

OUT = "metadata"
SOURCE_LANG = "ti"
TITLE_MAX = 100
DESC_MAX = 5000
TAGS_MAX_TOTAL = 500
HASHTAGS_MAX = 15
HASHTAG = re.compile(r"(?<!\w)#[\wሀ-፿]+")


def out_dir(folder: Path) -> Path:
    d = folder / OUT
    d.mkdir(exist_ok=True)
    return d


def validate(meta: dict, lang: str, links: dict[str, str]) -> tuple[list[str], list[str]]:
    errors, warnings = [], []
    title = str(meta.get("title", "")).strip()
    desc = str(meta.get("description", "")).strip()
    tags = meta.get("tags", []) or []
    if meta.get("language") and meta["language"] != lang:
        errors.append(f"{lang}: 'language' says {meta['language']}")
    if not title:
        errors.append(f"{lang}: title is empty")
    elif len(title) > TITLE_MAX:
        errors.append(f"{lang}: title is {len(title)} characters (max {TITLE_MAX})")
    elif len(title) > 70:
        warnings.append(f"{lang}: title is {len(title)} characters; under 70 shows fully in search")
    if not desc:
        errors.append(f"{lang}: description is empty")
    elif len(desc) > DESC_MAX:
        errors.append(f"{lang}: description is {len(desc)} characters (max {DESC_MAX})")
    for field, value in (("title", title), ("description", desc)):
        if "<" in value or ">" in value:
            errors.append(f"{lang}: {field} contains < or > (YouTube rejects them)")
    hashtags = HASHTAG.findall(desc)
    if len(hashtags) > HASHTAGS_MAX:
        errors.append(f"{lang}: {len(hashtags)} hashtags (more than {HASHTAGS_MAX} makes YouTube ignore all)")
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        errors.append(f"{lang}: tags must be a list of words")
    elif sum(len(t) + 1 for t in tags) > TAGS_MAX_TOTAL:
        errors.append(f"{lang}: tags are over {TAGS_MAX_TOTAL} characters in total")
    for label, url in links.items():
        if url not in desc:
            warnings.append(f"{lang}: link missing from description: {label} ({url})")
    return errors, warnings


def languages(folder: Path, data_dir) -> list[str]:
    cfg = config.load(data_dir)
    return [SOURCE_LANG] + [x for x in studio.video_languages(folder, cfg) if x != SOURCE_LANG]


EDITOR_TEXTS = {"description": ("description",), "chapters": ("chapters", "chapter")}


def editing_agent_texts(folder: Path) -> dict[str, str]:
    """description.txt / chapters.txt his editing agent may leave in the video folder (read only)."""
    found: dict[str, str] = {}
    ours = {"shorts", "audio", "subtitles", "thumbnails", "metadata", "dubbing"}
    for p in sorted(folder.rglob("*.txt"), key=lambda p: p.stat().st_mtime, reverse=True):
        if any(x.lower() in ours for x in p.relative_to(folder).parts[:-1]):
            continue
        stem = p.stem.lower()
        for kind, names in EDITOR_TEXTS.items():
            if kind not in found and any(stem.startswith(n) for n in names):
                found[kind] = str(p)
    return found


def cmd_prepare(folder: Path, args) -> int:
    d = out_dir(folder)
    result, sentences = studio.prepare(folder, d, video=args.video, transcript=args.transcript,
                                       rechoose=args.rechoose, data_dir=args.data_dir)
    if sentences is None:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return loc.EXIT_ASK if result["status"] == "ask" else loc.EXIT_ERROR
    (d / "transcript.txt").write_text(compact(sentences) + "\n", encoding="utf-8")
    cfg = config.load(args.data_dir)
    # The English subtitles (made by the subtitles agent) are the client-checked meaning.
    # en.srt always holds the whole text, even when the translation was saved in parts.
    english = next((p for p in (folder / "subtitles" / "en.srt",
                                folder / "subtitles" / "translations" / "en.json") if p.is_file()), None)
    editor = editing_agent_texts(folder)
    studio.set_agent_status(folder, "titles", status="prepared")
    print(json.dumps({
        "status": "ok", "video": result["video"], "warnings": result.get("warnings", []),
        "minutes": round(sentences[-1].end / 60, 1), "transcript_txt": str(d / "transcript.txt"),
        "english_translation": str(english) if english else None,
        "editing_agent_description": editor.get("description"),
        "editing_agent_chapters": editor.get("chapters"),
        "languages": languages(folder, args.data_dir), "links": cfg.links(),
        "glossary": str(config.glossary_path(args.data_dir)), "metadata_folder": str(d),
        "next": "Write metadata/ti.json first (see reference/title-rules.md), get the client's OK, "
                "then the other languages.",
    }, ensure_ascii=False, indent=2))
    return 0


def check_all(folder: Path, data_dir) -> tuple[dict, int]:
    d = folder / OUT
    links = config.load(data_dir).links()
    report, problems = {}, 0
    for lang in languages(folder, data_dir):
        path = d / f"{lang}.json"
        if not path.is_file():
            report[lang] = {"status": "missing"}
            problems += 1
            continue
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            report[lang] = {"status": "error", "errors": [f"not valid JSON: {exc}"]}
            problems += 1
            continue
        errors, warnings = validate(meta, lang, links)
        report[lang] = {"status": "error" if errors else "ok", "title": meta.get("title", ""),
                        "title_chars": len(str(meta.get("title", ""))), "errors": errors, "warnings": warnings}
        problems += bool(errors)
    return report, problems


def cmd_check(folder: Path, args) -> int:
    report, problems = check_all(folder, args.data_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not problems:
        studio.set_agent_status(folder, "titles", status="done", languages=list(report))
    return 1 if problems else 0


def cmd_export(folder: Path, args) -> int:
    report, problems = check_all(folder, args.data_dir)
    d = folder / OUT
    parts = ["Titles and descriptions for YouTube Studio",
             "Copy each block into YouTube Studio > Details (Tigrinya) or > Languages (the others).", ""]
    for lang, r in report.items():
        if r["status"] == "missing":
            continue
        meta = json.loads((d / f"{lang}.json").read_text(encoding="utf-8"))
        parts += ["=" * 60, f"{config.language_name(lang)} ({lang})", "=" * 60,
                  "TITLE:", meta["title"].strip(), "", "DESCRIPTION:", meta["description"].strip(), ""]
        if meta.get("tags"):
            parts += ["TAGS:", ", ".join(meta["tags"]), ""]
    out = d / "youtube-studio.txt"
    out.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(json.dumps({"status": "ok" if not problems else "incomplete", "file": str(out),
                      "languages": [k for k, v in report.items() if v["status"] != "missing"],
                      "missing_or_errors": [k for k, v in report.items() if v["status"] != "ok"]},
                     ensure_ascii=False, indent=2))
    return 1 if problems else 0


def cmd_status(folder: Path, args) -> int:
    report, _ = check_all(folder, args.data_dir)
    print(json.dumps({config.language_name(k): v["status"] for k, v in report.items()},
                     ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    utf8_console()
    ap = argparse.ArgumentParser(description="Agent 5: translated titles and descriptions")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("prepare", "check", "export", "status"):
        p = sub.add_parser(name)
        p.add_argument("folder", nargs="?", help="video folder (default: current folder)")
        p.add_argument("--data-dir", help="plugin data folder (for .env and glossary)")
        if name == "prepare":
            p.add_argument("--video")
            p.add_argument("--transcript")
            p.add_argument("--rechoose", action="store_true")
    args = ap.parse_args(argv)
    folder = Path(args.folder or Path.cwd()).expanduser().resolve()
    if not folder.is_dir():
        print(f"ERROR: folder not found: {folder}")
        return 1
    try:
        return {"prepare": cmd_prepare, "check": cmd_check, "export": cmd_export,
                "status": cmd_status}[args.cmd](folder, args)
    except (studio.StudioError, ValueError) as exc:
        print(f"ERROR: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
