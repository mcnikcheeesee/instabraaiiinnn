from __future__ import annotations

import hmac
import logging
import re
import shutil
import urllib.parse
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates

from instaflow.bulk import BulkJobManager, extract_instagram_urls
from instaflow.config import Settings, load_settings, templates_dir, work_root
from instaflow.errors import InstaFlowError
from instaflow.export.indexes import iter_notes, read_note
from instaflow.inbox import merge_icloud_inbox
from instaflow.ingestion.media import ffmpeg_available
from instaflow.pipeline import Pipeline, build_pipeline
from instaflow.search import build_obsidian_uri, get_all_notes, search_vault
from instaflow.utils import clean_surrogates

log = logging.getLogger(__name__)


_SAFE_SHORTCODE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _validate_shortcode(value: str) -> str:
    clean = value.strip()
    if not _SAFE_SHORTCODE.fullmatch(clean):
        raise HTTPException(status_code=400, detail="Invalid shortcode")
    return clean


def _extract_token(request: Request) -> str:
    auth = request.headers.get("authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    header_token = request.headers.get("x-instaflow-token", "").strip()
    if header_token:
        return header_token
    cookie_token = request.cookies.get("instaflow_token", "").strip()
    if cookie_token:
        return cookie_token
    return ""


def _is_authorized(request: Request, settings: Settings) -> bool:
    expected = (settings.ingest_token or "").strip()
    if not expected:
        return True
    provided = _extract_token(request)
    if not provided:
        return False
    return hmac.compare_digest(provided, expected)


def create_app(settings: Settings | None = None, pipeline: Pipeline | None = None) -> FastAPI:
    settings = settings or load_settings()
    pipeline = pipeline or build_pipeline(settings)
    app = FastAPI(title="InstaBrain")
    app.state.settings = settings
    app.state.pipeline = pipeline
    app.state.templates_dir = templates_dir()
    app.state.templates = Jinja2Templates(directory=str(templates_dir()))
    bulk_manager = BulkJobManager()

    def require_auth(request: Request) -> None:
        if not _is_authorized(request, settings):
            raise HTTPException(
                status_code=401,
                detail="Unauthorized: provide Authorization: Bearer <token>",
            )

    def _sync_icloud_inbox() -> dict[str, int]:
        if not settings.icloud_inbox_path:
            return {"merged": 0, "skipped": 0, "errors": 0}
        return merge_icloud_inbox(
            pipeline.db,
            settings.icloud_inbox_path,
            pipeline.identify,
        )

    if settings.icloud_inbox_path:
        try:
            _sync_icloud_inbox()
        except Exception as exc:
            log.warning("Initial iCloud inbox sync failed: %s", exc)

    @app.get("/health")
    def health(request: Request):
        auth_required = bool((settings.ingest_token or "").strip())
        if auth_required and not _is_authorized(request, settings):
            return {"status": "ok", "auth_required": True}
        return {
            "status": "ok",
            "vault": settings.obsidian_vault_path,
            "gemini": bool(settings.gemini_api_key),
            "groq": bool(settings.groq_api_key),
            "ffmpeg": ffmpeg_available(),
            "templates": str(templates_dir()),
            "auth_required": auth_required,
        }

    @app.post("/api/auth/unlock")
    async def api_auth_unlock(request: Request):
        expected = (settings.ingest_token or "").strip()
        if not expected:
            return JSONResponse({"ok": True, "auth_required": False})
        body = await request.json() if "application/json" in request.headers.get("content-type", "") else dict(await request.form())
        provided = str(body.get("token") or "").strip()
        if not provided or not hmac.compare_digest(provided, expected):
            return JSONResponse({"error": "Invalid access token"}, status_code=401)
        resp = JSONResponse({"ok": True, "auth_required": True})
        is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto", "").lower() == "https"
        resp.set_cookie(
            key="instaflow_token",
            value=expected,
            httponly=True,
            samesite="lax",
            secure=is_https,
            max_age=60 * 60 * 24 * 30,
        )
        return resp

    @app.post("/api/auth/logout")
    def api_auth_logout():
        resp = JSONResponse({"ok": True})
        resp.delete_cookie("instaflow_token")
        return resp

    @app.get("/", response_class=HTMLResponse)
    def share(request: Request):
        return app.state.templates.TemplateResponse(
            request,
            "dashboard.html",
            {"message": None, "error": False},
        )

    @app.get("/notes", response_class=HTMLResponse)
    def notes(request: Request, _: None = Depends(require_auth)):
        items = clean_surrogates([read_note(path) for path in iter_notes(Path(settings.obsidian_vault_path))])
        accept = request.headers.get("accept", "")
        if "application/json" in accept:
            return JSONResponse(items)
        return app.state.templates.TemplateResponse(
            request,
            "notes.html",
            {"notes": items},
        )

    @app.get("/api/stats")
    def api_stats(request: Request):
        vault = Path(settings.obsidian_vault_path)
        vault_name = vault.name
        if not _is_authorized(request, settings):
            return JSONResponse(
                {
                    "auth_required": True,
                    "unlocked": False,
                    "vault_name": vault_name,
                    "total_notes": 0,
                    "pending_dms": 0,
                    "stacked_pending": 0,
                    "categories": {},
                    "media_types": {},
                    "obsidian_vault_uri": f"obsidian://open?vault={urllib.parse.quote(vault_name)}",
                }
            )

        all_notes = get_all_notes(vault)
        pending_dms = [n for n in all_notes if n.get("needs_dm") or n.get("status") == "incomplete"]
        categories: dict[str, int] = {}
        media_types: dict[str, int] = {}
        for n in all_notes:
            cat = n.get("category") or "General"
            categories[cat] = categories.get(cat, 0) + 1
            mt = str(n.get("media_type") or "reel")
            media_types[mt] = media_types.get(mt, 0) + 1

        inbox_stats = pipeline.db.inbox_counts() if hasattr(pipeline.db, "inbox_counts") else {"pending": 0}
        return JSONResponse(clean_surrogates({
            "auth_required": bool((settings.ingest_token or "").strip()),
            "unlocked": True,
            "total_notes": len(all_notes),
            "pending_dms": len(pending_dms),
            "stacked_pending": inbox_stats.get("pending", 0),
            "inbox_counts": inbox_stats,
            "categories": categories,
            "media_types": media_types,
            "vault_name": vault_name,
            "vault_path": str(vault),
            "obsidian_vault_uri": f"obsidian://open?vault={urllib.parse.quote(vault_name)}",
        }))

    @app.get("/api/notes")
    def api_notes(
        category: str | None = Query(None),
        media_type: str | None = Query(None),
        status: str | None = Query(None),
        q: str | None = Query(None),
        _: None = Depends(require_auth),
    ):
        vault = Path(settings.obsidian_vault_path)
        items = get_all_notes(vault)

        if category and category.lower() != "all":
            items = [n for n in items if (n.get("category") or "").lower() == category.lower()]
        if media_type and media_type.lower() != "all":
            items = [n for n in items if str(n.get("media_type") or "reel").lower() == media_type.lower()]
        if status == "incomplete":
            items = [n for n in items if n.get("needs_dm") or n.get("status") == "incomplete"]
        elif status and status != "all":
            items = [n for n in items if (n.get("status") or "").lower() == status.lower()]

        if q and q.strip():
            needle = q.strip().lower()
            items = [
                n for n in items
                if needle in (n.get("title") or "").lower()
                or needle in (n.get("summary") or "").lower()
                or needle in (n.get("creator") or "").lower()
                or needle in (n.get("category") or "").lower()
                or any(needle in str(t).lower() for t in (n.get("tags") or []))
            ]

        return JSONResponse(clean_surrogates({"count": len(items), "items": items}))

    @app.get("/api/notes/{shortcode}")
    def api_note_detail(shortcode: str, _: None = Depends(require_auth)):
        clean_code = _validate_shortcode(shortcode)
        vault = Path(settings.obsidian_vault_path)
        loaded = pipeline.db.load_note(clean_code)

        note_dict: dict[str, Any] = {}
        note_path: Path | None = None
        if loaded is not None:
            note_obj, relative = loaded
            note_path = vault / relative
            note_dict = note_obj.model_dump()
            note_dict["relative_path"] = relative
            note_dict["obsidian_uri"] = build_obsidian_uri(vault, note_path)
            note_dict["title"] = note_obj.topic
            note_dict["source_url"] = note_obj.url
            note_dict["created"] = note_obj.created_at
            note_dict["updated"] = note_obj.updated_at

        if not note_dict:
            matches = [n for n in get_all_notes(vault) if n.get("shortcode") == clean_code]
            if not matches:
                return JSONResponse({"error": f"Note not found for {clean_code}"}, status_code=404)
            note_dict = matches[0]
            note_path = Path(note_dict["path"])

        markdown_text = ""
        if note_path and note_path.is_file():
            markdown_text = note_path.read_text(encoding="utf-8", errors="ignore")

        att_dir = vault / "Attachments" / clean_code
        media_urls: list[str] = []
        poster_url: str | None = None
        if att_dir.is_dir():
            for p in sorted(att_dir.iterdir()):
                if p.is_file() and not p.name.startswith("."):
                    u = f"/api/vault-media/{urllib.parse.quote(clean_code)}/{urllib.parse.quote(p.name)}"
                    media_urls.append(u)
                    if poster_url is None and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
                        poster_url = u

        note_dict["markdown"] = markdown_text
        note_dict["media_urls"] = media_urls
        note_dict["poster_url"] = poster_url
        return JSONResponse(clean_surrogates(note_dict))

    @app.get("/api/vault-media/{shortcode}/{filename}")
    def api_vault_media(shortcode: str, filename: str, _: None = Depends(require_auth)):
        vault = Path(settings.obsidian_vault_path)
        attachments_root = (vault / "Attachments").resolve()
        candidate = (attachments_root / shortcode / filename).resolve()
        try:
            candidate.relative_to(attachments_root)
        except ValueError:
            raise HTTPException(status_code=403, detail="Invalid media path")
        if not candidate.is_file():
            raise HTTPException(status_code=404, detail="Media file not found")
        return FileResponse(candidate)

    @app.post("/api/queue")
    async def api_queue_add(request: Request, _: None = Depends(require_auth)):
        if "application/json" in request.headers.get("content-type", ""):
            body = await request.json()
        else:
            form = await request.form()
            body = dict(form)

        raw_url = str(body.get("url") or "").strip()
        source = str(body.get("source") or "api").strip() or "api"
        if not raw_url:
            return JSONResponse({"error": "A URL is required"}, status_code=400)

        try:
            canonical, shortcode = await run_in_threadpool(pipeline.identify, raw_url)
        except InstaFlowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        outcome, row = pipeline.db.enqueue_inbox(shortcode, canonical, source=source)
        messages = {
            "stacked": "Stacked for later ingest.",
            "already_queued": "Already stacked.",
            "already_saved": "Already saved in Obsidian.",
        }
        return JSONResponse(clean_surrogates({
            "ok": True,
            "status": outcome,
            "shortcode": shortcode,
            "url": canonical,
            "item": row,
            "message": messages.get(outcome, "Stacked."),
        }))

    @app.get("/api/queue")
    async def api_queue_list(_: None = Depends(require_auth)):
        sync_stats = await run_in_threadpool(_sync_icloud_inbox)
        counts = pipeline.db.inbox_counts()
        items = pipeline.db.list_inbox()
        return JSONResponse(clean_surrogates({
            "counts": counts,
            "items": items,
            "icloud_merge": sync_stats,
        }))

    @app.post("/api/queue/ingest")
    async def api_queue_ingest(_: None = Depends(require_auth)):
        sync_stats = await run_in_threadpool(_sync_icloud_inbox)
        claimed = pipeline.db.claim_pending_inbox()
        if not claimed:
            return JSONResponse({
                "started": False,
                "total": 0,
                "icloud_merge": sync_stats,
                "message": "Stack is empty — nothing pending to ingest.",
            })

        urls = [row["url"] for row in claimed]
        result = bulk_manager.start(pipeline, urls, from_inbox=True)
        if "error" in result:
            for row in claimed:
                pipeline.db.mark_inbox_status(row["shortcode"], "pending")
            return JSONResponse(result, status_code=409)

        result["icloud_merge"] = sync_stats
        return JSONResponse(clean_surrogates(result))

    @app.delete("/api/queue/{shortcode}")
    def api_queue_delete(shortcode: str, _: None = Depends(require_auth)):
        clean_code = shortcode.strip()
        deleted = pipeline.db.delete_inbox(clean_code)
        if not deleted:
            return JSONResponse({"error": f"No stacked item found for {clean_code}"}, status_code=404)
        return JSONResponse({"deleted": True, "shortcode": clean_code})

    @app.post("/api/search")
    async def api_search(request: Request, _: None = Depends(require_auth)):
        body: dict[str, Any] = {}
        if "application/json" in request.headers.get("content-type", ""):
            body = await request.json()
        else:
            form = await request.form()
            body = dict(form)

        query = str(body.get("query") or "").strip()
        if not query:
            return JSONResponse({"error": "Search query cannot be empty"}, status_code=400)

        result = await run_in_threadpool(
            search_vault,
            vault_path=Path(settings.obsidian_vault_path),
            query=query,
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
        )
        return JSONResponse(clean_surrogates(result))

    @app.get("/api/dms")
    def api_dms(_: None = Depends(require_auth)):
        vault = Path(settings.obsidian_vault_path)
        all_notes = get_all_notes(vault)
        pending = [n for n in all_notes if n.get("needs_dm") or n.get("status") == "incomplete"]
        return JSONResponse(clean_surrogates({
            "count": len(pending),
            "items": pending,
        }))

    @app.post("/api/dms/resolve")
    async def api_dm_resolve(
        shortcode: str = Form(...),
        text: str = Form(None),
        file: UploadFile | None = File(None),
        _: None = Depends(require_auth),
    ):
        clean_code = _validate_shortcode(shortcode)

        saved_file_path: Path | None = None
        if file and file.filename:
            root = work_root(settings).resolve()
            dest_dir = (root / clean_code).resolve()
            try:
                dest_dir.relative_to(root)
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid shortcode path")
            dest_dir.mkdir(parents=True, exist_ok=True)
            safe_name = Path(file.filename).name
            if not safe_name or safe_name in {".", ".."}:
                raise HTTPException(status_code=400, detail="Invalid filename")
            saved_file_path = (dest_dir / safe_name).resolve()
            try:
                saved_file_path.relative_to(dest_dir)
            except ValueError:
                raise HTTPException(status_code=400, detail="Invalid file path")
            with saved_file_path.open("wb") as buffer:
                shutil.copyfileobj(file.file, buffer)

        try:
            result = await run_in_threadpool(
                pipeline.merge_dm,
                clean_code,
                text=text,
                image=saved_file_path,
            )
            return JSONResponse(clean_surrogates({
                "success": True,
                "message": result.message,
                "note": _job(result),
            }))
        except InstaFlowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        finally:
            if saved_file_path and saved_file_path.exists():
                saved_file_path.unlink(missing_ok=True)

    @app.post("/api/dms/dismiss")
    async def api_dm_dismiss(request: Request, _: None = Depends(require_auth)):
        data = await request.json() if "application/json" in request.headers.get("content-type", "") else dict(await request.form())
        shortcode = str(data.get("shortcode") or "").strip()
        if not shortcode:
            return JSONResponse({"error": "Shortcode is required"}, status_code=400)
        try:
            result = await run_in_threadpool(pipeline.dismiss_dm, shortcode)
            return JSONResponse(clean_surrogates({
                "success": True,
                "message": result.message,
                "shortcode": shortcode,
            }))
        except InstaFlowError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.post("/api/bulk")
    async def api_bulk(
        file: UploadFile | None = File(None),
        urls: str = Form(None),
        _: None = Depends(require_auth),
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
        return JSONResponse(clean_surrogates(result))

    @app.get("/api/bulk/status")
    def api_bulk_status(_: None = Depends(require_auth)):
        return JSONResponse(clean_surrogates(bulk_manager.get_status()))

    @app.post("/api/bulk/stop")
    def api_bulk_stop(_: None = Depends(require_auth)):
        return JSONResponse(bulk_manager.stop())

    @app.post("/process")
    async def process(request: Request, _: None = Depends(require_auth)):
        url, force, wants_json = await _read_url(request)
        if not url:
            return _fail(request, "A URL is required", wants_json)
        try:
            result = await run_in_threadpool(pipeline.add, url, force=force)
        except InstaFlowError as exc:
            return _fail(request, str(exc), wants_json)
        if wants_json:
            return JSONResponse(clean_surrogates(_job(result)))
        return app.state.templates.TemplateResponse(
            request,
            "dashboard.html",
            {"message": result.message, "error": False},
        )

    @app.post("/dm")
    async def dm(request: Request, _: None = Depends(require_auth)):
        target, text, wants_json = await _read_dm(request)
        if not target:
            return _fail(request, "A shortcode or URL is required", wants_json)
        try:
            result = await run_in_threadpool(pipeline.merge_dm, target, text=text)
        except InstaFlowError as exc:
            return _fail(request, str(exc), wants_json)
        if wants_json:
            return JSONResponse(clean_surrogates(_job(result)))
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
