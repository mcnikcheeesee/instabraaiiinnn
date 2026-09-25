from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from instaflow.bulk import BulkJobManager, extract_instagram_urls
from instaflow.config import Settings, load_settings, templates_dir, work_root
from instaflow.errors import InstaFlowError
from instaflow.export.indexes import iter_notes, read_note
from instaflow.ingestion.media import ffmpeg_available
from instaflow.pipeline import Pipeline, build_pipeline
from instaflow.search import build_obsidian_uri, get_all_notes, search_vault


def create_app(settings: Settings | None = None, pipeline: Pipeline | None = None) -> FastAPI:
    settings = settings or load_settings()
    pipeline = pipeline or build_pipeline(settings)
    app = FastAPI(title="InstaFlow")
    app.state.settings = settings
    app.state.pipeline = pipeline
    app.state.templates_dir = templates_dir()
    app.state.templates = Jinja2Templates(directory=str(templates_dir()))
    bulk_manager = BulkJobManager()

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "vault": settings.obsidian_vault_path,
            "gemini": bool(settings.gemini_api_key),
            "groq": bool(settings.groq_api_key),
            "ffmpeg": ffmpeg_available(),
            "templates": str(templates_dir()),
        }

    @app.get("/", response_class=HTMLResponse)
    def share(request: Request):
        return app.state.templates.TemplateResponse(
            request,
            "dashboard.html",
            {"message": None, "error": False},
        )

    @app.get("/notes", response_class=HTMLResponse)
    def notes(request: Request):
        items = [read_note(path) for path in iter_notes(Path(settings.obsidian_vault_path))]
        accept = request.headers.get("accept", "")
        if "application/json" in accept:
            return JSONResponse(items)
        return app.state.templates.TemplateResponse(
            request,
            "notes.html",
            {"notes": items},
        )

    @app.get("/api/stats")
    def api_stats():
        vault = Path(settings.obsidian_vault_path)
        all_notes = get_all_notes(vault)
        pending_dms = [n for n in all_notes if n.get("needs_dm") or n.get("status") == "incomplete"]
        categories: dict[str, int] = {}
        for n in all_notes:
            cat = n.get("category") or "General"
            categories[cat] = categories.get(cat, 0) + 1

        vault_name = vault.name
        return {
            "total_notes": len(all_notes),
            "pending_dms": len(pending_dms),
            "categories": categories,
            "vault_name": vault_name,
            "vault_path": str(vault),
            "obsidian_vault_uri": f"obsidian://open?vault={vault_name}",
        }

    @app.post("/api/search")
    async def api_search(request: Request):
        body: dict[str, Any] = {}
        if "application/json" in request.headers.get("content-type", ""):
            body = await request.json()
        else:
            form = await request.form()
            body = dict(form)

        query = str(body.get("query") or "").strip()
        if not query:
            return JSONResponse({"error": "Search query cannot be empty"}, status_code=400)

        result = search_vault(
            vault_path=Path(settings.obsidian_vault_path),
            query=query,
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
        )
        return JSONResponse(result)

    @app.get("/api/dms")
    def api_dms():
        vault = Path(settings.obsidian_vault_path)
        all_notes = get_all_notes(vault)
        pending = [n for n in all_notes if n.get("needs_dm") or n.get("status") == "incomplete"]
        return JSONResponse({
            "count": len(pending),
            "items": pending,
        })

    @app.post("/api/dms/resolve")
    async def api_dm_resolve(
        shortcode: str = Form(...),
        text: str = Form(None),
        file: UploadFile | None = File(None),
    ):
        clean_code = shortcode.strip()
        if not clean_code:
            return JSONResponse({"error": "Shortcode is required"}, status_code=400)

        saved_file_path: Path | None = None
        if file and file.filename:
            dest_dir = work_root(settings) / clean_code
            dest_dir.mkdir(parents=True, exist_ok=True)
            saved_file_path = dest_dir / file.filename
            with saved_file_path.open("wb") as buffer:
                shutil.copyfileobj(file.file, buffer)

        try:
            result = pipeline.merge_dm(clean_code, text=text, image=saved_file_path)
            return JSONResponse({
                "success": True,
                "message": result.message,
                "note": _job(result),
            })
        except InstaFlowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        finally:
            if saved_file_path and saved_file_path.exists():
                saved_file_path.unlink(missing_ok=True)

    @app.post("/api/dms/dismiss")
    async def api_dm_dismiss(request: Request):
        data = await request.json() if "application/json" in request.headers.get("content-type", "") else dict(await request.form())
        shortcode = str(data.get("shortcode") or "").strip()
        if not shortcode:
            return JSONResponse({"error": "Shortcode is required"}, status_code=400)
        try:
            result = pipeline.dismiss_dm(shortcode)
            return JSONResponse({
                "success": True,
                "message": result.message,
                "shortcode": shortcode,
            })
        except InstaFlowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.post("/api/bulk")
    async def api_bulk(
        file: UploadFile | None = File(None),
        urls: str = Form(None),
    ):
        extracted_urls: list[str] = []
        if file and file.filename:
            content = await file.read()
            extracted_urls.extend(extract_instagram_urls(content, file.filename))
        if urls and urls.strip():
            extracted_urls.extend(extract_instagram_urls(urls.strip(), "input.txt"))

        if not extracted_urls:
            return JSONResponse({"error": "No valid Instagram reels or posts found in upload or text"}, status_code=400)

        result = bulk_manager.start(pipeline, extracted_urls)
        if "error" in result:
            return JSONResponse(result, status_code=400)
        return JSONResponse(result)

    @app.get("/api/bulk/status")
    def api_bulk_status():
        return JSONResponse(bulk_manager.get_status())

    @app.post("/api/bulk/stop")
    def api_bulk_stop():
        return JSONResponse(bulk_manager.stop())

    @app.post("/process")
    async def process(request: Request):
        url, force, wants_json = await _read_url(request)
        if not url:
            return _fail(request, "A URL is required", wants_json)
        try:
            result = pipeline.add(url, force=force)
        except InstaFlowError as exc:
            return _fail(request, str(exc), wants_json)
        if wants_json:
            return JSONResponse(_job(result))
        return app.state.templates.TemplateResponse(
            request,
            "dashboard.html",
            {"message": result.message, "error": False},
        )

    @app.post("/dm")
    async def dm(request: Request):
        target, text, wants_json = await _read_dm(request)
        if not target:
            return _fail(request, "A shortcode or URL is required", wants_json)
        try:
            result = pipeline.merge_dm(target, text=text)
        except InstaFlowError as exc:
            return _fail(request, str(exc), wants_json)
        if wants_json:
            return JSONResponse(_job(result))
        return app.state.templates.TemplateResponse(
            request,
            "dashboard.html",
            {"message": result.message, "error": False},
        )

    return app


def _job(result) -> dict:
    note = result.note
    return {
        "shortcode": note.shortcode,
        "note_path": result.note_file,
        "status": note.status,
        "needs_dm": note.needs_dm,
        "comment_keyword": note.comment_keyword,
        "topic": note.topic,
        "already_saved": result.already_saved,
        "message": result.message,
    }


def _fail(request: Request, message: str, wants_json: bool):
    if wants_json:
        return JSONResponse({"error": message}, status_code=400)
    return request.app.state.templates.TemplateResponse(
        request,
        "dashboard.html",
        {"message": message, "error": True},
        status_code=400,
    )


async def _read_url(request: Request) -> tuple[str, bool, bool]:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        body = await request.json()
        return str(body.get("url") or "").strip(), bool(body.get("force")), True
    form = await request.form()
    return str(form.get("url") or "").strip(), False, False


async def _read_dm(request: Request) -> tuple[str, str | None, bool]:
    content_type = request.headers.get("content-type", "")
    if "application/json" in content_type:
        body = await request.json()
        text = body.get("text")
        return str(body.get("shortcode") or "").strip(), None if text is None else str(text), True
    form = await request.form()
    text = str(form.get("text") or "")
    return str(form.get("shortcode") or "").strip(), text, False
