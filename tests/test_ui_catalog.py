"""Bootstrap catalogue tests. Offline: nothing here geocodes or fetches."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from presets import PRESETS
from themes import REQUIRED_KEYS, get_available_themes
from ui import catalog
from ui.server import create_app
from ui.settings import DEFAULT_SETTINGS

# TrustedHostMiddleware rejects TestClient's default "testserver" Host, which is
# the point of it -- so every client here speaks to the app as a loopback caller.
BASE_URL = "http://127.0.0.1"

VALID_THEME = {
    "name": "Fixture", "description": "A valid fixture theme",
    "bg": "#FFFFFF", "text": "#000000", "gradient_color": "#FFFFFF",
    "water": "#C0C0C0", "parks": "#F0F0F0", "road_motorway": "#0A0A0A",
    "road_primary": "#1A1A1A", "road_secondary": "#2A2A2A",
    "road_tertiary": "#3A3A3A", "road_residential": "#4A4A4A",
    "road_default": "#5A5A5A",
}


def _write_theme(directory, key, **overrides):
    """Drop a valid theme into a monkeypatched THEMES_DIR, never the real one."""
    theme = dict(VALID_THEME, **overrides)
    (directory / f"{key}.json").write_text(json.dumps(theme), encoding="utf-8")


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


def test_theme_catalog_reports_broken_files_instead_of_raising(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "THEMES_DIR", str(tmp_path))
    _write_theme(tmp_path, "good")
    (tmp_path / "broken.json").write_text(
        json.dumps({"name": "Broken", "bg": "not-a-color"}), encoding="utf-8")
    entries, broken = catalog.theme_catalog()
    assert [e["key"] for e in entries] == ["good"]
    assert [b["file"] for b in broken] == ["broken.json"]
    assert "bg" in broken[0]["message"]


def test_theme_catalog_survives_a_theme_that_is_not_utf8(tmp_path, monkeypatch):
    """A latin-1 file raises UnicodeDecodeError from json.load, not JSONDecodeError."""
    monkeypatch.setattr(catalog, "THEMES_DIR", str(tmp_path))
    _write_theme(tmp_path, "good")
    latin1 = dict(VALID_THEME, description="café terrace")
    (tmp_path / "latin1.json").write_bytes(
        json.dumps(latin1, ensure_ascii=False).encode("latin-1"))
    entries, broken = catalog.theme_catalog()
    assert [e["key"] for e in entries] == ["good"]
    assert [b["file"] for b in broken] == ["latin1.json"]
    assert "utf-8" in broken[0]["message"]


def test_theme_catalog_survives_a_scalar_json_theme(tmp_path, monkeypatch):
    """Top-level `42` parses fine, then `key not in theme` raises TypeError."""
    monkeypatch.setattr(catalog, "THEMES_DIR", str(tmp_path))
    _write_theme(tmp_path, "good")
    (tmp_path / "scalar.json").write_text("42", encoding="utf-8")
    entries, broken = catalog.theme_catalog()
    assert [e["key"] for e in entries] == ["good"]
    assert [b["file"] for b in broken] == ["scalar.json"]


def test_theme_catalog_reports_a_missing_themes_directory(tmp_path, monkeypatch):
    """Launched from the wrong cwd, boot degrades to a footnote instead of a 500."""
    missing = tmp_path / "nowhere"
    monkeypatch.setattr(catalog, "THEMES_DIR", str(missing))
    entries, broken = catalog.theme_catalog()
    assert entries == []
    assert len(broken) == 1
    assert "themes directory not found" in broken[0]["message"]
    assert str(missing) in broken[0]["message"]


def test_theme_colors_carry_the_required_keys_and_nothing_else(tmp_path, monkeypatch):
    """Extra keys in a user's theme file must not leak into the paint-chip payload."""
    monkeypatch.setattr(catalog, "THEMES_DIR", str(tmp_path))
    _write_theme(tmp_path, "extras", author="Ada", version=3)
    entries, broken = catalog.theme_catalog()
    assert broken == []
    assert set(entries[0]["colors"]) == set(REQUIRED_KEYS)


def test_recent_places_reads_coords_pickles(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path)
    (tmp_path / "coords_venice_italy.pkl").write_bytes(b"x")
    (tmp_path / "graph_1_2_667_all.pkl").write_bytes(b"x")
    assert catalog.recent_places() == [{"city": "Venice", "country": "Italy"}]


def test_recent_places_handles_multiword_cities(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path)
    (tmp_path / "coords_new york_usa.pkl").write_bytes(b"x")
    assert catalog.recent_places() == [{"city": "New York", "country": "Usa"}]


def test_recent_places_survives_a_pickle_deleted_mid_listing(tmp_path, monkeypatch):
    """
    Clear cache deletes these very pickles, and this runs inside /api/bootstrap.

    One vanishing between the glob and the stat used to raise FileNotFoundError
    out of the request that draws the whole UI -- a 500 on reload, caused by the
    other button in §2.7.
    """
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path)
    (tmp_path / "coords_venice_italy.pkl").write_bytes(b"x")
    vanishing = tmp_path / "coords_lisbon_portugal.pkl"
    vanishing.write_bytes(b"x")
    real_stat = Path.stat

    def stat(self, *args, **kwargs):
        # The concurrent clear, landing at the one moment that used to be fatal.
        if self.name == vanishing.name:
            real_unlink(self)
        return real_stat(self, *args, **kwargs)

    real_unlink = Path.unlink
    monkeypatch.setattr(Path, "stat", stat)
    assert catalog.recent_places() == [{"city": "Venice", "country": "Italy"}]


def test_bootstrap_survives_a_cache_emptied_underneath_it(tmp_path, monkeypatch):
    """The same failure at the endpoint it would have been a 500 on."""
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(catalog, "RESPONSE_CACHE_DIR", tmp_path / "osmnx")
    (tmp_path / "coords_venice_italy.pkl").write_bytes(b"x")
    real_stat = Path.stat

    def stat(self, *args, **kwargs):
        if self.name.startswith("coords_"):
            raise FileNotFoundError(2, "No such file or directory", str(self))
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", stat)
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.get("/api/bootstrap")
    assert response.status_code == 200
    assert response.json()["recents"] == []


def test_cache_size_counts_the_pickles_and_the_response_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(catalog, "RESPONSE_CACHE_DIR", tmp_path / "osmnx")
    (tmp_path / "a.pkl").write_bytes(b"0" * 10)
    (tmp_path / "osmnx").mkdir()
    (tmp_path / "osmnx" / "b.json").write_bytes(b"0" * 5)
    assert catalog.cache_size_bytes() == 15


def test_cache_size_counts_only_what_this_app_wrote(tmp_path, monkeypatch):
    """It is the number next to a delete button, so it must mean the same files."""
    monkeypatch.setattr(catalog, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(catalog, "RESPONSE_CACHE_DIR", tmp_path / "osmnx")
    (tmp_path / "a.pkl").write_bytes(b"0" * 10)
    (tmp_path / "notes.txt").write_bytes(b"0" * 999)
    (tmp_path / "someone-elses-cache").mkdir()
    (tmp_path / "someone-elses-cache" / "big.pack").write_bytes(b"0" * 999)
    assert catalog.cache_size_bytes() == 10
    assert [p.name for p in catalog.cache_files()] == ["a.pkl"]


# §4.6 -- "Cached: instant, no state shown". The panel cannot know which
# families are already on disk, and guessing means a "Downloading Inter…" line
# that flickers past on a font that resolves in a millisecond.


def test_only_curated_families_with_a_cached_regular_weight_are_reported(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(catalog, "FONTS_CACHE_DIR", tmp_path)
    (tmp_path / "inter_regular.woff2").write_bytes(b"0")
    (tmp_path / "noto_sans_jp_regular.ttf").write_bytes(b"0")
    # Bold without a regular is not a usable family, and the bundled Roboto is
    # never downloaded, so neither may be reported as cached.
    (tmp_path / "dm_sans_bold.woff2").write_bytes(b"0")
    (tmp_path / "roboto_(bundled)_regular.woff2").write_bytes(b"0")
    # Something else's file that happens to share a prefix.
    (tmp_path / "inter_regular_backup.txt").write_bytes(b"0")
    assert catalog.cached_font_families() == ["Inter", "Noto Sans JP"]


def test_an_absent_font_cache_reports_nothing_rather_than_raising(monkeypatch, tmp_path):
    """Nothing has been downloaded yet -- the common case on a fresh checkout."""
    monkeypatch.setattr(catalog, "FONTS_CACHE_DIR", tmp_path / "never-created")
    assert catalog.cached_font_families() == []


def test_bootstrap_endpoint_serves_the_catalogue():
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = client.get("/api/bootstrap").json()
    assert len(payload["themes"]) >= 26
    assert len(payload["presets"]) == 12
    assert payload["fonts"][0] == "Roboto (bundled)"
    # A subset of the curated list, never the bundled family (§4.6).
    assert set(payload["cached_fonts"]) <= set(payload["fonts"][1:])
    assert payload["logo_positions"][0] == "top-left"
    assert {chip["city"] for chip in payload["suggestions"]} >= {"Venice", "Paris"}
    assert payload["posters_dir"].endswith("posters")
    assert all(set(theme["colors"]) == set(REQUIRED_KEYS) for theme in payload["themes"])


def test_bootstrap_echoes_the_live_session_so_a_reload_does_not_reset_it():
    """
    The panel seeds its store from `defaults` and immediately POSTs that store
    back, so defaults that ignore the session make every reload a silent reset:
    city, theme and distance return to the module values, and because distance
    goes back to 18 km a session that was warm at 1,501 m is left needing an
    uncached fetch nobody asked for.
    """
    with TestClient(create_app(), base_url=BASE_URL) as client:
        # A session nobody has touched still answers with the module defaults.
        assert client.get("/api/bootstrap").json()["defaults"] == dict(DEFAULT_SETTINGS)
        client.post("/api/settings", json={
            "city": "Venice", "country": "Italy", "distance": 1501,
            "theme": "deep_sea", "preset": "a3",
        })
        defaults = client.get("/api/bootstrap").json()["defaults"]
    assert defaults["city"] == "Venice"
    assert defaults["country"] == "Italy"
    assert defaults["theme"] == "deep_sea"
    assert defaults["distance"] == 1501


def test_bootstrap_is_no_store():
    """
    /api/bootstrap echoes live session state (settings), so a cached answer
    would hand back a stale city/theme/distance after that session moved on --
    exactly the kind of thing NO_STORE already protects on every other
    volatile endpoint.
    """
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.get("/api/bootstrap")
    assert response.headers["cache-control"] == "no-store"


def test_index_is_served_at_the_root():
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.get("/")
    assert response.status_code == 200
    assert "maptoposter" in response.text


def test_localhost_is_an_allowed_host():
    with TestClient(create_app(), base_url="http://localhost:8765") as client:
        assert client.get("/api/bootstrap").status_code == 200


def test_a_foreign_host_header_is_rejected():
    """DNS rebinding: binding 127.0.0.1 does not stop a browser resolving evil.com to it."""
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.get("/api/bootstrap", headers={"host": "evil.example.com"})
    assert response.status_code == 400
