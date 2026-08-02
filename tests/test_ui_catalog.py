"""Bootstrap catalogue tests. Offline: nothing here geocodes or fetches."""

import json
import os

from fastapi.testclient import TestClient

from presets import PRESETS
from themes import REQUIRED_KEYS, get_available_themes
from ui import catalog
from ui.server import create_app

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_preset_catalog_covers_every_preset_exactly_once():
    entries = catalog.preset_catalog()
    assert sorted(entry["key"] for entry in entries) == sorted(PRESETS)


def test_preset_catalog_bands_match_the_ux_spec():
    bands = {entry["key"]: entry["band"] for entry in catalog.preset_catalog()}
    assert bands["a3"] == "print"
    assert bands["4k-portrait"] == "screen"
    assert bands["instagram-story"] == "social"


def test_preset_catalog_reports_true_pixel_dimensions():
    a3 = next(e for e in catalog.preset_catalog() if e["key"] == "a3")
    assert (a3["width_px"], a3["height_px"]) == (3508, 4961)
    assert a3["width_in"] == round(3508 / 300, 2)


def test_theme_catalog_returns_every_colour_key_and_a_check_glyph_colour():
    entries, broken = catalog.theme_catalog()
    assert broken == []
    assert len(entries) == len(get_available_themes())
    terracotta = next(e for e in entries if e["key"] == "terracotta")
    assert set(REQUIRED_KEYS) == set(terracotta["colors"])
    assert terracotta["name"] and terracotta["description"]
    assert terracotta["check_color"] in ("#000000", "#FFFFFF")


def test_check_glyph_colour_flips_on_dark_backgrounds():
    assert catalog.check_glyph_color("#FFFFFF") == "#000000"
    assert catalog.check_glyph_color("#000000") == "#FFFFFF"


def test_theme_catalog_reports_broken_files_instead_of_raising():
    path = os.path.join(REPO_ROOT, "themes", "_pytest_broken.json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({"name": "Broken", "bg": "not-a-color"}, handle)
    try:
        entries, broken = catalog.theme_catalog()
    finally:
        os.remove(path)
    assert [e["key"] for e in entries].count("_pytest_broken") == 0
    assert broken and broken[0]["file"] == "_pytest_broken.json"
    assert "bg" in broken[0]["message"]


def test_recent_places_reads_coords_pickles(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path)
    (tmp_path / "coords_venice_italy.pkl").write_bytes(b"x")
    (tmp_path / "graph_1_2_667_all.pkl").write_bytes(b"x")
    assert catalog.recent_places() == [{"city": "Venice", "country": "Italy"}]


def test_recent_places_handles_multiword_cities(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path)
    (tmp_path / "coords_new york_usa.pkl").write_bytes(b"x")
    assert catalog.recent_places() == [{"city": "New York", "country": "Usa"}]


def test_cache_size_counts_every_file(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path)
    (tmp_path / "a.pkl").write_bytes(b"0" * 10)
    (tmp_path / "osmnx").mkdir()
    (tmp_path / "osmnx" / "b.json").write_bytes(b"0" * 5)
    assert catalog.cache_size_bytes() == 15


def test_bootstrap_endpoint_serves_the_catalogue():
    with TestClient(create_app()) as client:
        payload = client.get("/api/bootstrap").json()
    assert len(payload["themes"]) >= 26
    assert len(payload["presets"]) == 12
    assert payload["fonts"][0] == "Roboto (bundled)"
    assert payload["logo_positions"][0] == "top-left"
    assert {chip["city"] for chip in payload["suggestions"]} >= {"Venice", "Paris"}
    assert payload["posters_dir"].endswith("posters")


def test_index_is_served_at_the_root():
    with TestClient(create_app()) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "maptoposter" in response.text
