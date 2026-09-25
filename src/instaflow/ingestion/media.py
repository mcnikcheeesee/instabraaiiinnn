from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

import os
import sys

log = logging.getLogger(__name__)


def _find_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    venv_bin = Path(sys.executable).parent / "ffmpeg"
    if venv_bin.is_file() and os.access(venv_bin, os.X_OK):
        return str(venv_bin)
    try:
        import static_ffmpeg
        static_ffmpeg.add_paths()
        found = shutil.which("ffmpeg")
        if found:
            return found
    except Exception:
        pass
    for candidate in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/opt/anaconda3/bin/ffmpeg"):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def ffmpeg_available() -> bool:
    return _find_ffmpeg() is not None


def _ffmpeg_env() -> dict[str, str]:
    env = os.environ.copy()
    extra_paths = [
        str(Path(sys.executable).parent),
        "/opt/homebrew/bin",
        "/usr/local/bin",
    ]
    current = env.get("PATH", "").split(os.pathsep)
    new_paths = [p for p in extra_paths if p not in current] + current
    env["PATH"] = os.pathsep.join(new_paths)
    return env


def extract_audio(video: Path, dest: Path) -> Path | None:
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        log.warning("ffmpeg is not installed; audio was not extracted")
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "64k",
        str(dest),
    ]
    completed = subprocess.run(cmd, capture_output=True, text=True, check=False, env=_ffmpeg_env())
    if completed.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
        log.info("ffmpeg audio extract failed: %s", (completed.stderr or "")[-300:])
        return None
    return dest


def extract_frames(video: Path, dest_dir: Path, count: int) -> list[Path]:
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin or count < 1:
        return []
    dest_dir.mkdir(parents=True, exist_ok=True)
    pattern = dest_dir / "frame_%02d.jpg"
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video),
        "-vf",
        f"fps=1/3,scale=640:-1",
        "-frames:v",
        str(count),
        str(pattern),
    ]
    completed = subprocess.run(cmd, capture_output=True, text=True, check=False, env=_ffmpeg_env())
    if completed.returncode != 0:
        log.info("ffmpeg frames failed: %s", (completed.stderr or "")[-300:])
        return []
    return sorted(dest_dir.glob("frame_*.jpg"))


def poster_frame(video: Path, dest: Path) -> Path | None:
    ffmpeg_bin = _find_ffmpeg()
    if not ffmpeg_bin:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video),
        "-frames:v",
        "1",
        "-vf",
        "scale=640:-1",
        str(dest),
    ]
    completed = subprocess.run(cmd, capture_output=True, text=True, check=False, env=_ffmpeg_env())
    if completed.returncode != 0 or not dest.is_file():
        return None
    return dest
