from __future__ import annotations

import re

from instaflow.errors import InstaFlowError

_SHORTCODE = re.compile(
    r"instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
_BARE = re.compile(r"^[A-Za-z0-9_-]{5,}$")


class UrlError(InstaFlowError):
    pass


def parse_shortcode(value: str) -> str:
    text = value.strip()
    if re.search(r"/share/", text, re.IGNORECASE):
        raise UrlError("Share links have to be opened before the shortcode is known.")
    match = _SHORTCODE.search(text)
    if match:
        return match.group(1)
    if _BARE.fullmatch(text):
        return text
    raise UrlError(
        "That is not an Instagram Reel, Post, or Carousel link. "
        "Paste a URL that contains /reel/ or /p/, or pass the shortcode."
    )


def canonical_url(url: str, shortcode: str) -> str:
    text = url.strip()
    if "instagram.com" in text.lower():
        return text.split("?")[0].rstrip("/") + "/"
    return f"https://www.instagram.com/p/{shortcode}/"


def media_hint_from_url(url: str) -> str:
    lower = url.lower()
    if "/reel/" in lower or "/reels/" in lower or "/tv/" in lower:
        return "reel"
    return "post"
