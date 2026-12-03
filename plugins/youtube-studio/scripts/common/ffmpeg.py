"""Thin, Windows-safe wrappers around ffmpeg / ffprobe.

Always pass arguments as a list (never a shell string), so paths with spaces work.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

# Hide the console window flash when called from Claude Code on Windows.
_CREATE_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0


class FFmpegError(RuntimeError):
    pass


def which(tool: str = "ffmpeg") -> Path | None:
    found = shutil.which(tool)
    return Path(found) if found else None


def _require(tool: str) -> str:
    path = which(tool)
    if not path:
        raise FFmpegError(
            f"{tool} was not found. Run /youtube-studio:setup to see how to install it."
        )
    return str(path)


def version(tool: str = "ffmpeg") -> str | None:
    path = which(tool)
    if not path:
        return None
    out = subprocess.run([str(path), "-version"], capture_output=True, text=True,
                         encoding="utf-8", errors="replace", creationflags=_CREATE_FLAGS)
    first = (out.stdout or "").splitlines()
    return first[0] if first else None


def run(args: list[str | os.PathLike], *, quiet: bool = True) -> subprocess.CompletedProcess:
    """Run ffmpeg with the given arguments (without the leading 'ffmpeg')."""
    cmd = [_require("ffmpeg"), "-hide_banner", "-y"]
    if quiet:
        cmd += ["-loglevel", "error"]
    cmd += [str(a) for a in args]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=_CREATE_FLAGS)
    if proc.returncode != 0:
        raise FFmpegError(f"ffmpeg failed ({proc.returncode}): {proc.stderr.strip()[-2000:]}")
    return proc


def probe(path: str | os.PathLike) -> dict:
    """Return ffprobe's format + streams info as a dict."""
    cmd = [_require("ffprobe"), "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", str(Path(path))]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", creationflags=_CREATE_FLAGS)
    if proc.returncode != 0:
        raise FFmpegError(f"ffprobe could not read {path}: {proc.stderr.strip()}")
    return json.loads(proc.stdout or "{}")


def duration(path: str | os.PathLike) -> float:
    info = probe(path)
    try:
        return float(info["format"]["duration"])
    except (KeyError, TypeError, ValueError):
        raise FFmpegError(f"Could not read the duration of {path}")


def video_size(path: str | os.PathLike) -> tuple[int, int] | None:
    for s in probe(path).get("streams", []):
        if s.get("codec_type") == "video":
            return int(s["width"]), int(s["height"])
    return None


def extract_audio(video: str | os.PathLike, out: str | os.PathLike,
                  sample_rate: int = 44100) -> Path:
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    run(["-i", Path(video), "-vn", "-ac", "1", "-ar", str(sample_rate), out])
    return out


def filter_path(path: str | os.PathLike) -> str:
    """Escape a file path for use *inside* a filter graph (subtitles=, ass=, movie=).

    On Windows 'C:\\My Videos\\a.ass' must become 'C\\:/My Videos/a.ass' and be quoted.
    """
    p = Path(path).resolve().as_posix()
    p = p.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
    return f"'{p}'"


def atempo_chain(factor: float) -> str:
    """Build an atempo filter string; each atempo stage must stay within 0.5-2.0."""
    if factor <= 0:
        raise ValueError("tempo factor must be positive")
    stages = []
    while factor > 2.0:
        stages.append(2.0)
        factor /= 2.0
    while factor < 0.5:
        stages.append(0.5)
        factor /= 0.5
    stages.append(factor)
    return ",".join(f"atempo={s:.4f}" for s in stages)
