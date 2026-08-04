"""Everything the UI needs once, at boot: themes, presets, fonts, recents, cache size."""

import json
import os
from pathlib import Path

import osmnx as ox

from font_management import FONTS_CACHE_DIR
from layout import LOGO_POSITIONS
from osm_fetch import CACHE_DIR
from presets import DEFAULT_DPI, PRESETS
from themes import REQUIRED_KEYS, THEMES_DIR, contrast_ratio, validate_theme
from ui.settings import DEFAULT_SETTINGS

# `maptoposter-ui` is a console script, so the cwd is wherever the user happened
# to be standing. Anchor the output folder to the repo root -- the same place the
# CLI writes to when run from a checkout -- rather than to that cwd.
POSTERS_DIR = Path(__file__).resolve().parent.parent / "posters"

# OSMnx keeps its downloaded responses in its own folder; osm_fetch has already
# placed it by the time this module is imported. Read once -- nothing moves it
# afterwards, and both the size shown and the files deleted must mean the same
# folder for the whole run.
RESPONSE_CACHE_DIR = Path(ox.settings.cache_folder)

# The only shape this app writes at the top of CACHE_DIR. Anything else in
# there belongs to whoever put it there -- $CACHE_DIR can point at a directory
# that is not ours alone, and the default sits in a checkout.
PICKLE_GLOB = "*.pkl"

# §2.2 -- three bands that map to what the file is *for*, in spec order.
PRESET_BANDS = {
    "print": ["a4", "a3", "a2", "18x24", "24x36"],
    "screen": ["mobile", "hd", "4k", "4k-portrait", "square"],
    "social": ["instagram-post", "instagram-story"],
}
PRESET_LABELS = {
    "a4": "A4", "a3": "A3", "a2": "A2", "18x24": "18×24", "24x36": "24×36",
    "mobile": "Mobile", "hd": "HD", "4k": "4K", "4k-portrait": "4K portrait",
    "square": "Square", "instagram-post": "IG post", "instagram-story": "IG story",
}

# §2.4 -- curated families that pair well and cover non-Latin scripts.
CURATED_FONTS = [
    "Roboto (bundled)", "Inter", "Playfair Display", "Libre Baskerville",
    "Space Grotesk", "DM Sans", "Cormorant Garamond", "IBM Plex Sans",
    "Noto Sans JP", "Noto Sans KR", "Noto Sans Arabic",
]

# §3.1 -- straight from the CLI's own print_examples(), each with its tuned distance.
SUGGESTIONS = [
    {"city": "Venice", "country": "Italy", "distance": 4000},
    {"city": "Paris", "country": "France", "distance": 10000},
    {"city": "Tokyo", "country": "Japan", "distance": 15000},
    {"city": "New York", "country": "USA", "distance": 12000},
    {"city": "Amsterdam", "country": "Netherlands", "distance": 6000},
]


def check_glyph_color(bg_hex: str) -> str:
    """Black or white for the selected-swatch check glyph, whichever clears best (§7)."""
    if contrast_ratio("#000000", bg_hex) >= contrast_ratio("#FFFFFF", bg_hex):
        return "#000000"
    return "#FFFFFF"


def theme_catalog() -> tuple[list[dict], list[dict]]:
    """
    (usable themes, broken files). A theme that fails validate_theme is omitted
    from the grid and reported as a footnote (§4.7) rather than crashing boot.

    The except tuple is deliberately wide. ThemeError, json.JSONDecodeError and
    UnicodeDecodeError (a latin-1 theme file) are all ValueError subclasses;
    TypeError covers a scalar at the top level, where validate_theme's
    `key not in theme` is the thing that blows up rather than the parse.
    """
    entries: list[dict] = []
    broken: list[dict] = []
    try:
        filenames = sorted(os.listdir(THEMES_DIR))
    except OSError:
        # THEMES_DIR is anchored to the repo root, so this now means the bundled
        # themes are genuinely missing rather than merely out of reach.
        return [], [{"file": str(THEMES_DIR),
                     "message": f"themes directory not found: {os.path.abspath(THEMES_DIR)}"}]
    for filename in filenames:
        if not filename.endswith(".json"):
            continue
        key = filename[:-5]
        path = os.path.join(THEMES_DIR, filename)
        try:
            with open(path, "r", encoding="utf-8") as handle:
                theme = json.load(handle)
            validate_theme(theme, filename)
        except (ValueError, TypeError, OSError) as exc:
            broken.append({"file": filename, "message": str(exc)})
            continue
        # Allowlist, not exclusion: a theme carrying author/version keys must not
        # leak them into the paint chips. validate_theme guarantees all 11 exist.
        colors = {k: theme[k] for k in REQUIRED_KEYS}
        entries.append({
            "key": key,
            "name": theme.get("name", key),
            "description": theme.get("description", ""),
            "colors": colors,
            "check_color": check_glyph_color(theme["bg"]),
        })
    return entries, broken


def preset_catalog() -> list[dict]:
    """Every preset with its band, label and true dimensions, in band order."""
    entries = []
    for band, keys in PRESET_BANDS.items():
        for key in keys:
            width_px, height_px = PRESETS[key]
            entries.append({
                "key": key,
                "label": PRESET_LABELS[key],
                "band": band,
                "width_px": width_px,
                "height_px": height_px,
                "width_in": round(width_px / DEFAULT_DPI, 2),
                "height_in": round(height_px / DEFAULT_DPI, 2),
            })
    return entries


def recent_places(limit: int = 6) -> list[dict]:
    """
    Cities with a coords_*.pkl, newest first (§3.1).

    The key is coords_{city.lower()}_{country.lower()} and cities may contain
    spaces, so the split is on the *last* underscore.

    A file that vanishes between the listing and its stat is skipped, exactly
    as in cache_size_bytes: Clear cache deletes these very pickles, and this
    runs inside /api/bootstrap -- so an unguarded stat turns a clear that lands
    during a page reload into a 500 on the request that draws the whole UI.
    """
    directory = Path(CACHE_DIR)
    if not directory.exists():
        return []
    dated = []
    for path in directory.glob("coords_*.pkl"):
        try:
            dated.append((path.stat().st_mtime, path))
        except OSError:              # deleted between the listing and the stat
            continue
    files = [path for _, path in sorted(dated, key=lambda pair: pair[0], reverse=True)]
    places = []
    for path in files[:limit]:
        stem = path.stem[len("coords_"):]
        if "_" not in stem:
            continue
        city, country = stem.rsplit("_", 1)
        places.append({"city": city.title(), "country": country.title()})
    return places


def cache_files() -> list[Path]:
    """
    Every file this app put in the cache: its pickles and the OSMnx responses.

    One definition, two callers. The number the panel shows and the set the
    Clear cache button deletes have to be the same files, or the count never
    reaches zero after a clear -- or, worse, the button promises to free bytes
    that belong to somebody else's directory.

    Deduplicated by resolved path because the response cache normally sits
    *inside* CACHE_DIR, and a file counted twice is a wrong number either way.
    """
    found: dict[Path, Path] = {}
    for path in sorted(Path(CACHE_DIR).glob(PICKLE_GLOB)):
        if path.is_file():
            found[path.resolve()] = path
    responses = Path(RESPONSE_CACHE_DIR)
    if responses.exists():
        for path in sorted(responses.rglob("*")):
            if path.is_file():
                found[path.resolve()] = path
    return list(found.values())


def cache_size_bytes() -> int:
    """Bytes this app is holding in the cache -- what Clear cache would free."""
    total = 0
    for path in cache_files():
        try:
            total += path.stat().st_size
        except OSError:              # deleted between the listing and the stat
            continue
    return total


def cached_font_families() -> list[str]:
    """
    Which curated families are already on disk (§4.6: "Cached: instant, no
    state shown").

    The panel cannot know this by itself and must not guess: showing
    "Downloading Inter…" for a family that resolves in a millisecond is a
    flicker on every re-selection. One listing of a directory that holds at
    most three files per family, read once at boot.

    Only the curated list is answered for. download_google_font lowercases the
    family and turns its spaces into underscores, which is not reversible --
    "Noto Sans JP" and "noto sans jp" are one filename -- so the cache is
    probed per known family rather than enumerated into names. A custom family
    that happens to be cached shows the downloading line for one render and
    then clears, which is the same thing that happens the first time.
    """
    try:
        present = {path.name for path in FONTS_CACHE_DIR.iterdir()}
    except OSError:              # nothing downloaded yet, or no fonts dir
        return []
    cached = []
    for family in CURATED_FONTS[1:]:                 # [0] is the bundled Roboto
        stem = f"{family.replace(' ', '_').lower()}_regular."
        if any(name.startswith(stem) for name in present):
            cached.append(family)
    return cached


def bootstrap_payload(settings: dict | None = None) -> dict:
    """
    One request, everything the UI needs before the user touches anything.

    `settings` is the live session's settings, and it is what `defaults` carries
    whenever there is a session to speak for. The panel seeds its store from
    `defaults` and posts that store straight back, so answering with the module
    values would make every reload overwrite the session with them -- dropping
    the city, the theme and, most expensively, a distance the user had tuned
    down for a distance that needs a fresh download. A session nobody has
    touched holds exactly DEFAULT_SETTINGS, so a cold boot is unchanged.
    """
    entries, broken = theme_catalog()
    return {
        "themes": entries,
        "theme_errors": broken,
        "presets": preset_catalog(),
        "fonts": list(CURATED_FONTS),
        "cached_fonts": cached_font_families(),
        "logo_positions": list(LOGO_POSITIONS),
        "suggestions": list(SUGGESTIONS),
        "recents": recent_places(),
        "cache_bytes": cache_size_bytes(),
        "posters_dir": str(POSTERS_DIR),
        "defaults": dict(DEFAULT_SETTINGS if settings is None else settings),
    }
