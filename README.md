# InstaBrain

> Turn saved Instagram Reels, Posts, and Carousels into structured, searchable Markdown notes inside your Obsidian vault — self-hosted on your own laptop.

InstaBrain replaces an unsearchable Instagram Saved folder with a local-first second brain. Capture Reels one-by-one or stack them from your phone in under a second, then let `gallery-dl` / `yt-dlp`, `ffmpeg`, and Gemini transcribe spoken audio, inspect video keyframes, extract action items & resources, and file clean Obsidian Markdown notes automatically.

---

## Two Ways to Capture Reels

1. **Save Now (Direct)**: Paste any Reel link in the dashboard (or press `Cmd/Ctrl+V` anywhere) to download, transcribe, enrich with Gemini, and write directly to Obsidian.
2. **Stack Now, Digest Later**: Share Reels from Instagram via an iOS/Android Share Sheet Shortcut (or paste into **Stack** mode) to queue URLs in `<1s` without waiting on your phone. When you sit at your laptop, click **Ingest Stack** (or paste a batch of URLs / Instagram export `.zip`) to process everything cleanly in one run.

---

## Features

- **Digext-Inspired Dark Library UI**: Responsive Master–Detail reader workspace with a persistent bottom **Paste Dock** (`Stack` vs `Save Now`), Content Type filters, visual Collections grid mapped to your Obsidian categories, inline `✦ Summary` cards, and library-grounded **Ask Brain** RAG search.
- **Spoken Audio + Visual Frame Analysis**: Extracts 64kbps MP3 audio and key video frames via `ffmpeg`, transcribes spoken dialogue, and captures on-screen links/code/tips that aren't in the caption.
- **Comment-for-DM Tracking**: Detects *"Comment X for the link"* reels, flags them as `Needs DM`, and lets you paste the DM text or screenshot later to complete the note.
- **Shortcode Deduplication**: Local SQLite gate ensures re-queued or duplicate Reels never overwrite or double-process your notes.
- **Self-Hostable & Private**: Runs locally on macOS, Linux, or Windows; API keys and vault paths stay in `.env`; optional bearer token (`INSTAFLOW_INGEST_TOKEN`) protects remote access.

---

## Quick Start (3 Steps)

### 1. Clone & Install

Requires **Python 3.11+**, `ffmpeg` on `PATH`, and a browser logged into Instagram (Chrome by default; Brave, Safari, Edge, Firefox, or a `cookies.txt` file also supported).

```bash
git clone https://github.com/mcnikcheeesee/instabraaiiinnn.git
cd instabraaiiinnn
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 2. Configure `.env`

```bash
cp .env.example .env
```

Edit `.env` with your [Google AI Studio](https://aistudio.google.com/) API key and Obsidian vault path:

```env
GEMINI_API_KEY=your_gemini_api_key
OBSIDIAN_VAULT_PATH=/path/to/your/Obsidian/Vault
INSTAFLOW_COOKIES_BROWSER=chrome

# Optional: discard video bytes after generating poster thumbnail (saves disk space)
INSTAFLOW_DISCARD_VIDEO=true

# Optional: protect remote phone/tunnel requests with a bearer token
INSTAFLOW_INGEST_TOKEN=
```

Verify your setup:

```bash
instaflow doctor
```

### 3. Run the Dashboard

```bash
instaflow serve
```

Open `http://localhost:8787` on your laptop (or `http://<your-lan-ip>:8787` on your phone).

*(Optional macOS Menu Bar Companion)*:

```bash
pip install -e ".[macos]"
instaflow menubar
```

---

## CLI & Mobile Sharing

```bash
# Save a single Reel directly from terminal
instaflow add "https://www.instagram.com/reel/DcpywIhACdG/"

# Force re-extract an existing note
instaflow add --force "https://www.instagram.com/reel/DcpywIhACdG/"

# Merge a comment-for-DM reply or screenshot
instaflow dm DcpywIhACdG --text "https://github.com/example/repo"
instaflow dm DcpywIhACdG --image /path/to/dm.png

# Check local dependencies and environment
instaflow doctor
```

- **Phone Share Sheet & Remote Tunnel Guide**: See [docs/SHORTCUTS.md](docs/SHORTCUTS.md) for iOS Shortcuts, Android HTTP Shortcuts, Tailscale, Cloudflare Tunnel, and offline iCloud `inbox.txt` setup.
- **System Architecture**: See [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Development & Tests

```bash
pip install -e ".[dev]"
pytest -v
```

Licensed under the [MIT License](LICENSE).
