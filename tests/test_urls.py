import httpx

from instaflow.ingestion.oembed import resolve_url
from instaflow.ingestion.urls import parse_shortcode, unwrap_instagram_url


def test_unwrap_l_instagram_wrapper():
    wrapped = "https://l.instagram.com/?u=https%3A%2F%2Fwww.instagram.com%2Freel%2FWrap1234%2F%3Figsh%3Dabc&e=123"
    assert unwrap_instagram_url(wrapped) == "https://www.instagram.com/reel/Wrap1234/?igsh=abc"
    assert parse_shortcode(wrapped) == "Wrap1234"


def test_resolve_url_extracts_og_url_from_share_html(monkeypatch):
    class FakeResponse:
        url = "https://www.instagram.com/share/reel/Share99/"
        text = '<html><head><meta property="og:url" content="https://www.instagram.com/reel/RealCode99/"></head></html>'

    monkeypatch.setattr(httpx, "get", lambda *args, **kwargs: FakeResponse())
    resolved = resolve_url("https://www.instagram.com/share/reel/Share99/")
    assert resolved == "https://www.instagram.com/reel/RealCode99/"
    assert parse_shortcode(resolved) == "RealCode99"
