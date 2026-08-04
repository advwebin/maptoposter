# Design: maptoposter Studio (Local Web UI) + Rendering Fixes

Date: 2026-08-02
Status: Approved
Companion: [2026-08-02-studio-ui-ux-spec.md](2026-08-02-studio-ui-ux-spec.md) — the full UX
specification (layout, control inventory, flows, states, microcopy, visual style,
accessibility, cut list). The UX spec is normative for everything user-facing; this document
is normative for architecture, the rendering fixes, and testing.

## Goals

1. Fix the high-resolution road rendering bug and the greenery layer gaps found by
   validation (Part A).
2. A local web UI — "Studio" — for poster generation: live preview, drag-and-snap logo
   placement, every CLI capability surfaced, comprehensive yet simple (Part B).

Non-goals: hosting/multi-user serving, phone layouts, theme editor, batch queues, upstream
contribution of the UI (upstream guide prohibits UI submissions — this stays on the fork).
See UX spec §8 for the complete list of twenty deliberate exclusions.

---

## Part A — Rendering fixes (prerequisites)

Grounded in two validation reports (2026-08-02, investigator subagents; evidence renders and
measurements in the session scratchpad).

### A1. Road width scaling

Road linewidths are absolute typographic points (`get_edge_widths_by_type`: motorway 1.2 …
residential 0.4) passed unscaled to `ox.plot_graph`, while every other poster element scales
via `scale_factor = min(height_in, width_in) / 12.0`. Points are physical units, so a
9000×12000 px poster draws the same ~3.2 px stroke as a 3600×4800 one — the network visually
vanishes at large sizes and turns to mud at small ones (measured 0.4×–3.33× intended weight
across the preset table; only `a3`/`4k` near-correct).

**Fix:** compute `scale_factor` before the road draw and pass it into
`get_edge_widths_by_type(g, scale=scale_factor)`, multiplying each width. The 12×16 in
default has scale 1.0 — default output is unchanged. `--dpi` was never affected (pixel-exact
already) and stays so.

### A2. Cache-key float precision

`compensated_dist = dist * (max(h,w)/min(h,w)) / 4` enters the pickle cache key as a raw
float. `--pixels 3000x4000` computes `666.6666666666667` where the cached 12×16 entry holds
`666.6666666666666` — a refetch for the identical aspect ratio.

**Fix:** round `compensated_dist` to whole meters wherever it enters a cache key.

### A3. Greenery tag expansion

`PARK_TAGS` covers 2 of ~20 real OSM greenery tags. Measured on Venice (2 km): 433 greenery
polygons exist, 187 captured; 15 of 17 green polygons in the rendered frame are dropped.
`leisure=garden` alone is 40% of in-frame green area; `landuse=forest` + `natural=wood` —
the dominant green of typical inland cities — are absent entirely; cemeteries (often major
green areas, e.g. Venice's San Michele) render as nothing.

**Fix — new tag set:**

```python
PARK_TAGS = {
    "leisure": ["park", "garden", "nature_reserve", "recreation_ground"],
    "landuse": ["grass", "forest", "meadow", "village_green", "cemetery",
                "allotments", "orchard", "vineyard"],
    "natural": ["wood", "scrub", "heath", "grassland"],
}
```

**Explicitly excluded:** `natural=wetland`. OSMnx returns unclipped relations (Venice's
Laguna Sud is 130 km²) and parks render above water (zorder 0.8 vs 0.5) — wetland would
flood posters green.

### A4. Feature cache-key fingerprint

The feature cache key uses `"_".join(tags.keys())` — tag **values** are invisible, so A3
would be a silent no-op for anyone with a warm cache (the same latent bug shipped with the
bay/strait addition in `6bf8bf3`).

**Fix:** replace the key fragment with a short stable hash of the full tag dict
(sorted keys and values, e.g. first 8 hex chars of its SHA-1). Old entries become unreachable
and refetch once; stale `.pkl` files remain safe to delete.

### A5. Parks visibility in themes

18 of 26 themes have parks-vs-background ΔE < 12 (default `terracotta` is 5.99): even
captured parks are invisible. **Fix:** adjust the `parks` color only — no other keys — in the
affected themes, worst offenders first, preserving each theme's documented character. Target:
parks clearly distinguishable from `bg` at poster scale (guideline ΔE ≥ 15 where the theme's
character allows it). Each change visually verified with a sample render.

### Accepted compatibility break

A3 + A5 intentionally change default poster output (more, visible green). Approved by the
project owner 2026-08-02 — this supersedes the previous branch's bit-identical guarantee.
A1 changes output only for non-default sizes (that is the bug being fixed).

### Explicitly not changing

`compensated_dist`'s `/ 4` means `-d 2000` renders a ~666 m radius. Long-standing semantics
every existing poster depends on; we document it, not alter it.

**The CLI's only change outside A1–A5** (shipped): `create_map_poster.py` drops its own
`THEMES_DIR = "themes"` and imports `THEMES_DIR` from `themes.py`, which anchors it to the
module's own directory rather than the working directory. `maptoposter-ui` is a console
script, so its cwd is wherever the user was standing — the relative constant made every
bundled theme invisible from anywhere but a checkout, and `ui/catalog.py` degraded boot to a
"themes directory not found" footnote. Behavior-neutral for the CLI run from a checkout,
which is the only way it was ever run, and it makes the CLI and the UI resolve themes the
same way instead of by two constants that could drift.

---

## Part B — Studio UI

### Stack and layout on disk

- `ui/server.py` — FastAPI + uvicorn, wraps the render pipeline in-process. Python ≥ 3.11.
- `ui/static/` — `index.html`, `app.js`, `style.css` (vanilla; **no build step, no npm**).
- Entry point: `maptoposter-ui` console script (pyproject) → starts uvicorn on
  `127.0.0.1:<port>` and opens the browser. Binds localhost only.
- New deps: `fastapi`, `uvicorn`, `python-multipart` (logo upload). Added to
  `pyproject.toml` + `requirements.txt`, `uv.lock` regenerated.
- The CLI (`create_map_poster.py`) is untouched by Part B, with one one-line exception —
  the `THEMES_DIR` import, recorded under Part A's "Explicitly not changing".

### Server architecture

**Session state (in-memory, single user):** the loaded, projected graph; water and parks
GeoDataFrames; the edge-width array (theme-independent — a theme switch rebuilds only the
color array, which is what makes sub-second theme preview possible); logo bytes; current
settings.

**Render serialization:** `render.py` drives global pyplot state, which is not thread-safe.
All rendering funnels through one worker thread with a newest-wins queue: a superseded
preview request is dropped, never run. Export requests are never superseded — the one way an
export ends without a file is the server shutting down under it, and that answers with a
message saying so rather than an empty success (UX spec §3.7 has no Cancel for the same
reason: there is no endpoint that could stop one).

**One OSM job in flight, ever.** The public Overpass endpoint grants two concurrent slots
per IP and the fetch pool already uses both (`MAX_FETCH_WORKERS = 2` — never raise it). The
Map data card disables while a job runs (UX spec §3.2).

**Over-fetch so aspect changes stay local (UX spec §9.1).** `compensated_dist` depends on
aspect ratio, so naively a size-card click would change the cache key and hit the network —
wrecking the "one box owns everything that costs 20 seconds" model. The server fetches once
at the widest supported aspect (16:9 → `dist × 16/9 ÷ 4 = dist × 0.4̄`) and `get_crop_limits`
crops locally for every narrower aspect. Cost: ~78% more fetched area on first load. Win:
size, orientation, and pixel changes never touch the network. UI-created cache entries carry
the 16:9-compensated key; existing CLI cache entries refetch once from the UI.

**The over-fetch is capped, and the cap is derived rather than typed.**
`fetch_radius` never returns more than `FETCH_RADIUS_MAX_M`, which is
`ceil(MAX_MANUAL_DISTANCE_M × 16/9 ÷ 4)` = **44,445 m** — the largest distance the Area
number input accepts (100,000 m, UX spec §2.1), at the widest over-fetch aspect. The
invariant it exists to hold is:

> for every accepted distance and every size at most as wide as 16:9,
> `fetch_radius(s, size) >= compensated_distance(s.distance, w, h)`
>
> — the fetch always covers what `get_crop_limits` will crop to.

It holds because `compensated_distance` is monotone in both the distance and the aspect, so
the widest over-fetch of the largest legal distance bounds every one of them, and `ceil()`
keeps the bound on the right side of `compensated_distance`'s `round()`. **A cap below what
the accepted distance implies renders the poster's outer edges blank** — fetched less than
the frame shows — which is why the constant is computed from `MAX_MANUAL_DISTANCE_M` in the
same module rather than written down beside it, and why the invariant is pinned across the
whole preset table rather than at one point.

Aspects *wider* than 16:9 are the one documented exception: `12000x100 px` is inside every
other cap and would otherwise compute a ~3,000 km radius and hand it straight to Overpass.
Those posters get a fetch that is cropped rather than country-sized — the extreme edges of
the frame run out of roads before the download runs out of patience.

**Staleness is server-truth.** The client never hardcodes which fields are network-affecting.
Every settings diff returns a server-computed `needs_fetch` flag; the client renders the
stale banner, dirty dot, and `Load city` → `Update map` relabel from that flag alone
(UX spec §3.6, §9.2).

**`POST /api/settings` is a full replace, not a patch.** The body is coerced through
`Settings.from_payload`, which merges the request over `DEFAULT_SETTINGS` and keeps only
recognised keys — so an omitted field is not "unchanged", it is *reset to its default*.
Clients send the whole settings object, every time. The contract is total over the `Settings`
dataclass rather than a diff because a diff needs a shared notion of "unset" that JSON does
not have (`null` is a legitimate value for `preset`, `latitude`, `orientation` and
`font_family`), and because a session that is only ever assigned whole makes
`needs_fetch` a comparison between two complete states instead of an accumulation.

The consequence that makes a page reload lossless: **`/api/bootstrap`'s `defaults` key is the
live session's settings**, not the module constants. The panel seeds its store from
`defaults` and posts that store straight back on the first change — so answering with
`DEFAULT_SETTINGS` would make every reload silently overwrite the session with them, dropping
the city, the theme, and most expensively a distance the user had tuned down, for one that
needs a fresh download. A session nobody has touched holds exactly `DEFAULT_SETTINGS`, so a
cold boot is unchanged. `/api/bootstrap` is therefore a live snapshot rather than a static
catalogue, and is sent `no-store` like every other endpoint that answers with session state.

**Shutdown is bounded at three seconds; an interrupted export leaves no file.** `uvicorn.run`
sets `timeout_graceful_shutdown=3`, because an open `/api/events` stream is a response that
never completes and uvicorn waits for in-flight responses before running lifespan shutdown —
without the bound, Ctrl-C with a tab open hangs until a second Ctrl-C. But an export can take
minutes, and the render worker is a daemon thread, so a Ctrl-C mid-export genuinely cuts the
write off. `ui/export.py`'s `write_poster` is what makes that safe: `fig.savefig` writes to a
`.{poster name}.{unique}.part` temp file in the *same* directory, and only a successful save
is promoted with `os.replace`, which is atomic within a filesystem. The failure mode this
rules out is the one that matters — a file at the real name, in the folder the user opens,
holding half a poster. A missing file is a failure the user can see; a truncated PNG under a
plausible name is one they find later. `BaseException` (including `KeyboardInterrupt`) also
discards the temp file on the way out, so nothing is left behind either.

### Render pipeline refactor (render.py)

`create_poster` today fetches, renders, and writes a file in one call. Split (keeping
`create_poster`'s public signature and behavior for the CLI):

- `render_poster_figure(data, options) -> Figure` — pure: takes pre-fetched
  graph/water/parks and all styling options, returns the assembled figure.
- `save_figure(fig, target, size, fmt, preview)` — writes to a path **or** a bytes buffer.
- `create_poster(...)` — unchanged wrapper: fetch → figure → save-to-file.
- The server calls fetch, figure, and save-to-bytes separately: preview = 96 DPI PNG bytes;
  export = full-resolution file in `posters/` (then offered as browser download too).

**Progress events, not stdout.** The fetch/render path gains an optional callback delivering
the real stages: `geocode_start/done{cached}`, `fetch_start`,
`fetch_layer_done{layer, cached}` (layers complete out of order — 2-worker pool truth),
`render_start{edge_count}` (feeds "Drawing 84,213 roads"), `save_start`, `done`,
`error{kind, message}`. `kind` classifies offline / throttled / generic for UX spec §4.3.
The CLI keeps its prints; callback default is None.

### HTTP surface

| Endpoint | Purpose |
|---|---|
| `GET /` | Static UI |
| `GET /api/bootstrap` | Themes (name, description, all 11 colors — feeds paint chips), presets, curated font list, recents (from `coords_*.pkl`), cache size, and `defaults` = the **live session's** settings (see above) |
| `POST /api/settings` | Full settings object → validated, stored; returns resolved dimensions, `needs_fetch`, per-field errors. Full replace: an omitted field resets to its default |
| `POST /api/load` | Start the OSM job for current settings (409 if one runs) |
| `GET /api/events` | SSE stream of progress events |
| `POST /api/preview` | Render current settings at 96 DPI from session data → PNG bytes (newest-wins) |
| `POST /api/logo` | Upload logo (PNG/JPEG, size checks per UX spec §4.5); `DELETE` removes |
| `POST /api/export` | Full-resolution render to `posters/`; progress via SSE; returns filename + size |
| `GET /api/download/{name}` | Browser-download an exported file (path-confined to `posters/`) |
| `POST /api/cache/clear` | Clear pickle + response caches |

The placeholder poster (empty state, UX spec §3.1) is rendered by the same pipeline with an
empty road graph — real typography, real theme colors, no fake roads.

### Frontend

Single-page vanilla JS, one state object, unidirectional: control change → `POST /api/settings`
→ server verdict (`needs_fetch`, resolved dims, errors) → DOM update → debounced (180 ms)
preview request when local. All visual/interaction specifics — layout regions, three-tier
disclosure, paint-chip construction, drag-and-snap mechanics with six live anchor targets,
staleness treatments, progress list, palette/type/motion tokens, ARIA contracts — are
normative in the UX spec §§1–7. Implementation follows it verbatim; deviations require a
spec edit first.

### Error handling

Server: every endpoint returns structured errors `{field?, kind, message}`; messages are the
verbatim strings from UX spec §5. Geocode failure attaches to the country field; fetch
failures classify offline/throttled/generic; partial data (water/parks `None`) is a
non-blocking notice with a retry that refetches only the feature layers. Uncaught render
exceptions surface as a generic stage error, never a silent hang.

### Testing

- **Part A unit tests:** width scaling (table of size → expected multiplier; default = 1.0),
  cache-key rounding, tag fingerprint (value change ⇒ new key), new PARK_TAGS contents,
  wetland exclusion. Theme A5 changes verified by contrast assertions
  (parks vs bg distance floor) added to the theme test suite.
- **Server tests:** pytest + FastAPI TestClient, pipeline mocked — settings validation
  matrix (caps, DPI, pixel/inch precedence), `needs_fetch` truth table, over-fetch key math,
  newest-wins queue behavior, logo upload validation, export path confinement.
- **Frontend:** no JS framework, no npm; correctness rides on server tests, a stubbed-DOM
  boot harness (plain node, ~90 lines of DOM/fetch/EventSource stubs that execute `boot()`
  and fail on unresolved symbols or boot-order regressions — added after `node --check`
  passed a file that could not boot), and one scripted browser smoke test (chrome-devtools:
  load app, set city from a cached fixture, switch theme, drag logo, export) at the end of
  the branch.
- **Visual verification:** before/after renders for A1 (large + small), A3/A5 (green
  visibility on default theme), plus one full Studio export compared against the CLI output
  for identical settings.

### Global constraints

- Overpass: never raise `MAX_FETCH_WORKERS`; one OSM job in flight; no cold-fetch
  benchmarking against the public endpoint.
- ODbL: attribution always renders; no toggle.
- flake8 max-line 120; mypy clean; pytest green; no new npm/node toolchain.
- The CLI's behavior changes only via A1–A5; everything else is additive.
