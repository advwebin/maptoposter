# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased] - Community Contributions

### Fixed
- **Road widths now scale with poster size** - line widths are matplotlib points
  (physical units), so a 9000×12000 px poster drew the same ~3.2 px stroke as a
  3600×4800 one and the street network visually vanished; small sizes turned to mud.
  Measured 0.4×–3.33× intended weight across the preset table. The 12×16 in default is
  unchanged (scale 1.0); `--dpi` was never affected
- **OSM cache radius is rounded to whole metres** - `--pixels 3000x4000` computed
  `666.6666666666667` where the cached 12×16 entry held `666.6666666666666`, refetching
  identical data for an identical aspect ratio. Existing cache entries with float keys
  become unreachable and refetch once
- **Greenery coverage** - `PARK_TAGS` covered 2 of ~20 real OSM greenery tags. Measured
  on Venice (2 km): 433 greenery polygons exist, 187 were captured, and 15 of the 17
  green polygons in the rendered frame were dropped. Now covers gardens, forest, wood,
  cemeteries, nature reserves, meadows, allotments, orchards, vineyards, scrub, heath and
  grassland. `natural=wetland` is deliberately excluded — it renders above water on
  unclipped relations and would flood estuary posters green
- **Feature cache key includes tag values** - the key hashed only tag *keys*, so the
  bay/strait water change in `6bf8bf3` never reached anyone with a warm cache, and the
  greenery expansion above would have been a silent no-op. All `parks_*` and `water_*`
  pickles refetch once; `graph_*` keys are unaffected
- **Parks are visible in every theme** - 18 of 26 themes painted parks within CIE76
  ΔE 12 of their background (default `terracotta` at 5.99). Only the `parks` colour
  changed in each, holding the theme's hue family; the suite now enforces ΔE ≥ 15
- **Z-order bug** - Roads now render above parks and water features (fixes [#39](https://github.com/originalankur/maptoposter/issues/39), relates to [PR #42](https://github.com/originalankur/maptoposter/pull/42))
  - Water layer: `zorder=1` → `zorder=0.5`
  - Parks layer: `zorder=2` → `zorder=0.8`
  - Roads remain at `zorder=2` (matplotlib default), ensuring proper layering
- **Text scaling for landscape orientations** - Font size now scales based on `min(height, width)` instead of just width (fixes [#112](https://github.com/originalankur/maptoposter/issues/112))
- **Corrupt cache entries** degrade to a cache miss and refetch instead of aborting the run
- **Malformed theme JSON** reports a friendly error and exits, instead of a traceback

### Added
- **maptoposter Studio** - a local web UI (`maptoposter-ui`) with a live preview, every
  CLI capability surfaced, drag-and-snap logo placement over six real anchors, 26 paint-chip
  theme swatches derived from the theme JSON, and a placeholder poster that lets you choose
  a theme and a size before any city is downloaded. FastAPI + vanilla ES modules, no build
  step, binds 127.0.0.1 only
- **Studio accepts areas past the 30 km slider** - the Area slider keeps its calibrated
  1-30 km range, but the number input beside it now takes up to 100,000 m and validation
  clamps there instead of silently snapping back to 30,000. Past 30 km the slider pins at
  its maximum while the number and the readout carry the real value, and an advisory says
  the download will take minutes and may be refused. The over-fetch cap
  (`ui.settings.FETCH_RADIUS_MAX_M`, now 44,445 m) is computed from that ceiling rather than
  typed, so the fetch always covers what the render crops to. The CLI's `--distance` never
  had a cap and is unchanged
- **Edge fade is adjustable** - the gradient scrims were fixed for the life of the CLI:
  always on, always a 4 in extent, always full alpha. They are the difference between a
  legible title and a title lying across a motorway junction — and on a sparse coastal
  poster, a smudge. Now `--no-fade`, `--fade-height PCT` (25–200, default 100) and
  `--fade-opacity PCT` (0–100, default 100), with the same three controls in Studio's Text
  group. The defaults render the previous poster exactly; wallpaper mode
  (`--text-position none`) still has no fade at all, whatever the three are set to
- **Render pipeline split** - `render_poster_figure(data, options)` and
  `save_figure(fig, target, …)`; `create_poster` is an unchanged wrapper over them
- **Progress callbacks** - `progress.emit` plus optional `progress=` on `get_coordinates`,
  `fetch_graph`, `fetch_features` and `fetch_all`, reporting real stages and classifying
  failures as offline / throttled / generic. Default `None`, so the CLI is unchanged
- **`themes.delta_e`** - CIE76 perceptual distance, the metric `contrast_ratio` cannot give
- **Output size presets** - `--preset`/`-p` with 12 named sizes (`mobile`, `hd`, `4k`,
  `4k-portrait`, `square`, `instagram-post`, `instagram-story`, `a4`, `a3`, `a2`, `18x24`,
  `24x36`), rendered at exact pixel dimensions
- **Exact pixel output** - `--pixels WxH`, plus `--dpi` (default 300) and
  `--orientation portrait|landscape` to swap a resolved size
  - Precedence: `--pixels` > `--preset` > `-W`/`-H`; `-W`/`-H` are ignored when a preset or pixel
    size is given
  - The 20-inch cap applies only to explicit `-W`/`-H`; every path is capped at 12000 px per side
    and rejected before any network access
- **Preview mode** - `--preview` renders a 96 DPI draft (PNG only) and marks the filename with
  `_preview`
- **Logo overlay** - `--logo`, `--logo-position` (six anchors, default `above-title`),
  `--logo-size` (fraction of poster width, default 0.12) and `--logo-opacity`
  - `above-title` anchors to the bottom text block; with `--text-position top` or `none` it falls
    back to a fixed position in the bottom area
- **Text placement** - `--text-position bottom|top|none`; `none` is wallpaper mode (no text block
  and no gradient fades, attribution still drawn)
- **Network type selection** - `--network-type all|drive|bike|walk`; `drive` is much faster on
  large cities
- **Nine designer themes** - `alpine_dawn`, `art_deco`, `brutalist`, `deep_sea`, `desert_night`,
  `nordic_light`, `riso_print`, `sakura`, `vaporwave_dusk` (26 themes total), each with
  WCAG-checked text/background contrast and a monotonic road hierarchy
- **Theme validation** - theme JSON must supply all 11 color keys as `#RRGGBB`; extra keys are
  allowed and preserved. Broken themes fail with a message listing every problem, before geocoding
- **Persistent OSMnx response cache** - stored in `~/.cache/maptoposter`; the `CACHE_DIR`
  environment variable relocates both the pickle cache and the response cache
- **Test suite** - `tests/` (98 pytest tests, no network access) plus a `python -m pytest -q` step
  in the PR checks workflow
- **Module split** - `presets.py`, `themes.py`, `osm_fetch.py`, `layout.py` and `render.py`;
  `create_map_poster.py` is now the CLI layer only
- **uv package manager support** ([PR #20](https://github.com/originalankur/maptoposter/pull/20))
  - Added `pyproject.toml` with project metadata and dependencies
  - Added `uv.lock` for reproducible builds
  - Added shebang to `create_map_poster.py` for direct execution
  - Updated README with uv installation instructions
- **Python version specification** - `requires-python = ">=3.11"` in pyproject.toml (fixes [#79](https://github.com/originalankur/maptoposter/issues/79))
- **Coordinate override** - `--latitude` and `--longitude` arguments to override the geocoded center point (existing from upstream PR #106, clarifies [#100](https://github.com/originalankur/maptoposter/issues/100))
  - Still requires `--city` and `--country` for display name
  - Useful for precise location control

### Changed
- **Default poster output changes on purpose** - two of the fixes above are visible on
  posters you have already made. The greenery expansion draws parks, gardens, cemeteries
  and scrub that were previously dropped, and the per-theme `parks` colour makes them
  distinguishable from the background. Same city, same command, more green, and it is
  meant to be there. README screenshots predate both and may need regenerating
- **Coordinate format** - coordinates are now unsigned with a hemisphere letter:
  `40.7128° N / 74.0060° W` (previously `-74.0060° W`)
- **Attribution typography** - the attribution scales with poster size and follows
  `--font-family`, instead of a fixed 8pt Roboto
- **Title fitting** - the title is shrunk to fit using real text measurement, replacing the
  10-character-length heuristic; long city names no longer overflow or shrink needlessly
- **Geocoding** moved from geopy to OSMnx's cached, rate-limited Nominatim wrapper — no fixed
  one-second sleep per lookup
- **Map data is fetched concurrently**, capped at 2 requests in flight because the public Overpass
  API grants 2 slots per IP. This is not guaranteed to beat sequential fetching; the dependable
  speed win is the response cache, not the threads
- **Pickle cache key format changed** (keys now carry the network type and tag set) - entries
  written by older versions are refetched once, and stale `.pkl` files can be deleted safely
- **Importing `render`** sets the matplotlib backend to `Agg` process-wide (headless rendering,
  and required for title measurement)
- **Dependencies** - osmnx 2.0.7 → 2.1.1, matplotlib 3.10.8 → 3.11.1, numpy 2.4.0 → 2.4.1,
  pillow 12.1.0 → 12.3.0, geopandas 1.1.2 → 1.1.4, pyogrio 0.12.1 → 0.13.0, requests 2.32.5 →
  2.34.2, tqdm 4.67.1 → 4.70.0, fonttools 4.61.1 → 4.63.0; `pytest==9.1.1` pinned in
  `requirements.txt`
- Updated `.gitignore` with poster outputs, Python build artifacts, IDE files, and OS-specific files

### Removed
- **geopy**, **geographiclib** and **scipy** dependencies - geocoding now goes through OSMnx

### Post-merge verification (completed 2026-08-02)

These could not be exercised while the public Overpass endpoint was unreachable from the build
environment; all three were verified once access recovered:

- [x] One fresh `--preset hd` render — Lisbon `art_deco -d 8000 --preset hd`, live fetch,
      output exactly 1920x1080
- [x] One `--network-type drive` run — Lisbon `noir --network-type drive`, fresh graph cache key,
      fetched and rendered. (Fun fact surfaced along the way: Venice fails `drive` with a clean
      "no data" error — its center genuinely has no drivable streets.)
- [x] `brutalist` and `riso_print` rendered on Lisbon (has motorways) — both accent tiers read
      exactly as designed (safety-orange / red ink on the top tier)

---

## [0.3.0] - 2026-01-27 (Maintainer: @originalankur)

### Added
- **Custom coordinates support** - `--latitude` and `--longitude` arguments ([#106](https://github.com/originalankur/maptoposter/pull/106))
- **Emerald theme** - Lush dark green aesthetic with mint accents ([#114](https://github.com/originalankur/maptoposter/pull/114))
- **GitHub Actions** - PR checks workflow ([#98](https://github.com/originalankur/maptoposter/pull/98))
- **Conflict labeling** - Auto-label PRs with merge conflicts

### Changed
- **Default theme** changed from `feature_based` to `terracotta` ([#131](https://github.com/originalankur/maptoposter/pull/131))
- **Default distance** changed from 12000m to 18000m ([#128](https://github.com/originalankur/maptoposter/pull/128))
- **Max dimensions** enforced at 20 inches for width/height (supports up to 4K resolution) ([#128](https://github.com/originalankur/maptoposter/pull/128), [#129](https://github.com/originalankur/maptoposter/pull/129))

### Removed
- `feature_based` theme ([#131](https://github.com/originalankur/maptoposter/pull/131))

### Fixed
- Cache directory handling ([#109](https://github.com/originalankur/maptoposter/pull/109))
- Dynamic font scaling based on poster width

---

## [0.2.1] - 2026-01-18 (Maintainer: @originalankur)

### Added
- **SVG/PDF export** - `--format` flag for vector output ([#57](https://github.com/originalankur/maptoposter/pull/57))
- **Variable poster dimensions** - `-W` and `-H` arguments ([#59](https://github.com/originalankur/maptoposter/pull/59))
- **Caching** - Downloaded OSM data is now cached locally
- **Rate limiting** - 0.3s delay between API requests

### Fixed
- Map warping issues with variable dimensions ([#59](https://github.com/originalankur/maptoposter/pull/59))
- Edge nodes retention for complete road networks ([#27](https://github.com/originalankur/maptoposter/pull/27))
- Point geometry filtering to prevent dots on maps
- Dynamic font size adjustment for long city names
- Nominatim timeout increased to 10 seconds

### Changed
- Graph projection to linear coordinates for proper aspect ratio
- Improved cache handling with hashed filenames and error handling

---

## [0.2.0] - 2026-01-17 (Tag: v0.2)

### Added
- Example poster images in README
- Initial theme collection

---

## [0.1.0] - 2026-01-17 (Initial Release)

### Added
- Initial maptoposter source code
- README with usage instructions
- 17 built-in themes:
  - autumn, blueprint, contrast_zones, copper_patina
  - forest, gradient_roads, japanese_ink, midnight_blue
  - monochrome_blue, neon_cyberpunk, noir, ocean
  - pastel_dream, sunset, terracotta, warm_beige
- Core features:
  - City/country based map generation
  - Customizable themes via JSON
  - Road hierarchy coloring
  - Water and park feature rendering
  - Typography with Roboto font
  - Coordinate display
  - OSM attribution
