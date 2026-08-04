"""Load-job and SSE tests. Every OSM seam is monkeypatched -- no network."""

import json
import queue
import threading

import pytest
from fastapi.testclient import TestClient

from progress import emit
from ui import copy
from ui import session as session_module
from ui.events import EventBus, format_sse
from ui.server import create_app
from ui.session import StudioSession, get_session
from ui.settings import DEFAULT_SETTINGS

# TrustedHostMiddleware rejects TestClient's default "testserver" Host.
BASE_URL = "http://127.0.0.1"

VENICE = {**DEFAULT_SETTINGS, "city": "Venice", "country": "Italy", "distance": 2000}
VENICE_POINT = (45.4372, 12.3346)


# The stand-ins below emit exactly what osm_fetch emits (progress.py's normative
# list), because the stage sequence the UI draws is assembled from both sides:
# geocode_start/geocode_done and fetch_start/fetch_layer_done come from the
# fetcher, and only `done` and `error` come from the session. A fake that stays
# silent would let the session grow duplicate stage events unnoticed.
def _fake_get_coordinates(city, country, progress=None):
    emit(progress, "geocode_start")
    emit(progress, "geocode_done", cached=False, lat=VENICE_POINT[0],
         lon=VENICE_POINT[1])
    return VENICE_POINT


def _fake_fetch_all(graph, water="WATER", parks="PARKS", gate=None, seen=None,
                    entered=None):
    """A fetch_all stand-in: the real event shapes, optionally parked on a gate."""
    def fetch_all(point, dist, network_type="all", progress=None):
        emit(progress, "fetch_start")
        if seen is not None:
            seen.update(point=point, dist=dist, network_type=network_type)
        if entered is not None:
            entered.set()           # the job has read its settings and is fetching
        if gate is not None:
            gate.wait(5)
        for layer, value in (("streets", graph), ("water", water), ("parks", parks)):
            emit(progress, "fetch_layer_done", layer=layer, cached=False,
                 ok=value is not None, error=None if value is not None else "generic")
        return graph, water, parks
    return fetch_all


@pytest.fixture
def app_with_fake_osm(monkeypatch, tiny_graph):
    monkeypatch.setattr(session_module, "get_coordinates", _fake_get_coordinates)
    monkeypatch.setattr(session_module, "fetch_all", _fake_fetch_all(tiny_graph))
    monkeypatch.setattr(session_module.ox, "project_graph", lambda g: g)
    return create_app()


def test_format_sse_wire_shape():
    frame = format_sse("render_start", {"edge_count": 84213})
    assert frame == 'event: render_start\ndata: {"edge_count": 84213}\n\n'


def test_a_payload_the_json_encoder_does_not_know_never_breaks_the_wire():
    """One unserialisable payload would otherwise poison the replay buffer."""
    frame = format_sse("done", {"point": (1.5, 2.5), "graph": object()})
    assert frame.startswith("event: done\ndata: {")
    assert frame.endswith("\n\n") and "\n" not in frame[17:-2]


def test_event_bus_replays_history_to_a_late_subscriber():
    bus = EventBus()
    bus.publish("fetch_start", {})
    bus.publish("done", {"kind": "load"})
    bus.close()
    frames = "".join(bus.stream())
    assert frames.count("event: ") == 2
    assert "event: done" in frames


def test_event_bus_fans_out_to_every_subscriber():
    bus = EventBus()
    seen = []
    bus.publish("fetch_start", {})
    bus.close()
    for _ in range(2):
        seen.append(len(list(bus.stream())))
    assert seen == [1, 1]


def _pump(frames):
    """
    Consume an SSE stream on a worker thread, into a queue.

    Everything about a live stream is a blocking read, so a stream that never
    wakes must fail a test with a timeout rather than hang the suite.
    """
    out: queue.Queue = queue.Queue()
    threading.Thread(target=lambda: [out.put(frame) for frame in frames],
                     daemon=True).start()
    return out


def _next_event(out, timeout=2.0):
    """The next real event frame, skipping keepalives."""
    for _ in range(200):
        frame = out.get(timeout=timeout)
        if frame.startswith("event: "):
            return frame
    raise AssertionError("only keepalives arrived")


def test_an_idle_stream_wakes_up_and_then_delivers_live_events():
    """
    A stream blocked forever in get() cannot be collected: Starlette iterates it
    on a threadpool worker and never interrupts the thread, so a closed tab
    would pin one of the threads every sync endpoint shares.
    """
    bus = EventBus()
    frames = _pump(bus.stream(heartbeat=0.01))
    assert frames.get(timeout=2) == ": keep-alive\n\n"   # subscribed, and awake
    bus.publish("done", {"kind": "load"})                # ... from another thread
    assert _next_event(frames) == format_sse("done", {"kind": "load"})
    bus.close()


def test_closing_the_bus_releases_a_stream_that_is_waiting():
    bus = EventBus()
    received: queue.Queue = queue.Queue()
    finished = threading.Event()

    def consume():
        for frame in bus.stream(heartbeat=5):
            received.put(frame)
        finished.set()

    threading.Thread(target=consume, daemon=True).start()
    bus.publish("fetch_start", {})
    assert received.get(timeout=5)                  # subscribed, and now blocked
    bus.close()
    assert finished.wait(2), "close must end every open stream"


def test_load_emits_the_full_stage_sequence(app_with_fake_osm):
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        assert client.post("/api/load").status_code == 202
        session = get_session(app)
        session.wait_for_load(timeout=5)
        names = [name for name, _ in session.events.history()]
    assert names[:3] == ["geocode_start", "geocode_done", "fetch_start"]
    assert names.count("fetch_layer_done") == 3      # one per layer, as completed
    assert names[-1] == "done"


def test_load_stores_a_projected_graph_for_fast_theme_switches(app_with_fake_osm):
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        session = get_session(app)
        session.wait_for_load(timeout=5)
    assert session.data is not None
    assert session.data.graph_proj is not None
    assert session.needs_fetch() is False


def test_load_fetches_at_the_overfetch_radius(monkeypatch, app_with_fake_osm,
                                              tiny_graph):
    seen: dict = {}
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, seen=seen))
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        get_session(app).wait_for_load(timeout=5)
    assert seen["dist"] == 889          # 2000 * (16/9) / 4, rounded


def test_manual_coordinates_skip_the_geocoder(monkeypatch, app_with_fake_osm,
                                              tiny_graph):
    def never(city, country, progress=None):
        raise AssertionError("the geocoder must not be consulted for coordinates")

    seen: dict = {}
    monkeypatch.setattr(session_module, "get_coordinates", never)
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, seen=seen))
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json={**VENICE, "latitude": "45.4372",
                                           "longitude": "12.3346"})
        client.post("/api/load")
        session = get_session(app)
        session.wait_for_load(timeout=5)
        history = session.events.history()
    assert seen["point"] == (45.4372, 12.3346)
    assert [name for name, _ in history][:2] == ["geocode_start", "geocode_done"]
    assert history[1][1]["cached"] is True
    assert history[-1][0] == "done"


def test_a_second_load_while_one_runs_is_refused(monkeypatch, app_with_fake_osm,
                                                 tiny_graph):
    gate = threading.Event()
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, None, None, gate=gate))
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        assert client.post("/api/load").status_code == 202
        second = client.post("/api/load")
        assert second.status_code == 409
        assert second.json()["kind"] == "busy"
        gate.set()
        get_session(app).wait_for_load(timeout=5)


# Racing two threads through _start and hoping to catch a double claim is not a
# test: the window between the check and the claim is a couple of bytecodes wide
# and never lands. Assert the guarantee instead -- hold the lock, and no other
# thread can take the slot. (retry_feature_layers with nothing loaded is the one
# job that reaches no seam at all, so this stays offline by construction.)
LOCK_HELD_GRACE_S = 0.25


def test_claiming_the_one_job_slot_happens_under_the_session_lock():
    session = StudioSession()
    claimed: queue.Queue = queue.Queue()
    thread = threading.Thread(
        target=lambda: claimed.put(session.retry_feature_layers()), daemon=True)
    with session.lock:
        thread.start()
        with pytest.raises(queue.Empty):
            claimed.get(timeout=LOCK_HELD_GRACE_S)
        assert session.is_loading() is False, "the slot was claimed without the lock"
    assert claimed.get(timeout=5) is True
    assert session.wait_for_load(timeout=5)


def test_a_layer_retry_while_a_load_runs_is_refused(monkeypatch, app_with_fake_osm,
                                                    tiny_graph):
    gate = threading.Event()
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, None, None, gate=gate))
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        refused = client.post("/api/load/layers")
        assert (refused.status_code, refused.json()["kind"]) == (409, "busy")
        gate.set()
        get_session(app).wait_for_load(timeout=5)


def test_the_settings_response_reports_a_job_in_flight(monkeypatch, app_with_fake_osm,
                                                       tiny_graph):
    gate = threading.Event()
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, gate=gate))
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        assert client.post("/api/settings", json=VENICE).json()["loading"] is True
        gate.set()
        get_session(app).wait_for_load(timeout=5)
        assert client.post("/api/settings", json=VENICE).json()["loading"] is False


# The whole point of the over-fetch and the background job is that the panel keeps
# answering while Overpass takes its twenty seconds. Holding session.lock across
# the fetch would block every settings POST for the duration.
def test_the_session_lock_is_free_while_the_fetch_runs(monkeypatch, app_with_fake_osm,
                                                       tiny_graph):
    gate, entered = threading.Event(), threading.Event()
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, gate=gate, entered=entered))
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        assert entered.wait(5), "the job never reached the fetch"
        answered = threading.Event()

        def worker():
            client.post("/api/settings", json={**VENICE, "text_position": "top"})
            answered.set()

        threading.Thread(target=worker, daemon=True).start()
        assert answered.wait(2), "a settings POST waited on the Overpass fetch"
        gate.set()
        get_session(app).wait_for_load(timeout=5)


def test_a_city_typed_mid_fetch_does_not_mark_the_old_download_fresh(
        monkeypatch, app_with_fake_osm, tiny_graph):
    """The job records the settings it ran with, not whatever the panel holds now."""
    gate, entered = threading.Event(), threading.Event()
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, gate=gate, entered=entered))
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        assert entered.wait(5), "the job never reached the fetch"
        client.post("/api/settings", json={**VENICE, "city": "Bruges",
                                           "country": "Belgium"})
        gate.set()
        session = get_session(app)
        session.wait_for_load(timeout=5)
    assert session.loaded.label == "Venice, Italy"
    assert session.needs_fetch() is True


def test_geocode_failure_attaches_to_the_country_field(monkeypatch, app_with_fake_osm):
    def boom(city, country, progress=None):
        raise ValueError("Could not find coordinates for Bruges, Belgum: nope")

    monkeypatch.setattr(session_module, "get_coordinates", boom)
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json={**VENICE, "city": "Bruges",
                                           "country": "Belgum"})
        client.post("/api/load")
        get_session(app).wait_for_load(timeout=5)
        name, payload = get_session(app).events.history()[-1]
    assert name == "error"
    assert payload["kind"] == "geocode"
    assert payload["field"] == "country"
    assert payload["title"] == 'Couldn\'t find "Bruges, Belgum".'


def test_a_geocode_failure_that_is_really_the_network_says_so(monkeypatch,
                                                              app_with_fake_osm):
    """
    osm_fetch wraps every geocoder failure in one ValueError, including "the
    wifi is off" -- and telling someone to check their spelling is the wording
    that sends them looking in the wrong place.
    """
    def boom(city, country, progress=None):
        raise ValueError("Could not find coordinates for Venice, Italy: "
                         "Max retries exceeded (Caused by NewConnectionError("
                         "'Failed to establish a new connection: [Errno 8]'))")

    monkeypatch.setattr(session_module, "get_coordinates", boom)
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        get_session(app).wait_for_load(timeout=5)
        name, payload = get_session(app).events.history()[-1]
    assert (name, payload["kind"]) == ("error", "offline")
    assert payload["title"] == "No internet connection."
    assert "field" not in payload


@pytest.mark.parametrize("classification,title", [
    ("offline", "No internet connection."),
    ("throttled", "OpenStreetMap is throttling this connection."),
    ("generic", "Couldn't download the map data."),
])
def test_street_failure_uses_the_classified_message(monkeypatch, app_with_fake_osm,
                                                    classification, title):
    def failing_fetch(point, dist, network_type="all", progress=None):
        progress("fetch_layer_done", {"layer": "streets", "cached": False,
                                      "ok": False, "error": classification})
        return None, None, None

    monkeypatch.setattr(session_module, "fetch_all", failing_fetch)
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        get_session(app).wait_for_load(timeout=5)
        name, payload = get_session(app).events.history()[-1]
    assert (name, payload["kind"], payload["title"]) == ("error", classification, title)


# Three layers fail with three different causes and the user gets one sentence.
# "Your connection is down" explains a throttle; "wait a minute" does not explain
# a dead connection -- so the worst cause wins.
@pytest.mark.parametrize("layer_errors,expected", [
    (("generic", "offline", "throttled"), "offline"),
    (("generic", "generic", "throttled"), "throttled"),
    (("generic", None, None), "generic"),
    ((None, None, None), "generic"),
])
def test_the_worst_layer_failure_wins_the_wording(monkeypatch, app_with_fake_osm,
                                                  layer_errors, expected):
    def failing_fetch(point, dist, network_type="all", progress=None):
        for layer, error in zip(("streets", "water", "parks"), layer_errors):
            progress("fetch_layer_done", {"layer": layer, "cached": False,
                                          "ok": error is None, "error": error})
        return None, None, None

    monkeypatch.setattr(session_module, "fetch_all", failing_fetch)
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        get_session(app).wait_for_load(timeout=5)
        name, payload = get_session(app).events.history()[-1]
    assert (name, payload["kind"]) == ("error", expected)


@pytest.mark.parametrize("exception,kind", [
    (RuntimeError("something nobody predicted"), "generic"),
    (ConnectionError("the socket went away"), "offline"),
])
def test_an_unexpected_failure_still_ends_the_stream(monkeypatch, app_with_fake_osm,
                                                     exception, kind):
    """A job that dies without a terminal event leaves the UI spinning forever."""
    def boom(point, dist, network_type="all", progress=None):
        raise exception

    monkeypatch.setattr(session_module, "fetch_all", boom)
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        session = get_session(app)
        assert session.wait_for_load(timeout=5)
        name, payload = session.events.history()[-1]
    assert (name, payload["kind"]) == ("error", kind)
    assert session.is_loading() is False


def test_partial_layers_are_reported_without_blocking_the_poster(monkeypatch,
                                                                 app_with_fake_osm,
                                                                 tiny_graph):
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, None, None))
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        session = get_session(app)
        session.wait_for_load(timeout=5)
        name, payload = session.events.history()[-1]
    assert name == "done"
    assert sorted(payload["partial"]) == ["parks", "water"]
    assert session.data is not None      # the poster still renders


def test_retry_layers_refetches_only_water_and_parks(monkeypatch, app_with_fake_osm,
                                                     tiny_graph):
    calls = []
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, None, None))
    monkeypatch.setattr(session_module, "fetch_features",
                        lambda point, dist, tags, name, progress=None:
                        calls.append(name) or f"{name.upper()}")
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        session = get_session(app)
        session.wait_for_load(timeout=5)
        assert client.post("/api/load/layers").status_code == 202
        session.wait_for_load(timeout=5)
    assert sorted(calls) == ["parks", "water"]
    assert session.data.parks == "PARKS"


def test_retry_layers_refetches_at_the_radius_the_graph_was_fetched_at(
        monkeypatch, app_with_fake_osm, tiny_graph):
    """A retry must reuse the loaded radius, not recompute one from newer settings."""
    seen = []
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, None, None))
    monkeypatch.setattr(session_module, "fetch_features",
                        lambda point, dist, tags, name, progress=None:
                        seen.append(dist) or "OK")
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        session = get_session(app)
        session.wait_for_load(timeout=5)
        client.post("/api/settings", json={**VENICE, "distance": 9000})
        client.post("/api/load/layers")
        session.wait_for_load(timeout=5)
        name, payload = session.events.history()[-1]
    assert seen == [889, 889]
    assert (name, payload["kind"], payload["partial"]) == ("done", "layers", [])


def test_retrying_layers_with_nothing_loaded_reports_rather_than_hanging(
        app_with_fake_osm):
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        assert client.post("/api/load/layers").status_code == 202
        session = get_session(app)
        assert session.wait_for_load(timeout=5)
        name, payload = session.events.history()[-1]
    assert (name, payload["kind"]) == ("error", "generic")


# The client dedupes terminal events, because the bus replays its history to
# everyone who reconnects. Two loads of the same city at the same distance
# produce done payloads identical down to the edge count, so without a marker
# the second one is indistinguishable from a replay of the first -- and a
# client that is right about reconnects is then wrong about reloads.
def test_two_identical_loads_are_told_apart_by_their_run_marker(app_with_fake_osm):
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        session = get_session(app)
        dones = []
        for _ in range(2):
            client.post("/api/load")
            session.wait_for_load(timeout=5)
            name, payload = session.events.history()[-1]
            assert name == "done"
            dones.append(payload)
    first, second = dones
    assert {k: v for k, v in first.items() if k != "run_id"} \
        == {k: v for k, v in second.items() if k != "run_id"}    # identical otherwise
    assert first["run_id"] != second["run_id"]


def test_a_layer_retry_carries_its_own_run_marker(monkeypatch, app_with_fake_osm):
    """Both job kinds are replayed on the same terms, so both are marked."""
    # app_with_fake_osm only stands in for fetch_all; the retry path calls
    # fetch_features directly, and an unpatched one is a real Overpass query.
    monkeypatch.setattr(session_module, "fetch_features",
                        lambda point, dist, tags, name, progress=None: name.upper())
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        session = get_session(app)
        client.post("/api/load")
        session.wait_for_load(timeout=5)
        load_run = session.events.history()[-1][1]["run_id"]
        client.post("/api/load/layers")
        session.wait_for_load(timeout=5)
        name, payload = session.events.history()[-1]
    assert (name, payload["kind"]) == ("done", "layers")
    assert payload["run_id"] != load_run


def test_a_failed_job_marks_its_error_with_the_run_that_produced_it(monkeypatch,
                                                                    app_with_fake_osm):
    """An error is a job's last word too, and is replayed exactly like a done."""
    def failing_geocode(city, country, progress=None):
        raise ValueError(f"Could not find coordinates for {city}, {country}")

    monkeypatch.setattr(session_module, "get_coordinates", failing_geocode)
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        session = get_session(app)
        client.post("/api/load")
        session.wait_for_load(timeout=5)
        name, payload = session.events.history()[-1]
    assert (name, payload["kind"]) == ("error", "geocode")
    assert payload["run_id"] == 1


def test_events_endpoint_streams_the_history(app_with_fake_osm):
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        session = get_session(app)
        session.wait_for_load(timeout=5)
        session.events.close()
        body = client.get("/api/events").text
    assert "event: geocode_start" in body
    assert "event: done" in body
    assert json.loads(body.split("data: ")[-1].strip())["kind"] == "load"


def test_events_endpoint_declares_the_sse_content_type(app_with_fake_osm):
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        get_session(app).events.close()
        response = client.get("/api/events")
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"


def test_the_partial_notice_carries_its_wording_from_ui_copy(monkeypatch,
                                                             app_with_fake_osm,
                                                             tiny_graph):
    """
    §4.4's notice is the client's to show and §5's to word. Sending the sentence
    with the event is what keeps a second copy of it out of the JavaScript.
    """
    monkeypatch.setattr(session_module, "fetch_all",
                        _fake_fetch_all(tiny_graph, None, None))
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        session = get_session(app)
        session.wait_for_load(timeout=5)
        _, payload = session.events.history()[-1]
    assert payload["title"] == copy.PARTIAL_LAYERS["title"]
    assert payload["body"] == copy.PARTIAL_LAYERS["body"]


def test_a_complete_load_says_nothing_about_missing_layers(app_with_fake_osm):
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json=VENICE)
        client.post("/api/load")
        session = get_session(app)
        session.wait_for_load(timeout=5)
        _, payload = session.events.history()[-1]
    assert payload["partial"] == []
    assert "title" not in payload and "body" not in payload


def test_an_unreadable_coordinate_fails_on_its_own_field(app_with_fake_osm):
    """
    §4.7. lat_lon_parser raises inside _resolve_point, and the generic geocode
    handler would attach that to Country -- pointing at the one field that had
    nothing to do with it.
    """
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json={**VENICE, "latitude": "north-ish",
                                           "longitude": "12.3346"})
        client.post("/api/load")
        session = get_session(app)
        assert session.wait_for_load(timeout=5)
        name, payload = session.events.history()[-1]
    assert (name, payload["field"], payload["kind"]) == ("error", "latitude",
                                                         "coordinates")
    assert payload["title"] == copy.BAD_LATITUDE["title"]
    assert session.is_loading() is False


def test_a_readable_coordinate_pair_skips_the_geocoder_entirely(app_with_fake_osm):
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json={**VENICE, "latitude": "45.4372",
                                           "longitude": "12.3346"})
        client.post("/api/load")
        session = get_session(app)
        assert session.wait_for_load(timeout=5)
        names = [name for name, _ in session.events.history()]
        cached = [payload for name, payload in session.events.history()
                  if name == "geocode_done"][0]
    assert names[:2] == ["geocode_start", "geocode_done"]
    assert cached["cached"] is True          # the stage row says "Used saved coordinates"
    assert session.loaded is not None


def test_the_loaded_summary_remembers_the_city_as_it_was_typed(app_with_fake_osm):
    """§3.6's banner reads it; place_key only has it lower-cased."""
    app = app_with_fake_osm
    with TestClient(app, base_url=BASE_URL) as client:
        client.post("/api/settings", json={**VENICE, "city": "VENICE"})
        client.post("/api/load")
        session = get_session(app)
        session.wait_for_load(timeout=5)
        summary = session.loaded_summary()
    assert summary["city"] == "VENICE"
    assert summary["distance"] == 2000
