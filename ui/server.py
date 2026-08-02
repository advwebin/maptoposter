"""FastAPI application for maptoposter Studio. Binds localhost only."""

import os
import threading
import webbrowser
from pathlib import Path

from fastapi import Body, FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from ui.catalog import bootstrap_payload
from ui.session import get_session

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_PORT = 8765

# Binding 127.0.0.1 keeps other machines out; it does not stop a page on the
# public web resolving its own hostname to 127.0.0.1 and talking to this server
# from the user's browser. /api/bootstrap already discloses filesystem paths and
# the cities in the cache, so pin the Host header before uploads land.
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]


def create_app() -> FastAPI:
    """Build the app. One process, one user, one session -- see ui/session.py."""
    app = FastAPI(title="maptoposter Studio", docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/bootstrap")
    def bootstrap() -> dict:
        return bootstrap_payload()

    @app.post("/api/settings")
    def settings(payload: dict = Body(default={})) -> dict:
        """
        Every settings change round-trips here: the server owns needs_fetch (§9.2).

        Sync endpoints run in the threadpool, so the write and the response that
        reads it back are held together under the session lock.
        """
        session = get_session(app)
        with session.lock:
            return session.apply_settings(payload)

    @app.post("/api/load", status_code=202)
    def load() -> JSONResponse:
        """Start the OSM job, or say no. 409 is a state, not an error (§4.5)."""
        if not get_session(app).start_load():
            return JSONResponse({"kind": "busy"}, status_code=409)
        return JSONResponse({"kind": "started"}, status_code=202)

    @app.post("/api/load/layers", status_code=202)
    def load_layers() -> JSONResponse:
        if not get_session(app).retry_feature_layers():
            return JSONResponse({"kind": "busy"}, status_code=409)
        return JSONResponse({"kind": "started"}, status_code=202)

    @app.get("/api/events")
    def events() -> StreamingResponse:
        """
        The one progress channel. Long-lived; every job publishes into it.

        X-Accel-Buffering is meaningless on loopback and harmless -- it is here
        because an SSE stream behind any buffering proxy arrives in one lump at
        the end, which is indistinguishable from the server having hung.
        """
        return StreamingResponse(
            get_session(app).events.stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return app


def main() -> None:
    """Console-script entry point: serve on localhost and open a browser."""
    import uvicorn

    port = int(os.environ.get("MAPTOPOSTER_UI_PORT", DEFAULT_PORT))
    url = f"http://127.0.0.1:{port}"
    if os.environ.get("MAPTOPOSTER_UI_NO_BROWSER") != "1":
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"maptoposter Studio -> {url}")
    # An open /api/events stream is a response that never completes, and uvicorn
    # waits for in-flight responses before it runs lifespan shutdown -- so with a
    # tab open, Ctrl-C would otherwise hang until a second Ctrl-C. Bound the wait.
    uvicorn.run(create_app(), host="127.0.0.1", port=port, log_level="info",
                timeout_graceful_shutdown=3)
