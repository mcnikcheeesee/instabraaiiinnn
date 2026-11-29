from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from pathlib import Path

from instaflow.errors import EmptyDownloadError
from instaflow.ingestion.oembed import fetch_oembed
from instaflow.ingestion.urls import media_hint_from_url
from instaflow.models import MediaType, RawPost

log = logging.getLogger(__name__)

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".m4v", ".mkv"}
MEDIA_EXT = IMAGE_EXT | VIDEO_EXT

_GENERIC_CAPTIONS = {"instagram", "reel", "reels", "post", "watch this reel"}


def _cookie_args(browser: str | None, cookies_file: str | None = None) -> list[str]:
    if cookies_file and Path(cookies_file).is_file():
        return ["--cookies", cookies_file]
    if browser:
        return ["--cookies-from-browser", browser]
    return []


def gallery_dl_cmd(url: str, dest: Path, browser: str | None, cookies_file: str | None = None) -> list[str]:
    cmd = ["gallery-dl"]
    cmd.extend(_cookie_args(browser, cookies_file))
    cmd.extend(["--directory", str(dest), "--write-metadata", "--no-mtime", url])
    return cmd


def yt_dlp_cmd(url: str, dest: Path, browser: str | None, cookies_file: str | None = None) -> list[str]:
    cmd = ["yt-dlp"]
    cmd.extend(_cookie_args(browser, cookies_file))
    cmd.extend(
        [
            "--no-mtime",
            "--no-playlist",
            "-P",
            str(dest),
            "-o",
            "%(id)s.%(ext)s",
            "--write-info-json",
            "--write-subs",
            "--write-auto-subs",
            "--sub-langs",
            "en.*,en",
            url,
        ]
    )
    return cmd


def list_media(dest: Path) -> list[Path]:
    if not dest.exists():
        return []
    files = [
        path
        for path in dest.rglob("*")
        if path.is_file() and path.suffix.lower() in MEDIA_EXT and not path.name.startswith(".")
    ]
    return sorted(files, key=lambda path: str(path).lower())


def subtitles_from_dir(dest: Path) -> str | None:
    import re
    if not dest.exists():
        return None
    for path in dest.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".vtt", ".srt"}:
            continue
        try:
            content = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            continue
        lines: list[str] = []
        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("WEBVTT") or "-->" in line or line.isdigit():
                continue
            cleaned = re.sub(r"<[^>]+>", "", line).strip()
            if cleaned and (not lines or lines[-1] != cleaned):
                lines.append(cleaned)
        if lines:
            return " ".join(lines)
    return None


def metadata_from_dir(dest: Path) -> tuple[str | None, str | None]:
    creator = None
    caption = None
    if not dest.exists():
        return None, None
    for path in dest.rglob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, list):
            data = next((item for item in data if isinstance(item, dict)), None)
        if not isinstance(data, dict):
            continue
        user = data.get("user") if isinstance(data.get("user"), dict) else {}
        creator = creator or _first(data, "username", "uploader", "channel", "author_name")
        creator = creator or _clean_creator(user.get("username"))
        caption = caption or _first(data, "description", "caption", "title")
    return _clean_creator(creator), _clean_caption(caption)


def infer_media_type(url: str, files: list[Path]) -> MediaType:
    if media_hint_from_url(url) == "reel":
        return MediaType.reel
    if len(files) > 1:
        return MediaType.carousel
    return MediaType.post


class ToolDownloader:
    """Download with gallery-dl, then yt-dlp. A URL string is never treated as a file."""

    def __init__(self, browser: str, runner=None, oembed=fetch_oembed, cookies_file: str | None = None):
        self.browser = browser
        self.runner = runner or _default_runner
        self.oembed = oembed
        self.cookies_file = cookies_file

    def download(self, url: str, shortcode: str, dest: Path) -> RawPost:
        dest.mkdir(parents=True, exist_ok=True)
        errors: list[str] = []

        files: list[Path] = []
        attempts = [
            gallery_dl_cmd(url, dest, self.browser, self.cookies_file),
            yt_dlp_cmd(url, dest, self.browser, self.cookies_file),
        ]
        if self.browser or self.cookies_file:
            attempts.extend([
                gallery_dl_cmd(url, dest, None, None),
                yt_dlp_cmd(url, dest, None, None),
            ])
        for cmd in attempts:
            self._run(cmd, errors)
            files = list_media(dest)
            if files:
                break
        if not files:
            detail = errors[-1] if errors else "both tools exited without a media file"
            raise EmptyDownloadError(
                "Instagram returned no media file (gallery-dl, then yt-dlp, with and without cookies). "
                f"Stay logged in in the {self.browser} profile these tools read cookies from. "
                f"Last error: {detail}"
            )

        creator, caption = metadata_from_dir(dest)
        if not creator or not caption:
            meta = self._oembed(url)
            creator = creator or _clean_creator(meta.get("author_name"))
            caption = caption or _clean_caption(meta.get("title"))
        subs = subtitles_from_dir(dest)
        return RawPost(
            url=url,
            shortcode=shortcode,
            media_type=infer_media_type(url, files),
            creator=creator,
            caption=caption,
            local_files=files,
            transcript=subs,
        )

    def _oembed(self, url: str) -> dict:
        try:
            data = self.oembed(url)
        except Exception as exc:
            log.info("oEmbed skipped: %s", exc)
            return {}
        return data if isinstance(data, dict) else {}

    def _run(self, cmd: list[str], errors: list[str]) -> None:
        log.info("Running %s", " ".join(cmd[:1]))
        try:
            completed = self.runner(cmd)
        except FileNotFoundError:
            errors.append(f"{cmd[0]} is not installed")
            return
        except subprocess.TimeoutExpired:
            errors.append(f"{cmd[0]} timed out")
            return
        code = getattr(completed, "returncode", 1)
        stderr = (getattr(completed, "stderr", None) or "").strip()
        if code != 0:
            errors.append(f"{cmd[0]} exit {code}: {stderr[-500:]}")


def _default_runner(cmd: list[str]):
    env = os.environ.copy()
    extra_paths = [
        str(Path(sys.executable).parent),
        "/opt/homebrew/bin",
        "/usr/local/bin",
    ]
    current_paths = env.get("PATH", "").split(os.pathsep)
    new_paths = [p for p in extra_paths if p not in current_paths] + current_paths
    env["PATH"] = os.pathsep.join(new_paths)
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
        env=env,
    )


def _first(data: dict, *keys: str) -> str | None:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _clean_creator(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().lstrip("@")
    return text or None


def _clean_caption(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text.lower() in _GENERIC_CAPTIONS:
        return None
    return text
