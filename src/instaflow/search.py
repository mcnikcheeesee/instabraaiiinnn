from __future__ import annotations

import logging
import re
import urllib.parse
from pathlib import Path
from typing import Any

from instaflow.export.indexes import iter_notes, read_note

log = logging.getLogger(__name__)


def build_obsidian_uri(vault_path: Path, note_path: Path) -> str:
    """Construct a direct macOS obsidian:// deep link to open the note."""
    vault_name = vault_path.name
    try:
        relative = note_path.relative_to(vault_path)
    except ValueError:
        relative = note_path
    clean_target = relative.as_posix()
    if clean_target.lower().endswith(".md"):
        clean_target = clean_target[:-3]
    encoded_vault = urllib.parse.quote(vault_name)
    encoded_file = urllib.parse.quote(clean_target)
    return f"obsidian://open?vault={encoded_vault}&file={encoded_file}"


def _poster_for_shortcode(vault_path: Path, shortcode: str) -> str | None:
    att_dir = vault_path / "Attachments" / shortcode
    if not att_dir.is_dir():
        return None
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        for candidate in sorted(att_dir.iterdir()):
            if candidate.is_file() and candidate.suffix.lower() == ext and not candidate.name.startswith("."):
                return f"/api/vault-media/{urllib.parse.quote(shortcode)}/{urllib.parse.quote(candidate.name)}"
    return None


def get_all_notes(vault_path: Path) -> list[dict[str, Any]]:
    """Retrieve all structured notes from the Obsidian vault."""
    notes: list[dict[str, Any]] = []
    if not vault_path.is_dir():
        return notes

    for path in iter_notes(vault_path):
        data = read_note(path)
        shortcode = data.get("shortcode")
        if not shortcode:
            continue

        topic = data.get("topic") or path.stem
        category = data.get("category") or data.get("subject") or "General"
        subcategory = data.get("subcategory") or ""
        tags = data.get("tags") or []
        summary = data.get("summary") or ""
        claims = data.get("claims") or []
        resources = data.get("resources") or []
        creator = data.get("creator") or ""
        source_url = data.get("source_url") or ""
        media_type = data.get("media_type") or "reel"
        needs_dm = bool(data.get("needs_dm"))
        comment_keyword = data.get("comment_keyword") or ""
        dm_promise = data.get("dm_promise") or ""
        status = data.get("status") or "complete"
        created = data.get("created") or ""
        updated = data.get("updated") or created
        uri = build_obsidian_uri(vault_path, path)
        poster_url = _poster_for_shortcode(vault_path, str(shortcode))

        notes.append({
            "shortcode": shortcode,
            "title": topic,
            "topic": topic,
            "path": str(path),
            "relative_path": path.relative_to(vault_path).as_posix(),
            "category": category,
            "subcategory": subcategory,
            "tags": tags,
            "summary": summary,
            "claims": claims,
            "resources": resources,
            "creator": creator,
            "source_url": source_url,
            "media_type": media_type,
            "needs_dm": needs_dm,
            "comment_keyword": comment_keyword,
            "dm_promise": dm_promise,
            "status": status,
            "created": created,
            "updated": updated,
            "poster_url": poster_url,
            "obsidian_uri": uri,
        })

    notes.sort(key=lambda item: str(item.get("updated") or item.get("created") or ""), reverse=True)
    return notes


def score_note(note: dict[str, Any], query_terms: list[str]) -> float:
    """Heuristic scoring based on term frequency and field prominence."""
    if not query_terms:
        return 1.0

    score = 0.0
    title_text = (note.get("title") or "").lower()
    cat_text = f"{note.get('category') or ''} {note.get('subcategory') or ''}".lower()
    tags_text = " ".join(note.get("tags") or []).lower()
    summary_text = (note.get("summary") or "").lower()
    claims_text = " ".join(note.get("claims") or []).lower()
    creator_text = (note.get("creator") or "").lower()

    resources_text = " ".join([
        f"{r.get('name', '')} {r.get('url', '')}" if isinstance(r, dict) else str(r)
        for r in note.get("resources") or []
    ]).lower()

    for term in query_terms:
        if not term:
            continue
        # Title match (high weight)
        if term in title_text:
            score += 15.0
        # Category/subcategory match
        if term in cat_text:
            score += 10.0
        # Tags match
        if term in tags_text:
            score += 8.0
        # Resources match
        if term in resources_text:
            score += 8.0
        # Summary match
        if term in summary_text:
            score += 5.0
        # Claims match
        if term in claims_text:
            score += 4.0
        # Creator match
        if term in creator_text:
            score += 6.0

    return score


def search_vault(
    vault_path: Path,
    query: str,
    api_key: str | None = None,
    model: str = "gemini-3-flash-preview",
) -> dict[str, Any]:
    """Search Obsidian notes and generate a synthesized AI answer with citations."""
    clean_query = query.strip()
    all_notes = get_all_notes(vault_path)

    if not all_notes:
        return {
            "query": clean_query,
            "answer": "Your Obsidian vault currently has no indexed reel notes. Paste a Reel URL or upload your saved posts to start populating your brain.",
            "sources": [],
            "total_notes": 0,
        }

    terms = [re.escape(w.lower()) for w in re.findall(r"\w+", clean_query) if len(w) > 1]
    
    # Score notes
    scored = []
    for note in all_notes:
        s = score_note(note, terms)
        scored.append((s, note))

    scored.sort(key=lambda x: x[0], reverse=True)
    
    # Filter candidate sources
    if terms:
        candidates = [note for score, note in scored if score > 0]
        if not candidates:
            # Fall back to top recent notes if no direct keyword match
            candidates = [note for _, note in scored[:5]]
    else:
        candidates = [note for _, note in scored[:10]]

    # Limit to top 10 relevant notes for Gemini context window efficiency
    top_sources = candidates[:10]

    ai_answer = ""
    if api_key and top_sources:
        try:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=api_key)

            context_snippets = []
            for idx, note in enumerate(top_sources, 1):
                res_lines = []
                for r in note.get("resources") or []:
                    if isinstance(r, dict):
                        res_lines.append(f"- {r.get('kind', 'Link')}: {r.get('name', '')} ({r.get('url', '')})")
                    else:
                        res_lines.append(f"- {r}")

                claims_lines = [f"- {c}" for c in (note.get("claims") or [])]

                snippet = (
                    f"[{idx}] Note Title: {note.get('title')}\n"
                    f"Category: {note.get('category')}" + (f" / {note.get('subcategory')}" if note.get('subcategory') else "") + "\n"
                    f"Creator: @{note.get('creator')}\n"
                    f"Summary: {note.get('summary')}\n"
                    f"Key Claims:\n" + ("\n".join(claims_lines) if claims_lines else "None") + "\n"
                    f"Captured Resources:\n" + ("\n".join(res_lines) if res_lines else "None")
                )
                context_snippets.append(snippet)

            vault_context = "\n\n---\n\n".join(context_snippets)

            system_instruction = (
                "You are the intelligent neural search assistant for the user's personal Obsidian knowledge brain (InstaBrain). "
                "The user will ask questions about workflows, tech libraries, tutorials, recipes, travel spots, or ideas they saved from Instagram. "
                "Answer directly, concisely, and insightfully based on the provided notes. "
                "Format with clear headings, bullet points, and exact links/resources where available. "
                "Cite which notes provided each piece of info using [Note Title]. "
                "If the vault does not contain the answer, politely say so and recommend related topics found in their vault."
            )

            prompt = (
                f"User Question: {clean_query}\n\n"
                f"Vault Notes Available:\n{vault_context}\n\n"
                f"Provide an organized, helpful, and synthesized answer:"
            )

            candidate_models = [model]
            if model != "gemini-3.1-flash-lite-preview":
                candidate_models.append("gemini-3.1-flash-lite-preview")

            for m in candidate_models:
                try:
                    resp = client.models.generate_content(
                        model=m,
                        contents=[prompt],
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                            temperature=0.3,
                        ),
                    )
                    if resp and resp.text:
                        ai_answer = resp.text.strip()
                        break
                except Exception as exc:
                    log.warning("Gemini search failed on model %s: %s", m, exc)
                    continue
        except Exception as exc:
            log.exception("Error executing AI search: %s", exc)

    if not ai_answer:
        # Fallback local synthesis if API key is not configured or offline
        if not terms or not candidates:
            ai_answer = f"Found {len(all_notes)} notes in your vault. Here are the most recent entries."
        else:
            bullets = []
            for n in top_sources[:4]:
                bullets.append(f"**{n['title']}** ({n['category']}): {n['summary']}")
            ai_answer = (
                f"Found {len(candidates)} matching notes for '{clean_query}'.\n\n"
                + "\n\n".join(bullets)
            )

    return {
        "query": clean_query,
        "answer": ai_answer,
        "sources": top_sources,
        "total_notes": len(all_notes),
    }
