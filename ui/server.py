"""FastAPI application for maptoposter Studio. Binds localhost only."""

import os
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import Body, FastAPI, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from ui import copy
from ui.catalog import bootstrap_payload
from ui.session import get_session

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_PORT = 8765

# Binding 127.0.0.1 keeps other machines out; it does not stop a page on the
# public web resolving its own hostname to 127.0.0.1 and talking to this server
# from the user's browser. /api/bootstrap already discloses filesystem paths and
# the cities in the cache, so pin the Host header before uploads land.
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]

# Every preview answer is a snapshot of settings that have already moved on --
# the 409 and the 500 as much as the image. A cached 409 would strand the panel
# on "a newer render is coming" for a render that already finished.
NO_STORE = {"Cache-Control": "no-store"}


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    Nothing to start; two things to stop.

    The render worker and the SSE bus both outlive any single request, so
    without this a test app -- or a reloaded dev server -- leaves a thread
    behind per instance. `getattr` rather than `get_session`: shutting down
    must not be the thing that creates a session, and spawning a render
    thread purely to close it is exactly that.
    """
    yield
    session = getattr(app.state, "session", None)
    if session is not None:
        session.renders.close()
        session.events.close()


def create_app() -> FastAPI:
    """Build the app. One process, one user, one session -- see ui/session.py."""
    app = FastAPI(title="maptoposter Studio", docs_url=None, redoc_url=None,
                  lifespan=_lifespan)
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

    @app.post("/api/preview")
    def preview() -> Response:
        """
        The current settings as a 96 DPI PNG. Newest wins.

        The request blocks on the render worker instead of handing back a job
        id: a preview is worth nothing to the client until the pixels exist.
        A superseded one is worth less than nothing -- returning it would paint
        an older poster over a newer one -- so it answers 409 and the panel
        waits for the render that replaced it.
        """
        session = get_session(app)
        job = session.renders.submit(session.preview_png, droppable=True)
        job.wait()
        if job.dropped:
            return JSONResponse({"kind": "superseded"}, status_code=409,
                                headers=NO_STORE)
        if job.error is not None:
            return JSONResponse({"kind": "render",
                                 **copy.formatted(copy.RENDER_FAIL,
                                                  detail=str(job.error))},
                                status_code=500, headers=NO_STORE)
        return Response(content=job.result, media_type="image/png",
                        headers=NO_STORE)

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
