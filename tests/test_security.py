from fastapi.testclient import TestClient

from instaflow.server import create_app
from tests.conftest import make_pipeline


def test_dm_resolve_blocks_path_traversal(tmp_path):
    pipeline, _downloader, _enricher = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline)
    client = TestClient(app)

    res = client.post(
        "/api/dms/resolve",
        data={"shortcode": "../../evil", "text": "https://example.com"},
        files={"file": ("shot.png", b"pngbytes", "image/png")},
    )
    assert res.status_code == 400
    assert not (tmp_path / "evil").exists()


def test_health_hides_paths_when_token_configured(tmp_path):
    pipeline, _downloader, _enricher = make_pipeline(tmp_path)
    settings = pipeline.settings.model_copy(update={"ingest_token": "secret-token-123"})
    app = create_app(settings, pipeline)
    client = TestClient(app)

    unauth = client.get("/health")
    assert unauth.status_code == 200
    assert unauth.json() == {"status": "ok", "auth_required": True}

    auth = client.get("/health", headers={"Authorization": "Bearer secret-token-123"})
    assert auth.status_code == 200
    assert "vault" in auth.json()
    assert auth.json()["templates"].endswith("templates")


def test_vault_media_blocks_traversal(tmp_path):
    pipeline, _downloader, _enricher = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline)
    client = TestClient(app)

    res = client.get("/api/vault-media/%2e%2e/secret.txt")
    assert res.status_code in {403, 404}
