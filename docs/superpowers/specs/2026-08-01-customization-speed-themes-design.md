# Design: Size Presets, Logo/Text Placement, Speed, Designer Themes, Dependency Refresh

Date: 2026-08-01
Status: Approved

## Goals

1. First-class output sizing for screens and print (presets + arbitrary pixels).
2. Logo image placement and movable text block.
3. Faster end-to-end generation without changing the default data source.
4. 8–10 new designer-quality themes with theme schema validation.
5. Dependency refresh: upgrade safe pins, drop redundant deps.

Non-goals: web/desktop UI, Dockerization, new data sources (pyrosm/Overture are future options), changing default poster output for existing invocations.

## Architecture

`create_map_poster.py` remains the CLI entry point. New focused modules:

| Module | Responsibility |
|---|---|
| `presets.py` | Size preset table, `--pixels` parsing, orientation handling, precedence resolution to (width_in, height_in, dpi) |
| `layout.py` | Typography layout engine (text block position, fit-to-width title sizing), logo placement |
| `themes.py` | Theme discovery, loading, schema validation, friendly errors |
| `osm_fetch.py` | Geocoding (via `ox.geocoder`), concurrent graph/water/parks fetching, cache management |
| `render.py` | Figure assembly: layers, gradients, calls into `layout.py`, save |

`create_map_poster.py` keeps argparse, orchestration, `print_examples`, `list_themes`. Existing `font_management.py` unchanged.

## 1. Size Presets (`presets.py`)

- `--preset <name>`: `mobile` 1080×1920, `hd` 1920×1080, `4k` 3840×2160, `4k-portrait` 2160×3840, `square` 2048×2048, `instagram-post` 1080×1350, `instagram-story` 1080×1920, `a4` 2480×3508, `a3` 3508×4961, `a2` 4961×7016, `18x24` (in @300dpi), `24x36` (in @300dpi).
- `--pixels WxH` (e.g. `1920x1080`): arbitrary pixel target.
- `--dpi N` (default 300). Pixel targets convert to inches: `inches = pixels / dpi`. Screen presets ship with a sensible dpi so pixel output is exact.
- `--orientation portrait|landscape`: swaps preset/pixel dimensions if needed.
- Precedence: `--pixels` > `--preset` > `-W`/`-H` inches. Existing `-W/-H` behavior and its 20-inch cap unchanged.
- Preset/pixel paths cap by pixel count instead (12000 px per side), since memory scales with pixels, not inches. Large print presets (`a2`, `18x24`, `24x36`) internally render at width/height inches = pixels/dpi even when that exceeds 20 in — the inch cap applies only to explicit `-W/-H`.
- Output filename unchanged in format.

## 2. Layout Engine + Logo (`layout.py`)

Replaces fixed axes-fraction text placement and char-count font heuristic.

- Font sizes computed from physical poster inches (as today via scale factor) but title is measured with the actual renderer and shrunk to fit a maximum width (0.9 of poster width), replacing the `len(city) > 10` heuristic. Works for spaced Latin and non-Latin scripts.
- `--text-position bottom|top|none` (default `bottom`). The whole block moves: title, country, coordinates, divider line. Gradient fades: legacy draws fades at BOTH top and bottom as a frame — `bottom`/`top` text keep both fades (text always sits over a fade; default output stays bit-identical to pre-refactor). `none` renders no text block and no gradients (wallpaper mode).
- OSM attribution ("© OpenStreetMap contributors") always renders, bottom-right — ODbL requirement.
- `--logo <path>`: raster image (PNG/JPEG; PNG alpha respected) placed via Pillow + matplotlib.
- `--logo-position top-left|top-center|top-right|bottom-left|bottom-right|above-title` (default `above-title`).
- `--logo-size <fraction>` of poster width (default 0.12), `--logo-opacity <0..1>` (default 1.0).
- Logo z-order above gradient, below nothing (topmost with text).
- Landscape-safe: text block vertical metrics scale off poster height in inches, not hardcoded fractions tuned for 12×16.

## 3. Speed (`osm_fetch.py`)

- Geocoding: replace `geopy` Nominatim + `time.sleep(1)` with `ox.geocoder.geocode()` (same Nominatim, built-in rate limiting + response caching). Keep existing pickle coordinate cache for compatibility.
- Enable persistent OSMnx cache: `ox.settings.use_cache = True`, `ox.settings.cache_folder = ~/.cache/maptoposter` (overridable via `CACHE_DIR` env, current behavior preserved for the pickle cache).
- Concurrent fetching: graph, water, parks via `ThreadPoolExecutor(max_workers=2)`. The public Overpass API grants 2 concurrent slots per IP — a third in-flight request stalls on the status endpoint and is measured ~7× slower than sequential, so the pool is capped at 2 (graph submitted first). Wall time ≈ graph + max(water, parks) queueing instead of the full sum.
- Rate-limit sleeps only on cache miss.
- `--network-type all|drive|bike|walk` (default `all` — output unchanged by default). `drive` is 3–5× fewer edges on large metros. Cache key includes network type.
- `--preview`: renders PNG at 96 DPI, skips nothing else. Filename gains `_preview` suffix. Ignored with a warning for `svg`/`pdf` (vector formats have no DPI benefit).

## 4. Themes (`themes.py` + new theme JSONs)

- Validation on load: required keys (`bg`, `text`, `gradient_color`, `water`, `parks`, `road_motorway`, `road_primary`, `road_secondary`, `road_tertiary`, `road_residential`, `road_default`), each a valid hex color. Hand-rolled (~15 lines), no new dependency. Errors list every missing/invalid key with the theme filename.
- Unknown extra keys allowed (forward compatibility).
- 8–10 new themes authored by a senior-designer subagent with documented rationale in each JSON `description`. Direction candidates: art-deco (black/champagne gold), nordic minimal, riso print, sakura, desert night, brutalist concrete, deep-sea, vaporwave dusk, ink & vermillion, alpine dawn. Constraints per theme: road hierarchy must remain legible (motorway→residential monotonic contrast against bg), text/bg contrast ≥ 4.5:1, water/parks distinguishable from bg.
- Sample poster rendered per new theme during development for visual verification.

## 5. Dependencies

Upgrades (verified safe, PyPI as of 2026-08-01):

| Package | From | To |
|---|---|---|
| osmnx | 2.0.7 | 2.1.1 |
| matplotlib | 3.10.8 | 3.11.1 |
| geopandas | 1.1.2 | 1.1.4 |
| pillow | 12.1.0 | 12.3.0 |
| requests | 2.32.5 | 2.34.2 |
| tqdm | 4.67.1 | 4.70.0 |
| fonttools | 4.61.1 | 4.63.0 |
| pyogrio | 0.12.1 | 0.13.0 |

Holds: pandas 2.3.x (3.0 is a major with behavior changes), numpy 2.4.x (2.5 requires Python ≥3.12; project keeps `requires-python >=3.11`), shapely/pyproj/networkx already current.

Removals: `geopy`, `geographiclib` (its only dependent), `scipy` (not a hard osmnx dep, unused directly). `lat-lon-parser` stays (used by `-lat/-long`).

Update `pyproject.toml`, `requirements.txt`, and regenerate `uv.lock`.

## 6. Testing

- New `pytest` suite for pure logic: preset resolution/precedence, `--pixels` parsing, orientation, theme validation (valid/missing-key/bad-hex), layout math (positions for each text-position/logo-position combination).
- Extend `test/all_variations.sh` with new flags (preset, pixels, logo, text-position, network-type, preview).
- Verification renders: one portrait, one landscape, one square, one wallpaper (`--text-position none` + logo), one per new theme.

## Error Handling

- Bad preset name: list available presets, exit 1.
- Bad `--pixels` format: show expected `WxH` example, exit 1.
- Logo file missing/unreadable: clear error, exit 1.
- Theme validation failure: per-key errors, exit 1.
- Fetch failures: unchanged behavior (graph failure fatal, features degrade gracefully).

## Backward Compatibility

A `python create_map_poster.py -c "Paris" -C "France"` run produces the same poster as before (same defaults: terracotta, 18000 m, 12×16 in, 300 DPI, `all` network, bottom text).
