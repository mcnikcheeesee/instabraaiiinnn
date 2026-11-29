import time

import pytest

from instaflow import bulk as bulk_mod
from instaflow.bulk import BulkJobManager, extract_instagram_urls
from instaflow.config import work_root
from instaflow.errors import EnrichmentError
from instaflow.ingestion.download import list_media
from instaflow.models import MediaType, RawPost

from tests.conftest import make_pipeline, tiny_png


def _reset_bulk():
    mgr = BulkJobManager()
    mgr._init()
    return mgr


def test_failsafe_stops_job_without_sigterm(tmp_path, monkeypatch):
    mgr = _reset_bulk()
    real_sleep = time.sleep
    monkeypatch.setattr(bulk_mod.time, "sleep", lambda _s: None)

    class AlwaysFailPipeline:
        def add(self, url, force=False):
            raise RuntimeError("boom")

    urls = [f"https://www.instagram.com/reel/Fail{i:04d}/" for i in range(13)]
    mgr.start(AlwaysFailPipeline(), urls, max_workers=1)
    if mgr._thread is not None:
        mgr._thread.join(timeout=5.0)
    else:
        real_sleep(0.05)

    status = mgr.get_status()
    assert status["is_running"] is False
    assert status["failsafe_triggered"] is True
    assert status["failed"] == 11
    assert "FAILSAFE TRIGGERED" in status["stopped_reason"]


def test_bulk_skips_sleep_for_already_saved(tmp_path, monkeypatch):
    mgr = _reset_bulk()
    pipeline, _dl, _en = make_pipeline(tmp_path)
    urls = [
        "https://www.instagram.com/reel/Cached001/",
        "https://www.instagram.com/reel/Cached002/",
    ]
    for u in urls:
        pipeline.add(u)

    sleeps = []
    monkeypatch.setattr(bulk_mod.time, "sleep", lambda sec: sleeps.append(sec))

    mgr.start(pipeline, urls, max_workers=1)
    if mgr._thread is not None:
        mgr._thread.join(timeout=5.0)

    assert mgr.already_saved == 2
    assert sleeps == []


def test_pipeline_reuses_cached_work_dir_after_enrichment_error(tmp_path):
    class DirWritingDownloader:
        def __init__(self):
            self.calls = 0

        def download(self, url: str, shortcode: str, dest):
            self.calls += 1
            dest.mkdir(parents=True, exist_ok=True)
            img = tiny_png(dest / "frame.png")
            return RawPost(
                url=url,
                shortcode=shortcode,
                media_type=MediaType.reel,
                creator="ada",
                caption="Cached reel caption",
                local_files=[img],
            )

    pipeline, downloader, enricher = make_pipeline(tmp_path, downloader=DirWritingDownloader())
    original_enrich = enricher.enrich

    def flaky_enrich(raw):
        if enricher.calls == 0:
            enricher.calls += 1
            raise EnrichmentError("429 RESOURCE_EXHAUSTED")
        return original_enrich(raw)

    enricher.enrich = flaky_enrich

    url = "https://www.instagram.com/reel/Retry429/"
    with pytest.raises(EnrichmentError):
        pipeline.add(url)

    work = work_root(pipeline.settings) / "Retry429"
    assert list_media(work)
    assert downloader.calls == 1

    # Second call reuses cached work directory instead of re-downloading
    result = pipeline.add(url)
    assert downloader.calls == 1
    assert result.note.shortcode == "Retry429"


def test_extract_instagram_urls_supports_share_links():
    raw = """
    https://www.instagram.com/share/reel/BAL12345/
    https://www.instagram.com/reel/Direct99/?igsh=foo
    """
    urls = extract_instagram_urls(raw, "list.txt")
    assert "https://www.instagram.com/share/reel/BAL12345/" in urls
    assert "https://www.instagram.com/reel/Direct99/" in urls


def test_gemini_keys_dedup_and_failover():
    from instaflow.config import Settings, gemini_keys
    from instaflow.enrichment.gemini import GeminiEnricher

    s = Settings(
        gemini_api_key="key-one",
        gemini_api_key_2="key-two",
        gemini_api_keys="key-two, key-three",
    )
    assert gemini_keys(s) == ["key-one", "key-two", "key-three"]
    enricher = GeminiEnricher(gemini_keys(s), "gemini-3.5-flash-lite")
    assert enricher.api_keys == ["key-one", "key-two", "key-three"]
    assert enricher.api_key == "key-one"
