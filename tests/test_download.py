import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from instaflow.errors import EmptyDownloadError
from instaflow.ingestion.download import ToolDownloader, gallery_dl_cmd
from instaflow.ingestion.urls import UrlError, parse_shortcode
from instaflow.models import MediaType


def test_parse_reel_post_and_reject_share_links():
    assert parse_shortcode("https://www.instagram.com/reel/AbC12345/?igsh=foo") == "AbC12345"
    assert parse_shortcode("https://www.instagram.com/p/AbC12345/") == "AbC12345"
    assert parse_shortcode("https://instagram.com/ada.codes/reel/AbC12345/") == "AbC12345"
    with pytest.raises(UrlError):
        parse_shortcode("https://www.instagram.com/share/reel/not-the-shortcode/")


def test_gallery_dl_writes_into_an_exact_directory():
    cmd = gallery_dl_cmd("https://www.instagram.com/p/AbC12345/", Path("/tmp/out"), "chrome")
    assert cmd[cmd.index("--directory") + 1] == "/tmp/out"
    assert "--dest" not in cmd
    assert "--cookies-from-browser" in cmd


def test_gallery_dl_is_used_before_yt_dlp(tmp_path):
    calls = []

    def runner(cmd):
        calls.append(cmd[0])
        dest = tmp_path / "out"
        (dest / "pic.jpg").write_bytes(b"jpeg")
        (dest / "pic.json").write_text(
            json.dumps({"username": "ada", "description": "A real caption"}),
            encoding="utf-8",
        )
        return CompletedProcess(cmd, 0, stderr="")

    raw = ToolDownloader("chrome", runner=runner, oembed=lambda url: {}).download(
        "https://www.instagram.com/p/AbC12345/",
        "AbC12345",
        tmp_path / "out",
    )
    assert calls == ["gallery-dl"]
    assert raw.creator == "ada"
    assert raw.caption == "A real caption"
    assert raw.media_type == MediaType.post
    assert raw.local_files


def test_yt_dlp_runs_only_when_gallery_dl_saves_nothing(tmp_path):
    calls = []

    def runner(cmd):
        calls.append(cmd[0])
        if cmd[0] == "gallery-dl":
            return CompletedProcess(cmd, 1, stderr="no files")
        dest = tmp_path / "out"
        (dest / "clip.mp4").write_bytes(b"\x00\x00")
        (dest / "clip.info.json").write_text(
            json.dumps({"uploader": "ada", "description": "Spoken caption"}),
            encoding="utf-8",
        )
        return CompletedProcess(cmd, 0, stderr="")

    raw = ToolDownloader("chrome", runner=runner, oembed=lambda url: {}).download(
        "https://www.instagram.com/reel/AbC12345/",
        "AbC12345",
        tmp_path / "out",
    )
    assert calls == ["gallery-dl", "yt-dlp"]
    assert raw.media_type == MediaType.reel
    assert raw.creator == "ada"
    assert raw.local_files[0].suffix == ".mp4"


def test_both_tools_empty_raises_and_returns_no_file(tmp_path):
    def runner(cmd):
        return CompletedProcess(cmd, 1, stderr="login required")

    with pytest.raises(EmptyDownloadError):
        ToolDownloader("chrome", runner=runner, oembed=lambda url: {}).download(
            "https://www.instagram.com/reel/AbC12345/",
            "AbC12345",
            tmp_path / "out",
        )
    assert list((tmp_path / "out").rglob("*.mp4")) == []
    assert list((tmp_path / "out").rglob("*.jpg")) == []
