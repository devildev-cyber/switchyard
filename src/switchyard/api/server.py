"""Run the workbench server on the loopback interface."""

from __future__ import annotations

import secrets
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

from switchyard.api.app import create_app
from switchyard.store import Store

HOST = "127.0.0.1"


def frontend_dir() -> Path:
    """Where the built workbench is installed (see frontend/vite.config.ts)."""
    return Path(__file__).resolve().parent.parent / "web" / "dist"


def serve(db: Path, *, port: int, open_browser: bool) -> int:
    """Serve the store until interrupted. Returns the exit status."""
    store = Store(db)
    token = secrets.token_urlsafe(32)
    app = create_app(store, token=token, frontend=frontend_dir())
    url = f"http://{HOST}:{port}/"
    config = uvicorn.Config(
        app,
        host=HOST,
        port=port,
        log_level="warning",
        server_header=False,
        proxy_headers=False,
        access_log=False,
    )
    server = uvicorn.Server(config)
    print(f"Switchyard is serving {db} at {url} (Ctrl+C to stop)", file=sys.stderr)
    if open_browser:
        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    server.run()
    return 0 if server.started else 1
