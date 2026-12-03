"""Find a font that can draw Ge'ez (Tigrinya) text.

Preferred: Noto Sans Ethiopic (CLAUDE.md rule 9). Fallbacks that ship with Windows:
Nyala, then Ebrima. GEEZ_FONT in .env (or the environment) can point at a font file.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

PREFERRED = ["notosansethiopic"]
FALLBACKS = ["nyala", "ebrima"]


@dataclass
class GeezFont:
    path: Path
    family: str
    preferred: bool  # True for Noto Sans Ethiopic


def font_dirs() -> list[Path]:
    dirs: list[Path] = []
    if os.name == "nt":
        dirs.append(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    else:
        home = Path.home()
        dirs += [home / "Library/Fonts", Path("/Library/Fonts"), Path("/System/Library/Fonts"),
                 Path("/usr/share/fonts"), Path("/usr/local/share/fonts"),
                 home / ".local/share/fonts", home / ".fonts"]
    return dirs


def _key(p: Path) -> str:
    return p.name.lower().replace(" ", "").replace("-", "").replace("_", "")


def _candidates(prefixes: list[str], bold: bool) -> list[Path]:
    found = []
    for d in font_dirs():
        if not d.is_dir():
            continue
        for p in d.rglob("*"):
            if p.suffix.lower() in {".ttf", ".otf"} and any(_key(p).startswith(x) for x in prefixes):
                found.append(p)
    # Prefer bold for captions, regular otherwise; static files over variable fonts.
    def rank(p: Path):
        k = _key(p)
        is_bold = "bold" in k or k.endswith("bd.ttf")
        is_other_weight = any(w in k for w in ("black", "light", "thin", "medium", "semi", "extra"))
        return (is_bold != bold, is_other_weight, "variable" in k or "[" in p.name, len(k))
    return sorted(found, key=rank)


def family_name(path: Path) -> str:
    try:
        from PIL import ImageFont
        return ImageFont.truetype(str(path), 20).getname()[0]
    except Exception:
        k = _key(path)
        if k.startswith("notosansethiopic"):
            return "Noto Sans Ethiopic"
        if k.startswith("nyala"):
            return "Nyala"
        if k.startswith("ebrima"):
            return "Ebrima"
        return path.stem


GEEZ_LANGS = {"ti", "am", "tig", "gez"}
# Latin + Arabic script: Arial ships with Windows and covers both (Urdu renders in Naskh style).
WORLD_FONTS = ["arialbd", "arial", "segoeuib", "segoeui", "tahomabd", "tahoma", "dejavusans-bold", "dejavusans"]


def find_font_for_language(lang: str, bold: bool = True, override: str | None = None) -> GeezFont | None:
    """Font for captions in a language: Ge'ez languages use the Ge'ez font, others Arial."""
    if lang in GEEZ_LANGS:
        return find_geez_font(bold=bold, override=override)
    order = WORLD_FONTS if bold else [x for x in WORLD_FONTS if "bd" not in x and "bold" not in x and not x.endswith("b")]
    for name in order:
        for d in font_dirs():
            for ext in (".ttf", ".TTF"):
                p = d / f"{name}{ext}"
                if p.is_file():
                    return GeezFont(p, family_name(p), False)
    return None


def find_geez_font(bold: bool = True, override: str | None = None) -> GeezFont | None:
    override = override or os.environ.get("GEEZ_FONT")
    if override and Path(override).is_file():
        p = Path(override)
        return GeezFont(p, family_name(p), "notosansethiopic" in _key(p))
    for prefixes, preferred in ((PREFERRED, True), (FALLBACKS, False)):
        cands = _candidates(prefixes, bold)
        if cands:
            return GeezFont(cands[0], family_name(cands[0]), preferred)
    return None
