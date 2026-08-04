import pytest

from themes import (
    REQUIRED_KEYS,
    ThemeError,
    contrast_ratio,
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


def test_contrast_ratio_bounds():
    assert contrast_ratio("#000000", "#FFFFFF") == pytest.approx(21.0, abs=0.1)
    assert contrast_ratio("#777777", "#777777") == pytest.approx(1.0, abs=0.01)
