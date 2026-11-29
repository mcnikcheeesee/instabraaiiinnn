from fastapi.testclient import TestClient

from instaflow.server import create_app

from tests.conftest import make_pipeline


def test_share_page_and_health(tmp_path):
    pipeline, downloader, _enricher = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline)
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["templates"].endswith("templates")
    page = client.get("/")
    assert page.status_code == 200
    assert "Instagram URL" in page.text

    saved = client.post("/process", data={"url": "https://www.instagram.com/reel/AbC12345/"})
    assert saved.status_code == 200
    assert downloader.calls == 1
    notes = client.get("/notes")
    assert notes.status_code == 200
    assert "Queue the work" in notes.text
