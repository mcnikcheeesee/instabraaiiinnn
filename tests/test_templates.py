from pathlib import Path

from instaflow.config import repo_root, templates_dir
from instaflow.export.indexes import INDEXES
from instaflow.export.render import jinja_env
from instaflow.server import create_app


def test_templates_live_next_to_the_repo_not_inside_the_package():
    root = repo_root()
    templates = templates_dir()
    assert templates == root / "templates"
    assert (templates / "post.md.j2").is_file()
    assert (templates / "index.md.j2").is_file()
    assert (templates / "dashboard.html").is_file()
    assert not (root / "src" / "instaflow" / "templates").exists()


def test_writer_and_server_load_that_same_directory(tmp_path):
    env = jinja_env()
    assert Path(env.loader.searchpath[0]).resolve() == templates_dir()
    rendered = env.get_template("post.md.j2").render(
        topic="Queues",
        creator="ada",
        source_url="https://www.instagram.com/reel/AbC12345/",
        shortcode="AbC12345",
        media_type="reel",
        subject="Engineering",
        needs_dm=False,
        comment_keyword=None,
        status="complete",
        created="2026-09-25T00:00:00+00:00",
        updated="2026-09-25T00:00:00+00:00",
        summary="A summary.",
        claims=[],
        resources=[],
        transcript=None,
        dm_text=None,
        attachments=["Attachments/AbC12345/pixel.png"],
    )
    assert "Queues" in rendered
    assert "Attachments/AbC12345/pixel.png" in rendered

    from tests.conftest import make_pipeline

    pipeline, _downloader, _enricher = make_pipeline(tmp_path)
    app = create_app(pipeline.settings, pipeline)
    assert Path(app.state.templates_dir).resolve() == templates_dir()
    assert Path(app.state.templates.env.loader.searchpath[0]).resolve() == templates_dir()
    for filename in INDEXES:
        assert (templates_dir() / INDEXES[filename]).is_file()
        assert (pipeline.vault / filename).is_file()
