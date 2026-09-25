from __future__ import annotations

import logging

import httpx

log = logging.getLogger(__name__)

_OEMBED = "https://www.instagram.com/api/v1/oembed/"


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


def resolve_url(url: str, timeout: float = 20.0) -> str:
    """Follow share-sheet redirects so the shortcode is in the final URL."""
    try:
        response = httpx.get(
            url,
            headers={"User-Agent": "InstaFlow/0.1"},
            timeout=timeout,
            follow_redirects=True,
        )
        return str(response.url)
    except httpx.HTTPError as exc:
        log.info("Could not resolve %s: %s", url, exc)
        return url
