from __future__ import annotations

import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

from instaflow.config import Settings, database_path, gemini_keys, vault_path, work_root
from instaflow.db import Database
from instaflow.enrichment.detect import (
    caption_asks_for_dm,
    detect_comment_keyword,
    merge_resources,
    resources_from_text,
)
from instaflow.enrichment.gemini import GeminiEnricher, GroqTranscriber
from instaflow.errors import EmptyDownloadError, EnrichmentError, InstaFlowError, NotFoundError
from instaflow.export.indexes import ensure_vault, rebuild_indexes
from instaflow.export.writer import VaultWriter
from instaflow.ingestion.download import (
    VIDEO_EXT,
    ToolDownloader,
    infer_media_type,
    list_media,
    metadata_from_dir,
    subtitles_from_dir,
)
from instaflow.ingestion.media import extract_audio, extract_frames, poster_frame
from instaflow.ingestion.oembed import resolve_url
from instaflow.ingestion.urls import UrlError, canonical_url, parse_shortcode
from instaflow.models import EnrichedPost, JobResult, ProcessedNote, RawPost

log = logging.getLogger(__name__)

_BAD_TOPICS = {"untitled", "unknown", "n/a", "none"}


class Pipeline:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        downloader,
        enricher,
        writer: VaultWriter,
        resolver=resolve_url,
    ):
        self.settings = settings
        self.db = db
        self.downloader = downloader
        self.enricher = enricher
        self.writer = writer
        self.resolver = resolver
        self.vault = writer.vault
        ensure_vault(self.vault)

    def add(self, url: str, force: bool = False) -> JobResult:
        source_url, shortcode = self.identify(url)
        existing = self.db.load_note(shortcode)
        if existing and not force:
            note, relative = existing
            return self._finish_existing(note, relative)

        work = work_root(self.settings) / shortcode
        cached_files = list_media(work) if (work.exists() and not force) else []
        if cached_files:
            log.info("Reusing cached download in %s", work)
            creator, caption = metadata_from_dir(work)
            raw = RawPost(
                url=source_url,
                shortcode=shortcode,
                media_type=infer_media_type(source_url, cached_files),
                creator=creator,
                caption=caption,
                local_files=cached_files,
                transcript=subtitles_from_dir(work),
            )
        else:
            if work.exists():
                shutil.rmtree(work)
            work.mkdir(parents=True, exist_ok=True)
            try:
                raw = self.downloader.download(source_url, shortcode, work)
            except EmptyDownloadError:
                shutil.rmtree(work, ignore_errors=True)
                raise
        if not raw.local_files:
            shutil.rmtree(work, ignore_errors=True)
            raise EmptyDownloadError(
                "Instagram returned no media file. Nothing was written."
            )
        if not raw.caption and not raw.creator and not raw.local_files:
            shutil.rmtree(work, ignore_errors=True)
            raise InstaFlowError("Caption, creator, and file are all missing. No note was written.")

        self._prepare_media(raw, work)
        try:
            enriched = self.enricher.enrich(raw)
        except EnrichmentError as exc:
            raise EnrichmentError(f"{exc} Downloaded files were left in {work}") from exc

        previous = existing[0] if existing else None
        previous_path = existing[1] if existing else None
        note = self._compose(raw, enriched, previous)
        sources = self._files_for_vault(raw, work)
        path = self.writer.write(note, source_files=sources, previous_relative=previous_path)
        relative = path.relative_to(self.vault).as_posix()
        self.db.upsert(note, relative)
        if hasattr(self.db, "mark_inbox_status"):
            self.db.mark_inbox_status(shortcode, "done")
        rebuild_indexes(self.vault)
        if self.settings.delete_download_cache:
            shutil.rmtree(work, ignore_errors=True)
        return JobResult(
            note=note,
            note_file=str(path),
            already_saved=False,
            message=self._message(note, path, already_saved=False),
        )

    def merge_dm(self, target: str, text: str | None = None, image: Path | None = None) -> JobResult:
        _url, shortcode = self.identify(target)
        loaded = self.db.load_note(shortcode)
        if loaded is None:
            raise NotFoundError(
                f"No note for {shortcode}. Add the reel first with instaflow add."
            )
        note, relative = loaded
        if image is not None and not image.is_file():
            raise InstaFlowError(f"DM image does not exist: {image}")
        if not (text and text.strip()) and image is None:
            raise InstaFlowError("Paste the DM text or a screenshot.")
        found = resources_from_text(text)
        if image is not None:
            found = merge_resources(found, self._read_dm(text, image, allow_failure=False))
        elif text and text.strip() and not found:
            found = merge_resources(found, self._read_dm(text, None, allow_failure=False))
        if found:
            note.resources = merge_resources(note.resources, found)
            note.needs_dm = False
            note.status = "complete"
        if text and text.strip():
            note.dm_text = text.strip()
        elif image is not None:
            note.dm_text = note.dm_text or "Captured from a screenshot."
        note.updated_at = _now()
        path = self.writer.write(note, source_files=None, previous_relative=relative)
        stored = path.relative_to(self.vault).as_posix()
        self.db.upsert(note, stored)
        rebuild_indexes(self.vault)
        if found:
            message = f"Merged the DM into {path}."
        else:
            message = (
                f"No resources were in that paste. {path} is still incomplete. "
                "The DM text was saved on the note."
            )
        return JobResult(note=note, note_file=str(path), already_saved=True, message=message)

    def dismiss_dm(self, target: str) -> JobResult:
        _url, shortcode = self.identify(target)
        loaded = self.db.load_note(shortcode)
        if loaded is None:
            raise NotFoundError(f"No note found for {shortcode}.")
        note, relative = loaded
        note.needs_dm = False
        note.status = "dismissed"
        note.updated_at = _now()
        path = self.writer.write(note, source_files=None, previous_relative=relative)
        stored = path.relative_to(self.vault).as_posix()
        self.db.upsert(note, stored)
        rebuild_indexes(self.vault)
        return JobResult(
            note=note,
            note_file=str(path),
            already_saved=True,
            message=f"Cancelled DM tracking for {note.title or shortcode}.",
        )

    def identify(self, value: str) -> tuple[str, str]:
        text = value.strip()
        if not text:
            raise InstaFlowError("A URL or shortcode is required")
        try:
            shortcode = parse_shortcode(text)
            return canonical_url(text, shortcode), shortcode
        except UrlError:
            resolved = self.resolver(text)
            shortcode = parse_shortcode(resolved)
            return canonical_url(resolved, shortcode), shortcode

    def _finish_existing(self, note: ProcessedNote, relative: str) -> JobResult:
        path = self.vault / relative
        if not path.is_file():
            path = self.writer.write(note, source_files=None, previous_relative=relative)
            relative = path.relative_to(self.vault).as_posix()
            self.db.upsert(note, relative)
        if hasattr(self.db, "mark_inbox_status"):
            self.db.mark_inbox_status(note.shortcode, "done")
        rebuild_indexes(self.vault)
        return JobResult(
            note=note,
            note_file=str(path),
            already_saved=True,
            message=self._message(note, path, already_saved=True),
        )

    def _prepare_media(self, raw: RawPost, work: Path) -> None:
        videos = [path for path in raw.local_files if path.suffix.lower() in VIDEO_EXT]
        if not videos:
            return
        video = videos[0]
        raw.audio_path = extract_audio(video, work / "audio.mp3")
        raw.frame_paths = extract_frames(video, work / "frames", self.settings.max_frames)

    def _files_for_vault(self, raw: RawPost, work: Path) -> list[Path]:
        if not self.settings.discard_video_attachment:
            return list(raw.local_files)
        kept: list[Path] = []
        for path in raw.local_files:
            if path.suffix.lower() not in VIDEO_EXT:
                kept.append(path)
                continue
            if raw.frame_paths and raw.frame_paths[0].is_file():
                poster = work / f"{path.stem}-poster.jpg"
                shutil.copy2(raw.frame_paths[0], poster)
                kept.append(poster)
            else:
                poster = poster_frame(path, work / f"{path.stem}-poster.jpg")
                if poster is not None:
                    kept.append(poster)
        return kept or list(raw.local_files)

    def _compose(self, raw: RawPost, enriched: EnrichedPost, previous: ProcessedNote | None) -> ProcessedNote:
        topic = (enriched.topic or "").strip()
        if not topic or topic.lower() in _BAD_TOPICS:
            raise EnrichmentError("Refusing to write Untitled. Gemini did not return a topic.")
        keyword = (enriched.comment_keyword or detect_comment_keyword(raw.caption) or None)
        needs_dm = bool(enriched.needs_dm or keyword or caption_asks_for_dm(raw.caption))
        if keyword:
            needs_dm = True
        resources = merge_resources(
            enriched.resources,
            resources_from_text(raw.caption),
            resources_from_text(enriched.transcript),
        )
        now = _now()
        return ProcessedNote(
            url=raw.url,
            shortcode=raw.shortcode,
            media_type=raw.media_type,
            creator=(raw.creator or enriched.creator or "").strip(),
            topic=topic,
            caption=(raw.caption or "").strip(),
            summary=(enriched.summary or "").strip(),
            claims=[claim.strip() for claim in enriched.claims if claim and claim.strip()],
            resources=resources,
            category=enriched.category or str(enriched.subject),
            subcategory=enriched.subcategory,
            tags=list(enriched.tags),
            subject=enriched.category or str(enriched.subject),
            needs_dm=needs_dm,
            comment_keyword=keyword,
            dm_promise=enriched.dm_promise,
            transcript=enriched.transcript,
            dm_text=previous.dm_text if previous else None,
            status="incomplete" if needs_dm else "complete",
            created_at=previous.created_at if previous else now,
            updated_at=now,
        )

    def _read_dm(self, text: str | None, image: Path | None, allow_failure: bool) -> list:
        reader = getattr(self.enricher, "extract_dm", None)
        if reader is None:
            return []
        if image is None and not (text and text.strip()):
            return []
        try:
            return reader(text, image)
        except EnrichmentError:
            if allow_failure:
                log.info("DM text had direct links; structured read failed and was skipped")
                return []
            raise

    def _message(self, note: ProcessedNote, path: Path, already_saved: bool) -> str:
        if already_saved and note.needs_dm:
            keyword = note.comment_keyword or "the word on the reel"
            return (
                f"Already saved {path}. Still incomplete. "
                f"Comment {keyword}, then paste the DM: instaflow dm {note.shortcode}"
            )
        if already_saved:
            return f"Already saved {path}. Same shortcode, same note."
        if note.needs_dm:
            keyword = note.comment_keyword or "the word on the reel"
            return (
                f"Saved {path} as incomplete. Comment {keyword}, then paste the DM: "
                f"instaflow dm {note.shortcode}"
            )
        return f"Saved {path}"


def build_pipeline(settings: Settings) -> Pipeline:
    transcriber = None
    if settings.groq_api_key:
        transcriber = GroqTranscriber(settings.groq_api_key, settings.groq_model)
    cookies_file = settings.cookies_file or None
    keys = gemini_keys(settings)
    return Pipeline(
        settings=settings,
        db=Database(database_path(settings)),
        downloader=ToolDownloader(settings.cookies_browser, cookies_file=cookies_file),
        enricher=GeminiEnricher(keys or settings.gemini_api_key, settings.gemini_model, transcriber),
        writer=VaultWriter(vault_path(settings), discard_video=settings.discard_video_attachment),
        resolver=lambda url: resolve_url(
            url,
            cookies_browser=settings.cookies_browser or None,
            cookies_file=cookies_file,
        ),
    )


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
