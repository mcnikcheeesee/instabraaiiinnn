# InstaBrain 🧠

> Automatically transform Instagram Reels, Posts, and Carousels into beautifully structured, actionable knowledge notes in your Obsidian vault.

InstaBrain is a personal content pipeline. Instead of letting useful tips, dev tools, setups, recipes, and startup insights get lost in your Instagram saved folder or re-reading vague captions, InstaBrain captures the post, extracts and transcribes the audio, analyzes the on-screen visual content with Gemini, and outputs a complete, organized markdown note directly into your Obsidian vault.

---

## ⚡ Quick Tour: How to Test & Use

The easiest and most convenient way to use InstaBrain is through its built-in mobile-friendly web dashboard:

```bash
# 1. Start the InstaBrain server
instaflow serve
```

```
======================================================================
  InstaBrain Server running at: http://localhost:8787
  Network access (for phone on same Wi-Fi): http://<your-local-ip>:8787
======================================================================
```

### Testing with Obsidian:
1. **Open the Dashboard**:
   - On your Mac: Open `http://localhost:8787` in any browser.
   - On your Phone (same Wi-Fi): Open `http://<your-mac-ip>:8787` (your IP is shown in the terminal when launching `instaflow serve`).
2. **Paste Any Instagram Reel Link**:
   - Copy a link to any Instagram Reel, Post, or Carousel (e.g., `https://www.instagram.com/reel/DcpywIhACdG/`).
   - Paste it into the input box on the web page and click **Save to Vault** (or press Enter).
3. **Check Your Obsidian Vault**:
   - Open Obsidian.
   - Within seconds, a new note is created under `Categories/<Subject>/<Subcategory>/<Title>.md`.
   - The note contains an in-depth breakdown of what was actually said, actionable step-by-step claims, links/resources, and an embedded poster thumbnail!

---

## 🏗️ Architecture & Pipeline

```
[ Instagram Link ] 
        │
        ▼
[ 1. Ingestion / Download ]
  • Uses gallery-dl & yt-dlp with session cookies
  • Downloads media & checks for native Instagram subtitles
        │
        ▼
[ 2. Media Processing ]
  • ffmpeg extracts a 64kbps MP3 audio stream & key visual frames in ~0.5s
        │
        ▼
[ 3. AI Audio Transcription & Synthesis ]
  • Dedicated speech-to-text pass using Gemini 3.8 Flash (with resilient fallback to 3.1 Flash Lite)
  • Single-pass multimodal analysis synthesizing audio, caption, and visuals
        │
        ▼
[ 4. Obsidian Vault Export ]
  • Generates Obsidian-flavored Markdown with YAML frontmatter
  • Automatically categorizes into clean folder hierarchies
  • Updates Dataview query indexes (_Index.md, _Recent.md)
```

---

## 🛠️ Prerequisites

Before you start, make sure you have:

1. **Python 3.11+** installed.
2. **A Browser Logged Into Instagram**:
   - `gallery-dl` and `yt-dlp` read Instagram session cookies from your local browser profile so private/restricted reels can be fetched without unofficial login credentials.
   - Chrome is the default; Brave, Safari, Edge, and Firefox are also supported.
3. **Google Gemini API Key**:
   - Get a free API key from [Google AI Studio](https://aistudio.google.com/).

---

## 🚀 Installation & Setup

### 1. Clone the Repository
```bash
git clone https://github.com/mcnikcheeesee/instabraaiiinnn.git
cd instabraaiiinnn
```

### 2. Set Up Python Virtual Environment
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```
*(ffmpeg binaries are bundled and configured automatically via `static-ffmpeg` if system ffmpeg is absent.)*

### 3. Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

Open `.env` in any text editor and fill in your values:
```env
# Required: Google AI Studio API key
GEMINI_API_KEY=your_actual_gemini_api_key_here

# Required: Absolute path to your Obsidian vault folder
OBSIDIAN_VAULT_PATH=/Users/yourusername/Documents/ObsidianVault

# Optional: Browser used for Instagram session cookies (default: chrome)
INSTAFLOW_COOKIES_BROWSER=chrome

# Optional: Preferred model (defaults to gemini-3.5-flash-lite, auto-falls back to 3.1 & 3.8)
INSTAFLOW_GEMINI_MODEL=gemini-3.5-flash-lite

# Optional: Delete downloaded video files after creating thumbnail poster (saves vault space)
INSTAFLOW_DISCARD_VIDEO=true

# Optional: Web server settings
INSTAFLOW_HOST=0.0.0.0
INSTAFLOW_PORT=8787
```

---

## 💻 Usage Options

### Option A: Web Dashboard (Recommended)
Run the server:
```bash
instaflow serve
```
- Open `http://localhost:8787` on your Mac.
- Or open `http://<your-mac-ip>:8787` from your phone on the same Wi-Fi network.
- Simply paste links to save them to your vault in real-time.

### Option B: Terminal Command Line (CLI)
You can also run InstaBrain directly from your terminal:

```bash
# Add a single reel
instaflow add 'https://www.instagram.com/reel/DcpywIhACdG/'

# Force re-process an already saved reel (updates note in-place)
instaflow add --force 'https://www.instagram.com/reel/DcpywIhACdG/'
```

### Option C: Handling "Comment for DM" Reels
Many creators say: *"Comment 'ROADMAP' and I'll DM you the link"*. When this happens:
1. InstaBrain detects the call-to-action and marks the note as `incomplete`, recording the keyword.
2. Once you receive the DM on Instagram, copy the text or take a screenshot of the DM.
3. Merge it into your note:
```bash
# By passing text:
instaflow dm <SHORTCODE> --text "https://github.com/example/link"

# Or by screenshot:
instaflow dm <SHORTCODE> --image /path/to/screenshot.png
```
The note status will automatically transition from `incomplete` to `complete`.

---

## 📝 Generated Note Structure

Notes are written as clean Markdown matching Obsidian conventions:

```markdown
---
topic: "Optimizing Claude Code Settings for Productivity"
creator: "themarketinginterns"
source_url: "https://www.instagram.com/reel/DcpywIhACdG/"
shortcode: "DcpywIhACdG"
media_type: "reel"
category: "Ai & Tech"
subcategory: "Dev Tools"
tags:
  - instaflow
  - "Ai & Tech"
  - "dev-tools"
  - "claude"
status: "complete"
created: "2026-09-25T17:36:39+00:00"
updated: "2026-09-25T18:07:17+00:00"
---

# Optimizing Claude Code Settings for Productivity

> **Group:** [[Ai & Tech]] / [[Dev Tools]] | **Creator:** [@themarketinginterns](https://www.instagram.com/reel/DcpywIhACdG/)

## Caption
Pure knowledge from the ceo #tech #startup #building #codex #claude

## What was said
This guide outlines a high-performance configuration for Claude Code to maximize automation and speed. The setup prioritizes 'Full Access' permissions to allow the AI to execute tasks, run commands, and edit files without constant manual approval...

### Claims
- Enable 'Full Access' permissions to allow the AI to run commands and edit files without manual approval.
- Enable 'Prevent sleep' to keep tasks running while the computer is idle.
- Set speed to 'Fast' to maximize token throughput.
- Disable 'Approval policy' to remove friction during task execution.
- Enable 'Web search' to ensure the AI has access to the latest information.

## Resources
- tool: [Claude Code](https://claude.ai)

## Media
![[Attachments/DcpywIhACdG/poster.jpg]]
```

---

## 🔒 Privacy & Security

- **Zero Secrets Tracked**: API keys and personal directories live exclusively in `.env`, which is ignored by git.
- **Local SQLite Gate**: The shortcode database (`data/instaflow.db`) runs locally on your machine and prevents duplicate notes and redundant downloads.
- **Private Media**: Downloaded temporary video and audio files are stored locally in `data/work/` and cleaned up after processing.

---

## 📁 Repository Layout

```
instabraaiiinnn/
├── src/
│   └── instaflow/
│       ├── config.py         # Settings & environment validation
│       ├── db.py             # SQLite deduplication & state tracking
│       ├── errors.py         # Structured pipeline error classes
│       ├── main.py           # CLI entry points (add, dm, serve)
│       ├── models.py         # Pydantic data schemas
│       ├── pipeline.py       # Orchestration pipeline
│       ├── server.py         # FastAPI web server for mobile sharing
│       ├── enrichment/
│       │   ├── gemini.py     # Gemini client, audio transcription & fallback cascade
│       │   └── prompts.py    # Prompts for deep note synthesis & claims extraction
│       ├── export/
│       │   ├── indexes.py    # Dataview query index generators
│       │   ├── render.py     # Jinja2 environment setup
│       │   └── writer.py     # Safe atomic Obsidian file writer
│       └── ingestion/
│           ├── download.py   # gallery-dl, yt-dlp & subtitle extraction
│           ├── media.py      # ffmpeg audio extraction & frame generation
│           ├── oembed.py     # Fast Instagram metadata resolver
│           └── urls.py       # URL canonicalization & shortcode parsing
├── templates/
│   ├── post.md.j2            # Obsidian note template
│   ├── dashboard.html        # Mobile web dashboard
│   ├── notes.html            # Web note viewer
│   └── *.md.j2               # Dataview query templates (_Index.md, _Recent.md, etc.)
├── .env.example              # Safe environment variable configuration template
├── .gitignore                # Security rules excluding .env, databases, and tests
├── pyproject.toml            # Python package dependencies & tool settings
└── README.md                 # Complete documentation
```

---

## ❓ Troubleshooting & FAQs

### 1. "Instagram returned no media file" or Cookie errors
Instagram requires a logged-in browser session for many reels. Make sure:
- You are logged into Instagram in your default browser (e.g., Google Chrome).
- If using another browser like Brave, set `INSTAFLOW_COOKIES_BROWSER=brave` in `.env`.
- Ensure the browser is not in Private/Incognito mode when logging in.

### 2. Google AI Studio 503 / 429 Errors
Google's Gemini endpoints occasionally experience temporary traffic spikes or rate limits. InstaBrain has a built-in multi-model fallback cascade:
- It automatically attempts `gemini-3.8-flash`, `gemini-3.1-flash-lite`, `gemini-3-flash-preview`, and `gemini-3.5-flash-lite` with exponential backoff before failing.
- If you hit rate limits frequently, ensure your API key has free-tier quota remaining at [Google AI Studio](https://aistudio.google.com/).

### 3. Re-processing an existing note
If a note was saved previously and you want to re-run it with updated prompts or higher-quality audio extraction:
```bash
instaflow add --force 'https://www.instagram.com/reel/<SHORTCODE>/'
```
InstaBrain will update the existing note in-place without creating duplicate files like `note-1.md`.
