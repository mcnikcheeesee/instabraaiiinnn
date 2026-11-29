from __future__ import annotations

import json
import logging
import re
import threading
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
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        raise EnrichmentError("Gemini returned JSON that was not an object")
    return data


def _parse_retry_delay(err_msg: str, default_delay: float = 4.0) -> float:
    match = re.search(r"retry in (\d+(?:\.\d+)?)s", err_msg, re.IGNORECASE)
    if not match:
        match = re.search(r"retryDelay': '(\d+)s", err_msg)
    if match:
        return min(float(match.group(1)) + 1.0, 8.0)
    return min(default_delay, 8.0)


def _is_daily_quota_error(err_msg: str) -> bool:
    return "GenerateRequestsPerDay" in err_msg or "PerDay" in err_msg


def _is_transient_error(err_msg: str) -> bool:
    return any(tok in err_msg for tok in ("503", "429", "UNAVAILABLE", "RESOURCE_EXHAUSTED"))


class GeminiEnricher:
    def __init__(self, api_key: str | list[str], model: str, transcriber=None):
        if isinstance(api_key, str):
            keys = [k.strip() for k in api_key.split(",") if k.strip()]
        else:
            keys = [str(k).strip() for k in api_key if str(k).strip()]
        self.api_keys: list[str] = list(dict.fromkeys(keys))
        self.api_key: str = self.api_keys[0] if self.api_keys else ""
        self.model = model
        self.transcriber = transcriber
        self._daily_exhausted: set[tuple[int, str]] = set()
        self._clients: dict[str, object] = {}
        self._clients_lock = threading.Lock()

    def _get_client(self, key: str):
        from google import genai
        from google.genai import types

        with self._clients_lock:
            client = self._clients.get(key)
            if client is None:
                client = genai.Client(
                    api_key=key,
                    http_options=types.HttpOptions(
                        timeout=45000,
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                )
                self._clients[key] = client
            return client

    def _run_with_failover(
        self,
        candidate_models: list[str],
        contents: list[object],
        config: object,
    ) -> tuple[object | None, Exception | None]:
        last_exc: Exception | None = None
        for model_name in candidate_models:
            tried_any = False
            transient_err: str | None = None
            hard_model_error = False

            for key_idx, key in enumerate(self.api_keys):
                if (key_idx, model_name) in self._daily_exhausted:
                    continue
                tried_any = True
                try:
                    client = self._get_client(key)
                    res = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=config,
                    )
                    return res, None
                except Exception as exc:
                    last_exc = exc
                    err_msg = str(exc)
                    if _is_daily_quota_error(err_msg):
                        log.warning("Key #%d %s daily quota exhausted, skipping pair...", key_idx + 1, model_name)
                        self._daily_exhausted.add((key_idx, model_name))
                        continue
                    if _is_transient_error(err_msg):
                        log.warning(
                            "Key #%d %s transient error (%s), trying next...",
                            key_idx + 1,
                            model_name,
                            err_msg[:80],
                        )
                        transient_err = err_msg
                        continue
                    log.warning("Model %s failed (%s), trying next model...", model_name, err_msg[:80])
                    hard_model_error = True
                    break

            if hard_model_error or not tried_any:
                continue
            if transient_err is not None:
                continue
        return None, last_exc

    def transcribe_audio(self, audio: Path | None) -> str | None:
        if audio is None or not audio.is_file() or audio.stat().st_size == 0:
            return None
        try:
            from google.genai import types
        except ImportError as exc:
            raise EnrichmentError("The google-genai package is not installed") from exc

        part = _file_part(audio)
        candidate_transcribers = [
            "gemini-flash-lite-latest",
            "gemini-3-flash-preview",
            "gemini-3.5-flash-lite",
            "gemini-3.6-flash",
            "gemini-3.5-transcribe",
        ]
        res, last_exc = self._run_with_failover(
            candidate_transcribers,
            [part, AUDIO_TRANSCRIPTION_PROMPT],
            types.GenerateContentConfig(temperature=0.1),
        )
        if res is not None:
            text = getattr(res, "text", None) or ""
            if not text.strip():
                text = _audio_transcription_text(res) or ""
            cleaned = text.strip()
            if cleaned == "(Background music only, no speech)":
                return None
            if cleaned:
                log.info("Audio transcribed successfully")
                return cleaned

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

        transcript = raw.transcript
        has_inline_audio = (
            not transcript
            and raw.audio_path is not None
            and raw.audio_path.is_file()
            and 0 < raw.audio_path.stat().st_size <= _AUDIO_LIMIT
        )

        # Single-pass enrichment with inline audio + keyframes (cuts latency & quota in half)
        if has_inline_audio:
            try:
                data = self._generate(raw, transcript=None, attach_audio=True)
                data["transcript"] = data.get("transcript") or None
                return EnrichedPost.model_validate(data)
            except EnrichmentError as exc:
                if not _audio_rejected(exc):
                    raise
                log.info("Inline audio rejected; falling back to dedicated transcription pass")
                transcript = self.transcribe_audio(raw.audio_path)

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
        for path in chosen[:4]:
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
            from google.genai import types
        except ImportError as exc:
            raise EnrichmentError("The google-genai package is not installed") from exc
        if not self.api_keys:
            raise EnrichmentError("GEMINI_API_KEY is required")

        candidate_models = [self.model]
        for fallback in (
            "gemini-flash-lite-latest",
            "gemini-3-flash-preview",
            "gemini-3.5-flash-lite",
            "gemini-3.6-flash",
        ):
            if fallback not in candidate_models:
                candidate_models.append(fallback)

        response, last_exc = self._run_with_failover(
            candidate_models,
            parts,
            types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                temperature=0.2,
            ),
        )
        if response is None:
            raise EnrichmentError(f"Gemini call failed after retries across keys/models: {last_exc}")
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


def _audio_transcription_text(res: object) -> str:
    candidates = getattr(res, "candidates", None) or []
    content = getattr(candidates[0], "content", None) if candidates else None
    for part in getattr(content, "parts", None) or []:
        transcription = getattr(part, "audio_transcription", None)
        text = getattr(transcription, "text", "") if transcription else ""
        if text:
            return text
    return ""


def _file_part(path: Path):
    from google.genai import types

    mime = _MIME.get(path.suffix.lower(), "application/octet-stream")
    return types.Part.from_bytes(data=path.read_bytes(), mime_type=mime)


def _audio_rejected(exc: EnrichmentError) -> bool:
    text = str(exc).lower()
    needles = ("audio", "mime", "unsupported", "invalid argument", "payload", "too large", "400")
    return any(needle in text for needle in needles)
