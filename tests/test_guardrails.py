from pathlib import Path

from instaflow.enrichment.detect import detect_comment_keyword


def test_comment_keyword():
    assert detect_comment_keyword('Comment "GUIDE" and I will DM you') == "GUIDE"
    assert detect_comment_keyword("comment BRAIN for the list") == "BRAIN"
    assert detect_comment_keyword("no call to action here") is None


def test_source_has_no_browser_automation_or_local_model():
    root = Path(__file__).resolve().parents[1] / "src"
    text = "\n".join(path.read_text(encoding="utf-8") for path in root.rglob("*.py")).lower()
    for banned in ("playwright", "camoufox", "ollama"):
        assert banned not in text
