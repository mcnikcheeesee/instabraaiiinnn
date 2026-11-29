from instaflow.errors import InstaFlowError
from instaflow.export.indexes import iter_notes
from instaflow.export.writer import AttachmentError, copy_attachment
from instaflow.models import EnrichedPost

from tests.conftest import make_pipeline, tiny_png


def test_attachment_is_a_copied_file_not_a_cdn_url(tmp_path):
    pipeline, _downloader, _enricher = make_pipeline(tmp_path)
    png = tiny_png(tmp_path / "pixel.png")
    result = pipeline.add("https://www.instagram.com/reel/AbC12345/")
    note = result.note_file
    text = open(note, encoding="utf-8").read()
    copied = pipeline.vault / "Attachments" / "AbC12345" / "pixel.png"
    assert copied.is_file()
    assert copied.read_bytes() == png.read_bytes()
    assert "Attachments/AbC12345/pixel.png" in text
    assert "A reel about queues." in text
    assert "cdn.instagram.com" not in text
    assert "![[" in text

    try:
        copy_attachment("https://cdn.instagram.com/v/clip.mp4", pipeline.vault, "AbC12345")
        raised = False
    except AttachmentError:
        raised = True
    assert raised


def test_same_shortcode_rewrites_one_note_and_skips_download_and_gemini(tmp_path):
    pipeline, downloader, enricher = make_pipeline(tmp_path)
    url = "https://www.instagram.com/reel/AbC12345/?igsh=abc"
    first = pipeline.add(url)
    second = pipeline.add(url)
    assert downloader.calls == 1
    assert enricher.calls == 1
    assert first.note_file == second.note_file
    assert second.already_saved is True
    notes = iter_notes(pipeline.vault)
    assert len(notes) == 1
    assert notes[0].name == "Queue the work.md"
    assert "note-2" not in notes[0].name
    assert pipeline.db.get("AbC12345")["note_path"].endswith("Queue the work.md")


def test_empty_download_writes_nothing(tmp_path):
    pipeline, downloader, enricher = make_pipeline(tmp_path)
    downloader.files = []
    try:
        pipeline.add("https://www.instagram.com/reel/AbC12345/")
        raised = False
    except InstaFlowError:
        raised = True
    assert raised
    assert downloader.calls == 1
    assert enricher.calls == 0
    assert iter_notes(pipeline.vault) == []
    assert pipeline.db.get("AbC12345") is None
    names = [path.name for path in pipeline.vault.rglob("*") if path.is_file()]
    assert "Untitled.md" not in names
    assert not any("untitled" in name.lower() for name in names)


def test_untitled_topic_is_refused(tmp_path):
    pipeline, _downloader, enricher = make_pipeline(tmp_path)
    enricher.enriched = EnrichedPost(topic="Untitled", summary="nope")
    try:
        pipeline.add("https://www.instagram.com/p/AbC12345/")
        raised = False
    except InstaFlowError:
        raised = True
    assert raised
    assert iter_notes(pipeline.vault) == []
    assert pipeline.db.get("AbC12345") is None


def test_comment_for_dm_stays_incomplete_until_the_paste(tmp_path):
    pipeline, downloader, enricher = make_pipeline(tmp_path)
    downloader.caption = "Comment GUIDE and I'll DM you the repo."
    result = pipeline.add("https://www.instagram.com/reel/AbC12345/")
    assert result.note.needs_dm is True
    assert result.note.comment_keyword == "GUIDE"
    assert result.note.status == "incomplete"
    text = open(result.note_file, encoding="utf-8").read()
    assert "GUIDE" in text
    assert "Waiting on a DM" in text

    merged = pipeline.merge_dm("AbC12345", text="https://github.com/example/tools")
    assert merged.note_file == result.note_file
    assert merged.note.needs_dm is False
    assert merged.note.status == "complete"
    assert len(iter_notes(pipeline.vault)) == 1
    body = open(merged.note_file, encoding="utf-8").read()
    assert "https://github.com/example/tools" in body
    assert downloader.calls == 1
    assert enricher.calls == 1


def test_transcript_is_included_in_db_but_omitted_from_note(tmp_path):
    pipeline, _downloader, enricher = make_pipeline(tmp_path)
    enricher.enriched = EnrichedPost(
        topic="Peak Codex Setup",
        summary="Detailed guide to configuring Codex with full permissions and zero approvals.",
        claims=["approval policy: never ask", "speed: fast", "sandbox: full access"],
        transcript="Hey Steph, what is your peak Codex setup? Oh I'd love to show you...",
        category="AI & Tech",
    )
    result = pipeline.add("https://www.instagram.com/reel/AbC12345/")
    note_text = open(result.note_file, encoding="utf-8").read()
    assert "## Transcript" not in note_text
    assert "approval policy: never ask" in note_text
    assert "Detailed guide to configuring Codex" in note_text
    assert result.note.transcript is not None
    saved = pipeline.db.get("AbC12345")
    assert "Hey Steph" in saved["payload"]
