from __future__ import annotations

import logging
import subprocess
import sys
import webbrowser

import httpx

from instaflow.config import Settings, load_settings

log = logging.getLogger(__name__)


def run_menubar(settings: Settings | None = None) -> None:
    """Launch a lightweight macOS menu bar companion for InstaBrain (requires rumps)."""
    try:
        import rumps
    except ImportError as exc:
        raise RuntimeError(
            "macOS menu bar requires 'rumps'. Install with: pip install -e '.[macos]'"
        ) from exc

    settings = settings or load_settings()
    base_url = f"http://127.0.0.1:{settings.port}"
    headers = {"Authorization": f"Bearer {settings.ingest_token}"} if settings.ingest_token else {}

    class InstaBrainBarApp(rumps.App):
        def __init__(self):
            super().__init__("🧠", quit_button=None)
            self.server_proc: subprocess.Popen | None = None
            self.status_item = rumps.MenuItem("Server: Checking...")
            self.stack_item = rumps.MenuItem("Ingest Stack (0)", callback=self.ingest_stack)
            self.start_stop_item = rumps.MenuItem("Start Server", callback=self.toggle_server)
            self.menu = [
                self.status_item,
                None,
                self.stack_item,
                rumps.MenuItem("Open Dashboard", callback=self.open_dashboard),
                rumps.MenuItem("Open Obsidian Vault", callback=self.open_vault),
                self.start_stop_item,
                None,
                rumps.MenuItem("Quit", callback=self.quit_app),
            ]
            self.timer = rumps.Timer(self.refresh_state, 5)
            self.timer.start()

        def _server_alive(self) -> bool:
            try:
                r = httpx.get(f"{base_url}/health", timeout=1.5)
                return r.status_code == 200
            except Exception:
                return False

        def refresh_state(self, _sender=None) -> None:
            alive = self._server_alive()
            if alive:
                self.status_item.title = f"Server: Running (:{settings.port})"
                self.start_stop_item.title = "Stop Server" if self.server_proc else "Server Running"
                try:
                    r = httpx.get(f"{base_url}/api/queue", headers=headers, timeout=2.5)
                    if r.status_code == 200:
                        pending = (r.json().get("counts") or {}).get("pending", 0)
                        self.title = f"🧠 {pending}" if pending else "🧠"
                        self.stack_item.title = f"Ingest Stack ({pending})"
                except Exception:
                    pass
            else:
                self.title = "🧠"
                self.status_item.title = "Server: Stopped"
                self.start_stop_item.title = "Start Server"

        def toggle_server(self, _sender) -> None:
            if self.server_proc and self.server_proc.poll() is None:
                self.server_proc.terminate()
                self.server_proc = None
                self.refresh_state()
                return
            if self._server_alive():
                rumps.notification("InstaBrain", "Already running", f"Listening on {base_url}")
                return
            self.server_proc = subprocess.Popen(
                [sys.executable, "-m", "instaflow", "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self.refresh_state()

        def ingest_stack(self, _sender) -> None:
            if not self._server_alive():
                rumps.notification("InstaBrain", "Server stopped", "Start the server first.")
                return
            try:
                r = httpx.post(f"{base_url}/api/queue/ingest", headers=headers, timeout=5.0)
                data = r.json()
                msg = data.get("message") or f"Started ingesting {data.get('total', 0)} reels."
                rumps.notification("InstaBrain", "Stack Ingest", msg)
            except Exception as exc:
                rumps.notification("InstaBrain", "Error", str(exc))

        def open_dashboard(self, _sender) -> None:
            webbrowser.open(base_url)

        def open_vault(self, _sender) -> None:
            webbrowser.open("obsidian://open")

        def quit_app(self, _sender) -> None:
            if self.server_proc and self.server_proc.poll() is None:
                self.server_proc.terminate()
            rumps.quit_application()

    InstaBrainBarApp().run()
