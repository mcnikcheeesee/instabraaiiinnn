from __future__ import annotations

import io
import json
import logging
import queue
import re
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from instaflow.ingestion.urls import canonical_url, parse_shortcode, unwrap_instagram_url

log = logging.getLogger(__name__)

INSTAGRAM_URL_REGEX = re.compile(
    r"https?://(?:www\.)?instagram\.com/(?:[\w.]+/)?(?:p|reel|reels|tv|share(?:/(?:p|reel|reels|tv))?)/([a-zA-Z0-9_-]+)/?",
    re.IGNORECASE,
)


def extract_instagram_urls(content: bytes | str, filename: str = "") -> list[str]:
    """Parse text, HTML, JSON, or ZIP archives and extract all Instagram reel/post URLs."""
    urls: list[str] = []
    lower_name = filename.lower()

    # Handle ZIP archives
    if lower_name.endswith(".zip") or (isinstance(content, bytes) and content.startswith(b"PK\x03\x04")):
        try:
            with zipfile.ZipFile(io.BytesIO(content if isinstance(content, bytes) else content.encode())) as z:
                for member in z.namelist():
                    if member.endswith("/") or member.startswith("__MACOSX"):
                        continue
                    try:
                        extracted = z.read(member)
                        sub_urls = extract_instagram_urls(extracted, member)
                        urls.extend(sub_urls)
                    except Exception as exc:
                        log.warning("Could not read zip entry %s: %s", member, exc)
        except Exception as exc:
            log.warning("Failed to inspect zip file: %s", exc)
        return _deduplicate(urls)

    # Convert bytes to string
    text = content.decode("utf-8", errors="ignore") if isinstance(content, bytes) else content

    # Handle JSON format
    if lower_name.endswith(".json") or text.strip().startswith(("{", "[")):
        try:
            data = json.loads(text)
            urls.extend(_walk_json_for_urls(data))
        except Exception:
            pass

    # Extract regex matches across text or HTML
    for match in INSTAGRAM_URL_REGEX.finditer(text):
        raw_match = match.group(0)
        if "/share/" in raw_match.lower():
            urls.append(raw_match.rstrip("/") + "/")
        else:
            shortcode = match.group(1)
            kind = "reel" if "/reel" in raw_match.lower() else "p"
            urls.append(f"https://www.instagram.com/{kind}/{shortcode}/")

    return _deduplicate(urls)


def _walk_json_for_urls(obj: Any) -> list[str]:
    found: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str):
                for m in INSTAGRAM_URL_REGEX.finditer(v):
                    found.append(m.group(0))
            else:
                found.extend(_walk_json_for_urls(v))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_walk_json_for_urls(item))
    return found


def _deduplicate(urls: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw_url in urls:
        u = unwrap_instagram_url(raw_url)
        try:
            shortcode = parse_shortcode(u)
            if shortcode not in seen:
                seen.add(shortcode)
                result.append(canonical_url(u, shortcode))
        except Exception:
            clean = u.split("?")[0].rstrip("/") + "/" if "instagram.com" in u.lower() else u
            if clean and clean not in seen:
                seen.add(clean)
                result.append(clean)
    return result


class BulkJobManager:
    """Thread-safe background queue manager for bulk reel ingestion."""

    _instance: BulkJobManager | None = None
    _lock = threading.Lock()

    def __new__(cls) -> BulkJobManager:
        with cls._lock:
            if cls._instance is None:
                cls._instance = super().__new__(cls)
                cls._instance._init()
            return cls._instance

    def _init(self) -> None:
        self.is_running: bool = False
        self.should_stop: bool = False
        self.total: int = 0
        self.processed: int = 0
        self.success: int = 0
        self.failed: int = 0
        self.already_saved: int = 0
        self.consecutive_failures: int = 0
        self.last_successful_title: str = ""
        self.last_successful_url: str = ""
        self.stopped_reason: str = ""
        self.worker_count: int = 1
        self.current_url: str = ""
        self.current_title: str = ""
        self.current_index: int = 0
        self.start_time: float = 0.0
        self.durations: list[float] = []
        self.items: list[dict[str, Any]] = []
        self._thread: threading.Thread | None = None

    def start(self, pipeline, urls: list[str], max_workers: int = 2, from_inbox: bool = False) -> dict[str, Any]:
        with self._lock:
            if self.is_running:
                return {"error": "A bulk job is already in progress"}

            deduped = _deduplicate(urls)
            if not deduped:
                return {"error": "No valid Instagram URLs provided"}

            self.is_running = True
            self.should_stop = False
            self.consecutive_failures = 0
            self.stopped_reason = ""
            self.last_successful_title = ""
            self.last_successful_url = ""
            self.total = len(deduped)
            self.processed = 0
            self.success = 0
            self.failed = 0
            self.already_saved = 0
            self.current_url = ""
            self.current_title = ""
            self.current_index = 0
            self.start_time = time.time()
            self.durations = []
            self.items = []

            work_queue: queue.Queue[tuple[int, str]] = queue.Queue()
            for idx, url in enumerate(deduped, 1):
                work_queue.put((idx, url))

            worker_count = min(max_workers, len(deduped))
            self.worker_count = worker_count
            self._thread = threading.Thread(
                target=self._run_concurrent,
                args=(pipeline, work_queue, worker_count, from_inbox),
                daemon=True,
            )
            self._thread.start()

            return {
                "started": True,
                "total": self.total,
                "status": "running",
            }

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if not self.is_running:
                return {"message": "No active bulk job running"}
            self.should_stop = True
            return {"message": "Stopping bulk job..."}

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            elapsed = time.time() - self.start_time if self.is_running and self.start_time else 0.0
            avg_duration = sum(self.durations) / len(self.durations) if self.durations else 8.0
            remaining_items = max(0, self.total - self.processed)
            eta_seconds = (
                int((remaining_items * avg_duration) / max(self.worker_count, 1))
                if self.is_running
                else 0
            )

            return {
                "is_running": self.is_running,
                "total": self.total,
                "processed": self.processed,
                "success": self.success,
                "failed": self.failed,
                "already_saved": self.already_saved,
                "consecutive_failures": self.consecutive_failures,
                "last_successful_title": self.last_successful_title,
                "last_successful_url": self.last_successful_url,
                "failsafe_triggered": bool(self.stopped_reason),
                "stopped_reason": self.stopped_reason,
                "progress_percent": int((self.processed / self.total * 100)) if self.total > 0 else 0,
                "current_url": self.current_url,
                "current_title": self.current_title,
                "current_index": self.current_index,
                "elapsed_seconds": int(elapsed),
                "eta_seconds": eta_seconds,
                "items": self.items[-15:],  # Return most recent 15 processed items
            }

    def _run_concurrent(
        self,
        pipeline,
        work_queue: queue.Queue[tuple[int, str]],
        worker_count: int,
        from_inbox: bool = False,
    ) -> None:
        def _mark_inbox(code: str, st: str, err: str | None = None) -> None:
            if hasattr(pipeline, "db") and hasattr(pipeline.db, "mark_inbox_status"):
                try:
                    pipeline.db.mark_inbox_status(code, st, error=err)
                except Exception:
                    pass

        def _worker():
            items_done = 0
            while not self.should_stop:
                try:
                    idx, url = work_queue.get_nowait()
                except queue.Empty:
                    break

                with self._lock:
                    self.current_index = idx
                    self.current_url = url
                    self.current_title = "Processing..."

                item_start = time.time()
                status = "success"
                note_title = ""
                is_cached = False
                shortcode = ""
                try:
                    shortcode = parse_shortcode(url)
                except Exception:
                    shortcode = url

                try:
                    try:
                        result = pipeline.add(url, force=False)
                    except Exception as exc:
                        err_str = str(exc)
                        if not any(tok in err_str for tok in ("429", "RESOURCE_EXHAUSTED", "503", "UNAVAILABLE")):
                            raise
                        log.warning("Bulk item %s hit transient AI error, pausing 6s before retry...", url)
                        time.sleep(6.0)
                        result = pipeline.add(url, force=False)

                    duration = time.time() - item_start
                    shortcode = result.note.shortcode or shortcode
                    note_title = result.note.topic or shortcode
                    is_cached = result.already_saved
                    _mark_inbox(shortcode, "done")

                    with self._lock:
                        self.durations.append(duration)
                        self.processed += 1
                        self.consecutive_failures = 0
                        self.last_successful_title = note_title
                        self.last_successful_url = url
                        if is_cached:
                            self.already_saved += 1
                            status = "already_saved"
                        else:
                            self.success += 1
                            items_done += 1
                        self.current_title = note_title
                        self.items.append({
                            "shortcode": shortcode,
                            "url": url,
                            "title": note_title,
                            "category": result.note.category,
                            "status": status,
                            "error": None,
                            "duration_s": round(duration, 1),
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        })

                except Exception as exc:
                    duration = time.time() - item_start
                    log.warning("Bulk item %s failed: %s", url, exc)
                    _mark_inbox(shortcode, "failed", str(exc))
                    items_done += 1
                    with self._lock:
                        self.durations.append(duration)
                        self.processed += 1
                        self.failed += 1
                        self.consecutive_failures += 1
                        self.items.append({
                            "shortcode": shortcode,
                            "url": url,
                            "title": shortcode,
                            "category": "Error",
                            "status": "failed",
                            "error": str(exc),
                            "duration_s": round(duration, 1),
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        })

                        if self.consecutive_failures > 10:
                            self.should_stop = True
                            self.stopped_reason = (
                                f"FAILSAFE TRIGGERED: {self.consecutive_failures} consecutive reels failed! "
                                f"Last successfully ingested reel: '{self.last_successful_title}' ({self.last_successful_url})"
                            )
                            log.critical(self.stopped_reason)

                finally:
                    work_queue.task_done()
                    if not self.should_stop and not is_cached and not work_queue.empty():
                        if items_done > 0 and items_done % 15 == 0:
                            log.info("Batch checkpoint: completed group of 15 items. Taking a 5-second breather...")
                            time.sleep(5.0)
                        else:
                            time.sleep(1.5)

        threads = []
        try:
            for _ in range(worker_count):
                t = threading.Thread(target=_worker, daemon=True)
                threads.append(t)
                t.start()

            for t in threads:
                t.join()

            if from_inbox:
                while not work_queue.empty():
                    try:
                        _idx, leftover_url = work_queue.get_nowait()
                        try:
                            _mark_inbox(parse_shortcode(leftover_url), "pending")
                        except Exception:
                            pass
                        work_queue.task_done()
                    except queue.Empty:
                        break
        finally:
            with self._lock:
                self.is_running = False
                self.current_url = ""
                self.current_title = ""
