from __future__ import annotations

import re

from instaflow.models import Resource

_URL = re.compile(r"https?://[^\s<>\"')\]]+")
_KEYWORD_PATTERNS = (
    re.compile(r"comment\s+[\"“']([A-Za-z0-9][\w-]{1,40})[\"”']", re.IGNORECASE),
    re.compile(
        r"comment\s+([A-Za-z][\w-]{1,40})\s+(?:and\b|for\b|to\b|below\b|down\b|if\b|on\b)",
        re.IGNORECASE,
    ),
)
_DM_HINT = re.compile(r"\bdm\b|direct message|i['’]?ll send|i will send|i['’]?ll dm", re.IGNORECASE)
_COMMENT = re.compile(r"\bcomment\b", re.IGNORECASE)
_STOP = {
    "the",
    "this",
    "below",
    "down",
    "me",
    "for",
    "and",
    "your",
    "my",
    "a",
    "to",
    "word",
    "something",
    "on",
    "if",
}


def classify_url(url: str) -> str:
    host = url.lower()
    if "github.com" in host or host.endswith(".git"):
        return "repo"
    return "url"


def resources_from_text(text: str | None) -> list[Resource]:
    found: list[Resource] = []
    seen: set[str] = set()
    for match in _URL.findall(text or ""):
        url = match.rstrip(".,)")
        if url in seen:
            continue
        seen.add(url)
        found.append(Resource(kind=classify_url(url), name=url, url=url))
    return found


def merge_resources(*groups: list[Resource]) -> list[Resource]:
    merged: list[Resource] = []
    seen: set[str] = set()
    for group in groups:
        for item in group:
            key = (item.url or item.name).strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            merged.append(item)
    return merged


def detect_comment_keyword(caption: str | None) -> str | None:
    text = caption or ""
    for pattern in _KEYWORD_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        word = match.group(1).strip()
        if word.lower() in _STOP:
            continue
        return word
    return None


def caption_asks_for_dm(caption: str | None) -> bool:
    text = caption or ""
    return bool(_COMMENT.search(text) and _DM_HINT.search(text)) or detect_comment_keyword(text) is not None
