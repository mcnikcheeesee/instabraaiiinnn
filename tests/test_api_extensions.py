from pathlib import Path
from fastapi.testclient import TestClient

from instaflow.server import create_app
from instaflow.search import build_obsidian_uri, get_all_notes, search_vault
from instaflow.bulk import extract_instagram_urls, BulkJobManager
from tests.conftest import make_pipeline


def test_obsidian_uri_generation():
    vault = Path("/Users/test/Vault")
    note = vault / "Web Dev" / "Claude Tools.md"
    uri = build_obsidian_uri(vault, note)
    assert uri == "obsidian://open?vault=Vault&file=Web%20Dev/Claude%20Tools"


def test_bulk_url_extraction():
    html_sample = """
    <div>
      <a href="https://www.instagram.com/reel/C3abc123/?utm_source=ig_web_copy_link">Reel 1</a>
      <a href="https://instagram.com/p/D4def456/">Post 2</a>
    </div>
    """
    urls = extract_instagram_urls(html_sample, "saved_posts.html")
    assert len(urls) == 2
    assert "https://www.instagram.com/reel/C3abc123/" in urls
    assert "https://www.instagram.com/p/D4def456/" in urls


def test_api_endpoints_integration(tmp_path):
    pipeline, downloader, _enricher = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline)
    client = TestClient(app)

    # 1. Health & Stats
    stats_res = client.get("/api/stats")
    assert stats_res.status_code == 200
    assert "total_notes" in stats_res.json()
    assert "obsidian_vault_uri" in stats_res.json()

    # 2. DMs list
    dms_res = client.get("/api/dms")
    assert dms_res.status_code == 200
    assert dms_res.json()["count"] == 0

    # 3. Search endpoint
    search_res = client.post("/api/search", json={"query": "test query"})
    assert search_res.status_code == 200
    data = search_res.json()
    assert "answer" in data
    assert "sources" in data

    # 4. Bulk status
    bulk_status = client.get("/api/bulk/status")
    assert bulk_status.status_code == 200
    assert "is_running" in bulk_status.json()

    # 5. Add a reel
    save_res = client.post("/process", json={"url": "https://www.instagram.com/reel/AbC12345/"})
    assert save_res.status_code == 200

    # 6. Check updated stats
    stats_after = client.get("/api/stats").json()
    assert stats_after["total_notes"] >= 1
