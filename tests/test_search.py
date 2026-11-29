from pathlib import Path

from instaflow.export.indexes import iter_notes
from instaflow.models import MediaType, ProcessedNote, Subject
from instaflow.export.writer import VaultWriter

from tests.conftest import tiny_png


def _note(tmp_path: Path, subject: str, kind: str, shortcode: str) -> None:
    vault = tmp_path
    folder = vault / "Categories" / subject / kind
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{shortcode}.md").write_text("---\nshortcode: x\n---\n", encoding="utf-8")


def test_search_walks_only_the_category_tree(tmp_path):
    _note(tmp_path, "Engineering", "Reels", "AbC12345")
    _note(tmp_path, "Design", "Posts", "DeF67890")
    (tmp_path / "Untitled.md").write_text("nope", encoding="utf-8")
    (tmp_path / "Attachments").mkdir()
    (tmp_path / "Attachments" / "loose.md").write_text("nope", encoding="utf-8")
    (tmp_path / "Categories" / "Engineering" / "loose.md").write_text("nope", encoding="utf-8")

    found = iter_notes(tmp_path)
    assert [path.name for path in found] == ["DeF67890.md", "AbC12345.md"]


def test_writer_places_reels_and_posts(tmp_path):
    vault = tmp_path / "vault"
    png = tiny_png(tmp_path / "pixel.png")
    writer = VaultWriter(vault)
    note = ProcessedNote(
        url="https://www.instagram.com/reel/AbC12345/",
        shortcode="AbC12345",
        media_type=MediaType.reel,
        creator="ada",
        topic="Queue the work",
        summary="A summary.",
        subject=Subject.AI_Tech,
        needs_dm=False,
        status="complete",
        created_at="2026-09-25T00:00:00+00:00",
        updated_at="2026-09-25T00:00:00+00:00",
    )
    path = writer.write(note, source_files=[png])
    assert path == vault / "AI_Tech" / "Queue the work.md"
    assert path.is_file()
    assert (vault / "Attachments" / "AbC12345" / "pixel.png").read_bytes() == png.read_bytes()
