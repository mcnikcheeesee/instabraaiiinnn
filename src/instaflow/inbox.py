from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

from instaflow.db import Database

log = logging.getLogger(__name__)
_ICLOUD_LOCK = threading.Lock()


def merge_icloud_inbox(
    db: Database,
    icloud_path: str | Path | None,
    identify_fn: Callable[[str], tuple[str, str]],
) -> dict[str, int]:
    """Read URLs from an optional synced inbox.txt file, enqueue them into SQLite, and clear processed lines."""
    if not icloud_path:
        return {"merged": 0, "skipped": 0, "errors": 0}
    path = Path(icloud_path).expanduser()
    if not path.is_file():
        return {"merged": 0, "skipped": 0, "errors": 0}

    with _ICLOUD_LOCK:
        try:
            raw_text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError as exc:
            log.warning("Could not read iCloud inbox file %s: %s", path, exc)
            return {"merged": 0, "skipped": 0, "errors": 1}

        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        if not lines:
            return {"merged": 0, "skipped": 0, "errors": 0}

        merged = 0
        skipped = 0
        errors = 0
        remaining: list[str] = []

        for line in lines:
            if line.startswith("#"):
                continue
            try:
                canonical, shortcode = identify_fn(line)
                outcome, _row = db.enqueue_inbox(shortcode, canonical, source="icloud")
                if outcome == "stacked":
                    merged += 1
                else:
                    skipped += 1
            except Exception as exc:
                log.warning("Failed to parse iCloud inbox line '%s': %s", line, exc)
                errors += 1
                remaining.append(line)

        try:
            temp = path.with_suffix(path.suffix + ".tmp")
            temp.write_text("\n".join(remaining) + ("\n" if remaining else ""), encoding="utf-8")
            temp.replace(path)
        except OSError as exc:
            log.warning("Could not update iCloud inbox file %s: %s", path, exc)

        return {"merged": merged, "skipped": skipped, "errors": errors}
