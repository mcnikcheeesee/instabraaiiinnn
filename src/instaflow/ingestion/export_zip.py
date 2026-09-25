from __future__ import annotations

import zipfile
from pathlib import Path


def export_note_zip(vault: Path, shortcode: str, note_file: Path, dest: Path) -> Path:
    """Zip the note plus its copied attachments. CDN links are not included."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    attachment_dir = vault / "Attachments" / shortcode
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        if note_file.is_file():
            archive.write(note_file, arcname=note_file.name)
        if attachment_dir.is_dir():
            for path in sorted(attachment_dir.rglob("*")):
                if path.is_file():
                    archive.write(path, arcname=str(Path("Attachments") / shortcode / path.name))
    return dest
