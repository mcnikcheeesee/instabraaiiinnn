from __future__ import annotations

import logging
import sys
from pathlib import Path

import typer

from instaflow import __version__
from instaflow.config import load_settings, vault_path
from instaflow.errors import InstaFlowError
from instaflow.export.indexes import ensure_vault, iter_notes, read_note, rebuild_indexes
from instaflow.ingestion.export_zip import export_note_zip
from instaflow.pipeline import build_pipeline

app = typer.Typer(add_completion=False, no_args_is_help=True, help="Save Instagram posts into an Obsidian vault.")


def _pipeline():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    return build_pipeline(load_settings())


def _run(action):
    try:
        result = action()
    except InstaFlowError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(1) from exc
    typer.echo(result.message)


@app.command()
def add(
    url: str = typer.Argument(..., help="Instagram URL or shortcode"),
    force: bool = typer.Option(False, "--force", help="Download and read the post again, into the same note"),
):
    """Download a Reel, Post, or Carousel and write one note."""
    pipeline = _pipeline()
    _run(lambda: pipeline.add(url, force=force))


@app.command()
def dm(
    target: str = typer.Argument(..., help="Shortcode or Instagram URL"),
    text: str | None = typer.Option(None, "--text", "-t", help="DM text. Reads stdin when omitted."),
    image: Path | None = typer.Option(None, "--image", "-i", help="Screenshot of the DM"),
):
    """Merge a pasted DM into the note for that shortcode."""
    if text is None and image is None:
        if sys.stdin.isatty():
            typer.secho("Pass --text, --image, or pipe the DM.", fg="red", err=True)
            raise typer.Exit(1)
        text = sys.stdin.read()
    pipeline = _pipeline()
    _run(lambda: pipeline.merge_dm(target, text=text, image=image))


@app.command()
def serve(
    host: str | None = typer.Option(None, "--host"),
    port: int | None = typer.Option(None, "--port"),
):
    """Serve the phone share page. Use --host 0.0.0.0 so the phone can reach the Mac."""
    import uvicorn

    settings = load_settings()
    uvicorn.run(
        "instaflow.server:create_app",
        host=host or settings.host,
        port=port or settings.port,
        factory=True,
    )


@app.command("rebuild-index")
def rebuild_index():
    """Rewrite the Dataview index notes from templates/."""
    settings = load_settings()
    vault = vault_path(settings)
    ensure_vault(vault)
    rebuild_indexes(vault)
    typer.echo(f"Indexes written in {vault}")


@app.command()
def notes():
    """List notes under Categories/<Subject>/<Reels|Posts>/."""
    settings = load_settings()
    found = iter_notes(vault_path(settings))
    if not found:
        typer.echo("No notes yet.")
        return
    for path in found:
        data = read_note(path)
        status = data.get("status") or "saved"
        typer.echo(f"{data.get('shortcode', path.stem)}  {status}  {data.get('topic', path.stem)}")


@app.command()
def export(
    shortcode: str = typer.Argument(...),
    output: Path = typer.Option(Path("instaflow-export.zip"), "--output", "-o"),
):
    """Zip one note and its copied attachments."""
    pipeline = _pipeline()
    loaded = pipeline.db.load_note(shortcode.strip())
    if loaded is None:
        typer.secho(f"No note for {shortcode}", fg="red", err=True)
        raise typer.Exit(1)
    _note, relative = loaded
    note_file = pipeline.vault / relative
    dest = export_note_zip(pipeline.vault, shortcode.strip(), note_file, output)
    typer.echo(str(dest))


@app.command()
def init():
    """Create the vault folders and Dataview indexes."""
    settings = load_settings()
    vault = vault_path(settings)
    ensure_vault(vault)
    typer.echo(f"Vault ready at {vault}")


@app.command()
def doctor():
    """Check local dependencies, API key, vault path, and optional remote settings."""
    import shutil
    from instaflow.ingestion.media import ffmpeg_available

    settings = load_settings()
    bin_dir = Path(sys.executable).parent

    def _find_tool(name: str) -> str | None:
        found = shutil.which(name)
        if found:
            return found
        candidate = bin_dir / name
        return str(candidate) if candidate.is_file() else None

    gdl = _find_tool("gallery-dl")
    ytd = _find_tool("yt-dlp")
    checks = [
        ("Python", f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}", True),
        ("GEMINI_API_KEY", "set" if settings.gemini_api_key else "MISSING", bool(settings.gemini_api_key)),
        ("OBSIDIAN_VAULT_PATH", settings.obsidian_vault_path, Path(settings.obsidian_vault_path).exists()),
        ("gallery-dl", gdl or "missing", bool(gdl)),
        ("yt-dlp", ytd or "missing", bool(ytd)),
        ("ffmpeg", "available" if ffmpeg_available() else "missing", ffmpeg_available()),
        ("INSTAFLOW_INGEST_TOKEN", "set (remote auth on)" if settings.ingest_token else "not set (open local mode)", True),
        ("INSTAFLOW_ICLOUD_INBOX", settings.icloud_inbox_path or "not configured", True),
    ]
    for label, detail, ok in checks:
        mark = "OK" if ok else "WARN"
        typer.secho(f"[{mark}] {label}: {detail}", fg="green" if ok else "yellow")


@app.command()
def menubar():
    """Launch the optional macOS menu bar companion (requires pip install -e '.[macos]')."""
    from instaflow.menubar import run_menubar

    try:
        run_menubar(load_settings())
    except RuntimeError as exc:
        typer.secho(str(exc), fg="red", err=True)
        raise typer.Exit(1) from exc


def version_callback(value: bool):
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def main(version: bool = typer.Option(False, "--version", callback=version_callback, is_eager=True)):
    """InstaFlow."""


if __name__ == "__main__":
    app()
