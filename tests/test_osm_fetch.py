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
    assert osm_fetch.fetch_graph((1.0, 2.0), 5000) == "FRESH"
    # The bad entry is replaced, so the next call is a normal hit.
    assert cache_get("graph_1.0_2.0_5000_all") == "FRESH"


def test_fetch_features_refetches_when_cache_is_corrupt(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    (tmp_path / "water_1.0_2.0_5000_natural_waterway.pkl").write_bytes(b"not a pickle")
    monkeypatch.setattr(osm_fetch.ox, "features_from_point", lambda *a, **kw: "FRESH")
    result = osm_fetch.fetch_features((1.0, 2.0), 5000, osm_fetch.WATER_TAGS, "water")
    assert result == "FRESH"


def test_fetch_all_returns_triple(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm_fetch, "fetch_graph", lambda p, d, network_type="all": "G")
    monkeypatch.setattr(osm_fetch, "fetch_features", lambda p, d, tags, name: name)
    graph, water, parks = osm_fetch.fetch_all((1.0, 2.0), 5000)
    assert (graph, water, parks) == ("G", "water", "parks")
