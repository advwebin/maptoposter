"""FastAPI application for maptoposter Studio. Binds localhost only."""

import os
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import AsyncIterator

from fastapi import Body, FastAPI, File, Form, Request, Response, UploadFile
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers

from ui import copy
from ui.catalog import bootstrap_payload, cache_size_bytes
from ui.export import (
    ExportError,
    clear_caches,
    reveal_in_file_manager,
    reveal_posters_dir,
    safe_detail,
    safe_poster_path,
)
from ui.logo import MAX_LOGO_BYTES, oversize_error, validate_logo
from ui.session import get_session
from ui.settings import settings_response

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

# Requests that change something, and the Sec-Fetch-Site values that may make
# them. "same-origin" is the Studio page itself; "none" is the user typing the
# URL or opening a bookmark.
WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
OWN_ORIGINS = frozenset({"same-origin", "none"})


class WriteGuard:
    """
    Refuse writes a browser made on some other site's behalf.

    Pinning the Host header keeps other machines out; it does nothing about a
    page on the public web posting to 127.0.0.1 through the user's own browser.
    A multipart form post is CORS-safelisted, so there is no preflight to fail
    and no consent to ask for: any open tab can upload a logo, retarget the
    poster, or start an Overpass fetch on this server, and never see a byte of
    the reply. Fetch metadata is the only thing that distinguishes those
    requests, and every browser that can send a CORS-safelisted cross-site
    request also sends it.

    Reads are deliberately left alone. The same-origin policy already stops the
    attacker's page reading the answer, and blocking them would break curl and
    every other client that sends no fetch metadata at all -- which is also why
    an absent header is allowed rather than refused.

    Plain ASGI rather than BaseHTTPMiddleware: /api/events is a response that
    never ends, and it should not be wrapped in an extra task per request for a
    header check that costs a dict lookup.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and scope["method"] in WRITE_METHODS:
            site = Headers(scope=scope).get("sec-fetch-site")
            if site is not None and site not in OWN_ORIGINS:
                refusal = JSONResponse({"kind": "cross_origin",
                                        **copy.formatted(copy.CROSS_ORIGIN)},
                                       status_code=403, headers=NO_STORE)
                await refusal(scope, receive, send)
                return
        await self.app(scope, receive, send)


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    """
    Nothing to start; three things to stop.

    The render worker and the SSE bus both outlive any single request, so
    without this a test app -- or a reloaded dev server -- leaves a thread
    behind per instance. The uploaded logo outlives the process itself: a temp
    file nobody deletes is one megabyte of somebody's desktop wallpaper left in
    /tmp per run. `getattr` rather than `get_session`: shutting down must not be
    the thing that creates a session, and spawning a render thread purely to
    close it is exactly that.
    """
    yield
    session = getattr(app.state, "session", None)
    if session is not None:
        session.renders.close()
        session.events.close()
        session.set_logo(None)


def create_app() -> FastAPI:
    """Build the app. One process, one user, one session -- see ui/session.py."""
    app = FastAPI(title="maptoposter Studio", docs_url=None, redoc_url=None,
                  lifespan=_lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.add_middleware(WriteGuard)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/bootstrap")
    def bootstrap() -> Response:
        # Reloading the page must not cost the session: the panel posts the
        # store it seeds from `defaults` straight back (§9.2). That makes this
        # a live snapshot of session state, not a static catalogue, so it is
        # no-store like every other endpoint that answers with the session.
        session = get_session(app)
        with session.lock:
            current = session.settings.as_dict()
        return JSONResponse(bootstrap_payload(current), headers=NO_STORE)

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
                                                  detail=safe_detail(str(job.error)))},
                                status_code=500, headers=NO_STORE)
        return Response(content=job.result, media_type="image/png",
                        headers=NO_STORE)

    @app.post("/api/export")
    def export() -> Response:
        """
        Write the poster at full resolution, and block until it exists.

        Non-droppable, so a preview arriving mid-export can never cancel the
        file the user asked for -- and unbounded, because a 24x36 in poster at
        300 DPI legitimately takes minutes and a timeout here would report a
        failure for an export that is still going to land.

        Every way this ends is answered on this response. An export is the one
        job nothing supersedes, so a failure that only went to the event bus
        would be a click that produced no file and said nothing.

        One at a time: a second click while the first is still rendering is a
        second file the user did not ask for, so it answers 409 -- a state, not
        an error, exactly like /api/load.
        """
        session = get_session(app)
        with session.export_slot() as claimed:
            if not claimed:
                return JSONResponse({"kind": "busy"}, status_code=409,
                                    headers=NO_STORE)
            job = session.renders.submit(session.export_poster, droppable=False)
            job.wait()
        if job.dropped:
            # Only reachable once the queue is closed, i.e. during shutdown.
            return JSONResponse({"kind": "cancelled",
                                 **copy.formatted(copy.EXPORT_CANCELLED)},
                                status_code=503, headers=NO_STORE)
        if isinstance(job.error, ExportError):
            return JSONResponse(job.error.payload, status_code=500, headers=NO_STORE)
        if job.error is not None:
            return JSONResponse({"kind": "render",
                                 **copy.formatted(copy.RENDER_FAIL,
                                                  detail=safe_detail(str(job.error)))},
                                status_code=500, headers=NO_STORE)
        return JSONResponse(job.result, headers=NO_STORE)

    @app.get("/api/download/{name:path}")
    def download(name: str) -> Response:
        """Hand the file to the browser. `:path` so an escape attempt is ours to
        refuse rather than a route that quietly does not match."""
        path = safe_poster_path(name)
        if path is None:
            return JSONResponse({"kind": "not_found"}, status_code=404,
                                headers=NO_STORE)
        return FileResponse(path, filename=path.name, headers=NO_STORE,
                            media_type="application/octet-stream")

    @app.post("/api/reveal")
    def reveal(payload: dict = Body(default={})) -> Response:
        """
        Show the file in Finder/Explorer -- the other half of §3.7.

        With no name at all, the output folder itself: §2.7 says Open always
        works, and before the first export there is no file to point at.

        Exactly those two cases and nothing between them. A name that is there
        is still confined to the folder and to the shape this server's own
        exports have, so `""` and `7` stay refusals rather than becoming a
        second, sloppier way of asking for the directory.
        """
        if "name" not in payload:
            reveal_posters_dir()
            return JSONResponse({"ok": True}, headers=NO_STORE)
        name = payload.get("name")
        path = safe_poster_path(name if isinstance(name, str) else "")
        if path is None:
            return JSONResponse({"kind": "not_found"}, status_code=404,
                                headers=NO_STORE)
        reveal_in_file_manager(path)
        return JSONResponse({"ok": True}, headers=NO_STORE)

    @app.post("/api/cache/clear")
    def cache_clear() -> Response:
        """
        Empty both caches and answer with what is left, so the panel never has
        to guess at the number it shows next to the button (§2.7).

        The session forgets its loaded map in the same breath: the download it
        came from is what was just deleted, and a session that goes on claiming
        the city is already loaded leaves Load disabled with no way to fetch it
        again (see StudioSession.forget_loaded). The settings echo rides along
        for the same reason every other verdict does -- the client renders the
        server's answer rather than working out for itself what a clear did.

        Refused while an export is running, with the same 409 /api/export
        answers a second click with. forget_loaded blanks session.data and
        export_poster reads that data lazily on the render worker -- queue wait
        plus a render_options that may spend seconds downloading a font -- so a
        clear landing inside that window leaves the export writing a real
        filename over a placeholder poster with no map on it, and answering 200
        while it does.

        The whole clear is done under the session lock, not only the check:
        export_slot claims itself under that same lock, so this is what stops an
        export starting between the check and the forget. It is held across the
        unlinks too, which delays a settings POST by the length of a delete
        sweep -- the cost of the one click that has to be atomic against an
        export, and the alternative is the same torn window a lock-free check
        leaves open.
        """
        session = get_session(app)
        with session.lock:
            if session.is_exporting():
                return JSONResponse({"kind": "busy",
                                     **copy.formatted(copy.CACHE_BUSY)},
                                    status_code=409, headers=NO_STORE)
            result = clear_caches()
            session.forget_loaded()
            echo = settings_response(session)
        return JSONResponse({**result, "cache_bytes": cache_size_bytes(),
                             "server": echo}, headers=NO_STORE)

    @app.post("/api/logo")
    def upload_logo(request: Request, file: UploadFile = File(...),
                    force: str = Form(default="")) -> JSONResponse:
        """
        Take a logo file, or say exactly why not (§4.5).

        400 rather than 422: every verdict here is about the file's contents,
        and the panel renders `title`/`body` the same way it renders every
        other field error. `force=true` is the "Use it anyway" button on the
        very-large-image warning, sent as a form field because it rides along
        with the same multipart body as the retry of the file itself.
        """
        # The cap, answered off the declared length before the bytes are pulled
        # into memory: without this a 200 MB upload is 200 MB of Python bytes,
        # copied again by the probe, before anything says it was too big.
        # Cheap refusal, not the check -- Content-Length can lie in either
        # direction, so validate_logo still measures the blob it was handed.
        # `force` is honoured here too: this is the one verdict "Use it anyway"
        # exists for, and a guard that ignored it would make that button a dead
        # end for exactly the files it is offered on. Content-Length also counts
        # the multipart envelope, so a file within a few hundred bytes of the cap
        # is refused a hair early -- the same recoverable verdict it would get
        # for being a hair larger.
        declared = request.headers.get("content-length", "")
        if force != "true" and declared.isdigit() and int(declared) > MAX_LOGO_BYTES:
            return JSONResponse(oversize_error(), status_code=400)
        session = get_session(app)
        try:
            upload, error = validate_logo(file.filename or "logo", file.file.read(),
                                          force=(force == "true"))
        except Exception as exc:
            # The temp file could not be written -- a full disk, a read-only
            # temp dir. Not a verdict on the user's file, but the panel has one
            # way to show a failure and it is this envelope, not a text/plain
            # 500 from the framework.
            return JSONResponse({"field": "logo", "kind": "store",
                                 "recoverable": False,
                                 **copy.formatted(copy.LOGO_STORE_FAIL,
                                                  detail=str(exc))},
                                status_code=500)
        if error is not None:
            return JSONResponse(error, status_code=400)
        # Installed and described as one step, or a second upload landing
        # between the two answers this request with the other file's name.
        with session.lock:
            session.set_logo(upload)
            return JSONResponse({"logo": session.logo_summary(),
                                 "notices": upload.notices})

    @app.get("/api/logo")
    def current_logo() -> Response:
        """
        The stored logo's own bytes, for a panel that did not upload it.

        §2.5's chip shows a thumbnail of the file the user picked, from an
        object URL the browser made out of the File itself. A reloaded page has
        the logo -- the session outlives the tab -- and no File to make one
        from, so the bytes have to be fetchable. no-store because this one URL
        stands for whatever logo is installed now: a cached copy of it would
        show the previous logo beside the new one's name.
        """
        found = get_session(app).logo_file()
        if found is None:
            return JSONResponse({"kind": "not_found"}, status_code=404,
                                headers=NO_STORE)
        path, media_type = found
        return FileResponse(path, media_type=media_type, headers=NO_STORE)

    @app.delete("/api/logo")
    def remove_logo() -> JSONResponse:
        session = get_session(app)
        session.set_logo(None)
        return JSONResponse({"logo": None})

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
