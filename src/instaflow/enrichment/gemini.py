from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

from instaflow.enrichment.prompts import (
    AUDIO_TRANSCRIPTION_PROMPT,
    DM_PROMPT,
    SYSTEM_PROMPT,
    user_prompt,
)
from instaflow.errors import EnrichmentError
from instaflow.models import EnrichedPost, RawPost, Resource

log = logging.getLogger(__name__)

_AUDIO_LIMIT = 15 * 1024 * 1024
_VIDEO_LIMIT = 20 * 1024 * 1024
_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".m4v": "video/mp4",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
}


def parse_model_json(text: str) -> dict:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    data = json.loads(cleaned)
    if not isinstance(data, dict):
        raise EnrichmentError("Gemini returned JSON that was not an object")
    return data


class GeminiEnricher:
    def __init__(self, api_key: str, model: str, transcriber=None):
        self.api_key = api_key
        self.model = model
        self.transcriber = transcriber

    def transcribe_audio(self, audio: Path | None) -> str | None:
        if audio is None or not audio.is_file() or audio.stat().st_size == 0:
            return None
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise EnrichmentError("The google-genai package is not installed") from exc

        client = genai.Client(api_key=self.api_key)
        part = _file_part(audio)
        candidate_transcribers = [
            "gemini-3.8-flash",
            "gemini-3.1-flash-lite",
            "gemini-3-flash-preview",
            "gemini-3.5-flash-lite",
            "gemini-3.5-flash",
            "gemini-flash-latest",
        ]
        last_exc = None

        for model_name in candidate_transcribers:
            for attempt in range(1, 3):
                try:
                    res = client.models.generate_content(
                        model=model_name,
                        contents=[part, AUDIO_TRANSCRIPTION_PROMPT],
                        config=types.GenerateContentConfig(temperature=0.1),
                    )
                    text = getattr(res, "text", None) or ""
                    cleaned = text.strip()
                    if cleaned and cleaned != "(Background music only, no speech)":
                        log.info("Audio transcribed successfully using %s", model_name)
                        return cleaned
                    if cleaned == "(Background music only, no speech)":
                        return None
                    break
                except Exception as exc:
                    last_exc = exc
                    err_msg = str(exc)
                    if "503" in err_msg or "429" in err_msg or "UNAVAILABLE" in err_msg:
                        log.warning(
                            "Transcription model %s transient error (%s), retrying (attempt %d)...",
                            model_name,
                            err_msg[:80],
                            attempt,
                        )
                        time.sleep(2 * attempt)
                        continue
                    log.warning("Transcription model %s failed (%s), trying next candidate...", model_name, err_msg[:80])
                    break

        if self.transcriber is not None:
            try:
                log.info("Falling back to Groq transcriber...")
                return self.transcriber.transcribe(audio)
            except Exception as exc:
                log.warning("Groq transcriber fallback also failed: %s", exc)

        log.warning("Audio transcription could not be completed: %s", last_exc)
        return None

    def enrich(self, raw: RawPost) -> EnrichedPost:
        if not self.api_key:
            raise EnrichmentError("GEMINI_API_KEY is required")

        # 1. Check for subtitles first, then extract audio transcript if available
        transcript = raw.transcript
        if not transcript and raw.audio_path and raw.audio_path.is_file():
            transcript = self.transcribe_audio(raw.audio_path)

        # 2. Generate structured note using caption, transcript, and keyframes
        data = self._generate(raw, transcript=transcript, attach_audio=False)
        data["transcript"] = transcript or data.get("transcript")
        try:
            return EnrichedPost.model_validate(data)
        except Exception as exc:
            raise EnrichmentError(f"Gemini returned an unexpected shape: {exc}") from exc

    def extract_dm(self, text: str | None, image: Path | None) -> list[Resource]:
        if not self.api_key:
            raise EnrichmentError("GEMINI_API_KEY is required to read a DM")
        parts = self._parts_for_dm(text, image)
        data = self._call(parts, DM_PROMPT)
        resources = []
        for item in data.get("resources") or []:
            if isinstance(item, dict) and item.get("name"):
                resources.append(Resource.model_validate(item))
        return resources

    def _generate(self, raw: RawPost, *, transcript: str | None, attach_audio: bool) -> dict:
        prompt = user_prompt(
            caption=raw.caption,
            creator=raw.creator,
            media_type=raw.media_type.value,
            transcript=transcript,
        )
        parts: list[object] = [prompt]
        parts.extend(self._image_parts(raw))
        if attach_audio and raw.audio_path is not None:
            parts.append(_file_part(raw.audio_path))
        return self._call(parts, SYSTEM_PROMPT)

    def _image_parts(self, raw: RawPost) -> list[object]:
        parts: list[object] = []
        frames = [path for path in raw.frame_paths if path.is_file()]
        images = [path for path in raw.local_files if path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}]
        chosen = frames or images
        for path in chosen[:8]:
            parts.append(_file_part(path))
        if not chosen:
            for path in raw.local_files:
                if path.suffix.lower() in {".mp4", ".mov", ".webm", ".m4v"} and path.stat().st_size <= _VIDEO_LIMIT:
                    parts.append(_file_part(path))
                    break
        return parts

    def _parts_for_dm(self, text: str | None, image: Path | None) -> list[object]:
        parts: list[object] = [text or "Read the attached screenshot."]
        if image is not None:
            if not image.is_file():
                raise EnrichmentError(f"DM image does not exist: {image}")
            parts.append(_file_part(image))
        return parts

    def _call(self, parts: list[object], system: str) -> dict:
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:
            raise EnrichmentError("The google-genai package is not installed") from exc
        client = genai.Client(api_key=self.api_key)
        response = None
        last_exc = None
        candidate_models = [self.model]
        for fallback in (
            "gemini-3.1-flash-lite",
            "gemini-3-flash-preview",
            "gemini-3.5-flash-lite",
            "gemini-3.8-flash",
            "gemini-3.5-flash",
            "gemini-flash-latest",
        ):
            if fallback not in candidate_models:
                candidate_models.append(fallback)

        for current_model in candidate_models:
            for attempt in range(1, 3):
                try:
                    response = client.models.generate_content(
                        model=current_model,
                        contents=parts,
                        config=types.GenerateContentConfig(
                            system_instruction=system,
                            response_mime_type="application/json",
                            temperature=0.2,
                        ),
                    )
                    break
                except Exception as exc:
                    last_exc = exc
                    err_msg = str(exc)
                    if "503" in err_msg or "429" in err_msg or "UNAVAILABLE" in err_msg:
                        log.warning("Model %s transient error (%s), retrying (attempt %d)...", current_model, err_msg[:80], attempt)
                        time.sleep(2 * attempt)
                        continue
                    log.warning("Model %s failed (%s), trying next candidate...", current_model, err_msg[:80])
                    break
            if response is not None:
                break
        if response is None:
            raise EnrichmentError(f"Gemini call failed after retries across candidate models: {last_exc}")
        text = getattr(response, "text", None) or ""
        if not text.strip():
            raise EnrichmentError("Gemini returned an empty response")
        try:
            return parse_model_json(text)
        except json.JSONDecodeError as exc:
            raise EnrichmentError(f"Gemini did not return JSON: {exc}") from exc


class GroqTranscriber:
    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model

    def transcribe(self, audio: Path) -> str:
        if not self.api_key:
            raise EnrichmentError("GROQ_API_KEY is required to transcribe audio")
        if not audio.is_file():
            raise EnrichmentError(f"Audio file does not exist: {audio}")
        try:
            from groq import Groq
        except ImportError as exc:
            raise EnrichmentError("The groq package is not installed") from exc
        client = Groq(api_key=self.api_key)
        try:
            with audio.open("rb") as handle:
                result = client.audio.transcriptions.create(
                    file=(audio.name, handle),
                    model=self.model,
                    response_format="text",
                )
        except Exception as exc:
            raise EnrichmentError(f"Groq transcription failed: {exc}") from exc
        text = result if isinstance(result, str) else getattr(result, "text", str(result))
        cleaned = text.strip()
        if not cleaned:
            raise EnrichmentError("Groq returned an empty transcript")
        return cleaned


def _file_part(path: Path):
    from google.genai import types

    mime = _MIME.get(path.suffix.lower(), "application/octet-stream")
    return types.Part.from_bytes(data=path.read_bytes(), mime_type=mime)


def _audio_rejected(exc: EnrichmentError) -> bool:
    text = str(exc).lower()
    needles = ("audio", "mime", "unsupported", "invalid argument", "payload", "too large", "400")
    return any(needle in text for needle in needles)
