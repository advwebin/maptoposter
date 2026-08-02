"""Settings validation, staleness and over-fetch maths. Offline by construction."""

import threading

import pytest
from fastapi.testclient import TestClient

from layout import LOGO_POSITIONS
from presets import MAX_PIXELS_PER_SIDE, PRESETS, resolve_size
from render import compensated_distance
from themes import get_available_themes
from ui.server import create_app
from ui.session import StudioSession, get_session
from ui.settings import (
    DEFAULT_SETTINGS,
    FETCH_RADIUS_MAX_M,
    MAX_DISTANCE_M,
    MIN_DISTANCE_M,
    OVERFETCH_HEIGHT_IN,
    OVERFETCH_WIDTH_IN,
    Settings,
    distance_caption,
    fetch_radius,
    place_key,
    resolve_settings,
)

# TrustedHostMiddleware rejects TestClient's default "testserver" Host.
BASE_URL = "http://127.0.0.1"


def _settings(**overrides):
    return Settings.from_payload({**DEFAULT_SETTINGS, **overrides})


def test_defaults_match_the_ux_spec():
    assert DEFAULT_SETTINGS["preset"] == "a3"
    assert DEFAULT_SETTINGS["distance"] == 18000
    assert DEFAULT_SETTINGS["theme"] == "terracotta"
    assert DEFAULT_SETTINGS["text_position"] == "bottom"
    assert DEFAULT_SETTINGS["logo_position"] == "above-title"
    assert DEFAULT_SETTINGS["logo_size"] == 0.12
    assert DEFAULT_SETTINGS["format"] == "png"


def test_preset_resolves_to_true_pixels():
    resolved = resolve_settings(_settings(preset="a3"))
    assert (resolved.width_px, resolved.height_px) == (3508, 4961)
    assert resolved.errors == []


def test_pixels_take_precedence_over_preset():
    resolved = resolve_settings(_settings(preset="a3", pixels_w=1000, pixels_h=2000))
    assert (resolved.width_px, resolved.height_px) == (1000, 2000)


def test_inches_take_effect_when_preset_and_pixels_are_cleared():
    resolved = resolve_settings(_settings(preset=None, width_in=10, height_in=20, dpi=150))
    assert (resolved.width_px, resolved.height_px) == (1500, 3000)
    assert resolved.size.exact_pixels is False


def test_pixel_cap_is_reported_per_field():
    resolved = resolve_settings(_settings(preset=None, pixels_w=13000, pixels_h=100))
    assert [e["field"] for e in resolved.errors] == ["pixels_w"]
    assert resolved.errors[0]["title"] == "Maximum is 12,000 px per side."


def test_non_positive_pixels_are_rejected():
    resolved = resolve_settings(_settings(preset=None, pixels_w=0, pixels_h=100))
    assert resolved.errors[0]["field"] == "pixels_w"


def test_inch_cap_clamps_and_explains():
    resolved = resolve_settings(_settings(preset=None, width_in=25, height_in=10))
    assert resolved.size.width_in == 20.0
    assert [e["field"] for e in resolved.errors] == ["width_in"]
    assert any(e["title"] == "Maximum 20 in." for e in resolved.errors)


def test_inch_cap_is_reported_against_the_side_that_is_actually_too_long():
    tall = resolve_settings(_settings(preset=None, width_in=10, height_in=25))
    assert [e["field"] for e in tall.errors] == ["height_in"]
    assert tall.size.height_in == 20.0
    both = resolve_settings(_settings(preset=None, width_in=25, height_in=25))
    assert [e["field"] for e in both.errors] == ["width_in", "height_in"]


def test_dpi_below_one_is_rejected():
    resolved = resolve_settings(_settings(dpi=0))
    assert any(e["title"] == "DPI must be at least 1." for e in resolved.errors)


def test_inches_times_dpi_over_the_cap_names_the_number():
    resolved = resolve_settings(_settings(preset=None, width_in=20, height_in=20, dpi=700))
    message = next(e for e in resolved.errors if e["field"] == "dpi")
    assert message["title"] == "20 in at 700 DPI is 14,000 px — over the 12,000 px limit."


def test_dpi_is_disabled_for_vector_formats():
    assert resolve_settings(_settings(format="png")).dpi_enabled is True
    assert resolve_settings(_settings(format="svg")).dpi_enabled is False
    assert resolve_settings(_settings(format="pdf")).dpi_enabled is False


def test_above_title_is_only_available_with_a_bottom_title_block():
    assert resolve_settings(_settings(text_position="bottom")).above_title_enabled is True
    assert resolve_settings(_settings(text_position="top")).above_title_enabled is False
    assert resolve_settings(_settings(text_position="none")).above_title_enabled is False


def test_layout_metrics_are_published_for_the_drag_targets():
    layout = resolve_settings(_settings(text_position="bottom")).layout
    assert layout["at_top"] is False
    assert 0 < layout["title_y"] < 0.5
    assert resolve_settings(_settings(text_position="none")).layout is None


def test_large_area_nudge_appears_only_for_big_all_network_pulls():
    assert any(n["kind"] == "large_area"
               for n in resolve_settings(_settings(distance=18000)).notices)
    assert not resolve_settings(_settings(distance=18000, network_type="drive")).notices
    assert not resolve_settings(_settings(distance=8000)).notices


@pytest.mark.parametrize("distance,caption", [
    (2000, "Just the historic core"),
    (4000, "Small or dense city — Venice, Amsterdam centre"),
    (6999, "Small or dense city — Venice, Amsterdam centre"),
    (7000, "Medium city, focused downtown — Paris, Barcelona"),
    (13000, "Whole metro area — Tokyo, Mumbai"),
    (21000, "Very large area — expect a slow first load"),
])
def test_distance_captions(distance, caption):
    assert distance_caption(distance) == caption


def test_distance_is_clamped_to_the_slider_range():
    assert Settings.from_payload({"distance": 50}).distance == 1000
    assert Settings.from_payload({"distance": 99999}).distance == 30000


def test_overfetch_radius_covers_every_preset():
    # 16:9 is the widest aspect any preset asks for, so one fetch serves them all
    # and a size change never touches the network.
    widest = compensated_distance(2000, OVERFETCH_WIDTH_IN, OVERFETCH_HEIGHT_IN)
    assert widest == 889
    for name in PRESETS:
        size = resolve_size(preset=name)
        assert compensated_distance(2000, size.width_in, size.height_in) <= widest


def test_fetch_radius_uses_the_overfetch_value_for_normal_sizes():
    settings = _settings(distance=2000, preset="a3")
    assert fetch_radius(settings, resolve_settings(settings).size) == 889


def test_fetch_radius_grows_for_an_aspect_wider_than_16_by_9():
    settings = _settings(distance=2000, preset=None, pixels_w=3000, pixels_h=1000)
    assert fetch_radius(settings, resolve_settings(settings).size) == 1500


def test_fetch_radius_is_capped_at_the_widest_job_worth_running():
    # 12,000 x 100 px clears every other cap, so the panel will accept it -- and
    # uncapped it asks Overpass for a 900 km radius.
    settings = _settings(distance=MAX_DISTANCE_M, preset=None,
                         pixels_w=MAX_PIXELS_PER_SIDE, pixels_h=100)
    assert fetch_radius(settings, resolve_settings(settings).size) == FETCH_RADIUS_MAX_M


def test_the_cap_never_binds_on_a_legitimate_16_by_9_pull():
    widest_real = compensated_distance(MAX_DISTANCE_M, OVERFETCH_WIDTH_IN,
                                       OVERFETCH_HEIGHT_IN)
    assert widest_real <= FETCH_RADIUS_MAX_M
    biggest = _settings(distance=MAX_DISTANCE_M, preset="a3")
    assert fetch_radius(biggest, resolve_settings(biggest).size) == widest_real


def test_place_key_ignores_size_and_style():
    a = place_key(_settings(preset="a3", theme="noir"))
    b = place_key(_settings(preset="hd", theme="forest", dpi=72, text_position="none"))
    assert a == b


def test_place_key_tracks_the_network_affecting_fields():
    base = _settings(city="Venice", country="Italy")
    assert place_key(base) != place_key(_settings(city="Verona", country="Italy"))
    assert place_key(base) != place_key(_settings(city="Venice", country="Italy",
                                                  distance=4000))
    assert place_key(base) != place_key(_settings(city="Venice", country="Italy",
                                                  network_type="drive"))
    assert place_key(base) == place_key(_settings(city="  venice ", country="ITALY"))


def test_place_key_prefers_manual_coordinates_over_the_city_name():
    coords = _settings(city="Venice", country="Italy", latitude="45.4372",
                       longitude="12.3346")
    other_name = _settings(city="Somewhere", country="Else", latitude="45.4372",
                           longitude="12.3346")
    assert place_key(coords) == place_key(other_name)
    assert place_key(coords) != place_key(_settings(city="Venice", country="Italy"))


NEEDS_FETCH_CASES = [
    ({}, False),                                  # unchanged since the load
    ({"theme": "noir"}, False),
    ({"preset": "hd"}, False),                    # the whole point of over-fetching
    ({"preset": "24x36"}, False),
    ({"orientation": "landscape"}, False),
    ({"dpi": 72}, False),
    ({"text_position": "none"}, False),
    ({"logo_size": 0.3}, False),
    ({"pixels_w": 3000, "pixels_h": 1000, "preset": None}, True),   # wider than 16:9
    ({"distance": 4000}, True),
    ({"city": "Verona"}, True),
    ({"network_type": "drive"}, True),
]


@pytest.mark.parametrize("changes,expected", NEEDS_FETCH_CASES)
def test_needs_fetch_truth_table(changes, expected):
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        loaded = {**DEFAULT_SETTINGS, "city": "Venice", "country": "Italy",
                  "distance": 2000}
        first = client.post("/api/settings", json=loaded).json()
        assert first["needs_fetch"] is True
        # Pretend the load succeeded, exactly as ui/session records it.
        session = get_session(app)
        session.mark_loaded(label="Venice, Italy")
        after = client.post("/api/settings", json={**loaded, **changes}).json()
    assert after["needs_fetch"] is expected


def test_unknown_theme_normalises_to_the_default():
    """themes.load_theme joins this onto a path, so it cannot stay free text."""
    assert _settings(theme="noir").theme == "noir"
    assert _settings(theme="../../etc/passwd").theme == "terracotta"
    assert _settings(theme="").theme == "terracotta"


def test_unknown_logo_anchor_normalises_to_the_default():
    """layout.compute_logo_box raises on an unknown anchor -- a deferred 500."""
    assert _settings(logo_position="top-left").logo_position == "top-left"
    assert _settings(logo_position="middle-of-nowhere").logo_position == "above-title"


# Every one of these is a body the panel cannot produce but a hand-edited
# request, a stale tab or a fuzzer can. None of them may 500, and none may put a
# non-finite number in the response -- `int(float('inf'))` raises OverflowError,
# which is an ArithmeticError and so escapes an `except ValueError`, and NaN
# compares False against everything and slips through clamping unchanged.
HOSTILE_BODIES = [
    "null",
    "{}",
    '{"distance": Infinity}',
    '{"distance": -Infinity}',
    '{"distance": 1e400}',
    '{"distance": NaN}',
    '{"dpi": Infinity}',
    '{"dpi": 1e400}',
    '{"dpi": NaN}',
    '{"pixels_w": Infinity, "pixels_h": 100, "preset": null}',
    '{"pixels_w": 100, "pixels_h": -Infinity, "preset": null}',
    '{"pixels_w": NaN, "pixels_h": NaN, "preset": null}',
    '{"width_in": NaN, "height_in": NaN, "preset": null}',
    '{"width_in": 1e400, "height_in": 1e400, "preset": null}',
    '{"width_in": Infinity, "height_in": 9, "preset": null}',
    '{"logo_size": NaN, "logo_opacity": Infinity}',
    '{"distance": "", "dpi": "", "pixels_w": "", "width_in": "", "theme": ""}',
    '{"distance": "abc", "dpi": "x", "logo_size": "loud", "logo_opacity": "?"}',
    '{"pixels_w": true, "pixels_h": false, "preset": null}',
    '{"distance": true, "dpi": true, "logo_size": true}',
    '{"distance": -5000, "dpi": -300, "pixels_w": -10, "pixels_h": -10, "preset": null}',
    '{"width_in": -5, "height_in": -5, "preset": null}',
    '{"pixels_w": 100000000000000000000000000, "pixels_h": 1, "preset": null}',
    '{"width_in": 1e307, "height_in": 1e307, "preset": null}',
    '{"city": "' + "x" * 5000 + '"}',
    '{"preset": "bogus"}',
    '{"theme": "../../etc/passwd", "logo_position": "middle-of-nowhere"}',
    '{"orientation": "sideways", "text_position": "middle", "format": "tiff"}',
    '{"network_type": ["drive"], "city": 123, "country": {"a": 1}}',
    '{"latitude": [], "longitude": {}, "font_family": 7}',
    '{"display_city": false, "display_country": 0, "preset": []}',
    '{"city": null, "country": null, "theme": null, "logo_position": null}',
    '{"unknown_field": "ignored", "settings": {"nested": true}}',
]


@pytest.mark.parametrize("body", HOSTILE_BODIES)
def test_hostile_payloads_never_500_and_never_echo_a_non_finite_number(body):
    with TestClient(create_app(), base_url=BASE_URL) as client:
        response = client.post("/api/settings", content=body,
                               headers={"content-type": "application/json"})
    assert response.status_code == 200, response.text
    # json.dumps happily emits bare NaN/Infinity tokens, which are not JSON and
    # which JSON.parse in the browser rejects outright.
    assert "NaN" not in response.text
    assert "Infinity" not in response.text
    payload = response.json()
    assert 1 <= payload["width_px"] <= MAX_PIXELS_PER_SIDE
    assert 1 <= payload["height_px"] <= MAX_PIXELS_PER_SIDE
    assert 1 <= payload["fetch_radius"] <= FETCH_RADIUS_MAX_M
    assert MIN_DISTANCE_M <= payload["settings"]["distance"] <= MAX_DISTANCE_M
    assert payload["settings"]["theme"] in get_available_themes()
    assert payload["settings"]["logo_position"] in LOGO_POSITIONS
    assert isinstance(payload["needs_fetch"], bool)


# `settings` and `resolved` are two halves of one value, and FastAPI runs `def`
# endpoints in a threadpool -- so an interleaved write can hand one request's
# Settings back beside another's Resolved. Racing two threads and hoping to
# catch it is not a test: the window is a couple of bytecodes wide and never
# lands, even with sys.setswitchinterval at a nanosecond. These assert the
# guarantee instead of fishing for the symptom -- hold the lock, and no other
# thread can complete a write.
LOCK_HELD_GRACE_S = 0.25


def test_apply_settings_completes_its_write_under_the_session_lock():
    session = StudioSession()
    finished = threading.Event()

    def worker():
        session.apply_settings({**DEFAULT_SETTINGS, "preset": "hd"})
        finished.set()

    thread = threading.Thread(target=worker, daemon=True)
    with session.lock:
        thread.start()
        assert not finished.wait(LOCK_HELD_GRACE_S), "write landed without the lock"
        assert session.settings.preset == "a3"
    thread.join(timeout=5)
    assert finished.is_set()
    assert session.settings.preset == "hd"


def test_the_settings_endpoint_serialises_concurrent_posts():
    app = create_app()
    with TestClient(app, base_url=BASE_URL) as client:
        session = get_session(app)
        answered = threading.Event()

        def worker():
            client.post("/api/settings", json={**DEFAULT_SETTINGS, "preset": "hd"})
            answered.set()

        thread = threading.Thread(target=worker, daemon=True)
        with session.lock:
            thread.start()
            assert not answered.wait(LOCK_HELD_GRACE_S), "endpoint wrote unserialised"
        thread.join(timeout=5)
        assert answered.is_set()
    assert session.settings.preset == "hd"


def test_settings_endpoint_reports_resolved_dimensions_and_captions():
    with TestClient(create_app(), base_url=BASE_URL) as client:
        payload = client.post("/api/settings", json={**DEFAULT_SETTINGS,
                                                     "city": "Venice",
                                                     "country": "Italy"}).json()
    assert payload["width_px"] == 3508 and payload["height_px"] == 4961
    assert payload["distance_caption"] == "Whole metro area — Tokyo, Mumbai"
    assert payload["fetch_radius"] == compensated_distance(18000, 16.0, 9.0)
    assert payload["loaded"] is None
