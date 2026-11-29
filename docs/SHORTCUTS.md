# Mobile Share Sheet & Remote Access Guide

Capture Instagram Reels directly from your phone without waiting 20 seconds for transcription or AI enrichment.

## Choose How Your Phone Reaches Your Laptop

| Setup | Best For | Setup Time | Works Outside Home? |
| :--- | :--- | :--- | :--- |
| **Local Wi-Fi** | Same home/office network | 0 min | No |
| **Tailscale** *(Recommended)* | Private remote access with zero domain | 2 min | Yes |
| **Cloudflare Tunnel** | Custom `https://` domain | 5 min | Yes |
| **iCloud `inbox.txt`** *(Mac + iPhone)* | Stacking links while Mac is asleep/closed | 1 min | Yes |

---

## Step 1: Secure Remote Requests (Recommended if exposing outside Wi-Fi)

Generate a random secret token and add it to `.env`:

```env
INSTAFLOW_INGEST_TOKEN=your-long-random-secret-token
```

Restart `instaflow serve`. Local browser sessions unlock once with this token; phone Shortcuts pass it in the `Authorization: Bearer <token>` header.

---

## Step 2: iPhone Share Sheet (Apple Shortcuts)

### Shortcut A: "InstaBrain Stack" (Default — < 1 second)

1. Open **Shortcuts** on iPhone → tap **+**.
2. Tap shortcut name → enable **Show in Share Sheet** → set **Receive: URLs** from Share Sheet.
3. Add action: **Get Contents of URL**:
   - **URL**: `http://<YOUR-TAILSCALE-OR-LAN-IP>:8787/api/queue` (or `https://your-tunnel-domain/api/queue`)
   - **Method**: `POST`
   - **Headers**:
     - `Content-Type`: `application/json`
     - `Authorization`: `Bearer your-long-random-secret-token` *(if token set)*
   - **Request Body (JSON)**:
     - `url`: `Shortcut Input`
     - `source`: `shortcut`
4. Add action: **Show Notification** → `"Stacked in InstaBrain!"`.

*(Optional Offline Fallback for Sleeping Mac)*: Configure `INSTAFLOW_ICLOUD_INBOX=~/Library/Mobile Documents/com~apple~CloudDocs/InstaBrain/inbox.txt` in `.env`. If the Shortcut's HTTP request fails or times out, add an **If** block in Shortcuts using **Append to File** to append `Shortcut Input` to `iCloud Drive/InstaBrain/inbox.txt`. Whenever your Mac wakes up and you open the dashboard (or click **Ingest Stack**), InstaBrain automatically merges `inbox.txt` into your stack!

### Shortcut B: "InstaBrain Now" (Immediate Note)

Same as above, except set URL to `/process` (and omit `source`). Wait ~15–20 seconds for the note to appear in Obsidian.

---

## Step 3: Android Share Sheet (HTTP Shortcuts)

1. Install **HTTP Shortcuts** (open-source, F-Droid / Google Play).
2. Create a new **POST** shortcut to `http://<YOUR-TAILSCALE-OR-LAN-IP>:8787/api/queue`:
   - Enable **Show in Share Sheet** (Share Text/URLs).
   - Add header `Authorization: Bearer <token>` (if configured) and `Content-Type: application/json`.
   - Body: `{"url": "{url}", "source": "android"}`.
3. In Instagram → **Share** → **HTTP Shortcuts** → **InstaBrain Stack**.

---

## Step 4: Remote Tunnel Options

### Option A: Tailscale (Simplest Private Access)
1. Install Tailscale on your laptop and phone (sign in with the same account).
2. Start `instaflow serve`.
3. Use your laptop's Tailscale IP or MagicDNS name (e.g., `http://my-macbook.tailnet.ts.net:8787`).

### Option B: Cloudflare Named Tunnel
1. Install `cloudflared` (`brew install cloudflared`).
2. Route a hostname to `http://localhost:8787`:
   ```bash
   cloudflared tunnel route dns instabrain instabrain.yourdomain.com
   cloudflared tunnel run --url http://localhost:8787 instabrain
   ```
