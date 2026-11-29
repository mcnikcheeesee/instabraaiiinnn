# InstaBrain Architecture

InstaBrain is a local-first Python pipeline that captures Instagram Reels, Posts, and Carousels into a structured Obsidian vault without requiring an official Instagram Graph API business account.

## Two-Path Capture Flow (Save Now vs. Stack for Later)

```mermaid
flowchart LR
  IG["Instagram App\n(iOS / Android / Desktop)"]
  SH1["Share Sheet: Stack\n(Default <1s)"]
  SH2["Offline Fallback\n(iCloud / Sync inbox.txt)"]
  SH3["Share Sheet / Web Dock\n(Save Now)"]

  IG --> SH1
  IG --> SH2
  IG --> SH3

  SH1 -->|"POST /api/queue\n(Bearer Token)"| INBOX[("SQLite inbox table")]
  SH2 -->|"Auto-merged on /api/queue\nand /api/queue/ingest"| INBOX
  INBOX -->|"Click 'Ingest Stack'"| BULK["BulkJobManager\n(src/instaflow/bulk.py)"]
  SH3 -->|"POST /process\n(Threadpool)"| PIPE["Pipeline\n(src/instaflow/pipeline.py)"]
  BULK --> PIPE

  PIPE --> DL["1. ToolDownloader\ngallery-dl -> yt-dlp + cookies"]
  DL --> MEDIA["2. ffmpeg\n64kbps MP3 + keyframes"]
  MEDIA --> AI["3. Gemini Multimodal\nTranscribe + Claims + Category"]
  AI --> VAULT[("4. VaultWriter\nObsidian Markdown + Attachments")]
```

## Key Design Decisions

1. **Non-blocking FastAPI + SQLite Shortcode Gate (`src/instaflow/db.py`, `server.py`)**:
   - `notes` table deduplicates every Instagram shortcode so re-submitting a Reel never re-downloads or overwrites your note unless `--force` is used.
   - `inbox` table stores stacked URLs (`pending` → `ingesting` → `done` / `failed`) and returns in milliseconds when sharing from mobile.
   - Sync routes (`pipeline.add`, `search_vault`, `merge_dm`) run inside FastAPI's worker threadpool so the UI and `/api/queue` stay responsive.
2. **Resilient Batch Processing (`src/instaflow/bulk.py`)**:
   - Reuses `BulkJobManager` for both stacked queues (`POST /api/queue/ingest`) and manual bulk paste / export ZIPs (`POST /api/bulk`).
   - Already-saved notes skip rate-limit sleeps.
   - Cached downloads in `data/work/<shortcode>` are preserved across Gemini `429` enrichment retries instead of re-scraping Instagram.
   - Consecutive-failure failsafe stops the batch job cleanly without killing the FastAPI server process.
3. **Zero-Build-Step Digext-Inspired Web UI (`templates/dashboard.html`)**:
   - Self-contained HTML/CSS/JS served directly by FastAPI—no Node.js, npm, or Vite build required for self-hosters.
   - Master–Detail split view on desktop, single-column navigation on mobile, persistent bottom floating Paste dock (`Stack` vs `Save Now` + `Cmd/Ctrl+V`), and library-grounded Gemini Ask Brain chat.
