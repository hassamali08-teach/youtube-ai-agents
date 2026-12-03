"""Shared helpers for the youtube-studio plugin.

Every skill script adds ``<plugin>/scripts`` to ``sys.path`` and then imports
``from common import config, locate, ffmpeg, elevenlabs``.
"""

from __future__ import annotations

import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def utf8_console() -> None:
    """Make print() safe for Ge'ez text and symbols on Windows consoles (cp1252)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass
