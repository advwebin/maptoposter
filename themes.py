"""Theme discovery, loading, and validation."""

import json
import os
import re

THEMES_DIR = "themes"
FILE_ENCODING = "utf-8"

REQUIRED_KEYS = (
    "bg", "text", "gradient_color", "water", "parks",
    "road_motorway", "road_primary", "road_secondary",
    "road_tertiary", "road_residential", "road_default",
)

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

_FALLBACK_TERRACOTTA = {
    "name": "Terracotta",
    "description": "Mediterranean warmth - burnt orange and clay tones on cream",
    "bg": "#F5EDE4",
    "text": "#8B4513",
    "gradient_color": "#F5EDE4",
    "water": "#A8C4C4",
    "parks": "#E8E0D0",
    "road_motorway": "#A0522D",
    "road_primary": "#B8653A",
    "road_secondary": "#C9846A",
    "road_tertiary": "#D9A08A",
    "road_residential": "#E5C4B0",
    "road_default": "#D9A08A",
}


class ThemeError(ValueError):
    """Raised when a theme file fails validation."""


def get_available_themes():
    """Scans the themes directory and returns a list of available theme names."""
    if not os.path.exists(THEMES_DIR):
        os.makedirs(THEMES_DIR)
        return []

    themes = []
    for file in sorted(os.listdir(THEMES_DIR)):
        if file.endswith(".json"):
            themes.append(file[:-5])
    return themes


def validate_theme(theme, source):
    """Validate required keys and hex colors. Raises ThemeError listing every problem."""
    errors = []
    for key in REQUIRED_KEYS:
        if key not in theme:
            errors.append(f"missing key '{key}'")
        elif not isinstance(theme[key], str) or not _HEX_RE.match(theme[key]):
            errors.append(f"key '{key}' is not a #RRGGBB hex color (got {theme[key]!r})")
    if errors:
        raise ThemeError(f"Invalid theme '{source}': " + "; ".join(errors))


def load_theme(theme_name="terracotta"):
    """Load and validate a theme from the themes directory."""
    theme_file = os.path.join(THEMES_DIR, f"{theme_name}.json")

    if not os.path.exists(theme_file):
        print(f"⚠ Theme file '{theme_file}' not found. Using default terracotta theme.")
        return dict(_FALLBACK_TERRACOTTA)

    with open(theme_file, "r", encoding=FILE_ENCODING) as f:
        theme = json.load(f)
    validate_theme(theme, theme_file)
    print(f"✓ Loaded theme: {theme.get('name', theme_name)}")
    if "description" in theme:
        print(f"  {theme['description']}")
    return theme


def _relative_luminance(hex_color):
    channels = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [
        c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
        for c in channels
    ]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(hex_a, hex_b):
    """WCAG contrast ratio between two #RRGGBB colors (1.0 to 21.0)."""
    lum_a, lum_b = _relative_luminance(hex_a), _relative_luminance(hex_b)
    lighter, darker = max(lum_a, lum_b), min(lum_a, lum_b)
    return (lighter + 0.05) / (darker + 0.05)
