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


def test_the_bundled_family_is_never_downloaded(session, monkeypatch):
    """CURATED_FONTS[0] is the repo's own Roboto; Google Fonts has no such family."""
    calls = []

    def fake_load_fonts(family=None):
        calls.append(family)
        return ROBOTO

    monkeypatch.setattr(session_module, "load_fonts", fake_load_fonts)
    session.apply_settings({**DEFAULT_SETTINGS,
                            "font_family": session_module.BUNDLED_FAMILY})
    assert session.load_session_fonts() == ROBOTO
    assert calls == [None]                     # the local path, not a family
    assert session.font_error() is None


def test_a_family_is_resolved_once_and_then_cached(session, monkeypatch):
    calls = []

    def fake_load_fonts(family=None):
        calls.append(family)
        return ROBOTO

    monkeypatch.setattr(session_module, "load_fonts", fake_load_fonts)
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": "Inter"})
    session.load_session_fonts()
    session.load_session_fonts()
    assert calls == ["Inter"]


def test_a_missing_family_falls_back_to_roboto_and_says_so(session, monkeypatch):
    monkeypatch.setattr(session_module, "load_fonts",
                        lambda family=None: None if family else ROBOTO)
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": "Nope Sans"})
    assert session.load_session_fonts() == ROBOTO
    assert "Nope Sans" in session.font_error()["body"]

    # Switching back to the bundled family clears the notice.
    session.apply_settings({**DEFAULT_SETTINGS, "font_family": None})
    session.load_session_fonts()
    assert session.font_error() is None


# -- the logo anchor (§3.5) ----------------------------------------------


def test_above_title_falls_back_when_the_title_is_not_at_the_bottom(session):
    session.logo = SimpleNamespace(path="logo.png")
    session.apply_settings({**DEFAULT_SETTINGS, "logo_position": "above-title",
                            "text_position": "bottom"})
    assert session.logo_spec().position == "above-title"
    session.apply_settings({**DEFAULT_SETTINGS, "logo_position": "above-title",
                            "text_position": "none"})
    assert session.logo_spec().position == session_module.FALLBACK_ANCHOR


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
