import pytest

from themes import REQUIRED_KEYS, contrast_ratio, get_available_themes, load_theme

NEW_THEMES = [
    "art_deco", "nordic_light", "riso_print", "sakura", "desert_night",
    "brutalist", "deep_sea", "vaporwave_dusk", "alpine_dawn",
]


@pytest.mark.parametrize("name", NEW_THEMES)
def test_theme_exists_and_valid(name):
    # Check the file is really on disk first: load_theme() silently falls back to
    # the built-in terracotta theme for a missing file, and terracotta satisfies
    # every assertion below, so without this the test passes for absent themes.
    assert name in get_available_themes()
    theme = load_theme(name)
    assert theme.get("name"), f"{name} needs a display name"
    assert theme.get("description"), f"{name} needs a design rationale in description"
    assert set(REQUIRED_KEYS) <= set(theme)


@pytest.mark.parametrize("name", NEW_THEMES)
def test_text_contrast_wcag_aa(name):
    theme = load_theme(name)
    assert contrast_ratio(theme["text"], theme["bg"]) >= 4.5


@pytest.mark.parametrize("name", NEW_THEMES)
def test_road_hierarchy_contrast(name):
    theme = load_theme(name)
    # Motorways must stand out from the background more than residential roads do.
    motorway = contrast_ratio(theme["road_motorway"], theme["bg"])
    residential = contrast_ratio(theme["road_residential"], theme["bg"])
    assert motorway >= residential
    assert motorway >= 2.0, "motorways must be clearly visible"
    assert residential >= 1.15, "residential roads must not vanish into the background"
