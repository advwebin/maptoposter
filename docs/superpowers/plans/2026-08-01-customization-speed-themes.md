# Sizing Presets, Logo/Layout, Speed, Themes, Dep Refresh — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add output-size presets/pixel targets, logo + movable text block, 2–4× faster generation, theme validation + 9 new designer themes, and a dependency refresh — with unchanged default output.

**Architecture:** `create_map_poster.py` stays the CLI entry point; logic moves into five focused modules (`presets.py`, `themes.py`, `osm_fetch.py`, `layout.py`, `render.py`). Pure logic is TDD'd with pytest; rendering verified with real small renders.

**Tech Stack:** Python ≥3.11, OSMnx 2.1.1, matplotlib 3.11.1, GeoPandas 1.1.4, Pillow, pytest, uv.

**Spec:** `docs/superpowers/specs/2026-08-01-customization-speed-themes-design.md` — read it first.

## Global Constraints

- `requires-python = ">=3.11"` stays (therefore numpy stays 2.4.x, pandas stays 2.3.x).
- Backward compatibility: `python create_map_poster.py -c "Paris" -C "France"` must produce the same poster as before (terracotta, 18000 m, 12×16 in, 300 DPI, network `all`, bottom text).
- Explicit `-W/-H` keep the existing 20-inch cap + warning; preset/pixel path caps at 12000 px per side instead.
- OSM attribution text always renders (ODbL requirement) — even with `--text-position none`.
- All code passes `uv run flake8` (max-line-length 120).
- Run tests with `uv run pytest tests/ -v`.
- Commit after every task. Conventional-commit style messages (`feat:`, `refactor:`, `test:`, `chore:`, `docs:`).
- Do not commit files under `posters/`, `cache/`, or `fonts/cache/` unless the task says so.

---

### Task 1: Dependency refresh + pytest scaffold

**Files:**
- Modify: `pyproject.toml`
- Modify: `requirements.txt`
- Create: `tests/__init__.py` (empty)

**Interfaces:**
- Produces: working `uv run pytest`, upgraded pins later tasks build on.

- [ ] **Step 1: Update `pyproject.toml` dependencies**

In the `dependencies` list change only these pins:

```
"fonttools==4.63.0",
"geopandas==1.1.4",
"matplotlib==3.11.1",
"osmnx==2.1.1",
"pillow==12.3.0",
"pyogrio==0.13.0",
"requests==2.34.2",
"tqdm==4.70.0",
```

Remove the line `"scipy==1.16.3",` (not an osmnx 2.x hard dep, unused by this project). Keep `geopy`/`geographiclib` for now — removed in Task 4 with the geocoder swap.

Append to `pyproject.toml`:

```toml
[dependency-groups]
dev = [
    "pytest>=8.4",
    "flake8==7.3.0",
]
```

- [ ] **Step 2: Update `requirements.txt`**

Apply the same eight version bumps, delete the `scipy==1.16.3` line, and add a `pytest>=8.4` line (flake8 is already present).

- [ ] **Step 3: Create `tests/__init__.py`** (empty file)

- [ ] **Step 4: Lock and smoke-test**

```bash
uv lock
uv sync
uv run python -c "import create_map_poster, font_management; print('imports ok')"
uv run pytest tests/ -v   # expect: no tests ran, exit code 5 is fine
uv run flake8
```

Expected: imports ok, flake8 clean.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml requirements.txt uv.lock tests/__init__.py
git commit -m "chore: upgrade deps (osmnx 2.1.1, matplotlib 3.11.1), drop scipy, add pytest"
```

---

### Task 2: `presets.py` — size resolution

**Files:**
- Create: `presets.py`
- Test: `tests/test_presets.py`

**Interfaces:**
- Produces: `SizeSpec(width_in: float, height_in: float, dpi: int, exact_pixels: bool)` frozen dataclass; `resolve_size(preset=None, pixels=None, width_in=12.0, height_in=16.0, dpi=300, orientation=None) -> SizeSpec`; `parse_pixels(value: str) -> tuple[int, int]`; `PRESETS: dict[str, tuple[int, int]]`; constants `MAX_PIXELS_PER_SIDE = 12000`, `DEFAULT_DPI = 300`.
- Consumed by: Task 8 CLI.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_presets.py
import pytest

from presets import PRESETS, SizeSpec, parse_pixels, resolve_size


def test_default_matches_legacy():
    spec = resolve_size()
    assert spec == SizeSpec(12.0, 16.0, 300, exact_pixels=False)


def test_explicit_inches_passthrough():
    spec = resolve_size(width_in=10, height_in=20, dpi=150)
    assert (spec.width_in, spec.height_in, spec.dpi) == (10, 20, 150)
    assert spec.exact_pixels is False


def test_preset_mobile():
    spec = resolve_size(preset="mobile")
    assert spec.exact_pixels is True
    assert spec.dpi == 300
    assert spec.width_in == pytest.approx(1080 / 300)
    assert spec.height_in == pytest.approx(1920 / 300)


def test_preset_orientation_flip():
    spec = resolve_size(preset="hd", orientation="portrait")
    assert spec.width_in < spec.height_in


def test_orientation_noop_when_already_matching():
    spec = resolve_size(preset="hd", orientation="landscape")
    assert spec.width_in == pytest.approx(1920 / 300)


def test_pixels_override_preset():
    spec = resolve_size(preset="4k", pixels="100x200")
    assert spec.width_in == pytest.approx(100 / 300)
    assert spec.height_in == pytest.approx(200 / 300)


def test_pixels_with_custom_dpi():
    spec = resolve_size(pixels="960x960", dpi=96)
    assert spec.width_in == pytest.approx(10.0)


def test_parse_pixels_variants():
    assert parse_pixels("1920x1080") == (1920, 1080)
    assert parse_pixels("1920X1080") == (1920, 1080)
    assert parse_pixels("1920×1080") == (1920, 1080)


@pytest.mark.parametrize("bad", ["1920", "axb", "1920x", "0x100", "-5x100", "1x2x3"])
def test_parse_pixels_rejects(bad):
    with pytest.raises(ValueError):
        parse_pixels(bad)


def test_unknown_preset_lists_available():
    with pytest.raises(ValueError, match="mobile"):
        resolve_size(preset="bogus")


def test_pixel_cap():
    with pytest.raises(ValueError, match="12000"):
        resolve_size(pixels="13000x100")


def test_all_presets_resolve():
    for name in PRESETS:
        spec = resolve_size(preset=name)
        assert spec.width_in > 0 and spec.height_in > 0
```

- [ ] **Step 2: Run — expect failure** `uv run pytest tests/test_presets.py -v` → `ModuleNotFoundError: presets`

- [ ] **Step 3: Implement `presets.py`**

```python
"""Output size presets and resolution handling."""

from dataclasses import dataclass

MAX_PIXELS_PER_SIDE = 12000
DEFAULT_DPI = 300
DEFAULT_WIDTH_IN = 12.0
DEFAULT_HEIGHT_IN = 16.0

# name: (width_px, height_px) at DEFAULT_DPI
PRESETS = {
    "mobile": (1080, 1920),
    "hd": (1920, 1080),
    "4k": (3840, 2160),
    "4k-portrait": (2160, 3840),
    "square": (2048, 2048),
    "instagram-post": (1080, 1350),
    "instagram-story": (1080, 1920),
    "a4": (2480, 3508),
    "a3": (3508, 4961),
    "a2": (4961, 7016),
    "18x24": (5400, 7200),
    "24x36": (7200, 10800),
}


@dataclass(frozen=True)
class SizeSpec:
    """Resolved output size. exact_pixels=True means save without tight bbox."""

    width_in: float
    height_in: float
    dpi: int
    exact_pixels: bool


def parse_pixels(value: str) -> tuple[int, int]:
    """Parse a 'WIDTHxHEIGHT' pixel string, e.g. '1920x1080'."""
    parts = value.lower().replace("×", "x").split("x")
    if len(parts) != 2:
        raise ValueError(
            f"Invalid --pixels value '{value}'. Expected WIDTHxHEIGHT, e.g. 1920x1080."
        )
    try:
        width, height = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(
            f"Invalid --pixels value '{value}'. Expected WIDTHxHEIGHT, e.g. 1920x1080."
        ) from exc
    if width <= 0 or height <= 0:
        raise ValueError(f"--pixels dimensions must be positive, got '{value}'.")
    return width, height


def _apply_orientation(width, height, orientation):
    if orientation == "portrait" and width > height:
        return height, width
    if orientation == "landscape" and height > width:
        return height, width
    return width, height


def resolve_size(
    preset=None,
    pixels=None,
    width_in=DEFAULT_WIDTH_IN,
    height_in=DEFAULT_HEIGHT_IN,
    dpi=DEFAULT_DPI,
    orientation=None,
) -> SizeSpec:
    """Resolve output size. Precedence: pixels > preset > explicit inches."""
    if pixels:
        px_w, px_h = parse_pixels(pixels)
    elif preset:
        if preset not in PRESETS:
            raise ValueError(
                f"Unknown preset '{preset}'. Available: {', '.join(sorted(PRESETS))}"
            )
        px_w, px_h = PRESETS[preset]
    else:
        w, h = _apply_orientation(width_in, height_in, orientation)
        return SizeSpec(w, h, dpi, exact_pixels=False)

    px_w, px_h = _apply_orientation(px_w, px_h, orientation)
    if px_w > MAX_PIXELS_PER_SIDE or px_h > MAX_PIXELS_PER_SIDE:
        raise ValueError(
            f"Pixel size {px_w}x{px_h} exceeds the maximum of {MAX_PIXELS_PER_SIDE} px per side."
        )
    return SizeSpec(px_w / dpi, px_h / dpi, dpi, exact_pixels=True)
```

- [ ] **Step 4: Run — expect pass** `uv run pytest tests/test_presets.py -v` and `uv run flake8 presets.py`

- [ ] **Step 5: Commit**

```bash
git add presets.py tests/test_presets.py
git commit -m "feat: add size presets, pixel targets, orientation (presets.py)"
```

---

### Task 3: `themes.py` — loading + validation

**Files:**
- Create: `themes.py`
- Test: `tests/test_themes.py`
- Modify: `create_map_poster.py` (delete `get_available_themes`/`load_theme` bodies, import from `themes`)

**Interfaces:**
- Produces: `get_available_themes() -> list[str]`; `load_theme(theme_name="terracotta") -> dict`; `validate_theme(theme: dict, source: str) -> None` (raises `ThemeError`); `contrast_ratio(hex_a: str, hex_b: str) -> float` (WCAG); `REQUIRED_KEYS: tuple[str, ...]`; `THEMES_DIR = "themes"`.
- Consumed by: Tasks 7, 8, 9.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_themes.py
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
```

- [ ] **Step 2: Run — expect failure** `uv run pytest tests/test_themes.py -v`

- [ ] **Step 3: Implement `themes.py`**

Move `get_available_themes()` and `load_theme()` from `create_map_poster.py` (lines 161–207) verbatim, then add validation. Full module:

```python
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
```

- [ ] **Step 4: Wire `create_map_poster.py`**

Delete `get_available_themes()` and `load_theme()` (lines 161–207) and the import of `json` if now unused. Add `from themes import get_available_themes, load_theme` near the other imports. The `THEMES_DIR` constant in `create_map_poster.py` stays only if still referenced by `list_themes()` — otherwise import it from `themes`.

- [ ] **Step 5: Run — expect pass** `uv run pytest tests/ -v && uv run flake8`

If any bundled theme fails validation (`test_all_bundled_themes_valid`), fix that theme JSON (bad hex → nearest valid 6-digit hex; missing key → copy from `road_default`) and note it in the commit message.

- [ ] **Step 6: Commit**

```bash
git add themes.py tests/test_themes.py create_map_poster.py themes/
git commit -m "feat: extract themes module with schema validation and contrast helper"
```

---

### Task 4: `osm_fetch.py` — geocoder swap, persistent cache, parallel fetch

**Files:**
- Create: `osm_fetch.py`
- Test: `tests/test_osm_fetch.py`
- Modify: `create_map_poster.py` (remove moved functions, import from `osm_fetch`)
- Modify: `pyproject.toml`, `requirements.txt` (remove `geopy`, `geographiclib`)

**Interfaces:**
- Produces: `get_coordinates(city: str, country: str) -> tuple[float, float]`; `fetch_all(point, dist, network_type="all") -> tuple[MultiDiGraph | None, GeoDataFrame | None, GeoDataFrame | None]` (streets, water, parks); `fetch_graph(point, dist, network_type="all")`; `fetch_features(point, dist, tags, name)`; `cache_get`/`cache_set`/`CacheError` (moved verbatim); `WATER_TAGS`, `PARK_TAGS`.
- Consumed by: Task 7.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_osm_fetch.py
import pickle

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


def test_fetch_all_returns_triple(tmp_path, monkeypatch):
    monkeypatch.setattr(osm_fetch, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(osm_fetch, "fetch_graph", lambda p, d, network_type="all": "G")
    monkeypatch.setattr(osm_fetch, "fetch_features", lambda p, d, tags, name: name)
    graph, water, parks = osm_fetch.fetch_all((1.0, 2.0), 5000)
    assert (graph, water, parks) == ("G", "water", "parks")
```

- [ ] **Step 2: Run — expect failure** `uv run pytest tests/test_osm_fetch.py -v`

- [ ] **Step 3: Implement `osm_fetch.py`**

Move `CacheError`, `_cache_path`, `cache_get`, `cache_set` from `create_map_poster.py` (lines 36–108) verbatim, except: `_cache_path` must read the module-level `CACHE_DIR` at call time (it already does — `os.path.join(CACHE_DIR, ...)` — keep it that way so tests can monkeypatch `CACHE_DIR`). Then:

```python
"""OSM data access: geocoding, caching, and concurrent fetching."""

import os
import pickle
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import cast

import osmnx as ox
from geopandas import GeoDataFrame
from networkx import MultiDiGraph
from tqdm import tqdm

CACHE_DIR_PATH = os.environ.get("CACHE_DIR", "cache")
CACHE_DIR = Path(CACHE_DIR_PATH)
CACHE_DIR.mkdir(exist_ok=True)

# Persistent OSMnx response cache: repeat renders of the same city skip the network.
ox.settings.use_cache = True
if "CACHE_DIR" in os.environ:
    ox.settings.cache_folder = str(Path(os.environ["CACHE_DIR"]) / "osmnx")
else:
    ox.settings.cache_folder = str(Path.home() / ".cache" / "maptoposter")

WATER_TAGS = {"natural": ["water", "bay", "strait"], "waterway": "riverbank"}
PARK_TAGS = {"leisure": "park", "landuse": "grass"}

# ... CacheError, _cache_path, cache_get, cache_set moved verbatim here ...


def get_coordinates(city, country):
    """City/country -> (lat, lon) via OSMnx's cached, rate-limited Nominatim geocoder."""
    key = f"coords_{city.lower()}_{country.lower()}"
    cached = cache_get(key)
    if cached:
        print(f"✓ Using cached coordinates for {city}, {country}")
        return cached

    print("Looking up coordinates...")
    try:
        lat, lon = ox.geocoder.geocode(f"{city}, {country}")
    except Exception as e:
        raise ValueError(f"Could not find coordinates for {city}, {country}: {e}") from e

    print(f"✓ Coordinates: {lat}, {lon}")
    try:
        cache_set(key, (lat, lon))
    except CacheError as e:
        print(e)
    return (lat, lon)


def fetch_graph(point, dist, network_type="all") -> MultiDiGraph | None:
    """Fetch the street network, using the pickle cache when possible."""
    lat, lon = point
    key = f"graph_{lat}_{lon}_{dist}_{network_type}"
    cached = cache_get(key)
    if cached is not None:
        print("✓ Using cached street network")
        return cast(MultiDiGraph, cached)

    try:
        g = ox.graph_from_point(
            point, dist=dist, dist_type="bbox",
            network_type=network_type, truncate_by_edge=True,
        )
        try:
            cache_set(key, g)
        except CacheError as e:
            print(e)
        return g
    except Exception as e:
        print(f"OSMnx error while fetching graph: {e}")
        return None


def fetch_features(point, dist, tags, name) -> GeoDataFrame | None:
    """Fetch polygon features (water, parks), using the pickle cache when possible."""
    lat, lon = point
    tag_str = "_".join(tags.keys())
    key = f"{name}_{lat}_{lon}_{dist}_{tag_str}"
    cached = cache_get(key)
    if cached is not None:
        print(f"✓ Using cached {name}")
        return cast(GeoDataFrame, cached)

    try:
        data = ox.features_from_point(point, tags=tags, dist=dist)
        try:
            cache_set(key, data)
        except CacheError as e:
            print(e)
        return data
    except Exception as e:
        print(f"OSMnx error while fetching {name}: {e}")
        return None


def fetch_all(point, dist, network_type="all"):
    """Fetch streets, water, and parks concurrently. Returns (graph, water, parks)."""
    with tqdm(
        total=3,
        desc="Fetching map data",
        unit="step",
        bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt}",
    ) as pbar:
        with ThreadPoolExecutor(max_workers=2) as pool:  # Overpass grants 2 slots/IP; 3 in flight stalls
            futures = {
                pool.submit(fetch_graph, point, dist, network_type=network_type): "streets",
                pool.submit(fetch_features, point, dist, WATER_TAGS, "water"): "water",
                pool.submit(fetch_features, point, dist, PARK_TAGS, "parks"): "parks",
            }
            results = {}
            for future in as_completed(futures):
                results[futures[future]] = future.result()
                pbar.update(1)
    return results["streets"], results["water"], results["parks"]
```

Notes:
- The manual `time.sleep(1)` / `time.sleep(0.5)` / `time.sleep(0.3)` calls are gone — OSMnx rate-limits Overpass itself and the response cache removes repeat traffic.
- Old cache keys (`graph_{lat}_{lon}_{dist}` without network type) become stale; that is fine, the cache directory is disposable and gitignored.
- The geopy coroutine workaround block (create_map_poster.py lines 341–354) is deleted, not moved.

- [ ] **Step 4: Wire `create_map_poster.py`**

Delete from `create_map_poster.py`: `CacheError`, cache constants/functions, `get_coordinates`, `fetch_graph`, `fetch_features`, the geopy import (`from geopy.geocoders import Nominatim`), `import pickle`, `import asyncio`, `import time` (if now unused). Add `from osm_fetch import get_coordinates` (create_poster still calls fetch functions — until Task 7 rewires it, import `fetch_graph`/`fetch_features` too and keep `create_poster` calling them sequentially; the parallel `fetch_all` is adopted in Task 7).

- [ ] **Step 5: Remove geopy pins**

Delete `"geopy==2.4.1",` and `"geographiclib==2.1",` from `pyproject.toml`; delete `geopy==2.4.1` and `geographiclib==2.1` from `requirements.txt`. Run `uv lock && uv sync`.

- [ ] **Step 6: Run — expect pass**

```bash
uv run pytest tests/ -v && uv run flake8
uv run ./create_map_poster.py --list-themes
```

- [ ] **Step 7: Real-network smoke test (small city, small distance)**

```bash
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t blueprint -d 2000
```

Expected: poster generated in `posters/`. Second identical run must print cache-hit messages and complete in seconds.

- [ ] **Step 8: Commit**

```bash
git add osm_fetch.py tests/test_osm_fetch.py create_map_poster.py pyproject.toml requirements.txt uv.lock
git commit -m "feat: osm_fetch module - ox.geocoder, persistent osmnx cache, network-type keys; drop geopy"
```

---

### Task 5: `layout.py` — text-block layout + fit-to-width title

**Files:**
- Create: `layout.py`
- Test: `tests/test_layout.py`

**Interfaces:**
- Produces: `TextLayout(title_y, divider_y, country_y, coords_y: float, gradient_frac: float, at_top: bool)` frozen dataclass; `compute_text_layout(width_in, height_in, position="bottom") -> TextLayout | None` (None for `"none"`); `is_latin_script(text) -> bool` (moved from `create_map_poster.py`); `fit_title_size(fig, ax, text, font_path, base_size, max_width_frac=0.9) -> float`; `format_coords(lat, lon) -> str`; constants `BASE_MAIN = 60`, `BASE_SUB = 22`, `BASE_COORDS = 14`, `BASE_ATTR = 8`.
- Consumed by: Tasks 6, 7.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_layout.py
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from layout import (  # noqa: E402
    compute_text_layout,
    fit_title_size,
    format_coords,
    is_latin_script,
)


def test_legacy_12x16_bottom_positions():
    lay = compute_text_layout(12, 16, "bottom")
    assert lay.title_y == pytest.approx(0.14)
    assert lay.divider_y == pytest.approx(0.125)
    assert lay.country_y == pytest.approx(0.10)
    assert lay.coords_y == pytest.approx(0.07)
    assert lay.gradient_frac == pytest.approx(0.25)
    assert lay.at_top is False


def test_landscape_text_not_cramped():
    lay = compute_text_layout(16, 12, "bottom")
    # In a 12in-tall landscape the block keeps its physical size,
    # so fractions grow relative to the 12x16 portrait values.
    assert lay.coords_y > 0.07
    assert lay.title_y > lay.divider_y > lay.country_y > lay.coords_y


def test_top_position_mirrors_stack():
    lay = compute_text_layout(12, 16, "top")
    assert lay.at_top is True
    assert lay.title_y > lay.divider_y > lay.country_y > lay.coords_y
    assert lay.coords_y > 0.5


def test_none_returns_none():
    assert compute_text_layout(12, 16, "none") is None


def test_gradient_bounded_by_third():
    # gradient_frac = 4*min(w,h)/(12*h) which is exactly 1/3 when h <= w
    # and strictly less when h > w — never needs an artificial cap.
    lay = compute_text_layout(19.2, 3.6, "bottom")  # extreme banner, h < w
    assert lay.gradient_frac == pytest.approx(1 / 3)
    portrait = compute_text_layout(12, 16, "bottom")
    assert portrait.gradient_frac < 1 / 3


def test_is_latin_script():
    assert is_latin_script("Paris")
    assert is_latin_script("São Paulo")
    assert not is_latin_script("東京")
    assert is_latin_script("123")


def test_format_coords_quadrants():
    assert format_coords(48.8566, 2.3522) == "48.8566° N / 2.3522° E"
    assert format_coords(-33.8688, 151.2093) == "33.8688° S / 151.2093° E"
    assert format_coords(40.7128, -74.0060) == "40.7128° N / 74.0060° W"


def test_fit_title_shrinks_long_names():
    fig, ax = plt.subplots(figsize=(12, 16))
    short = fit_title_size(fig, ax, "R  O  M  E", None, 60)
    long = fit_title_size(fig, ax, "L  L  A  N  F  A  I  R  P  W  L  L  G  W  Y  N  G  Y  L  L", None, 60)
    assert short == 60
    assert long < 60
    plt.close(fig)
```

- [ ] **Step 2: Run — expect failure** `uv run pytest tests/test_layout.py -v`

- [ ] **Step 3: Implement `layout.py`** (text part; logo added in Task 6)

```python
"""Typography layout engine: text-block placement, title fitting, logo placement."""

from dataclasses import dataclass

from matplotlib.font_manager import FontProperties

# Base font sizes at unit scale (min(width, height) == 12 in)
BASE_MAIN = 60
BASE_SUB = 22
BASE_COORDS = 14
BASE_ATTR = 8

# Vertical metrics in inches at unit scale. These reproduce the legacy
# 12x16 layout exactly: 1.12/16 = 0.07, 2.24/16 = 0.14, 4.0/16 = 0.25.
_COORDS_Y_IN = 1.12
_COUNTRY_Y_IN = 1.60
_DIVIDER_Y_IN = 2.00
_TITLE_Y_IN = 2.24
_GRADIENT_EXTENT_IN = 4.0

MAX_TITLE_WIDTH_FRAC = 0.9


@dataclass(frozen=True)
class TextLayout:
    title_y: float
    divider_y: float
    country_y: float
    coords_y: float
    gradient_frac: float
    at_top: bool


def compute_text_layout(width_in, height_in, position="bottom"):
    """Axes-fraction y positions for the text block, or None when position is 'none'.

    Metrics are defined in physical inches (scaled by min(w, h)/12) so the
    block keeps its size in landscape and non-16in-tall posters.
    """
    if position == "none":
        return None
    if position not in ("bottom", "top"):
        raise ValueError(f"Unknown text position '{position}'. Use bottom, top, or none.")

    unit = min(width_in, height_in) / 12.0
    inches = {
        "title": _TITLE_Y_IN * unit,
        "divider": _DIVIDER_Y_IN * unit,
        "country": _COUNTRY_Y_IN * unit,
        "coords": _COORDS_Y_IN * unit,
    }
    # min(w,h)/(3h): exactly 1/3 when h <= w, strictly less when h > w — no cap needed
    gradient_frac = _GRADIENT_EXTENT_IN * unit / height_in

    if position == "bottom":
        fracs = {k: v / height_in for k, v in inches.items()}
    else:
        # Mirror the stack to the top edge, keeping the title topmost.
        block_top = _TITLE_Y_IN * unit  # title's height above block origin
        fracs = {
            k: (height_in - _COORDS_Y_IN * unit - (block_top - v)) / height_in
            for k, v in inches.items()
        }
    return TextLayout(
        title_y=fracs["title"],
        divider_y=fracs["divider"],
        country_y=fracs["country"],
        coords_y=fracs["coords"],
        gradient_frac=gradient_frac,
        at_top=(position == "top"),
    )


def is_latin_script(text):
    """True if text is primarily Latin script (moved from create_map_poster.py)."""
    if not text:
        return True
    latin_count = 0
    total_alpha = 0
    for char in text:
        if char.isalpha():
            total_alpha += 1
            if ord(char) < 0x250:
                latin_count += 1
    if total_alpha == 0:
        return True
    return (latin_count / total_alpha) > 0.8


def format_coords(lat, lon):
    """Format a lat/lon pair as poster coordinate text."""
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{abs(lat):.4f}° {ns} / {abs(lon):.4f}° {ew}"


def _font(font_path, size, fallback_weight="bold"):
    if font_path:
        return FontProperties(fname=font_path, size=size)
    return FontProperties(family="monospace", weight=fallback_weight, size=size)


def fit_title_size(fig, ax, text, font_path, base_size, max_width_frac=MAX_TITLE_WIDTH_FRAC):
    """Largest font size <= base_size at which the title fits max_width_frac of the figure."""
    renderer = fig.canvas.get_renderer()
    fig_width_px = fig.get_size_inches()[0] * fig.dpi
    max_width_px = max_width_frac * fig_width_px
    size = float(base_size)
    for _ in range(8):
        probe = ax.text(0.5, -10, text, transform=ax.transAxes,
                        fontproperties=_font(font_path, size))
        width_px = probe.get_window_extent(renderer=renderer).width
        probe.remove()
        if width_px <= max_width_px or size <= 8:
            break
        size = max(size * max_width_px / width_px, 8)
    return size
```

Check the mirror math: for `top` at 12×16, title lands at `(16 - 1.12)/16 = 0.93`, coords at `(16 - 2.24)/16 = 0.86` — title topmost, same physical spacing as the bottom stack.

Wait — the test asserts `lay.title_y > lay.divider_y > ...` for top, and this formula gives title 0.93, divider `(16 - 1.12 - 0.24)/16 = 0.915`, country `(16 - 1.12 - 0.64)/16 = 0.89`, coords 0.86. Ordering holds.

- [ ] **Step 4: Run — expect pass** `uv run pytest tests/test_layout.py -v && uv run flake8 layout.py`

- [ ] **Step 5: Commit**

```bash
git add layout.py tests/test_layout.py
git commit -m "feat: layout engine - physical-inch text metrics, top/none positions, measured title fit"
```

---

### Task 6: `layout.py` — logo placement

**Files:**
- Modify: `layout.py`
- Test: `tests/test_layout.py` (append)

**Interfaces:**
- Produces: `LogoSpec(path: str, position: str = "above-title", size: float = 0.12, opacity: float = 1.0)` frozen dataclass; `LOGO_POSITIONS: tuple[str, ...]`; `compute_logo_box(position, w_frac, h_frac, title_y=None) -> tuple[float, float]` (figure-fraction lower-left corner); `place_logo(fig, spec, width_in, height_in, title_y=None) -> None`.
- Consumed by: Tasks 7, 8.

- [ ] **Step 1: Append failing tests to `tests/test_layout.py`**

```python
from PIL import Image  # noqa: E402

from layout import LogoSpec, compute_logo_box, place_logo  # noqa: E402


def test_logo_box_corners():
    x0, y0 = compute_logo_box("top-left", 0.12, 0.08)
    assert x0 == pytest.approx(0.03) and y0 == pytest.approx(1 - 0.03 - 0.08)
    x0, y0 = compute_logo_box("bottom-right", 0.12, 0.08)
    assert x0 == pytest.approx(1 - 0.03 - 0.12) and y0 == pytest.approx(0.03)
    x0, y0 = compute_logo_box("top-center", 0.12, 0.08)
    assert x0 == pytest.approx((1 - 0.12) / 2)


def test_logo_box_above_title():
    x0, y0 = compute_logo_box("above-title", 0.2, 0.1, title_y=0.14)
    assert x0 == pytest.approx(0.4)
    assert y0 == pytest.approx(0.14 + 0.035)


def test_logo_box_above_title_without_text_block():
    _, y0 = compute_logo_box("above-title", 0.2, 0.1, title_y=None)
    assert y0 == pytest.approx(0.07 + 0.035)


def test_logo_box_rejects_unknown_position():
    with pytest.raises(ValueError, match="top-left"):
        compute_logo_box("middle", 0.1, 0.1)


def test_place_logo_adds_axes(tmp_path):
    logo_path = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (255, 0, 0, 128)).save(logo_path)
    fig, ax = plt.subplots(figsize=(12, 16))
    n_axes_before = len(fig.axes)
    place_logo(fig, LogoSpec(path=str(logo_path)), 12, 16, title_y=0.14)
    assert len(fig.axes) == n_axes_before + 1
    plt.close(fig)
```

- [ ] **Step 2: Run — expect failure**

- [ ] **Step 3: Append implementation to `layout.py`**

```python
from PIL import Image  # add to imports at top

LOGO_POSITIONS = (
    "top-left", "top-center", "top-right",
    "bottom-left", "bottom-right", "above-title",
)
_LOGO_MARGIN = 0.03
_ABOVE_TITLE_GAP = 0.035


@dataclass(frozen=True)
class LogoSpec:
    path: str
    position: str = "above-title"
    size: float = 0.12
    opacity: float = 1.0


def compute_logo_box(position, w_frac, h_frac, title_y=None):
    """Figure-fraction (x0, y0) lower-left corner for a logo of w_frac x h_frac."""
    m = _LOGO_MARGIN
    if position == "top-left":
        return (m, 1 - m - h_frac)
    if position == "top-center":
        return ((1 - w_frac) / 2, 1 - m - h_frac)
    if position == "top-right":
        return (1 - m - w_frac, 1 - m - h_frac)
    if position == "bottom-left":
        return (m, m)
    if position == "bottom-right":
        return (1 - m - w_frac, m)
    if position == "above-title":
        base = title_y if title_y is not None else 0.07
        return ((1 - w_frac) / 2, base + _ABOVE_TITLE_GAP)
    raise ValueError(
        f"Unknown logo position '{position}'. Available: {', '.join(LOGO_POSITIONS)}"
    )


def place_logo(fig, spec, width_in, height_in, title_y=None):
    """Place a logo image on the figure as a dedicated inset axes (zorder above text)."""
    image = Image.open(spec.path).convert("RGBA")
    w_frac = spec.size
    h_frac = w_frac * (image.height / image.width) * (width_in / height_in)
    x0, y0 = compute_logo_box(spec.position, w_frac, h_frac, title_y)
    logo_ax = fig.add_axes((x0, y0, w_frac, h_frac), zorder=12)
    logo_ax.imshow(image, alpha=spec.opacity)
    logo_ax.axis("off")
```

- [ ] **Step 4: Run — expect pass** `uv run pytest tests/test_layout.py -v && uv run flake8 layout.py`

- [ ] **Step 5: Commit**

```bash
git add layout.py tests/test_layout.py
git commit -m "feat: logo placement - six anchor positions, size/opacity, alpha support"
```

---

### Task 7: `render.py` — assemble the pipeline; slim `create_map_poster.py`

**Files:**
- Create: `render.py`
- Modify: `create_map_poster.py` (becomes CLI-only)
- Test: `tests/test_render.py`

**Interfaces:**
- Consumes: `osm_fetch.fetch_all`, `layout.*`, `presets.SizeSpec`, theme dict from `themes.load_theme`.
- Produces: `create_poster(city, country, point, dist, output_file, output_format, theme, size, *, network_type="all", text_position="bottom", logo=None, preview=False, display_city=None, display_country=None, country_label=None, fonts=None) -> None` where `size: SizeSpec`, `logo: LogoSpec | None`. Also `get_edge_colors_by_type(g, theme)`, `get_edge_widths_by_type(g)`, `create_gradient_fade(ax, color, location="bottom", extent_frac=0.25, zorder=10)`, `get_crop_limits(g_proj, center_lat_lon, fig, dist)`.
- Consumed by: Task 8 CLI.

- [ ] **Step 1: Write failing test (pure parts)**

```python
# tests/test_render.py
import matplotlib

matplotlib.use("Agg")

import networkx as nx  # noqa: E402

from render import get_edge_colors_by_type, get_edge_widths_by_type  # noqa: E402

THEME = {
    "bg": "#FFFFFF", "text": "#000000", "gradient_color": "#FFFFFF",
    "water": "#C0C0C0", "parks": "#F0F0F0", "road_motorway": "#0A0A0A",
    "road_primary": "#1A1A1A", "road_secondary": "#2A2A2A",
    "road_tertiary": "#3A3A3A", "road_residential": "#4A4A4A",
    "road_default": "#5A5A5A",
}


def _graph(*highways):
    g = nx.MultiDiGraph()
    for i, hw in enumerate(highways):
        g.add_edge(i, i + 1, highway=hw)
    return g


def test_edge_colors_follow_hierarchy():
    g = _graph("motorway", "primary", "secondary", "tertiary", "residential", "footway")
    assert get_edge_colors_by_type(g, THEME) == [
        "#0A0A0A", "#1A1A1A", "#2A2A2A", "#3A3A3A", "#4A4A4A", "#5A5A5A",
    ]


def test_edge_colors_handle_list_highway():
    g = _graph(["motorway", "primary"])
    assert get_edge_colors_by_type(g, THEME) == ["#0A0A0A"]


def test_edge_widths_follow_hierarchy():
    g = _graph("motorway", "primary", "secondary", "tertiary", "residential")
    assert get_edge_widths_by_type(g) == [1.2, 1.0, 0.8, 0.6, 0.4]
```

- [ ] **Step 2: Run — expect failure** `uv run pytest tests/test_render.py -v`

- [ ] **Step 3: Implement `render.py`**

Move from `create_map_poster.py`, with these changes:

1. `get_edge_colors_by_type(g)` → `get_edge_colors_by_type(g, theme)` — replace every `THEME[...]` with `theme[...]`. Same for the body of `create_poster`.
2. `create_gradient_fade` gains `extent_frac=0.25`: replace the hardcoded `0.25`/`0.75` extents with `extent_frac` (`bottom`: 0 → `extent_frac`; `top`: `1 - extent_frac` → 1).
3. `get_crop_limits`, `get_edge_widths_by_type` move verbatim.
4. `create_poster` is restructured:

```python
"""Poster rendering: layer composition, typography, saving."""

import matplotlib
import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
import numpy as np
import osmnx as ox
from matplotlib.font_manager import FontProperties
from shapely.geometry import Point

from layout import (
    BASE_ATTR, BASE_COORDS, BASE_MAIN, BASE_SUB,
    compute_text_layout, fit_title_size, format_coords, is_latin_script, place_logo,
)
from osm_fetch import fetch_all

matplotlib.use("Agg")

PREVIEW_DPI = 96


# ... create_gradient_fade, get_edge_colors_by_type, get_edge_widths_by_type,
#     get_crop_limits here ...


def create_poster(
    city, country, point, dist, output_file, output_format, theme, size, *,
    network_type="all", text_position="bottom", logo=None, preview=False,
    display_city=None, display_country=None, country_label=None, fonts=None,
):
    display_city = display_city or city
    display_country = display_country or country_label or country

    print(f"\nGenerating map for {city}, {country}...")
    width, height = size.width_in, size.height_in
    compensated_dist = dist * (max(height, width) / min(height, width)) / 4

    g, water, parks = fetch_all(point, compensated_dist, network_type=network_type)
    if g is None:
        raise RuntimeError("Failed to retrieve street network data.")
    print("✓ All data retrieved successfully!")

    print("Rendering map...")
    fig, ax = plt.subplots(figsize=(width, height), facecolor=theme["bg"])
    ax.set_facecolor(theme["bg"])
    ax.set_position((0.0, 0.0, 1.0, 1.0))

    g_proj = ox.project_graph(g)

    # Water and parks polygons (same filtering/projection logic as before,
    # moved verbatim, THEME -> theme)
    ...

    edge_colors = get_edge_colors_by_type(g_proj, theme)
    edge_widths = get_edge_widths_by_type(g_proj)
    crop_xlim, crop_ylim = get_crop_limits(g_proj, point, fig, compensated_dist)
    ox.plot_graph(
        g_proj, ax=ax, bgcolor=theme["bg"], node_size=0,
        edge_color=edge_colors, edge_linewidth=edge_widths,
        show=False, close=False,
    )
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlim(crop_xlim)
    ax.set_ylim(crop_ylim)

    scale_factor = min(height, width) / 12.0
    lay = compute_text_layout(width, height, text_position)

    if lay is not None:
        # Legacy frames the poster with fades on BOTH edges; keep that for any
        # visible text block so the default render stays bit-identical.
        create_gradient_fade(ax, theme["gradient_color"], location="bottom",
                             extent_frac=lay.gradient_frac, zorder=10)
        create_gradient_fade(ax, theme["gradient_color"], location="top",
                             extent_frac=lay.gradient_frac, zorder=10)

        font_path_bold = fonts["bold"] if fonts else None
        font_path_light = fonts["light"] if fonts else None
        font_path_regular = fonts["regular"] if fonts else None

        if is_latin_script(display_city):
            title_text = "  ".join(list(display_city.upper()))
        else:
            title_text = display_city

        title_size = fit_title_size(fig, ax, title_text, font_path_bold,
                                    BASE_MAIN * scale_factor)
        # draw title, divider, country, coords at lay.title_y / lay.divider_y /
        # lay.country_y / lay.coords_y — same ax.text/ax.plot calls as the old
        # code but with y values from `lay` and sizes BASE_SUB/BASE_COORDS
        # * scale_factor; colors from theme["text"].
        ...

    # Attribution: always drawn (ODbL), bottom-right, same as before.
    ...

    if logo is not None:
        # above-title anchors to the bottom text block; with top or no text,
        # fall back to the bottom-area default (title_y=None -> 0.07 base).
        anchor_y = lay.title_y if (lay is not None and not lay.at_top) else None
        place_logo(fig, logo, width, height, title_y=anchor_y)

    print(f"Saving to {output_file}...")
    fmt = output_format.lower()
    save_kwargs = {"facecolor": theme["bg"]}
    if not size.exact_pixels:
        save_kwargs.update(bbox_inches="tight", pad_inches=0.05)
    if fmt == "png":
        save_kwargs["dpi"] = PREVIEW_DPI if preview else size.dpi
    plt.savefig(output_file, format=fmt, **save_kwargs)
    plt.close(fig)
    print(f"✓ Done! Poster saved as {output_file}")
```

The `...` sections are verbatim moves of the existing water/parks plotting (lines 573–593), text drawing (683–734, with the y coordinates and font sizes swapped as described — the divider `ax.plot` y becomes `lay.divider_y`), and attribution (736–753). The old `len(city) > 10` heuristic and the fixed `0.14/0.125/0.10/0.07` constants are deleted — `fit_title_size` and `TextLayout` replace them. `name_label` parameter is dropped (dead).

Also delete the tqdm block from the old `create_poster` — `fetch_all` owns progress now.

- [ ] **Step 4: Slim `create_map_poster.py`**

Remove everything that moved. Keep: shebang + docstring, imports (`argparse`, `sys`, `os`, `datetime`, `from font_management import load_fonts`, `from themes import ...`, `from osm_fetch import get_coordinates`, `from render import create_poster`, `from presets import resolve_size`, `from lat_lon_parser import parse`), `FONTS = load_fonts()`, `generate_output_filename`, `print_examples`, `list_themes`, and the `__main__` block. In the `__main__` block, replace the `THEME = load_theme(...)` global with a local `theme = load_theme(theme_name)` passed to `create_poster(...)`, and build `size = resolve_size(width_in=args.width, height_in=args.height)` (new flags arrive in Task 8). Pass `fonts=custom_fonts or FONTS`.

- [ ] **Step 5: Run — expect pass**

```bash
uv run pytest tests/ -v && uv run flake8
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t blueprint -d 2000
```

Expected: tests green; Venice render succeeds from cache (fast) and looks the same as the Task 4 output.

- [ ] **Step 6: Commit**

```bash
git add render.py tests/test_render.py create_map_poster.py
git commit -m "refactor: extract render module; theme as parameter; parallel fetch_all in pipeline"
```

---

### Task 8: CLI flags end-to-end + `test/all_variations.sh`

**Files:**
- Modify: `create_map_poster.py`
- Modify: `test/all_variations.sh`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: everything above.
- Produces: final CLI. New flags: `--preset`, `--pixels`, `--dpi`, `--orientation`, `--network-type`, `--preview`, `--logo`, `--logo-position`, `--logo-size`, `--logo-opacity`, `--text-position`.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_cli.py
import subprocess
import sys


def run_cli(*argv):
    return subprocess.run(
        [sys.executable, "create_map_poster.py", *argv],
        capture_output=True, text=True,
    )


def test_help_lists_new_flags():
    result = run_cli("--help")
    for flag in ("--preset", "--pixels", "--orientation", "--network-type",
                 "--preview", "--logo", "--logo-position", "--text-position"):
        assert flag in result.stdout


def test_unknown_preset_fails_fast():
    result = run_cli("-c", "Paris", "-C", "France", "--preset", "bogus")
    assert result.returncode == 1
    assert "mobile" in result.stdout + result.stderr


def test_bad_pixels_fails_fast():
    result = run_cli("-c", "Paris", "-C", "France", "--pixels", "abc")
    assert result.returncode == 1
    assert "1920x1080" in result.stdout + result.stderr


def test_missing_logo_file_fails_fast():
    result = run_cli("-c", "Paris", "-C", "France", "--logo", "no_such_file.png")
    assert result.returncode == 1
    assert "no_such_file.png" in result.stdout + result.stderr
```

(These fail fast before any network call — argument validation precedes geocoding.)

- [ ] **Step 2: Run — expect failure**

- [ ] **Step 3: Add argparse flags + wiring in `create_map_poster.py`**

```python
from presets import DEFAULT_DPI, PRESETS, resolve_size
from layout import LOGO_POSITIONS, LogoSpec

parser.add_argument("--preset", "-p", choices=sorted(PRESETS), metavar="PRESET",
                    help=f"Output size preset: {', '.join(sorted(PRESETS))}")
parser.add_argument("--pixels", type=str,
                    help="Exact pixel output, e.g. 1920x1080 (overrides --preset)")
parser.add_argument("--dpi", type=int, default=DEFAULT_DPI,
                    help=f"Output DPI (default: {DEFAULT_DPI})")
parser.add_argument("--orientation", choices=["portrait", "landscape"],
                    help="Force orientation (swaps preset/pixel dimensions if needed)")
parser.add_argument("--network-type", choices=["all", "drive", "bike", "walk"],
                    default="all",
                    help="OSM network type (drive is much faster for large cities)")
parser.add_argument("--preview", action="store_true",
                    help="Fast low-resolution draft (96 DPI, PNG only)")
parser.add_argument("--logo", type=str, help="Path to a logo image (PNG/JPEG)")
parser.add_argument("--logo-position", choices=list(LOGO_POSITIONS),
                    default="above-title", help="Logo anchor position")
parser.add_argument("--logo-size", type=float, default=0.12,
                    help="Logo width as fraction of poster width (default: 0.12)")
parser.add_argument("--logo-opacity", type=float, default=1.0,
                    help="Logo opacity 0..1 (default: 1.0)")
parser.add_argument("--text-position", choices=["bottom", "top", "none"],
                    default="bottom", help="Text block position (none = wallpaper mode)")
```

Wiring in `__main__` (after the existing width/height cap block, before geocoding):

```python
    try:
        size = resolve_size(
            preset=args.preset, pixels=args.pixels,
            width_in=args.width, height_in=args.height,
            dpi=args.dpi, orientation=args.orientation,
        )
    except ValueError as e:
        print(f"Error: {e}")
        sys.exit(1)

    logo = None
    if args.logo:
        if not os.path.isfile(args.logo):
            print(f"Error: logo file not found: {args.logo}")
            sys.exit(1)
        if not 0.0 <= args.logo_opacity <= 1.0:
            print("Error: --logo-opacity must be between 0 and 1.")
            sys.exit(1)
        logo = LogoSpec(path=args.logo, position=args.logo_position,
                        size=args.logo_size, opacity=args.logo_opacity)

    preview = args.preview
    if preview and args.format != "png":
        print("⚠ --preview only applies to PNG output; ignoring.")
        preview = False
```

`generate_output_filename` gains a `preview=False` parameter appending `_preview` before the extension. The theme loop passes `size=size, network_type=args.network_type, text_position=args.text_position, logo=logo, preview=preview` into `create_poster`.

- [ ] **Step 4: Run — expect pass** `uv run pytest tests/ -v && uv run flake8`

- [ ] **Step 5: Extend `test/all_variations.sh`**

Append cases (match the file's existing style):

```bash
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t blueprint -d 2000 --preset mobile --preview
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t noir -d 2000 --pixels 800x600 --preview
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t ocean -d 2000 --preset hd --orientation portrait --preview
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t sunset -d 2000 --network-type drive --preview
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t forest -d 2000 --text-position top --preview
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t noir -d 2000 --text-position none --preview
```

- [ ] **Step 6: End-to-end verification (network)**

```bash
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t blueprint -d 2000 --preset hd --preview
python3 -c "from PIL import Image; im = Image.open(sorted(__import__('glob').glob('posters/*preview.png'))[-1]); print(im.size)"
```

Expected: preview size ≈ (614–615, 345–346) — 1920×1080 scaled by 96/300, exact value depends on matplotlib rounding. The decisive check: run once WITHOUT `--preview` (`--preset hd`) and the printed size must be exactly (1920, 1080) — confirming exact-pixel mode (no tight-bbox drift).

- [ ] **Step 7: Commit**

```bash
git add create_map_poster.py tests/test_cli.py test/all_variations.sh
git commit -m "feat: CLI flags for presets, pixels, logo, text position, network type, preview"
```

---

### Task 9: Designer themes (senior-designer subagent) + contrast tests

**Files:**
- Create: `themes/art_deco.json`, `themes/nordic_light.json`, `themes/riso_print.json`, `themes/sakura.json`, `themes/desert_night.json`, `themes/brutalist.json`, `themes/deep_sea.json`, `themes/vaporwave_dusk.json`, `themes/alpine_dawn.json`
- Test: `tests/test_new_themes.py`

**Note for the dispatcher:** run this task's design step with a senior-designer persona (frontend-design skill if available). Palette quality is the deliverable — do not fill in arbitrary hex values just to pass tests.

- [ ] **Step 1: Write failing tests**

```python
# tests/test_new_themes.py
import pytest

from themes import REQUIRED_KEYS, contrast_ratio, get_available_themes, load_theme

NEW_THEMES = [
    "art_deco", "nordic_light", "riso_print", "sakura", "desert_night",
    "brutalist", "deep_sea", "vaporwave_dusk", "alpine_dawn",
]


@pytest.mark.parametrize("name", NEW_THEMES)
def test_theme_exists_and_valid(name):
    # load_theme falls back to terracotta for missing files, which would
    # satisfy every assertion below — pin real existence first.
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
```

- [ ] **Step 2: Run — expect failure** (files don't exist)

- [ ] **Step 3: Design the nine themes**

Design brief per theme — each JSON needs `name`, `description` (one-sentence design rationale, this is user-facing), and all `REQUIRED_KEYS`:

| Theme | Direction |
|---|---|
| `art_deco` | Gatsby-era luxury: near-black warm charcoal bg, champagne-gold road hierarchy, muted brass text |
| `nordic_light` | Scandinavian minimal: warm off-white bg, cool gray-blue roads, slate text, pale fjord water |
| `riso_print` | Risograph two-ink feel: cream paper bg, saturated blue + fluorescent-adjacent red accents |
| `sakura` | Tokyo spring: soft blush bg, plum/burgundy roads, rose water tint |
| `desert_night` | High-desert dusk: deep indigo bg, sand-to-amber road ramp, moonlit teal water |
| `brutalist` | Concrete and signal: light gray bg, near-black roads, one hard safety-orange accent (motorways) |
| `deep_sea` | Bathyal gradient: ink-navy bg, bioluminescent cyan-to-teal roads, abyssal water |
| `vaporwave_dusk` | 80s gradient haze: deep violet bg, hot-pink to cyan road ramp, chrome-lavender text |
| `alpine_dawn` | Mountain morning: pale ice-blue bg, granite roads, glacial water, forest parks |

Constraints (enforced by the tests): text/bg ≥ 4.5:1; road hierarchy monotonic-ish with motorway/bg ≥ 2.0 and residential/bg ≥ 1.15; water and parks must each be visually distinct from bg (designer judgment, verified by renders in Step 5).

- [ ] **Step 4: Run — expect pass** `uv run pytest tests/test_new_themes.py -v`

- [ ] **Step 5: Render each new theme for visual verification (network/cache)**

```bash
for t in art_deco nordic_light riso_print sakura desert_night brutalist deep_sea vaporwave_dusk alpine_dawn; do
  uv run ./create_map_poster.py -c "Venice" -C "Italy" -t "$t" -d 2000 --preview
done
```

Look at each output. Reject and re-tune any palette where roads vanish, water reads as land, or text sits uncomfortably. Iterate until all nine look intentional.

- [ ] **Step 6: Commit**

```bash
git add themes/*.json tests/test_new_themes.py
git commit -m "feat: nine designer themes with WCAG-checked palettes"
```

---

### Task 10: Verification matrix renders

**Files:**
- None created in repo (posters land in `posters/`, sample logo in scratch dir)

- [ ] **Step 1: Generate a test logo**

```bash
python3 - <<'EOF'
from PIL import Image, ImageDraw
img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.ellipse([20, 20, 380, 380], outline=(30, 30, 30, 255), width=24)
d.ellipse([140, 140, 260, 260], fill=(30, 30, 30, 255))
img.save("/tmp/test_logo.png")
EOF
```

- [ ] **Step 2: Run the matrix (uses cache where possible)**

```bash
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t noir -d 2000                                  # portrait default
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t noir -d 2000 --preset hd                      # landscape
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t ocean -d 2000 --preset square                 # square
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t blueprint -d 2000 --preset mobile --text-position none --logo /tmp/test_logo.png --logo-position bottom-right   # wallpaper + logo
uv run ./create_map_poster.py -c "Venice" -C "Italy" -t art_deco -d 2000 --logo /tmp/test_logo.png --logo-position above-title --text-position top                      # top text + logo
```

- [ ] **Step 3: Verify each output**

Check every poster: text block not clipped or overlapping the map edge fade; landscape text proportionate (not tiny/cramped); square balanced; wallpaper has attribution but no title; logo positioned as requested with transparency respected; exact pixel sizes for preset outputs (1920×1080 for hd, 1080×1920 for mobile, 2048×2048 for square).

- [ ] **Step 4: Full regression** `uv run pytest tests/ -v && uv run flake8 && bash test/all_variations.sh`

- [ ] **Step 5: Commit** (only if fixes were needed; otherwise nothing to commit)

---

### Task 11: Documentation rewrite

**Files:**
- Modify: `README.md`
- Modify: `CHANGELOG.md`

**Note for the dispatcher:** run AFTER the final review pass, per the process agreed with the user.

- [ ] **Step 1: Update README**

Rewrite affected sections: new flags in the options tables (`--preset` with full preset list + px dimensions, `--pixels`, `--dpi`, `--orientation`, `--network-type`, `--preview`, `--logo`/`--logo-position`/`--logo-size`/`--logo-opacity`, `--text-position`); replace the manual "Resolution Guide" table with preset usage; themes table gains the nine new themes; Project Structure section lists the new modules (`presets.py`, `themes.py`, `osm_fetch.py`, `layout.py`, `render.py`, `tests/`); Hacker's Guide "Key Functions" table updated to point at the new module locations; Performance Tips updated (persistent OSMnx cache, `--network-type drive`, `--preview`). Keep the existing document voice and table style.

- [ ] **Step 2: Update CHANGELOG** — add an entry for this release following the file's existing format.

- [ ] **Step 3: Verify** every documented command actually runs (`--help` output matches tables; spot-run two examples with `--preview`).

- [ ] **Step 4: Commit**

```bash
git add README.md CHANGELOG.md
git commit -m "docs: document presets, logo placement, speed flags, new themes"
```
