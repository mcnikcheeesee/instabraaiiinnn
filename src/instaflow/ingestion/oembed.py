from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from pathlib import Path

import httpx

from instaflow.ingestion.urls import unwrap_instagram_url

log = logging.getLogger(__name__)

_OEMBED = "https://www.instagram.com/api/v1/oembed/"
_CANONICAL_RE = re.compile(
    r"https?://(?:www\.)?instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/[A-Za-z0-9_-]+/?",
    re.IGNORECASE,
)


def fetch_oembed(url: str, timeout: float = 15.0) -> dict:
    """Best-effort public metadata. A failure does not stop the download."""
    response = httpx.get(
        _OEMBED,
        params={"url": url},
        headers={"User-Agent": "InstaFlow/0.1"},
        timeout=timeout,
        follow_redirects=True,
    )
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        return {}
    return data


def _ytdlp_resolve(url: str, cookies_browser: str | None = None, cookies_file: str | None = None) -> str | None:
    cmd = ["yt-dlp", "--simulate", "--no-playlist", "--print", "webpage_url"]
    if cookies_file and Path(cookies_file).is_file():
        cmd.extend(["--cookies", cookies_file])
    elif cookies_browser:
        cmd.extend(["--cookies-from-browser", cookies_browser])
    cmd.append(url)
    env = os.environ.copy()
    extra = [str(Path(sys.executable).parent), "/opt/homebrew/bin", "/usr/local/bin"]
    env["PATH"] = os.pathsep.join(extra + env.get("PATH", "").split(os.pathsep))
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25, check=False, env=env)
        for line in (proc.stdout or "").splitlines():
            match = _CANONICAL_RE.search(line.strip())
            if match:
                return match.group(0)
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError) as exc:
        log.debug("yt-dlp URL resolve skipped: %s", exc)
    return None


def resolve_url(
    url: str,
    timeout: float = 20.0,
    cookies_browser: str | None = None,
    cookies_file: str | None = None,
) -> str:
    """Follow share-sheet redirects and l.instagram.com wrappers so the shortcode is in the final URL."""
    target = unwrap_instagram_url(url)
    if _CANONICAL_RE.search(target) and "/share/" not in target.lower():
        return target

    try:
        response = httpx.get(
            target,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            },
            timeout=timeout,
            follow_redirects=True,
        )
        final_url = str(response.url)
        if _CANONICAL_RE.search(final_url) and "/share/" not in final_url.lower():
            return final_url
        meta_match = re.search(
            r'<meta[^>]+property=["\']og:url["\'][^>]+content=["\']([^"\']+)["\']',
            response.text,
            re.IGNORECASE,
        ) or re.search(
            r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']',
            response.text,
            re.IGNORECASE,
        )
        if meta_match:
            candidate = meta_match.group(1)
            if _CANONICAL_RE.search(candidate) and "/share/" not in candidate.lower():
                return candidate
    except httpx.HTTPError as exc:
        log.info("HTTP redirect resolve failed for %s: %s", target, exc)

    if cookies_browser or cookies_file:
        resolved = _ytdlp_resolve(target, cookies_browser=cookies_browser, cookies_file=cookies_file)
        if resolved:
            return resolved

    return target
