from __future__ import annotations

import re
import shutil
import threading
from pathlib import Path

from instaflow.errors import InstaFlowError
from instaflow.export.render import jinja_env
from instaflow.models import MediaType, ProcessedNote, Subject

_VIDEO_EXT = {".mp4", ".mov", ".webm", ".m4v", ".mkv"}


class AttachmentError(InstaFlowError):
    pass


def safe_filename(text: str, fallback: str = "note") -> str:
    cleaned = re.sub(r'[\\/*?:"<>|#^\[\]]', "", str(text))
    cleaned = " ".join(cleaned.split()).strip()
    if not cleaned:
        cleaned = fallback
    if len(cleaned) > 80:
        cleaned = cleaned[:80].rsplit(" ", 1)[0].strip()
    return cleaned


def note_relative(
    category: Subject | str,
    topic: str | None = None,
    shortcode: str | None = None,
    subcategory: str | None = None,
    media_type: MediaType | str | None = None,
) -> Path:
    # Handle backwards-compatible calls: note_relative(subject, media_type, shortcode)
    if topic is None and shortcode is None and media_type is not None:
        cat_dir = safe_filename(category.value if isinstance(category, Subject) else str(category))
        return Path(cat_dir) / f"{media_type}.md"

    cat_name = category.value if isinstance(category, Subject) else str(category or "General")
    cat_dir = safe_filename(cat_name, fallback="General")
    filename = safe_filename(topic or shortcode or "note", fallback=shortcode or "note")
    if subcategory and subcategory.strip():
        sub_dir = safe_filename(subcategory.strip(), fallback="")
        if sub_dir:
            return Path(cat_dir) / sub_dir / f"{filename}.md"
    return Path(cat_dir) / f"{filename}.md"


def copy_attachment(src: str | Path, vault: Path, shortcode: str, dest_name: str | None = None) -> str:
    raw = str(src).strip()
    if raw.startswith("http://") or raw.startswith("https://"):
        raise AttachmentError("A CDN URL is not an attachment. Copy a local file into the vault.")
    path = Path(raw)
    if not path.is_file():
        raise AttachmentError(f"Media file does not exist: {path}")
    dest_dir = vault / "Attachments" / shortcode
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / (dest_name or path.name)
    if path.resolve() != dest.resolve():
        shutil.copy2(path, dest)
    return f"Attachments/{shortcode}/{dest.name}"


def render_note(note: ProcessedNote) -> str:
    env = jinja_env()
    template = env.get_template("post.md.j2")
    category = getattr(note, "category", None) or getattr(note, "subject", "General")
    if hasattr(category, "value"):
        category = category.value
    subcategory = getattr(note, "subcategory", None)
    tags = getattr(note, "tags", [])
    return template.render(
        topic=note.topic,
        creator=note.creator,
        caption=note.caption,
        source_url=note.url,
        shortcode=note.shortcode,
        media_type=note.media_type.value,
        category=str(category),
        subcategory=subcategory,
        subject=str(category),
        tags=tags,
        needs_dm=note.needs_dm,
        comment_keyword=note.comment_keyword,
        dm_promise=getattr(note, "dm_promise", None),
        status=note.status,
        created=note.created_at,
        updated=note.updated_at,
        summary=note.summary,
        claims=note.claims,
        resources=[item.model_dump() for item in note.resources],
        transcript=note.transcript,
        dm_text=note.dm_text,
        attachments=note.attachments,
    )


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


class VaultWriter:
    def __init__(self, vault: Path, discard_video: bool = False):
        self.vault = vault
        self.discard_video = discard_video
        self._lock = threading.Lock()

    def write(
        self,
        note: ProcessedNote,
        source_files: list[Path] | None = None,
        previous_relative: str | None = None,
    ) -> Path:
        with self._lock:
            return self._write_locked(note, source_files, previous_relative)

    def _write_locked(
        self,
        note: ProcessedNote,
        source_files: list[Path] | None = None,
        previous_relative: str | None = None,
    ) -> Path:
        if not note.topic.strip() or note.topic.strip().lower() in {"untitled", "unknown", "n/a"}:
            raise InstaFlowError("Refusing to write a note without a real topic")
        if source_files is not None:
            if not source_files:
                raise AttachmentError("Refusing to write a note without a local media file")
            copied: list[str] = []
            used: set[str] = set()
            for index, path in enumerate(source_files, start=1):
                name = path.name
                if name in used:
                    name = f"{path.stem}-{index}{path.suffix}"
                used.add(name)
                copied.append(copy_attachment(path, self.vault, note.shortcode, dest_name=name))
            if self.discard_video:
                copied = _drop_videos(self.vault, copied)
            note.attachments = copied
        category = getattr(note, "category", None) or getattr(note, "subject", "General")
        if hasattr(category, "value"):
            category = category.value
        subcategory = getattr(note, "subcategory", None)
        relative = note_relative(
            category=str(category),
            topic=note.topic,
            shortcode=note.shortcode,
            subcategory=subcategory,
        )
        path = self.vault / relative
        if previous_relative and previous_relative != relative.as_posix():
            old = self.vault / previous_relative
            if old.is_file() and old.resolve() != path.resolve():
                old.unlink()
        atomic_write(path, render_note(note))
        return path


def _drop_videos(vault: Path, relative_paths: list[str]) -> list[str]:
    kept: list[str] = []
    for relative in relative_paths:
        path = vault / relative
        if path.suffix.lower() in _VIDEO_EXT and path.is_file():
            parent = path.parent
            path.unlink()
            if parent.is_dir() and not any(parent.iterdir()):
                try:
                    parent.rmdir()
                except OSError:
                    pass
            att_root = vault / "Attachments"
            if att_root.is_dir() and not any(att_root.iterdir()):
                try:
                    att_root.rmdir()
                except OSError:
                    pass
            continue
        kept.append(relative)
    return kept
