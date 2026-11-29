from __future__ import annotations

from typing import Any


def clean_surrogates(obj: Any) -> Any:
    """Recursively strip invalid UTF-16 surrogate code points before JSON serialization."""
    if isinstance(obj, str):
        return obj.encode("utf-8", "ignore").decode("utf-8")
    if isinstance(obj, dict):
        return {k: clean_surrogates(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [clean_surrogates(v) for v in obj]
    return obj
