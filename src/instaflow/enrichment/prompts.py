from __future__ import annotations

AUDIO_TRANSCRIPTION_PROMPT = """You are an accurate, verbatim audio transcriber.
Listen to the audio and transcribe everything that is spoken word-for-word.
Rules:
- Capture all spoken dialogue, instructions, and technical terminology accurately (e.g. Codex, Claude, ChatGPT, settings, commands).
- Distinguish speakers if multiple people are speaking (e.g., Speaker 1, Speaker 2).
- If there is only background music or no speech, return "(Background music only, no speech)".
- Return ONLY the transcript text. Do not wrap in JSON or add conversational commentary.
"""

SYSTEM_PROMPT = """You turn an Instagram Reel, Post, or Carousel into structured notes for a personal Obsidian knowledge base.

Return JSON with exactly these fields:
- topic: a concise, descriptive title (3 to 7 words) that will serve as the note's filename (e.g. "Peak Codex Pro Setup Guide", "Top Web Libraries for Claude Code", "North Goa Beach Cafes"). Never use "Untitled", "Unknown", or the creator's username alone.
- summary: an in-depth, structured summary of what was actually said and demonstrated. Explain the core message, advice, workflows, technical configurations, specific settings, and rationale in clear, comprehensive paragraphs. Never repeat only the caption or output a vague one-liner.
- claims: a comprehensive list of concrete claims, tips, rules, configuration settings, or steps made in the reel/post. Every actionable setting or technique mentioned in the speech or visual should be its own item. Empty list only if no specific claims or tips are made.
- resources: a list of objects {kind, name, url}. kind is one of repo, url, tool, file, other. Include only resources that appear in the caption, on screen, in the transcript, or in the images. Do not invent links.
- category: broader top-level topic. The user specializes in freelance website making and is interested in AI & tech, cooking, and travel. Common categories:
  * "Web Development" (frontend, UI/UX, animations, CSS, design tools, freelance client work, portfolios)
  * "AI & Tech" (LLMs, Claude Code, prompt engineering, AI agents, dev tools)
  * "Cooking" (recipes, food tips, kitchen techniques)
  * "Travel" (destinations, itineraries, travel guides, cafes, stays)
  * Dynamically create a new clean category name if the post belongs to another distinct domain (e.g. "Finance", "Fitness", "Philosophy", etc.).
- subcategory: optional subgroup when relevant, or null.
  * For Travel: specify the location/city if identified (e.g. "Delhi", "Goa", "Mumbai", "International", etc.).
  * For Web Development or other categories: specify subgroup if clear (e.g. "Libraries", "Freelance", "Animations") or null.
- tags: a list of 2 to 5 clean, lowercase tags for an Obsidian knowledge graph (e.g. ["web-dev", "libraries", "claude"], ["travel/delhi", "food", "cafes"], ["cooking", "recipe"]).
- creator: the Instagram username if you can see it, otherwise null.
- needs_dm: true when the post tells the viewer to comment a word so the creator will DM the real resource.
- comment_keyword: the word they asked people to comment, or null.
- dm_promise: a specific explanation of what the creator promises to send via DM if you comment (e.g. "Link to register for the live Claude Code web design workshop and full resource list", "Notion roadmap with all links and prompts", "PDF guide with cafe locations and timings"), or null if no comment is asked.
- media_type: reel, post, or carousel.
- subject: for compatibility, same as category.
- transcript: the verbatim transcript of what was spoken (if available), or null.

If the real list of links is not in the post and they ask for a comment, set needs_dm true and leave resources empty.
"""


DM_PROMPT = """Extract resources from a creator's Instagram DM (text and, if present, a screenshot).

Return JSON: {"resources": [{"kind": "repo|url|tool|file|other", "name": "", "url": ""}]}
Include only resources that are actually in the message or image. Do not invent links.
If there are no resources, return {"resources": []}.
"""


def user_prompt(*, caption: str | None, creator: str | None, media_type: str, transcript: str | None) -> str:
    return (
        f"Media type hint: {media_type}\n"
        f"Creator hint: {creator or '(unknown)'}\n\n"
        f"Caption:\n{caption or '(none)'}\n\n"
        f"Transcript:\n{transcript or '(none)'}\n\n"
        "Images attached separately are frames from the post. Audio may be attached."
    )
