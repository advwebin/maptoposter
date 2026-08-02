"""FastAPI application for maptoposter Studio. Binds localhost only."""

import os
import threading
import webbrowser
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from ui.catalog import bootstrap_payload

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_PORT = 8765


def create_app() -> FastAPI:
    """Build the app. One process, one user, one session -- see ui/session.py."""
    app = FastAPI(title="maptoposter Studio", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/bootstrap")
    def bootstrap() -> dict:
        return bootstrap_payload()

    return app


def main() -> None:
    """Console-script entry point: serve on localhost and open a browser."""
    import uvicorn

    port = int(os.environ.get("MAPTOPOSTER_UI_PORT", DEFAULT_PORT))
    url = f"http://127.0.0.1:{port}"
    if os.environ.get("MAPTOPOSTER_UI_NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"maptoposter Studio -> {url}")
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="info")
