from __future__ import annotations

import struct
import zlib
from pathlib import Path

from instaflow.config import Settings
from instaflow.db import Database
from instaflow.export.writer import VaultWriter
from instaflow.models import EnrichedPost, MediaType, RawPost, Subject
from instaflow.pipeline import Pipeline


def tiny_png(path: Path) -> Path:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"\x00\xff\x00\x00"
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)
    return path


def settings_for(tmp_path: Path) -> Settings:
    return Settings(
        obsidian_vault_path=str(tmp_path / "vault"),
        database_path=str(tmp_path / "data" / "instaflow.db"),
        delete_download_cache=True,
        gemini_api_key="",
        groq_api_key="",
    )


class FakeDownloader:
    def __init__(self, png: Path, caption: str = "A reel about queues.", creator: str = "ada"):
        self.png = png
        self.caption = caption
        self.creator = creator
        self.calls = 0
        self.files: list[Path] | None = None

    def download(self, url: str, shortcode: str, dest: Path) -> RawPost:
        self.calls += 1
        dest.mkdir(parents=True, exist_ok=True)
        files = self.files if self.files is not None else [self.png]
        return RawPost(
            url=url,
            shortcode=shortcode,
            media_type=MediaType.reel,
            creator=self.creator,
            caption=self.caption,
            local_files=files,
        )


class FakeEnricher:
    def __init__(self, enriched: EnrichedPost | None = None):
        self.enriched = enriched or EnrichedPost(
            topic="Queue the work",
            summary="She walks through a queue that survives sleep.",
            claims=["The Mac can sleep between jobs."],
            subject=Subject.Engineering,
            creator="ada",
        )
        self.calls = 0
        self.dm_resources = []

    def enrich(self, raw: RawPost) -> EnrichedPost:
        self.calls += 1
        return self.enriched

    def extract_dm(self, text, image):
        return list(self.dm_resources)


def make_pipeline(tmp_path: Path, downloader=None, enricher=None) -> tuple[Pipeline, FakeDownloader, FakeEnricher]:
    settings = settings_for(tmp_path)
    png = tiny_png(tmp_path / "pixel.png")
    downloader = downloader or FakeDownloader(png)
    enricher = enricher or FakeEnricher()
    pipeline = Pipeline(
        settings=settings,
        db=Database(Path(settings.database_path)),
        downloader=downloader,
        enricher=enricher,
        writer=VaultWriter(Path(settings.obsidian_vault_path)),
        resolver=lambda url: url,
    )
    return pipeline, downloader, enricher
