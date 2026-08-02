import threading

import pytest

import osm_fetch
from osm_fetch import CacheError, cache_get, cache_set, get_coordinates


def test_cache_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    cache_set("some_key", {"a": 1})
    assert cache_get("some_key") == {"a": 1}
    assert cache_get("missing") is None


def test_cache_path_sanitizes_separators(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    cache_set("a/b", 1)
    assert (tmp_path / "a_b.pkl").exists()


def test_cache_get_raises_on_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    (tmp_path / "bad.pkl").write_bytes(b"not a pickle")
    with pytest.raises(CacheError):
        cache_get("bad")


def test_get_coordinates_uses_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    cache_set("coords_paris_france", (48.85, 2.35))
    assert get_coordinates("Paris", "France") == (48.85, 2.35)


def test_get_coordinates_geocodes_and_caches(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm_fetch.ox.geocoder, "geocode", lambda q: (1.25, 103.8))
    assert get_coordinates("Singapore", "Singapore") == (1.25, 103.8)
    assert cache_get("coords_singapore_singapore") == (1.25, 103.8)


def test_get_coordinates_failure_raises_valueerror(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)

    def boom(query):
        raise RuntimeError("nominatim down")

    monkeypatch.setattr(osm_fetch.ox.geocoder, "geocode", boom)
    with pytest.raises(ValueError, match="Atlantis"):
        get_coordinates("Atlantis", "Nowhere")


def test_graph_cache_key_includes_network_type(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    sentinel = "GRAPH"
    cache_set("graph_1.0_2.0_5000_drive", sentinel)
    # Without this the test degrades to a live Overpass query if the key drifts.
    monkeypatch.setattr(osm_fetch.ox, "graph_from_point",
                        lambda *a, **kw: pytest.fail("cache miss — key shape drifted"))
    result = osm_fetch.fetch_graph((1.0, 2.0), 5000, network_type="drive")
    assert result == sentinel


def test_get_coordinates_regeocodes_when_cache_is_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    (tmp_path / "coords_venice_italy.pkl").write_bytes(b"not a pickle")
    monkeypatch.setattr(osm_fetch.ox.geocoder, "geocode", lambda q: (45.4372, 12.3346))
    assert get_coordinates("Venice", "Italy") == (45.4372, 12.3346)
    # The bad entry is replaced, so the next call is a normal hit.
    assert cache_get("coords_venice_italy") == (45.4372, 12.3346)


def test_fetch_graph_refetches_when_cache_is_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    (tmp_path / "graph_1.0_2.0_5000_all.pkl").write_bytes(b"not a pickle")
    monkeypatch.setattr(osm_fetch.ox, "graph_from_point", lambda *a, **kw: "FRESH")
    events, progress = _recorder()
    assert osm_fetch.fetch_graph((1.0, 2.0), 5000, progress=progress) == "FRESH"
    # The bad entry is replaced, so the next call is a normal hit.
    assert cache_get("graph_1.0_2.0_5000_all") == "FRESH"
    # A corrupt entry degrades to a miss, so the event has to own up to the
    # refetch: cached=True here would explain away a stage that really did
    # spend a network round trip.
    assert events == [("fetch_layer_done",
                       {"layer": "streets", "cached": False, "ok": True, "error": None})]


def test_fetch_features_refetches_when_cache_is_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    key = f"water_1.0_2.0_5000_{osm_fetch._tag_fingerprint(osm_fetch.WATER_TAGS)}"
    (tmp_path / f"{key}.pkl").write_bytes(b"not a pickle")
    monkeypatch.setattr(osm_fetch.ox, "features_from_point", lambda *a, **kw: "FRESH")
    result = osm_fetch.fetch_features((1.0, 2.0), 5000, osm_fetch.WATER_TAGS, "water")
    assert result == "FRESH"


def test_fetch_all_returns_triple(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm_fetch, "fetch_graph",
                        lambda p, d, network_type="all", progress=None: "G")
    monkeypatch.setattr(osm_fetch, "fetch_features",
                        lambda p, d, tags, name, progress=None: name)
    graph, water, parks = osm_fetch.fetch_all((1.0, 2.0), 5000)
    assert (graph, water, parks) == ("G", "water", "parks")


def test_tag_fingerprint_changes_when_only_values_change():
    # The bug this fixes: commit 6bf8bf3 widened WATER_TAGS["natural"] from
    # "water" to ["water", "bay", "strait"] and every warm cache kept serving
    # water-without-bays forever, because the key was just "natural_waterway".
    narrow = osm_fetch._tag_fingerprint({"natural": ["water"]})
    wide = osm_fetch._tag_fingerprint({"natural": ["water", "bay", "strait"]})
    assert narrow != wide


def test_tag_fingerprint_is_order_independent_and_short():
    a = osm_fetch._tag_fingerprint({"leisure": ["park", "garden"], "landuse": ["grass"]})
    b = osm_fetch._tag_fingerprint({"landuse": ["grass"], "leisure": ["garden", "park"]})
    assert a == b
    assert len(a) == 8
    assert all(char in "0123456789abcdef" for char in a)


def test_tag_fingerprint_treats_a_scalar_like_a_single_item_list():
    assert (osm_fetch._tag_fingerprint({"waterway": "riverbank"})
            == osm_fetch._tag_fingerprint({"waterway": ["riverbank"]}))


def test_tag_fingerprint_literals_are_pinned():
    # These two strings are every existing user's warm feature cache. Changing the
    # hash, the [:8] slice or the canonicalisation would keep every relative test
    # above green while silently invalidating all of it, so pin the literals: a
    # diff here is a deliberate, cache-busting decision, not an accident.
    assert osm_fetch._tag_fingerprint(osm_fetch.WATER_TAGS) == "2d5a6de7"
    assert osm_fetch._tag_fingerprint(osm_fetch.PARK_TAGS) == "03f92a43"


def test_feature_cache_key_uses_the_fingerprint(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    tags = {"leisure": ["park", "garden"]}
    cache_set(f"parks_1.0_2.0_667_{osm_fetch._tag_fingerprint(tags)}", "HIT")
    # Without this the test degrades to a live Overpass query if the key drifts.
    monkeypatch.setattr(osm_fetch.ox, "features_from_point",
                        lambda *a, **kw: pytest.fail("cache miss — key shape drifted"))
    assert osm_fetch.fetch_features((1.0, 2.0), 667, tags, "parks") == "HIT"


def test_old_key_shaped_entries_no_longer_hit(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    cache_set("parks_1.0_2.0_667_leisure_landuse", "STALE")
    monkeypatch.setattr(osm_fetch.ox, "features_from_point", lambda *a, **kw: "FRESH")
    result = osm_fetch.fetch_features((1.0, 2.0), 667, osm_fetch.PARK_TAGS, "parks")
    assert result == "FRESH"


def test_park_tags_cover_the_audited_greenery_classes():
    assert osm_fetch.PARK_TAGS == {
        "leisure": ["park", "garden", "nature_reserve", "recreation_ground"],
        "landuse": ["grass", "forest", "meadow", "village_green", "cemetery",
                    "allotments", "orchard", "vineyard"],
        "natural": ["wood", "scrub", "heath", "grassland"],
    }


def test_park_tags_exclude_wetland():
    # natural=wetland is 87% of Venice's "green" area and renders above water
    # (zorder 0.8 vs 0.5), on unclipped relations -- Laguna Sud is 130 km2.
    # Adding it floods estuary posters solid green.
    assert "wetland" not in osm_fetch.PARK_TAGS["natural"]
    assert all("wetland" not in values for values in osm_fetch.PARK_TAGS.values())


def _recorder():
    events = []
    return events, lambda name, payload: events.append((name, payload))


def test_get_coordinates_reports_a_cache_hit(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    cache_set("coords_paris_france", (48.85, 2.35))
    events, progress = _recorder()
    get_coordinates("Paris", "France", progress=progress)
    assert events == [
        ("geocode_start", {}),
        ("geocode_done", {"cached": True, "lat": 48.85, "lon": 2.35}),
    ]


def test_get_coordinates_reports_a_fresh_lookup(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm_fetch.ox.geocoder, "geocode", lambda q: (1.25, 103.8))
    events, progress = _recorder()
    get_coordinates("Singapore", "Singapore", progress=progress)
    assert events[-1] == ("geocode_done", {"cached": False, "lat": 1.25, "lon": 103.8})


def test_fetch_graph_reports_the_streets_layer_from_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    cache_set("graph_1.0_2.0_667_all", "GRAPH")
    events, progress = _recorder()
    osm_fetch.fetch_graph((1.0, 2.0), 667, progress=progress)
    assert events == [("fetch_layer_done",
                       {"layer": "streets", "cached": True, "ok": True, "error": None})]


def test_fetch_graph_classifies_a_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)

    def boom(*a, **kw):
        raise RuntimeError("HTTP Error 429: Too Many Requests")

    monkeypatch.setattr(osm_fetch.ox, "graph_from_point", boom)
    events, progress = _recorder()
    assert osm_fetch.fetch_graph((1.0, 2.0), 667, progress=progress) is None
    assert events == [("fetch_layer_done",
                       {"layer": "streets", "cached": False, "ok": False,
                        "error": "throttled"})]


def test_fetch_features_reports_its_own_layer_name(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm_fetch.ox, "features_from_point", lambda *a, **kw: "FRESH")
    events, progress = _recorder()
    osm_fetch.fetch_features((1.0, 2.0), 667, osm_fetch.PARK_TAGS, "parks", progress=progress)
    assert events == [("fetch_layer_done",
                       {"layer": "parks", "cached": False, "ok": True, "error": None})]


def test_fetch_all_emits_fetch_start_then_one_event_per_layer(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm_fetch.ox, "graph_from_point", lambda *a, **kw: "G")
    monkeypatch.setattr(osm_fetch.ox, "features_from_point", lambda *a, **kw: "F")
    events, progress = _recorder()
    osm_fetch.fetch_all((1.0, 2.0), 667, progress=progress)
    assert events[0] == ("fetch_start", {})
    layers = sorted(payload["layer"] for name, payload in events if name == "fetch_layer_done")
    assert layers == ["parks", "streets", "water"]


def test_fetch_all_reports_layers_in_completion_order_not_submission_order(tmp_path, monkeypatch):
    """
    streets is submitted first and reported last.

    The pool runs MAX_FETCH_WORKERS=2, so streets and water start together and
    parks waits for a free worker -- which can only be water's, since streets is
    made to block. Choreographed with an Event rather than sleeps so it is
    deterministic and costs no wall clock. A stage list built from submission
    order would announce streets first and then be lying for the whole duration
    of the graph query, which is the slowest of the three in production.
    """
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    parks_reported = threading.Event()
    lock = threading.Lock()
    events = []

    def progress(name, payload):
        with lock:  # emit fires from two worker threads
            events.append((name, payload))
        if payload.get("layer") == "parks":
            parks_reported.set()

    def blocking_graph(*a, **kw):
        parks_reported.wait(timeout=10)
        return "G"

    monkeypatch.setattr(osm_fetch.ox, "graph_from_point", blocking_graph)
    monkeypatch.setattr(osm_fetch.ox, "features_from_point", lambda *a, **kw: "F")
    osm_fetch.fetch_all((1.0, 2.0), 667, progress=progress)

    layer_events = [payload for name, payload in events if name == "fetch_layer_done"]
    assert [payload["layer"] for payload in layer_events] == ["water", "parks", "streets"]
    # Guards the degenerate pass: if the wait above ever timed out, fetch_graph
    # would swallow the failure and still report streets last, but not as ok.
    assert all(payload["ok"] for payload in layer_events)


# requests.exceptions.ConnectionError subclasses OSError, NOT the builtin
# ConnectionError, so the classifier's isinstance() check misses it entirely and
# only the type *name* in the text catches it. Built with type() so the class is
# genuinely named "ConnectionError" without shadowing the builtin in this module.
RequestsConnectionError = type("ConnectionError", (OSError,), {})


@pytest.mark.parametrize("exc,kind", [
    (OSError("Failed to establish a new connection: [Errno 8] nodename nor servname"), "offline"),
    (OSError("Temporary failure in name resolution"), "offline"),
    (ConnectionError("connection reset"), "offline"),
    (RuntimeError("HTTP Error 429: Too Many Requests"), "throttled"),
    (RuntimeError("Overpass server is slot-limited; pausing 180 seconds"), "throttled"),
    (RuntimeError("rate limit exceeded"), "throttled"),
    (ValueError("Found no graph nodes within the requested polygon"), "generic"),
    # The real production shape of an unreachable Overpass: the message says
    # nothing a marker would match, so the class name has to carry it.
    (RequestsConnectionError("Max retries exceeded with url: /api/interpreter"), "offline"),
    # Digits are not a classifier. A bare "429" marker matched an elapsed-time
    # readout and a bbox coordinate, promoting both to "retry later, you are
    # being throttled" -- advice that is wrong and that costs the user a wait.
    (RuntimeError("Read timed out after 14290 ms"), "generic"),
    (ValueError("Invalid bbox: 4.4295,51.9,4.5,52.0"), "generic"),
    # "slot" as a bare substring hits ordinary Python vocabulary.
    (TypeError("__slots__ conflict with class variable"), "generic"),
])
def test_classify_fetch_error(exc, kind):
    assert osm_fetch.classify_fetch_error(exc) == kind
