from fastapi.testclient import TestClient

from instaflow.server import create_app

from tests.conftest import make_pipeline


def test_queue_stack_dedup_and_delete(tmp_path):
    pipeline, downloader, _enricher = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline)
    client = TestClient(app)

    # Stack a reel URL (<1s, never invokes downloader)
    res1 = client.post("/api/queue", json={"url": "https://www.instagram.com/reel/Stack123/", "source": "shortcut"})
    assert res1.status_code == 200
    assert res1.json()["status"] == "stacked"
    assert res1.json()["shortcode"] == "Stack123"
    assert downloader.calls == 0

    # Duplicate stack is a no-op
    res2 = client.post("/api/queue", json={"url": "https://www.instagram.com/reel/Stack123/?igsh=xyz"})
    assert res2.status_code == 200
    assert res2.json()["status"] == "already_queued"

    # List queue
    q_list = client.get("/api/queue")
    assert q_list.status_code == 200
    assert q_list.json()["counts"]["pending"] == 1
    assert len(q_list.json()["items"]) == 1

    # Delete from queue
    del_res = client.delete("/api/queue/Stack123")
    assert del_res.status_code == 200
    assert client.get("/api/queue").json()["counts"]["pending"] == 0

    # Save directly, then queueing the same shortcode reports already_saved
    save_res = client.post("/process", json={"url": "https://www.instagram.com/reel/Saved999/"})
    assert save_res.status_code == 200
    dup_res = client.post("/api/queue", json={"url": "https://www.instagram.com/reel/Saved999/"})
    assert dup_res.status_code == 200
    assert dup_res.json()["status"] == "already_saved"


def test_queue_icloud_merge_and_ingest(tmp_path, monkeypatch):
    from instaflow import bulk as bulk_mod
    from instaflow.bulk import BulkJobManager

    BulkJobManager()._init()
    monkeypatch.setattr(bulk_mod.time, "sleep", lambda _s: None)

    pipeline, downloader, _enricher = make_pipeline(tmp_path)
    icloud_file = tmp_path / "icloud_inbox.txt"
    icloud_file.write_text(
        "https://www.instagram.com/reel/Cloud001/?igsh=1\n"
        "https://www.instagram.com/p/Cloud002/\n",
        encoding="utf-8",
    )
    pipeline.settings = pipeline.settings.model_copy(update={"icloud_inbox_path": str(icloud_file)})
    app = create_app(pipeline.settings, pipeline)
    client = TestClient(app)

    # On startup, iCloud inbox was merged into SQLite and cleared
    assert icloud_file.read_text(encoding="utf-8") == ""
    q_list = client.get("/api/queue").json()
    assert q_list["counts"]["pending"] == 2

    # Ingest stack transitions pending -> ingesting -> done
    ing = client.post("/api/queue/ingest")
    assert ing.status_code == 200
    assert ing.json()["started"] is True
    assert ing.json()["total"] == 2

    mgr = BulkJobManager()
    if mgr._thread is not None:
        mgr._thread.join(timeout=5.0)

    assert downloader.calls == 2
    assert client.get("/api/queue").json()["counts"]["done"] == 2


def test_auth_token_enforcement_and_reader_endpoints(tmp_path):
    pipeline, _downloader, _enricher = make_pipeline(tmp_path)
    pipeline.settings = pipeline.settings.model_copy(update={"ingest_token": "super-secret-token"})
    app = create_app(pipeline.settings, pipeline)
    client = TestClient(app)

    # Health stays public
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["auth_required"] is True

    # Protected endpoints reject without token
    assert client.post("/api/queue", json={"url": "https://www.instagram.com/reel/Auth111/"}).status_code == 401
    assert client.get("/api/notes").status_code == 401

    # Bearer header works
    headers = {"Authorization": "Bearer super-secret-token"}
    save = client.post("/process", json={"url": "https://www.instagram.com/reel/Auth111/"}, headers=headers)
    assert save.status_code == 200

    # Reader list + detail + attachment media serving
    notes_res = client.get("/api/notes", headers=headers)
    assert notes_res.status_code == 200
    assert notes_res.json()["count"] == 1
    poster_url = notes_res.json()["items"][0]["poster_url"]
    assert poster_url is not None

    detail_res = client.get("/api/notes/Auth111", headers=headers)
    assert detail_res.status_code == 200
    assert detail_res.json()["shortcode"] == "Auth111"
    assert "Queue the work" in detail_res.json()["markdown"]

    media_res = client.get(poster_url, headers=headers)
    assert media_res.status_code == 200

    # Path traversal blocked
    bad_media = client.get("/api/vault-media/Auth111/..%2F..%2F_Index.md", headers=headers)
    assert bad_media.status_code in {403, 404}

    # Cookie unlock endpoint
    unlock = client.post("/api/auth/unlock", json={"token": "super-secret-token"})
    assert unlock.status_code == 200
    assert client.get("/api/notes").status_code == 200
