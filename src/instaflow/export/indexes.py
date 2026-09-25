from __future__ import annotations

from pathlib import Path

import yaml

from instaflow.export.render import jinja_env

INDEXES = {
    "_Index.md": "index.md.j2",
}

_OBSOLETE_INDEXES = ("_Recent.md", "_By Subject.md", "_By Author.md")


def iter_notes(vault: Path) -> list[Path]:
    """Walk all markdown notes in the vault except index/system files."""
    if not vault.is_dir():
        return []
    found: list[Path] = []
    for path in vault.rglob("*.md"):
        rel_parts = path.relative_to(vault).parts
        if any(part.startswith(".") for part in rel_parts):
            continue
        if path.name.startswith("_") or path.name.startswith("."):
            continue
        if "Attachments" in rel_parts:
            continue
        data = read_note(path)
        if data.get("shortcode"):
            found.append(path)
    return sorted(found, key=lambda path: str(path).lower())


def read_note(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    data: dict = {"path": str(path), "name": path.name}
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) >= 3:
            loaded = yaml.safe_load(parts[1]) or {}
            if isinstance(loaded, dict):
                data.update(loaded)
            data["body"] = parts[2].strip()
    return data


def ensure_vault(vault: Path) -> None:
    vault.mkdir(parents=True, exist_ok=True)
    rebuild_indexes(vault)


import threading
_index_lock = threading.Lock()


def rebuild_indexes(vault: Path) -> None:
    with _index_lock:
        vault.mkdir(parents=True, exist_ok=True)
        for obsolete in _OBSOLETE_INDEXES:
            old_path = vault / obsolete
            if old_path.is_file():
                old_path.unlink()
        env = jinja_env()
        for filename, template_name in INDEXES.items():
            text = env.get_template(template_name).render()
            path = vault / filename
            temporary = path.with_suffix(path.suffix + ".tmp")
            temporary.write_text(text, encoding="utf-8")
            temporary.replace(path)
