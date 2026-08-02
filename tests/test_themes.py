import pytest

from themes import (
    REQUIRED_KEYS,
    ThemeError,
    contrast_ratio,
    delta_e,
    get_available_themes,
    load_theme,
    validate_theme,
)

VALID = {
    "bg": "#F5EDE4", "text": "#8B4513", "gradient_color": "#F5EDE4",
    "water": "#A8C4C4", "parks": "#E8E0D0", "road_motorway": "#A0522D",
    "road_primary": "#B8653A", "road_secondary": "#C9846A",
    "road_tertiary": "#D9A08A", "road_residential": "#E5C4B0",
    "road_default": "#D9A08A",
}

PARKS_BG_DELTA_E_FLOOR = 15.0
PARKS_ROAD_DELTA_E_FLOOR = 10.0


def test_valid_theme_passes():
    validate_theme(VALID, "inline")


def test_missing_key_reported_by_name():
    broken = {k: v for k, v in VALID.items() if k != "water"}
    with pytest.raises(ThemeError, match="water"):
        validate_theme(broken, "inline")


def test_bad_hex_reported():
    broken = dict(VALID, bg="not-a-color")
    with pytest.raises(ThemeError, match="bg"):
        validate_theme(broken, "inline")


def test_all_errors_reported_at_once():
    broken = dict(VALID, bg="nope")
    del broken["parks"]
    with pytest.raises(ThemeError, match=r"(?s)bg.*parks|parks.*bg"):
        validate_theme(broken, "inline")


def test_extra_keys_allowed():
    validate_theme(dict(VALID, my_future_key="#000000"), "inline")


def test_all_bundled_themes_valid():
    names = get_available_themes()
    assert len(names) >= 17
    for name in names:
        theme = load_theme(name)
        assert set(REQUIRED_KEYS) <= set(theme)


def test_load_theme_fallback_for_missing_file():
    theme = load_theme("does_not_exist_xyz")
    assert theme["name"] == "Terracotta"
    # The in-code fallback mirrors terracotta.json, so it has to clear the same
    # parks floor -- the file-scanning test below never reaches this copy.
    assert delta_e(theme["parks"], theme["bg"]) >= PARKS_BG_DELTA_E_FLOOR


def test_contrast_ratio_bounds():
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0, abs=0.1)
    assert contrast_ratio("#777777", "#777777") == pytest.approx(1.0, abs=0.01)


def test_delta_e_of_identical_colours_is_zero():
    assert delta_e("#123456", "#123456") == pytest.approx(0.0)


def test_delta_e_black_to_white_is_the_full_lightness_range():
    assert delta_e("#000000", "#FFFFFF") == pytest.approx(100.0, abs=0.5)


def test_delta_e_is_symmetric():
    assert delta_e("#F5EDE4", "#CBD2AE") == pytest.approx(delta_e("#CBD2AE", "#F5EDE4"))


def test_delta_e_separates_two_near_identical_greys():
    # Terracotta's old bg/parks pair. contrast_ratio says 1.13 on a 1-21 scale,
    # a number easy to wave through; delta_e says 6, i.e. the same colour at
    # poster scale. That gap is exactly why parks needed their own metric.
    assert contrast_ratio("#F5EDE4", "#E8E0D0") < 1.2
    assert delta_e("#F5EDE4", "#E8E0D0") < 7.0


def test_every_theme_keeps_parks_visible_against_the_background():
    too_flat = []
    for name in get_available_themes():
        theme = load_theme(name)
        distance = delta_e(theme["parks"], theme["bg"])
        if distance < PARKS_BG_DELTA_E_FLOOR:
            too_flat.append(f"{name} (dE {distance:.1f})")
    assert not too_flat, "parks invisible against bg: " + ", ".join(sorted(too_flat))


def test_every_theme_keeps_residential_roads_visible_over_parks():
    # The bg floor alone is not enough: lifting parks off the background can
    # push the fill straight into the residential stroke, so roads crossing a
    # park vanish instead. Both floors have to hold at once.
    swallowed = []
    for name in get_available_themes():
        theme = load_theme(name)
        distance = delta_e(theme["parks"], theme["road_residential"])
        if distance < PARKS_ROAD_DELTA_E_FLOOR:
            swallowed.append(f"{name} (dE {distance:.1f})")
    assert not swallowed, "residential roads lost in parks: " + ", ".join(sorted(swallowed))
