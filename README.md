# City Map Poster Generator

Generate beautiful, minimalist map posters for any city in the world.

<img src="posters/singapore_neon_cyberpunk_20260118_153328.png" width="250">
<img src="posters/dubai_midnight_blue_20260118_140807.png" width="250">

## Examples

| Country      | City           | Theme           | Poster |
|:------------:|:--------------:|:---------------:|:------:|
| USA          | San Francisco  | sunset          | <img src="posters/san_francisco_sunset_20260118_144726.png" width="250"> |
| Spain        | Barcelona      | warm_beige      | <img src="posters/barcelona_warm_beige_20260118_140048.png" width="250"> |
| Italy        | Venice         | blueprint       | <img src="posters/venice_blueprint_20260118_140505.png" width="250"> |
| Japan        | Tokyo          | japanese_ink    | <img src="posters/tokyo_japanese_ink_20260118_142446.png" width="250"> |
| India        | Mumbai         | contrast_zones  | <img src="posters/mumbai_contrast_zones_20260118_145843.png" width="250"> |
| Morocco      | Marrakech      | terracotta      | <img src="posters/marrakech_terracotta_20260118_143253.png" width="250"> |
| Singapore    | Singapore      | neon_cyberpunk  | <img src="posters/singapore_neon_cyberpunk_20260118_153328.png" width="250"> |
| Australia    | Melbourne      | forest          | <img src="posters/melbourne_forest_20260118_153446.png" width="250"> |
| UAE          | Dubai          | midnight_blue   | <img src="posters/dubai_midnight_blue_20260118_140807.png" width="250"> |
| USA          | Seattle        | emerald         | <img src="posters/seattle_emerald_20260124_162244.png" width="250"> |

## Installation

### With uv (Recommended)

Make sure [uv](https://docs.astral.sh/uv/) is installed. Running the script by prepending `uv run` automatically creates and manages a virtual environment.

```bash
# First run will automatically install dependencies
uv run ./create_map_poster.py --city "Paris" --country "France"

# Or sync dependencies explicitly first (using locked versions)
uv sync --locked
uv run ./create_map_poster.py --city "Paris" --country "France"
```

### With pip + venv

```bash
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Usage

### Generate Poster

If you're using `uv`:

```bash
uv run ./create_map_poster.py --city <city> --country <country> [options]
```

Otherwise (pip + venv):

```bash
python create_map_poster.py --city <city> --country <country> [options]
```

### Required Options

| Option | Short | Description |
|--------|-------|-------------|
| `--city` | `-c` | City name (used for geocoding) |
| `--country` | `-C` | Country name (used for geocoding) |

### Optional Flags

| Option | Short | Description | Default |
|--------|-------|-------------|---------|
| **OPTIONAL:** `--latitude` | `-lat` | Override latitude center point (use with --longitude) | |
| **OPTIONAL:** `--longitude` | `-long` | Override longitude center point (use with --latitude) | |
| **OPTIONAL:** `--country-label` | | Override country text displayed on poster | |
| **OPTIONAL:** `--theme` | `-t` | Theme name | terracotta |
| **OPTIONAL:** `--distance` | `-d` | Map radius in meters | 18000 |
| **OPTIONAL:** `--list-themes` | | List all available themes | |
| **OPTIONAL:** `--all-themes` | | Generate posters for all available themes | |
| **OPTIONAL:** `--format` | `-f` | Output format: `png`, `svg`, `pdf` | png |
| **OPTIONAL:** `--network-type` | | OSM network to fetch: `all`, `drive`, `bike`, `walk` (drive is much faster for large cities) | all |
| **OPTIONAL:** `--preview` | | Fast low-resolution draft at 96 DPI, PNG only | |
| **OPTIONAL:** `--text-position` | | Text block position: `bottom`, `top`, `none` | bottom |
| **OPTIONAL:** `--no-fade` | | Draw no edge gradients | fade on |
| **OPTIONAL:** `--fade-height` | | Fade height as a percentage of standard, 25-200 | 100 |
| **OPTIONAL:** `--fade-opacity` | | Fade strength as a percentage, 0-100 | 100 |
| **OPTIONAL:** `--width` | `-W` | Image width in inches (ignored when `--preset`/`--pixels` is given) | 12 (max: 20) |
| **OPTIONAL:** `--height` | `-H` | Image height in inches (ignored when `--preset`/`--pixels` is given) | 16 (max: 20) |
| **OPTIONAL:** `--preset` | `-p` | Named output size — see [Output Size & Resolution](#output-size--resolution) | |
| **OPTIONAL:** `--pixels` | | Exact pixel output, e.g. `1920x1080` | |
| **OPTIONAL:** `--dpi` | | Output DPI | 300 |
| **OPTIONAL:** `--orientation` | | Force `portrait` or `landscape` | |
| **OPTIONAL:** `--logo` | | Path to a logo image — see [Logo Overlay](#logo-overlay) | |
| **OPTIONAL:** `--logo-position` | | Logo anchor (six positions) | above-title |
| **OPTIONAL:** `--logo-size` | | Logo width as a fraction of poster width, 0-1 | 0.12 |
| **OPTIONAL:** `--logo-opacity` | | Logo opacity, 0-1 | 1.0 |

### Multilingual Support - i18n

Display city and country names in your language with custom fonts from google fonts:

| Option | Short | Description |
|--------|-------|-------------|
| `--display-city` | `-dc` | Custom display name for city (e.g., "東京") |
| `--display-country` | `-dC` | Custom display name for country (e.g., "日本") |
| `--font-family` | | Google Fonts family name (e.g., "Noto Sans JP") |

**Examples:**

```bash
# Japanese
python create_map_poster.py -c "Tokyo" -C "Japan" -dc "東京" -dC "日本" --font-family "Noto Sans JP"

# Korean
python create_map_poster.py -c "Seoul" -C "South Korea" -dc "서울" -dC "대한민국" --font-family "Noto Sans KR"

# Arabic
python create_map_poster.py -c "Dubai" -C "UAE" -dc "دبي" -dC "الإمارات" --font-family "Cairo"
```

**Note**: Fonts are automatically downloaded from Google Fonts and cached locally in `fonts/cache/`.

### Output Size & Resolution

Ask for a size by name instead of doing inch arithmetic:

```bash
python create_map_poster.py -c "Lisbon" -C "Portugal" --preset hd
python create_map_poster.py -c "Lisbon" -C "Portugal" --pixels 2560x1440
```

| Preset | Pixels | Best for |
|--------|--------|----------|
| `mobile` | 1080 x 1920 | Phone wallpaper |
| `hd` | 1920 x 1080 | Desktop wallpaper (1080p) |
| `4k` | 3840 x 2160 | 4K desktop wallpaper |
| `4k-portrait` | 2160 x 3840 | 4K portrait / tall displays |
| `square` | 2048 x 2048 | Square social crops |
| `instagram-post` | 1080 x 1350 | Instagram feed (4:5) |
| `instagram-story` | 1080 x 1920 | Instagram / TikTok stories |
| `a4` | 2480 x 3508 | A4 print |
| `a3` | 3508 x 4961 | A3 print |
| `a2` | 4961 x 7016 | A2 print |
| `18x24` | 5400 x 7200 | 18 x 24 inch print |
| `24x36` | 7200 x 10800 | 24 x 36 inch print |

**Precedence:** `--pixels` beats `--preset`, which beats `-W`/`-H`. When a preset or a pixel
size is given, `-W` and `-H` are ignored silently — the poster is sized from the preset alone.

**Size rules:**

- `--preset` and `--pixels` produce **exactly** the requested pixel dimensions (the tight-bbox
  crop is skipped). The `-W`/`-H` path still crops to content, so its final pixels are approximate.
- The 20-inch cap applies only to explicit `-W`/`-H`. Every path is capped at **12000 px per side**,
  so `--pixels 20000x1080` or `-W 20 --dpi 1000` is refused before any network access.
- `--dpi` (default 300) multiplies inches into pixels on the `-W`/`-H` path. With `--preset` or
  `--pixels`, the pixel count is already fixed, so `--dpi` sets the physical print size those
  pixels represent.
- `--orientation portrait|landscape` swaps the resolved width and height if they are the wrong
  way round — `--preset 4k --orientation portrait` gives 2160 x 3840.

**Drafts:** `--preview` re-renders at 96 DPI and writes `city_theme_timestamp_preview.png`. It is
PNG-only (ignored with a warning for SVG/PDF). Because it substitutes the DPI, a preview of
`--pixels 1600x1200` comes out at 512 x 384 — same framing, lower resolution.

### Logo Overlay

Drop a mark on the poster with `--logo` (PNG or JPEG, transparency preserved):

```bash
python create_map_poster.py -c "Porto" -C "Portugal" --logo assets/mark.png \
  --logo-position top-right --logo-size 0.08 --logo-opacity 0.85
```

| Option | Description | Default |
|--------|-------------|---------|
| `--logo` | Path to the image; a missing file is an error, not a warning | |
| `--logo-position` | `top-left`, `top-center`, `top-right`, `bottom-left`, `bottom-right`, `above-title` | above-title |
| `--logo-size` | Width as a fraction of poster width (height follows the image's aspect ratio) | 0.12 |
| `--logo-opacity` | 0 (invisible) to 1 (opaque) | 1.0 |

**Caveat:** `above-title` anchors to the **bottom** text block. With `--text-position top` or
`--text-position none` there is no bottom title to sit above, so the logo falls back to a fixed
position in the bottom area. Pick an explicit corner anchor in those modes.

### Text Placement & Wallpaper Mode

`--text-position` moves the city/country/coordinates block, or removes it:

| Value | Result |
|-------|--------|
| `bottom` | Default poster layout — text block at the bottom, gradient fades at both edges |
| `top` | Same block mirrored to the top edge, gradients unchanged |
| `none` | Wallpaper mode: no text block and **no gradient fades** — the map fills the frame |

The OpenStreetMap attribution is always drawn, including in wallpaper mode: the data is ODbL and
credit is required.

```bash
# 4K wallpaper, no typography
python create_map_poster.py -c "Oslo" -C "Norway" --preset 4k --text-position none -t nordic_light
```

### Edge Fade

The gradients that fade the map into the theme's `gradient_color` at the top and bottom edges
are what keep the title readable over a dense city — and what smudges a sparse coastal one.
Three flags control them:

| Option | Description | Default |
|--------|-------------|---------|
| `--no-fade` | Draw no gradients at all. The text block still prints — that is the difference between this and `--text-position none` | fade on |
| `--fade-height` | Percentage of the standard extent (4 in at the 12 in reference side), 25-200 | 100 |
| `--fade-opacity` | Percentage of full strength, 0-100. The ramp stays linear; only its maximum alpha scales | 100 |

The defaults are the fade every previous version drew, so leaving all three alone renders
exactly the poster it always did. In wallpaper mode there is no fade whatever they are set to.

```bash
# A tall, gentle scrim for a busy city
python create_map_poster.py -c "Tokyo" -C "Japan" --fade-height 150 --fade-opacity 70

# Nothing over the map at all, but keep the title
python create_map_poster.py -c "Reykjavik" -C "Iceland" --no-fade
```

### Usage Examples

#### Basic Examples

```bash
# Simple usage with default theme
python create_map_poster.py -c "Paris" -C "France"

# With custom theme and distance
python create_map_poster.py -c "New York" -C "USA" -t noir -d 12000
```

#### Multilingual Examples (Non-Latin Scripts)

Display city names in their native scripts:

```bash
# Japanese
python create_map_poster.py -c "Tokyo" -C "Japan" -dc "東京" -dC "日本" --font-family "Noto Sans JP" -t japanese_ink

# Korean
python create_map_poster.py -c "Seoul" -C "South Korea" -dc "서울" -dC "대한민국" --font-family "Noto Sans KR" -t midnight_blue

# Thai
python create_map_poster.py -c "Bangkok" -C "Thailand" -dc "กรุงเทพมหานคร" -dC "ประเทศไทย" --font-family "Noto Sans Thai" -t sunset

# Arabic
python create_map_poster.py -c "Dubai" -C "UAE" -dc "دبي" -dC "الإمارات" --font-family "Cairo" -t terracotta

# Chinese (Simplified)
python create_map_poster.py -c "Beijing" -C "China" -dc "北京" -dC "中国" --font-family "Noto Sans SC"

# Khmer
python create_map_poster.py -c "Phnom Penh" -C "Cambodia" -dc "ភ្នំពេញ" -dC "កម្ពុជា" --font-family "Noto Sans Khmer"
```

#### Advanced Examples

```bash
# Iconic grid patterns
python create_map_poster.py -c "New York" -C "USA" -t noir -d 12000           # Manhattan grid
python create_map_poster.py -c "Barcelona" -C "Spain" -t warm_beige -d 8000   # Eixample district

# Waterfront & canals
python create_map_poster.py -c "Venice" -C "Italy" -t blueprint -d 4000       # Canal network
python create_map_poster.py -c "Amsterdam" -C "Netherlands" -t ocean -d 6000  # Concentric canals
python create_map_poster.py -c "Dubai" -C "UAE" -t midnight_blue -d 15000     # Palm & coastline

# Radial patterns
python create_map_poster.py -c "Paris" -C "France" -t pastel_dream -d 10000   # Haussmann boulevards
python create_map_poster.py -c "Moscow" -C "Russia" -t noir -d 12000          # Ring roads

# Organic old cities
python create_map_poster.py -c "Tokyo" -C "Japan" -t japanese_ink -d 15000    # Dense organic streets
python create_map_poster.py -c "Marrakech" -C "Morocco" -t terracotta -d 5000 # Medina maze
python create_map_poster.py -c "Rome" -C "Italy" -t warm_beige -d 8000        # Ancient layout

# Coastal cities
python create_map_poster.py -c "San Francisco" -C "USA" -t sunset -d 10000    # Peninsula grid
python create_map_poster.py -c "Sydney" -C "Australia" -t ocean -d 12000      # Harbor city
python create_map_poster.py -c "Mumbai" -C "India" -t contrast_zones -d 18000 # Coastal peninsula

# River cities
python create_map_poster.py -c "London" -C "UK" -t noir -d 15000              # Thames curves
python create_map_poster.py -c "Budapest" -C "Hungary" -t copper_patina -d 8000  # Danube split

# Override center coordinates
python create_map_poster.py --city "New York" --country "USA" -lat 40.776676 -long -73.971321 -t noir

# List available themes
python create_map_poster.py --list-themes

# Generate posters for every theme
python create_map_poster.py -c "Tokyo" -C "Japan" --all-themes
```

#### Sizing, Speed & Branding

```bash
# Phone and desktop wallpapers, no text block
python create_map_poster.py -c "Kyoto" -C "Japan" --preset mobile --text-position none -t sakura
python create_map_poster.py -c "Chicago" -C "USA" --preset hd --text-position none -t brutalist

# Print-ready A2 at 300 DPI
python create_map_poster.py -c "Vienna" -C "Austria" --preset a2 -t art_deco

# Exact pixels for a specific screen, forced landscape
python create_map_poster.py -c "Cape Town" -C "South Africa" --pixels 2560x1440 --orientation landscape -t deep_sea

# Fast draft first, then the real render
python create_map_poster.py -c "Mumbai" -C "India" --preview -t riso_print
python create_map_poster.py -c "Mumbai" -C "India" --preset 18x24 -t riso_print

# Skip footpaths and cycleways on a huge metro (much faster)
python create_map_poster.py -c "Sao Paulo" -C "Brazil" -d 20000 --network-type drive -t desert_night

# Add a logo above the title
python create_map_poster.py -c "Reykjavik" -C "Iceland" --logo mark.png --logo-size 0.1 -t alpine_dawn
```

### Distance Guide

| Distance | Best for |
|----------|----------|
| 4000-6000m | Small/dense cities (Venice, Amsterdam center) |
| 8000-12000m | Medium cities, focused downtown (Paris, Barcelona) |
| 15000-20000m | Large metros, full city view (Tokyo, Mumbai) |

## Themes

26 themes available in `themes/` directory (`--list-themes` prints them with descriptions):

| Theme | Style |
|-------|-------|
| `gradient_roads` | Smooth gradient shading |
| `contrast_zones` | High contrast urban density |
| `noir` | Pure black background, white roads |
| `midnight_blue` | Navy background with gold roads |
| `blueprint` | Architectural blueprint aesthetic |
| `neon_cyberpunk` | Dark with electric pink/cyan |
| `warm_beige` | Vintage sepia tones |
| `pastel_dream` | Soft muted pastels |
| `japanese_ink` | Minimalist ink wash style |
| `emerald`      | Lush dark green aesthetic |
| `forest` | Deep greens and sage |
| `ocean` | Blues and teals for coastal cities |
| `terracotta` | Mediterranean warmth |
| `sunset` | Warm oranges and pinks |
| `autumn` | Seasonal burnt oranges and reds |
| `copper_patina` | Oxidized copper aesthetic |
| `monochrome_blue` | Single blue color family |
| `alpine_dawn` | Warm granite streets on ice-blue paper, glacial meltwater |
| `art_deco` | Champagne gold on black lacquer, Gatsby-era jewellery |
| `brutalist` | Three flat concrete grays, one safety-orange motorway |
| `deep_sea` | Bioluminescent cyan on ink navy, water darker than land |
| `desert_night` | Sand-to-amber roads on deep indigo, moonlit teal water |
| `nordic_light` | Cool blue-gray on warm paper white, Scandinavian restraint |
| `riso_print` | Two-ink risograph on cream, fluorescent red motorways |
| `sakura` | Plum and burgundy on blush paper, rose-tinted water |
| `vaporwave_dusk` | Hot-pink-to-cyan road ramp on violet, 80s airbrush sunset |

## Output

Posters are saved to `posters/` directory with format:

```text
{city}_{theme}_{YYYYMMDD_HHMMSS}.png
```

Draft renders made with `--preview` get a marker before the extension, so they are easy to spot
and delete next to full-resolution posters:

```text
{city}_{theme}_{YYYYMMDD_HHMMSS}_preview.png
```

## Studio (local web UI)

```bash
uv run maptoposter-ui           # opens http://127.0.0.1:8765
```

A local, single-user interface over the same pipeline. It binds localhost only, writes to
the same `posters/` folder, and shares the same `cache/`.

- **One box owns the slow part.** Every input that invalidates the OpenStreetMap download
  lives in the Map data card with `Load city` at its foot. Everything outside it — size,
  theme, text, logo, edge fade — is instant and never touches the network.
- **The Area slider stops at 30 km; the number beside it goes to 100.** The slider keeps the
  range its ticks are calibrated for; type a bigger number if you know the one you want. Past
  30 km the slider pins at its top, the readout shows the real value, and an advisory warns
  that the download takes minutes and may be refused.
- **Themes and sizes work before you load anything.** The empty state renders a real
  poster: real typography, real theme colours, real aspect ratio, no invented roads.
- **26 paint chips, not 26 renders.** Swatches are drawn from the theme JSON, so switching
  themes is a sub-second re-render rather than a fetch.
- **Drag the logo on the preview**, or use the six-cell anchor picker — same state, either
  direction, and the keyboard reaches all six.
- **Exports render fresh at full size.** The preview is a 96 DPI proxy and is never
  upscaled.

Not built, on purpose: an interactive map picker, a theme editor, batch export, accounts,
phone layouts, and fifteen other things — see
`docs/superpowers/specs/2026-08-02-studio-ui-ux-spec.md` §8.

The UI is fork-only: the upstream contributor guide asks for no web or desktop interfaces.

## Adding Custom Themes

Create a JSON file in `themes/` directory:

```json
{
  "name": "My Theme",
  "description": "Description of the theme",
  "bg": "#FFFFFF",
  "text": "#000000",
  "gradient_color": "#FFFFFF",
  "water": "#C0C0C0",
  "parks": "#F0F0F0",
  "road_motorway": "#0A0A0A",
  "road_primary": "#1A1A1A",
  "road_secondary": "#2A2A2A",
  "road_tertiary": "#3A3A3A",
  "road_residential": "#4A4A4A",
  "road_default": "#3A3A3A"
}
```

Themes are validated on load. All **11 color keys** above (`bg`, `text`, `gradient_color`,
`water`, `parks` and the six `road_*` keys) are required and must be `#RRGGBB` strings —
shorthand `#FFF`, named colors and `rgba()` are rejected. `name` and `description` are optional
but show up in `--list-themes`, and any extra keys you add are preserved for your own use.
A broken theme file fails immediately with a message listing every problem, before geocoding or
any map data is fetched.

## Project Structure

```text
map_poster/
├── create_map_poster.py    # CLI entry point: argument parsing and validation
├── presets.py              # Output size presets, pixel parsing, size resolution
├── themes.py               # Theme discovery, loading, validation, contrast math
├── osm_fetch.py            # Geocoding, caching, concurrent OSM fetching
├── layout.py               # Text-block metrics, title fitting, logo placement
├── render.py               # Poster rendering: layers, typography, saving
├── font_management.py      # Font loading and Google Fonts integration
├── ui/                     # maptoposter Studio (local web UI)
│   ├── server.py           # FastAPI routes
│   ├── session.py          # the one in-memory session: settings, fetched data, logo, jobs
│   ├── settings.py         # validation, staleness (needs_fetch), the 16:9 over-fetch radius
│   ├── catalog.py          # /api/bootstrap: themes, presets, fonts, recents, cache size
│   ├── renderqueue.py      # one render thread, newest-wins for previews
│   ├── events.py           # SSE bus
│   ├── logo.py             # upload validation
│   ├── export.py           # full-resolution write, download confinement, cache clearing
│   ├── copy.py             # every user-facing string, verbatim from the UX spec
│   └── static/             # index.html, style.css, js/ (vanilla ES modules, no build step)
├── themes/                 # Theme JSON files
├── fonts/                  # Font files
│   ├── Roboto-*.ttf        # Default Roboto fonts
│   └── cache/              # Downloaded Google Fonts (auto-generated)
├── tests/                  # pytest suite (no network access)
├── cache/                  # Cached OSM responses (auto-generated, gitignored)
├── posters/                # Generated posters
└── README.md
```


## Hacker's Guide

Quick reference for contributors who want to extend or modify the script.

### Contributors Guide

- Bug fixes are welcomed
- Don't submit user interface (web/desktop)
- Don't Dockerize for now
- If you vibe code any fix please test it and see before and after version of poster
- Before embarking on a big feature please ask in Discussions/Issue if it will be merged

### Running the Tests

The suite is offline — it never touches Nominatim or Overpass — so it is safe to run anywhere:

```bash
uv run pytest tests/ -q      # 742 tests
uv run flake8 .
```

With pip + venv, `requirements.txt` already includes `pytest` and `flake8`:

```bash
python -m pytest tests/ -q
```

Dev tooling is declared in **two** places on purpose: the `[dependency-groups] dev` group in
`pyproject.toml` (what `uv run` picks up) and `requirements.txt` (what CI and the pip path
install). Bump both when you change a pin. CI runs `python -m pytest -q` on every PR.

**Gotcha:** `themes.py` (module) and `themes/` (theme JSON directory) share a name. This works
only because the directory has no `__init__.py` — **never add one**, or `import themes` resolves
to the package instead of the module and every theme lookup breaks.

**Gotcha:** importing `render` sets the matplotlib backend to `Agg` process-wide. Rendering is
headless by design, and `fit_title_size()` needs `fig.canvas.get_renderer()` to measure text. If
you embed these modules in something that draws to a GUI backend, mind the import order.

**Gotcha:** the Studio fetches at the widest supported aspect (16:9) and crops locally,
so its cache keys differ from the CLI's for the same `--distance`. That is deliberate: it
is what makes changing the poster size free. Expect one refetch the first time you load a
city in the UI that you had previously rendered from the CLI.

### Architecture Overview

```text
┌─────────────────┐     ┌──────────────┐     ┌─────────────────┐
│   CLI Parser    │────▶│  Geocoding   │────▶│  Data Fetching  │
│   (argparse)    │     │  (Nominatim) │     │    (OSMnx)      │
│ create_map_     │     │ osm_fetch.py │     │  osm_fetch.py   │
│  poster.py      │     └──────────────┘     │  (cached, 2     │
│  + presets.py   │                          │   workers max)  │
│  + themes.py    │                          └─────────────────┘
└─────────────────┘                                  │
                        ┌──────────────┐             ▼
                        │    Output    │◀────┌─────────────────┐
                        │  (matplotlib)│     │   Rendering     │
                        │  png/svg/pdf │     │   render.py     │
                        └──────────────┘     │  + layout.py    │
                                             └─────────────────┘
```

### Modules

| Module | Responsibility |
|--------|----------------|
| `create_map_poster.py` | Argument parsing, validation, orchestration — no drawing or fetching |
| `presets.py` | `PRESETS` table, `parse_pixels()`, `resolve_size()` → immutable `SizeSpec` |
| `themes.py` | Theme discovery, JSON validation, WCAG contrast math |
| `osm_fetch.py` | Geocoding, both caches, concurrent street/water/park fetching |
| `layout.py` | Text-block metrics, title fitting, logo geometry, script detection |
| `render.py` | Figure assembly, layer z-order, typography, saving |

### Key Functions

| Function | Module | Purpose | Modify when... |
|----------|--------|---------|----------------|
| `get_coordinates()` | `osm_fetch.py` | City → lat/lon via OSMnx's cached Nominatim geocoder | Switching geocoding provider |
| `fetch_all()` | `osm_fetch.py` | Streets + water + parks, ≤2 requests in flight | Adding a fetched data layer |
| `resolve_size()` | `presets.py` | Flags → `SizeSpec` (inches, DPI, exact-pixel flag) | Adding a preset or size rule |
| `load_theme()` / `validate_theme()` | `themes.py` | JSON theme → validated dict | Adding new theme properties |
| `contrast_ratio()` | `themes.py` | WCAG ratio between two hex colors | Tightening palette checks |
| `compute_text_layout()` | `layout.py` | y positions for the text block (bottom/top/none) | Moving or adding text lines |
| `fit_title_size()` | `layout.py` | Shrinks the title until it fits 90% of the width | Changing title fitting |
| `compute_logo_box()` / `place_logo()` | `layout.py` | Logo anchor geometry and drawing | Adding a logo anchor |
| `is_latin_script()` | `layout.py` | Detects script for typography | Supporting new scripts |
| `format_coords()` | `layout.py` | `48.8566° N / 2.3522° E` | Changing coordinate format |
| `create_poster()` | `render.py` | Main rendering pipeline | Adding new map layers |
| `get_edge_colors_by_type()` | `render.py` | Road color by OSM highway tag | Changing road styling |
| `get_edge_widths_by_type()` | `render.py` | Road width by importance | Adjusting line weights |
| `create_gradient_fade()` | `render.py` | Top/bottom fade effect | Modifying gradient overlay |
| `load_fonts()` | `font_management.py` | Load custom/default fonts | Changing font loading logic |

### Rendering Layers (z-order)

```text
z=12   Logo overlay (its own inset axes)
z=11   Text labels (city, country, coords, attribution)
z=10   Gradient fades (skipped for --text-position none or --no-fade)
z=2    Roads (matplotlib default, via ox.plot_graph)
z=0.8  Parks (green polygons)
z=0.5  Water (blue polygons)
z=0    Background color
```

### OSM Highway Types → Road Hierarchy

```python
# In get_edge_colors_by_type() and get_edge_widths_by_type()
motorway, motorway_link     → Thickest (1.2), darkest
trunk, primary              → Thick (1.0)
secondary                   → Medium (0.8)
tertiary                    → Thin (0.6)
residential, living_street  → Thinnest (0.4), lightest
```

### Typography & Script Detection

The script automatically detects text scripts to apply appropriate typography:

- **Latin scripts** (English, French, Spanish, etc.): Letter spacing applied for elegant "P  A  R  I  S" effect
- **Non-Latin scripts** (Japanese, Arabic, Thai, Korean, etc.): Natural spacing for "東京" (no gaps between characters)

Script detection uses Unicode ranges (U+0000-U+024F for Latin). If >80% of alphabetic characters are Latin, spacing is applied.

### Adding New Features

**New map layer (e.g., railways):**

```python
# In osm_fetch.py, next to WATER_TAGS / PARK_TAGS:
RAILWAY_TAGS = {'railway': 'rail'}

# ...then in create_poster() (render.py), after the parks layer:
_plot_polygons(railways, ax, g_proj, theme['railway'], zorder=0.9)
```

Reuse `fetch_features()` so the new layer gets the pickle cache for free. Keep `fetch_all()` at
two concurrent workers (see Performance & Caching below) — add the tags to an existing worker
rather than raising the pool size.

**New theme property:**

1. Add to theme JSON: `"railway": "#FF0000"`
2. Use in code: `theme['railway']`
3. Extra keys pass validation untouched; add it to `REQUIRED_KEYS` in `themes.py` only if every
   theme must define it (that makes all 26 existing theme files fail until they are updated)

**New size preset:**

1. Add `"name": (width_px, height_px)` to `PRESETS` in `presets.py`
2. Keep both sides ≤ `MAX_PIXELS_PER_SIDE` (12000)
3. Add the row to the preset table in this README — `--help` picks up the name automatically

### Typography Positioning

Text positions are computed by `compute_text_layout()` in `layout.py` from physical inches scaled
by `min(width, height) / 12`, so the block keeps its size on landscape and non-16-inch posters.
On the default 12 x 16 portrait it reproduces the historical values exactly, in
`transform=ax.transAxes` (0-1 normalized) coordinates:

```text
y=0.14  City name (spaced letters for Latin scripts)
y=0.125 Decorative line
y=0.10  Country name
y=0.07  Coordinates
y=0.02  Attribution (bottom-right, always drawn)
```

With `--text-position top` the same stack is mirrored to the top edge, title topmost. With
`--text-position none` the layout is `None` and no text block (and no gradient) is drawn.
`--fade-height` scales the 4 in gradient extent before `gradient_frac` is computed; nothing in
the text block moves with it, because the four y positions are absolute inch metrics and
`gradient_frac` has exactly one consumer — `create_gradient_fade`'s `extent_frac`.

### Useful OSMnx Patterns

```python
# Get all buildings
buildings = ox.features_from_point(point, tags={'building': True}, dist=dist)

# Get specific amenities
cafes = ox.features_from_point(point, tags={'amenity': 'cafe'}, dist=dist)

# Different network types
G = ox.graph_from_point(point, dist=dist, network_type='drive')  # roads only
G = ox.graph_from_point(point, dist=dist, network_type='bike')   # bike paths
G = ox.graph_from_point(point, dist=dist, network_type='walk')   # pedestrian
```

### Performance & Caching

The dependable speed win is caching, not concurrency. Be honest about which is which:

- **Persistent OSMnx response cache.** Every HTTP response from Overpass and Nominatim is stored
  in `~/.cache/maptoposter`, so re-rendering a city you have already fetched skips the network
  entirely. Set the `CACHE_DIR` environment variable to move both caches (`$CACHE_DIR` for the
  pickle cache, `$CACHE_DIR/osmnx` for the response cache).
- **Pickle cache.** Parsed graphs and feature frames are pickled into `cache/`, keyed by center,
  distance, network type and tag set, so a repeat render skips the parse too. These files are
  written and read only by this tool; delete anything in `cache/` at any time — it is derived data
  and a corrupt entry degrades to a cache miss and refetches.
- **Geocoding** goes through OSMnx's own rate-limited Nominatim wrapper, so there is no fixed
  one-second sleep per lookup, and results are cached under `coords_*`.
- **Concurrent fetching is capped at 2** (`MAX_FETCH_WORKERS` in `osm_fetch.py`). The public
  Overpass API grants exactly 2 concurrent slots per IP; exceeding that makes OSMnx sleep per
  thread until a slot frees (measured: 3 workers took 70-79s versus 10s sequential). Even 2 is
  **not reliably faster than sequential**, because the allowance is shared with pause probes and
  shrinks as you accumulate rate-limit debt. Re-measure before assuming threads help — and do not
  raise the constant.
- **`--network-type drive`** drops footpaths, cycleways and service roads. On a large metro that
  is far fewer edges to download, parse and draw; `all` is the default because it looks denser.
- **`--preview`** renders at 96 DPI for a fast draft. Iterate on theme and distance there, then
  do the full-resolution render once.
- Large `--distance` values (>20km) are slow to download and memory heavy.

**Cache keys changed in this release** (they now carry the network type and the tag set). Entries
written by older versions no longer match and will be refetched once; stale `.pkl` files can be
deleted safely.

**Aspect ratio is part of the cache key.** The fetch radius is compensated for the viewport crop,
so switching `--preset` (or flipping `--orientation`) changes the requested distance and triggers
a fresh fetch of all three layers. Rendering the same city at the same aspect ratio — for example
every theme via `--all-themes` — reuses one cached fetch.
