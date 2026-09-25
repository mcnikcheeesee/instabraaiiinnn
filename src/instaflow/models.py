from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import BaseModel, Field, field_validator, model_validator


class MediaType(str, Enum):
    reel = "reel"
    post = "post"
    carousel = "carousel"


class Subject(str, Enum):
    Engineering = "Engineering"
    Career = "Career"
    AI_Tech = "AI_Tech"
    Finance = "Finance"
    Health = "Health"
    Design = "Design"
    Philosophy = "Philosophy"
    General = "General"


SUBJECTS: tuple[str, ...] = tuple(item.value for item in Subject)

_SUBJECT_ALIASES = {
    "engineering": Subject.Engineering,
    "career": Subject.Career,
    "ai": Subject.AI_Tech,
    "ai_tech": Subject.AI_Tech,
    "ai tech": Subject.AI_Tech,
    "aitech": Subject.AI_Tech,
    "tech": Subject.AI_Tech,
    "finance": Subject.Finance,
    "health": Subject.Health,
    "design": Subject.Design,
    "philosophy": Subject.Philosophy,
    "general": Subject.General,
}


def coerce_subject(value: str | None) -> str:
    if not value:
        return "General"
    if hasattr(value, "value"):
        value = value.value
    raw_str = str(value).strip()
    if raw_str.startswith("Subject."):
        raw_str = raw_str.split("Subject.", 1)[1]
    key = raw_str.replace("-", " ").replace("_", " ").lower()
    key = " ".join(key.split())
    if key in _SUBJECT_ALIASES:
        return _SUBJECT_ALIASES[key].value
    compact = key.replace(" ", "")
    for alias, subject in _SUBJECT_ALIASES.items():
        if alias.replace(" ", "") == compact:
            return subject.value
    return " ".join(word.capitalize() for word in raw_str.split())


class Resource(BaseModel):
    kind: str = "url"
    name: str
    url: str | None = None

    @field_validator("kind")
    @classmethod
    def _kind(cls, value: str) -> str:
        allowed = {"repo", "url", "tool", "file", "other"}
        cleaned = (value or "other").strip().lower()
        return cleaned if cleaned in allowed else "other"


class RawPost(BaseModel):
    url: str
    shortcode: str
    media_type: MediaType = MediaType.post
    creator: str | None = None
    caption: str | None = None
    local_files: list[Path] = Field(default_factory=list)
    audio_path: Path | None = None
    frame_paths: list[Path] = Field(default_factory=list)
    transcript: str | None = None

    model_config = {"arbitrary_types_allowed": True}


class EnrichedPost(BaseModel):
    topic: str
    summary: str = ""
    claims: list[str] = Field(default_factory=list)
    resources: list[Resource] = Field(default_factory=list)
    category: str = "General"
    subcategory: str | None = None
    tags: list[str] = Field(default_factory=list)
    subject: str = "General"
    creator: str | None = None
    needs_dm: bool = False
    comment_keyword: str | None = None
    dm_promise: str | None = None
    transcript: str | None = None
    media_type: MediaType | None = None

    @model_validator(mode="before")
    @classmethod
    def _sync(cls, data: object) -> object:
        if isinstance(data, dict):
            cat = data.get("category")
            sub = data.get("subject")
            if not cat and sub:
                data["category"] = sub
            elif cat and not sub:
                data["subject"] = cat
        return data

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, value: object) -> str:
        if not value:
            return "General"
        return coerce_subject(str(value))

    @field_validator("subcategory", mode="before")
    @classmethod
    def _subcategory(cls, value: object) -> str | None:
        if not value:
            return None
        text = str(value).strip()
        return text or None

    @field_validator("tags", mode="before")
    @classmethod
    def _tags(cls, value: object) -> list[str]:
        if not value:
            return []
        if isinstance(value, str):
            return [t.strip().lstrip("#") for t in value.split(",") if t.strip()]
        if isinstance(value, list):
            return [str(t).strip().lstrip("#") for t in value if str(t).strip()]
        return []

    @field_validator("subject", mode="before")
    @classmethod
    def _subject(cls, value: object) -> str:
        if not value:
            return "General"
        return coerce_subject(str(value))

    @field_validator("claims", mode="before")
    @classmethod
    def _claims(cls, value: object) -> list:
        if value is None:
            return []
        if isinstance(value, str):
            return [value]
        return value

    @field_validator("resources", mode="before")
    @classmethod
    def _resources(cls, value: object) -> list:
        return [] if not value else value

    @field_validator("comment_keyword", mode="before")
    @classmethod
    def _keyword(cls, value: object) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None


class ProcessedNote(BaseModel):
    """The document written to the vault and stored in SQLite."""

    url: str
    shortcode: str
    media_type: MediaType
    creator: str = ""
    topic: str
    caption: str = ""
    summary: str = ""
    claims: list[str] = Field(default_factory=list)
    resources: list[Resource] = Field(default_factory=list)
    category: str = "General"
    subcategory: str | None = None
    tags: list[str] = Field(default_factory=list)
    subject: str = "General"
    needs_dm: bool = False
    comment_keyword: str | None = None
    dm_promise: str | None = None
    transcript: str | None = None
    dm_text: str | None = None
    attachments: list[str] = Field(default_factory=list)
    status: str = "complete"
    created_at: str
    updated_at: str

    @model_validator(mode="before")
    @classmethod
    def _sync(cls, data: object) -> object:
        if isinstance(data, dict):
            cat = data.get("category")
            sub = data.get("subject")
            if not cat and sub:
                data["category"] = sub
            elif cat and not sub:
                data["subject"] = cat
        return data

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, value: object) -> str:
        if not value:
            return "General"
        return coerce_subject(str(value))

    @field_validator("subcategory", mode="before")
    @classmethod
    def _subcategory(cls, value: object) -> str | None:
        if not value:
            return None
        text = str(value).strip()
        return text or None

    @field_validator("tags", mode="before")
    @classmethod
    def _tags(cls, value: object) -> list[str]:
        if not value:
            return []
        if isinstance(value, str):
            return [t.strip().lstrip("#") for t in value.split(",") if t.strip()]
        if isinstance(value, list):
            return [str(t).strip().lstrip("#") for t in value if str(t).strip()]
        return []

    @field_validator("subject", mode="before")
    @classmethod
    def _subject(cls, value: object) -> str:
        if not value:
            return "General"
        return coerce_subject(str(value))


class JobResult(BaseModel):
    note: ProcessedNote
    note_file: str
    already_saved: bool = False
    message: str

    model_config = {"arbitrary_types_allowed": True}
