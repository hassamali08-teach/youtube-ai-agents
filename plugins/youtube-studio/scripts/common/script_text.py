"""Find and read the client's written script (.docx or .txt) in a video folder.

His editing agent works from a script he writes in Word. Comparing it with the automatic
transcript fixes most wrong numbers and names (see common/fixes.py). Read only; we never
change his files. No extra packages: a .docx is a zip with word/document.xml inside.

    python script_text.py "<video folder>"      prints the script text (or a JSON "ask")
"""

from __future__ import annotations

import json
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
OUR_FOLDERS = {"shorts", "audio", "subtitles", "thumbnails", "metadata", "dubbing"}


def docx_text(path: str | Path) -> str:
    with zipfile.ZipFile(path) as z:
        root = ElementTree.fromstring(z.read("word/document.xml"))
    paras = []
    for p in root.iter(f"{W}p"):
        text = "".join(t.text or "" for t in p.iter(f"{W}t"))
        if text.strip():
            paras.append(text.strip())
    return "\n".join(paras)


def find_scripts(folder: str | Path) -> list[Path]:
    folder = Path(folder)
    found = []
    for p in folder.rglob("*"):
        rel = p.relative_to(folder).parts
        if not p.is_file() or any(x.lower() in OUR_FOLDERS for x in rel[:-1]):
            continue
        if p.suffix.lower() == ".docx" and not p.name.startswith("~$"):
            found.append(p)
        elif p.suffix.lower() == ".txt" and re.search(r"script|ስክሪፕት", p.stem, re.I):
            found.append(p)
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


def read_script(path: str | Path) -> str:
    path = Path(path)
    if path.suffix.lower() == ".docx":
        return docx_text(path)
    return path.read_text(encoding="utf-8-sig", errors="replace")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = argv if argv is not None else sys.argv[1:]
    folder = Path(args[0] if args else ".").expanduser().resolve()
    scripts = find_scripts(folder)
    if len(scripts) != 1:
        print(json.dumps({"status": "ask" if scripts else "none",
                          "scripts": [str(p) for p in scripts],
                          "message": ("Several scripts found: ask the client which one belongs to the video."
                                      if scripts else "No script found. Ask the client if he has one (.docx).")},
                         ensure_ascii=False, indent=2))
        return 2
    print(f"# Script: {scripts[0].name}\n")
    print(read_script(scripts[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
