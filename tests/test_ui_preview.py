"""Render-queue semantics and the preview endpoint. No network, no real graphs."""

import io
import threading
from types import SimpleNamespace

import matplotlib.pyplot as plt
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from ui import copy
from ui import session as session_module
from ui.renderqueue import RenderQueue
from ui.server import create_app
from ui.session import StudioSession, get_session
from ui.settings import DEFAULT_SETTINGS

# TrustedHostMiddleware rejects TestClient's default "testserver" Host.
BASE_URL = "http://127.0.0.1"

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

ROBOTO = {"bold": "b.ttf", "regular": "r.ttf", "light": "l.ttf"}


@pytest.fixture
def queue():
    """A RenderQueue whose worker thread is always shut down."""
    render_queue = RenderQueue()
    try:
        yield render_queue
    finally:
        render_queue.close()


@pytest.fixture
def session():
    """A bare session, off the HTTP path, with its render worker shut down after."""
    studio = StudioSession()
    try:
        yield studio
    finally:
        studio.renders.close()


# -- the queue -----------------------------------------------------------


def test_queue_runs_jobs_and_captures_results(queue):
    job = queue.submit(lambda: 41 + 1)
    assert job.wait(5) is True
    assert job.result == 42 and job.error is None and job.dropped is False


def test_queue_captures_exceptions_instead_of_killing_the_worker(queue):
    def boom():
        raise ValueError("render blew up")

    job = queue.submit(boom)
    job.wait(5)
    assert isinstance(job.error, ValueError)
    follow_up = queue.submit(lambda: "still alive")
    follow_up.wait(5)
    assert follow_up.result == "still alive"


def test_a_superseded_droppable_job_never_runs(queue):
    gate = threading.Event()
    ran = []
    blocker = queue.submit(lambda: gate.wait(5))
    first = queue.submit(lambda: ran.append("first"), droppable=True)
    second = queue.submit(lambda: ran.append("second"), droppable=True)
    gate.set()
    blocker.wait(5)
    second.wait(5)
    assert first.dropped is True
    assert first.wait(1) is True          # a dropped job is settled, not hung
    assert ran == ["second"]


def test_exports_are_never_dropped(queue):
    gate = threading.Event()
    order = []
    blocker = queue.submit(lambda: gate.wait(5))
    a = queue.submit(lambda: order.append("a"))
    b = queue.submit(lambda: order.append("b"))
    gate.set()
    blocker.wait(5)
    b.wait(5)
    assert (a.dropped, b.dropped) == (False, False)
    assert order == ["a", "b"]


def test_a_preview_never_jumps_the_export_queue(queue):
    """Exports are FIFO and a droppable job waits its turn behind them."""
    gate = threading.Event()
    order = []
    blocker = queue.submit(lambda: gate.wait(5))
    queue.submit(lambda: order.append("export"))
    preview = queue.submit(lambda: order.append("preview"), droppable=True)
    gate.set()
    blocker.wait(5)
    preview.wait(5)
    assert order == ["export", "preview"]


def test_closing_settles_everything_pending(queue):
    gate = threading.Event()
    ran = []
    queue.submit(lambda: gate.wait(5))
    export = queue.submit(lambda: ran.append("export"))
    preview = queue.submit(lambda: ran.append("preview"), droppable=True)
    queue.close()
    gate.set()
    assert export.wait(5) is True and export.dropped is True
    assert preview.wait(5) is True and preview.dropped is True
    assert ran == []


def test_a_job_submitted_after_close_is_dropped_not_hung(queue):
    queue.close()
    job = queue.submit(lambda: "never")
    assert job.wait(1) is True
    assert job.dropped is True and job.result is None


# -- the session's render path -------------------------------------------


def test_render_options_carry_the_raw_user_distance(session):
    """
    render_poster_figure compensates for aspect itself (§9.1).

    fetch_radius is the fetcher's number; handing it to the renderer would
    compensate twice and crop the poster to a fraction of what was asked for.
    """
    session.apply_settings({**DEFAULT_SETTINGS, "distance": 9000, "preset": "a4"})
    assert session.render_options(preview=True).dist == 9000
    assert session.render_options(preview=False).dist == 9000


def test_the_fade_settings_reach_the_render_options(session):
    """
    §2.4's three fade fields cross the settings -> RenderOptions seam.

    Nothing else in the suite watches this crossing: the render tests build
    RenderOptions directly and the settings tests stop at the echo, so dropping
    the three lines in render_options leaves every one of them green while all
    three Studio controls go silently inert -- the panel posts, the echo agrees,
    and the poster never changes.
    """
    session.apply_settings({**DEFAULT_SETTINGS, "fade_enabled": False,
                            "fade_height": 2.0, "fade_opacity": 0.3})
    for preview in (True, False):
        options = session.render_options(preview=preview)
        assert (options.fade_enabled, options.fade_height,
                options.fade_opacity) == (False, 2.0, 0.3)


def test_only_the_preview_takes_the_exact_pixel_path(session):
    """Task 16's drag maths needs preview pixels to map 1:1 onto figure fractions."""
    session.apply_settings({**DEFAULT_SETTINGS, "preset": None,
                            "width_in": 4, "height_in": 6})
    assert session.render_options(preview=True).size.exact_pixels is True
    assert session.render_options(preview=False).size.exact_pixels is False


def test_render_data_is_the_placeholder_frame_until_a_city_loads(session, tiny_graph):
    placeholder = session.render_data()
    assert placeholder.graph is None and placeholder.point == (0.0, 0.0)
    session.data = session_module.FetchedData(
        graph=tiny_graph, water=None, parks=None, point=(45.4372, 12.3346))
    assert session.render_data() is session.data


def test_rendering_off_the_worker_thread_is_refused(session):
    """
    The invariant the whole design rests on, checked rather than assumed.

    _figure closes by diffing pyplot's global figure registry, which only
    identifies *its own* figure while one thread makes them. This is also why
    every test below reaches preview_png through the queue.
    """
    with pytest.raises(AssertionError, match="render worker"):
        session.preview_png()


def _rendered(session, timeout=10):
    """Run preview_png where it belongs -- on the render worker -- and settle."""
    job = session.renders.submit(session.preview_png)
    assert job.wait(timeout) is True
    return job


def test_preview_publishes_the_render_and_save_stages(session):
    assert _rendered(session).error is None
    events = [name for name, _ in session.events.history()]
    assert "render_start" in events and "save_start" in events


def test_a_failed_save_still_closes_the_figure(session, monkeypatch):
    """pyplot's registry is global: a leaked figure lives until the process ends."""
    def boom(*args, **kwargs):
        raise RuntimeError("savefig exploded")

    monkeypatch.setattr(session_module, "save_figure", boom)
    before = plt.get_fignums()
    job = _rendered(session)
    assert isinstance(job.error, RuntimeError)
    assert plt.get_fignums() == before


def test_a_render_that_raises_part_way_leaks_no_figure(session, monkeypatch):
    real = session_module.render_poster_figure

    def half_render(data, options, progress=None):
        real(data, options, progress=progress)
        raise RuntimeError("blew up after the figure existed")

    monkeypatch.setattr(session_module, "render_poster_figure", half_render)
    before = plt.get_fignums()
    job = _rendered(session)
    assert isinstance(job.error, RuntimeError)
    assert plt.get_fignums() == before


# -- fonts (§4.6) --------------------------------------------------------


def _no_downloads(monkeypatch, answer=None):
    """
    Every font test is offline. The session downloads directly (load_fonts
    hides the failure), so this is the call that must never reach the network
    -- and the list it returns is what proves it was or was not made.
    """
    calls = []

    def fake_download(family, weights=None):
        calls.append(family)
        return answer

    monkeypatch.setattr(session_module, "download_google_font", fake_download)
    monkeypatch.setattr(session_module, "load_fonts", lambda family=None: ROBOTO)
    return calls


def test_the_bundled_family_is_never_downloaded(session, monkeypatch):
    """CURATED_FONTS[0] is the repo's own Roboto; Google Fonts has no such family."""
    downloads = _no_downloads(monkeypatch, ROBOTO)
    session.apply_settings({**DEFAULT_SETTINGS,
                            "font_family": session_module.BUNDLED_FAMILY})
    assert session.load_session_fonts() == ROBOTO
    assert downloads == []                     # the local path, not a family
    assert session.font_error() is None


def test_roboto_by_name_is_the_bundled_family_too(session, monkeypatch):
    """load_fonts has always read "Roboto" as the local files; so does this."""
    downloads = _no_downloads(monkeypatch, ROBOTO)
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": "Roboto"})
    assert session.load_session_fonts() == ROBOTO
    assert downloads == []


def test_a_family_is_resolved_once_and_then_cached(session, monkeypatch):
    downloads = _no_downloads(monkeypatch, ROBOTO)
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": "Inter"})
    session.load_session_fonts()
    session.load_session_fonts()
    assert downloads == ["Inter"]


def test_a_missing_family_falls_back_to_roboto_and_says_so(session, monkeypatch):
    _no_downloads(monkeypatch)
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": "Nope Sans"})
    assert session.load_session_fonts() == ROBOTO
    assert "Nope Sans" in session.font_error()["body"]

    # Switching back to the bundled family clears the notice.
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": None})
    session.load_session_fonts()
    assert session.font_error() is None


def test_settings_stays_answerable_while_a_font_is_downloading():
    """
    §3.4: every non-map-data change is local and instant.

    load_session_fonts holds _font_lock across download_google_font -- three
    weights at a 10 s timeout each, plus the CSS request -- and it runs on the
    render worker. settings_response reads font_error() on every POST, so a
    font_error() that took that lock would freeze the whole panel for the
    length of a download. Choreographed rather than timed: the lock is provably
    held before the POST is made.
    """
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        studio = get_session(app)
        holding = threading.Event()
        release = threading.Event()
        answered: list[int] = []

        def downloading():
            with studio._font_lock:
                holding.set()
                release.wait(10)

        def posting():
            answered.append(
                client.post("/api/settings", json=DEFAULT_SETTINGS).status_code)

        worker = threading.Thread(target=downloading)
        worker.start()
        try:
            assert holding.wait(5), "the download never took the lock"
            caller = threading.Thread(target=posting)
            caller.start()
            caller.join(timeout=5)
            # Read before the lock is released: after it, a blocked POST would
            # complete and the assertion would pass for the wrong reason.
            blocked = caller.is_alive()
        finally:
            release.set()
            worker.join(10)
        caller.join(10)

    assert not blocked, "a settings POST waited on the font lock"
    assert answered == [200]


def test_a_font_failure_names_the_family_it_was_about(session, monkeypatch):
    """
    §4.6: the panel may not revert its select on a verdict about a family the
    user has already moved on from -- the download takes up to ten seconds, and
    the settings echo that carries this is read against whatever is selected
    when it arrives.
    """
    _no_downloads(monkeypatch)
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": "Nope Sans"})
    session.load_session_fonts()
    assert session.font_error()["family"] == "Nope Sans"


def test_a_font_failure_is_announced_on_the_bus(session, monkeypatch):
    """
    The failure happens on the render worker, long after the POST that asked
    for the family was answered. Without an event the panel would go on saying
    "Downloading…" for ever, over a poster drawn in Roboto.
    """
    _no_downloads(monkeypatch)
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": "Nope Sans"})
    session.load_session_fonts()
    published = [payload for event, payload in session.events.history()
                 if event == "font_error"]
    assert len(published) == 1
    assert published[0]["family"] == "Nope Sans"
    assert "Nope Sans" in published[0]["body"]

    # A family that resolves says nothing at all: §4.6's cached and
    # partial-weight cases are both "show nothing".
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": None})
    session.load_session_fonts()
    assert [event for event, _ in session.events.history()] == ["font_error"]


# -- the logo anchor (§3.5) ----------------------------------------------


def test_above_title_falls_back_when_the_title_is_not_at_the_bottom(session):
    # The whole LogoUpload shape, not just the path: the settings echo describes
    # the installed logo (§2.5's reload path) and reads every field of it.
    session.logo = SimpleNamespace(path="logo.png", filename="logo.png", width=10,
                                   height=10, fmt="PNG", notices=[])
    session.apply_settings({**DEFAULT_SETTINGS, "logo_position": "above-title",
                            "text_position": "bottom"})
    assert session.logo_spec().position == "above-title"
    session.apply_settings({**DEFAULT_SETTINGS, "logo_position": "above-title",
                            "text_position": "none"})
    assert session.logo_spec().position == session_module.FALLBACK_ANCHOR


def test_the_anchor_notice_names_the_place_the_logo_actually_went():
    """
    §3.5 and §5 both say "bottom centre" and layout.LOGO_POSITIONS has no such
    anchor, so the notice was describing a place the logo never goes. The
    sentence exists to say where to look for it; pinning it here keeps the copy
    and FALLBACK_ANCHOR from drifting apart again when Task 16 renders it.
    """
    assert session_module.FALLBACK_ANCHOR == "bottom-left"
    assert copy.LOGO_ANCHOR_MOVED["body"].startswith("Moved to bottom left — ")


def test_no_logo_means_no_spec(session):
    assert session.logo_spec() is None
    assert session.render_options(preview=True).logo is None


# -- the endpoint --------------------------------------------------------


def test_a_message_missing_a_field_renders_blank_rather_than_raising():
    """A KeyError inside the 500 builder would be a 500 raised by the 500."""
    assert copy.formatted(copy.RENDER_FAIL) == {
        "title": "Couldn't draw the poster.", "body": ""}


def test_preview_renders_the_placeholder_before_any_city_is_loaded():
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json={**DEFAULT_SETTINGS, "preset": "a4"})
        response = client.post("/api/preview")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["cache-control"] == "no-store"
    assert response.content[:8] == PNG_MAGIC
    # A4 is 2480x3508 px at 300 DPI, so 8.2667 x 11.6933 in, so 793.6 x 1122.56
    # px at PREVIEW_DPI. matplotlib truncates -- Task 16 must scale by the size
    # the image actually came back with and never recompute it from settings.
    assert Image.open(io.BytesIO(response.content)).size == (793, 1122)


def test_preview_uses_preview_dpi_and_exact_pixels():
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json={**DEFAULT_SETTINGS, "preset": None,
                                           "width_in": 4, "height_in": 6})
        response = client.post("/api/preview")
    image = Image.open(io.BytesIO(response.content))
    # exact pixels: no tight bbox, so 4x6 in at PREVIEW_DPI lands exactly.
    assert image.size == (4 * 96, 6 * 96)


def test_preview_renders_the_loaded_graph(tiny_graph, stub_osm):
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json={**DEFAULT_SETTINGS, "city": "Venice",
                                           "country": "Italy", "distance": 2000,
                                           "preset": "a4"})
        session = get_session(app)
        session.data = session_module.FetchedData(
            graph=tiny_graph, water=None, parks=None,
            point=(45.4372, 12.3346), graph_proj=tiny_graph)
        session.mark_loaded(label="Venice, Italy", edge_count=2)
        response = client.post("/api/preview")
    assert response.status_code == 200
    assert stub_osm["plot_graph"]["edge_linewidth"]


def test_a_superseded_preview_request_answers_409(monkeypatch):
    app = create_app()
    session = get_session(app)
    gate = threading.Event()
    session.renders.submit(lambda: gate.wait(5))

    # Both previews must be queued before the blocker releases, or the worker
    # picks up the first one and there is nothing to supersede. A sleep here is
    # a race; the semaphore is the handshake.
    submitted = threading.Semaphore(0)
    original = session.renders.submit

    def spy(fn, *, droppable=False):
        job = original(fn, droppable=droppable)
        submitted.release()
        return job

    monkeypatch.setattr(session.renders, "submit", spy)

    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=DEFAULT_SETTINGS)
        blocked = []

        def supersede_me():
            response = client.post("/api/preview")
            blocked.append((response.status_code,
                            response.headers.get("cache-control")))

        thread = threading.Thread(target=supersede_me)
        thread.start()
        assert submitted.acquire(timeout=10)
        second = threading.Thread(target=lambda: client.post("/api/preview"))
        second.start()
        assert submitted.acquire(timeout=10)
        gate.set()
        thread.join(10)
        second.join(10)
    assert blocked == [(409, "no-store")]


def test_a_render_failure_answers_500_with_the_reason(monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("no such font file")

    monkeypatch.setattr(session_module, "render_poster_figure", boom)
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=DEFAULT_SETTINGS)
        response = client.post("/api/preview")
    assert response.status_code == 500
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["kind"] == "render"
    assert "no such font file" in response.json()["body"]


def test_shutdown_stops_the_render_worker():
    """The worker is a daemon thread; without this it outlives every test app."""
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/preview")
    job = get_session(app).renders.submit(lambda: "should not run")
    assert job.wait(5) is True
    assert job.dropped is True and job.result is None
