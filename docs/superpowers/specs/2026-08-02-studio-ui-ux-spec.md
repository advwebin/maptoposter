# maptoposter Studio — UX Specification

Local web UI for the maptoposter render pipeline.
Design spec only. No code, no repo edits.

Grounded in: `create_map_poster.py` (flag surface), `presets.py` (sizes, caps),
`themes/*.json` (26 themes, 11 colour keys + name + description), `render.py`
(pipeline stages, preview DPI, attribution), `osm_fetch.py` (cache keys, Overpass
concurrency limits), `layout.py` (6 logo anchors, text metrics),
`font_management.py` (Google Fonts download + fallback), `themes.py`
(validation, `contrast_ratio`).

---

## 0. The governing tension

The user asked for something **"comprehensive and detailed AND simple for anyone
to use."** Those pull in opposite directions on every screen. This spec resolves
them with one rule and one structure:

**The rule — one bordered box owns everything that costs 20 seconds.**
Every input that invalidates the OpenStreetMap fetch lives inside a single
card with the `Load city` button at its foot. Everything outside that card is
free and instant. A first-time user learns the entire performance model of the
app in one glance, without reading anything. That is the whole hybrid-preview
concept made physical.

**The structure — three tiers of disclosure, not two.**
1. **Visible** — city, country, distance, size, theme, text position, logo.
2. **Local disclosures** — a `+` reveal inside the group that owns it
   (coordinates inside Map data; name overrides inside Text). Used when the
   advanced control is *inseparable from its group's contract* — coordinates
   must sit inside the Load-city box or the box's promise becomes a lie.
3. **Advanced accordion** at the panel foot — only things that are both rare
   *and* independent of every group above (DPI, exact pixels, orientation lock,
   cache).

Throughout this document, decisions carry a tag:
`→ simple` (serves the newcomer), `→ comprehensive` (serves the power user),
`→ both` (rare, and worth calling out when it happens).

---

## 1. Layout

### 1.1 Regions and proportions

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│ ▚  maptoposter        Lisbon, Portugal · Terracotta · A3            ☾   ?        │ 52
├───────────────────────┬─────────────────────────────────────────────────────────┤
│                       │                                                         │
│                       │                    ┌───────────────┐                    │
│  S E T T I N G S      │                    │               │                    │
│                       │                    │               │                    │
│  380 px fixed         │                    │   P O S T E R │                    │
│  scrolls internally   │                    │               │   PREVIEW STAGE    │
│  independent of stage │                    │   fit to      │   fluid            │
│                       │                    │   stage       │   never scrolls    │
│                       │                    │               │                    │
│                       │                    └───────────────┘                    │
│                       │              Preview · 96 DPI · not export resolution   │
├───────────────────────┴─────────────────────────────────────────────────────────┤
│  [ PNG ▾ ]   A3 · 3508 × 4961 px · 300 DPI              [  Export poster  ⌘↵ ]  │ 68
└─────────────────────────────────────────────────────────────────────────────────┘
```

| Region | Size | Behaviour |
|---|---|---|
| Top bar | 52 px, full width | App mark, live context line (city · theme · size), light/dark toggle, help |
| Settings panel | 380 px fixed, left | Own scroll container; scroll position preserved across renders |
| Preview stage | fills remainder, min 640 px | Poster scaled to fit with 48 px inset; never scrolls; hosts progress + stale banner |
| Export bar | 68 px, full width | Format, resolved dimensions, export action; also the export progress and result surface |

**Why 380 px.** It is the narrowest width that fits three size-preset cards at
112 px and six theme swatches at 52 px without crowding, and it still leaves
≥ 700 px of stage at the 1100 px minimum window. Narrower and the theme grid
drops to 5 columns and the 26 themes need 6 rows; wider and the stage stops
being the obvious subject of the screen. `→ both`

**Why settings on the left, not right.** Left-to-right reading order puts cause
before effect: you change a thing, your eye travels right and lands on the
result. The export bar spans the full width underneath because export is a
property of the whole document, not of the panel. `→ simple`

**Why no right-hand inspector.** A second panel would let us split "object
properties" from "document properties" — a real pattern in Figma-class tools —
but it costs a third of the stage and forces the user to learn which panel owns
what. One panel, ordered, with disclosure. `→ simple`

### 1.2 Settings panel order and grouping rationale

The panel narrates a sentence: **where → how big → how it looks → what it says →
what's on top of it → the fiddly bits.**

```
┌──────────────────────────────────────┐
│ ╔══════════════════════════════════╗ │  ← the box that costs 20 seconds
│ ║ MAP DATA                       ● ║ │     (● = dirty indicator)
│ ║                                  ║ │
│ ║ City                             ║ │
│ ║ [ Lisbon                       ] ║ │
│ ║ Country                          ║ │
│ ║ [ Portugal                     ] ║ │
│ ║                                  ║ │
│ ║ Area                    18,000 m ║ │
│ ║ ●━━━━━━━━━━━━━━━━━━━━━━━●━━━━━━  ║ │
│ ║ 5 km    10 km   15 km    25 km   ║ │
│ ║ Whole metro area                 ║ │
│ ║                                  ║ │
│ ║ + Set coordinates manually       ║ │
│ ║ + Choose which roads to include  ║ │
│ ║                                  ║ │
│ ║ [        Load city             ] ║ │
│ ║ Takes about 20 seconds the first ║ │
│ ║ time. Cached after that.         ║ │
│ ╚══════════════════════════════════╝ │
│                                      │
│ ────────────────────────────────────  │
│ SIZE                            ⇄     │
│  Print                               │
│  ┌────┐ ┌────┐ ┌────┐                │
│  │ A4 │ │ A3 │ │ A2 │                │
│  └────┘ └▔▔▔▔┘ └────┘                │
│  ┌──────┐ ┌──────┐ ┌────────┐        │
│  │18×24 │ │24×36 │ │Custom… │        │
│  └──────┘ └──────┘ └────────┘        │
│  Screen                              │
│  ┌──────┐ ┌────┐ ┌────┐ ┌──────┐     │
│  │Mobile│ │ HD │ │ 4K │ │Square│     │
│  └──────┘ └────┘ └────┘ └──────┘     │
│  ┌────────────┐                      │
│  │4K portrait │                      │
│  └────────────┘                      │
│  Social                              │
│  ┌────────┐ ┌────────┐               │
│  │IG post │ │IG story│               │
│  └────────┘ └────────┘               │
│  3508 × 4961 px · 300 DPI            │
│                                      │
│ ────────────────────────────────────  │
│ THEME                                │
│  ▪▪▪▪▪▪   26 paint chips, 6 cols     │
│  ▪▪▪▪▪▪                              │
│  ▪▪▪▪▪▪                              │
│  ▪▪▪▪▪▪                              │
│  ▪▪                                  │
│  Terracotta                          │
│  Mediterranean warmth — burnt orange │
│  and clay tones on cream             │
│                                      │
│ ────────────────────────────────────  │
│ TEXT                                 │
│  [ Bottom │  Top  │  None ]          │
│  Font                                │
│  [ Roboto (bundled)             ▾ ]  │
│  + Rename the labels                 │
│                                      │
│ ────────────────────────────────────  │
│ LOGO                                 │
│  ┌──────────────────────────────┐    │
│  │   Drop a PNG or JPEG here    │    │
│  │        or browse             │    │
│  └──────────────────────────────┘    │
│                                      │
│ ────────────────────────────────────  │
│ › Advanced                           │
└──────────────────────────────────────┘
```

Rationale per group:

- **Map data first** because it gates everything: with no city there is nothing
  to theme. It is also the only group with a button, which visually anchors the
  "this one is different" message. `→ simple`
- **Size second, before theme.** Aspect ratio changes the crop
  (`get_crop_limits` cuts inward to the figure aspect), so what you see of the
  city depends on the size. Choosing shape before colour matches how posters are
  actually composed. `→ comprehensive`
- **Theme third** — the highest-frequency, highest-delight control, placed at
  natural mid-panel resting height so it needs no scroll at 900 px window
  height. `→ simple`
- **Text and Logo last** because they are overlay concerns; you decide them once
  the map looks right.
- **Advanced collapsed at the foot** — never auto-expands, remembers its
  expanded state across sessions. `→ comprehensive`

### 1.3 Responsive behaviour

| Window width | Behaviour |
|---|---|
| ≥ 1400 px | Panel 380. Size cards 3-col (print/social) and 4-col (screen). Themes 6-col. Stage inset 64 px. |
| 1180–1400 px | Unchanged panel; stage inset drops to 48 px. |
| 1024–1180 px | Panel 340. Size cards 3-col everywhere. Themes 5-col (6 rows). |
| 900–1024 px | Panel becomes an overlay drawer over the stage, opened by a `Settings` button in the top bar; drawer is 340 px, dismissed with Esc or a click on the stage. Export bar stays pinned. Preview never hides. |
| < 900 px | Unsupported. Full-stage message: **"maptoposter Studio needs a window at least 900 px wide."** with a subline **"Resize the window and it'll come right back."** No layout is built below this. See §8. |

Vertical: minimum useful height 620 px. Top bar and export bar are fixed; only
the settings panel scrolls. The stage always fits the poster — it never
produces a scrollbar, because a poster you have to scroll is not a preview.

---

## 2. Control inventory

Every CLI capability, its control, its tier, its default. Tier is
**P** = primary/visible, **D** = local disclosure inside its group,
**A** = Advanced accordion, **—** = deliberately not exposed (see §8).

### 2.1 Map data card (network-affecting — all of it)

| Capability | CLI | Control | Tier | Default |
|---|---|---|---|---|
| City | `--city -c` | Text input, required | P | empty |
| Country | `--country -C` | Text input, required | P | empty |
| Area radius | `--distance -d` | Slider 1,000–30,000 m step 500, paired mono number input accepting **1,000–100,000 m**, tick labels at 5/10/15/20/25 km, live zone caption | P | **18,000 m** |
| Latitude / Longitude | `--latitude --longitude` | Disclosure "Set coordinates manually" → two text inputs accepting decimal or DMS (`lat_lon_parser.parse` handles both). When filled, geocoding is skipped and the city/country fields are visibly demoted to "label only" | D | empty |
| Road network | `--network-type` | Disclosure "Choose which roads to include" → segmented: All / Driving / Cycling / Walking | D | All |

Distance zone caption (verbatim, from the CLI's own distance guide):

| Range | Caption |
|---|---|
| < 4,000 | `Just the historic core` |
| 4,000–6,999 | `Small or dense city — Venice, Amsterdam centre` |
| 7,000–12,999 | `Medium city, focused downtown — Paris, Barcelona` |
| 13,000–20,999 | `Whole metro area — Tokyo, Mumbai` |
| ≥ 21,000 | `Very large area — expect a slow first load` |

**The 18,000 m default is kept for CLI parity, with a mitigation.** It is the
slowest possible first experience (largest graph, `all` network). Rather than
silently changing it, the empty state's suggestion chips carry tuned distances,
and a nudge appears whenever `distance > 12,000 && network == All`:

> **Large area.** Switching to *Driving* roads loads several times faster and
> still reads as a city. **[Use driving roads]**

One tap applies it. Dismissible; stays dismissed for the session.
`→ both` — the newcomer gets an escape hatch, the expert keeps the default.
*Flag for the team: if telemetry ever shows first-load abandonment, revisit the
default itself.*

**The slider stops at 30 km; the number input does not.** The two controls over
this one value no longer share a range. The slider keeps 1–30 km — its ticks,
its step and its feel are calibrated for that span, and stretching it to 100 km
would make every ordinary city a thumb-width apart. The paired number input
accepts **1,000–100,000 m**, because it is the control of record for anyone who
already knows the number they want, and refusing to type 50,000 into it was a
cap on the poster rather than on the widget. `→ expert`

Above 30,000 the slider **pins at its maximum** while the number input and the
`{n} m` readout carry the true value. That is the same rule every other paired
control here follows — each control is clamped to its own bounds — and the
readout, not the slider, is what says how large the area is.

A distance past the slider raises an advisory in the help row under the Area
control (invented copy, `ui.copy.HUGE_AREA`, listed in §5's *Added during
implementation*):

> **Beyond the slider's range.** Above 30 km the download is far larger —
> expect minutes rather than seconds, and OpenStreetMap may refuse the request
> outright.

An advisory, not a nudge: it has no one-tap remedy to offer, and someone who
typed 50,000 has already said what they want. The large-area nudge above still
appears alongside it — they say different things, and they appear in different
places. Nothing else changes network-side: `distance` was always in `place_key`,
so `needs_fetch` already flags it, and `MAX_FETCH_WORKERS` stays 2.

**The fetch radius has to keep up.** `ui.settings.FETCH_RADIUS_MAX_M` is
computed from `MAX_MANUAL_DISTANCE_M` rather than typed, because the invariant
it exists to hold — the fetch always covers what `get_crop_limits` crops to —
is what stops a poster rendering with blank outer edges. See the design doc's
over-fetch note.

### 2.2 Size

| Capability | CLI | Control | Tier | Default |
|---|---|---|---|---|
| Preset | `--preset -p` | 12 cards in 3 labelled bands — **Print** (a4, a3, a2, 18×24, 24×36), **Screen** (mobile, hd, 4k, 4k-portrait, square), **Social** (instagram-post, instagram-story). Each card draws a true-proportion glyph plus its name; dimensions appear on hover/selection | P | **a3** |
| Custom pixels | `--pixels` | `Custom…` card → inline panel with a Pixels / Inches toggle. Pixels: two mono number inputs `W × H`, live-validated against 12,000 | P (via card) | — |
| Inches | `--width -W --height -H` | Same inline panel, Inches mode: `W × H` capped at 20 | P (via card) | 12 × 16 in |
| Orientation | `--orientation` | `⇄` icon button in the SIZE header. Only enabled when the current size is non-square. Swaps the resolved dimensions | P | unset (natural) |
| DPI | `--dpi` | One value, shown in two places: the Custom… inline panel and the Advanced row, which mirror each other. **Scoped by format, not by sizing mode** | P (via card) / A | 300 |

Below the card grid, always, in mono:
`3508 × 4961 px · 300 DPI` — the single source of truth about what will be
exported. In inches mode it reads `≈ 3600 × 4800 px · 300 DPI` with a tooltip:

> **Approximate** — inch sizes are trimmed to the artwork, so the final file is
> usually a few pixels off. Use pixel sizes if you need an exact number.

(Grounded: `size.exact_pixels == False` takes the `bbox_inches="tight",
pad_inches=0.05` path in `render.py`.) `→ comprehensive`

**DPI belongs to the format, not to the sizing mode** (shipped: an earlier draft
tied it to the inches path). The server resolves one `dpi_enabled` flag —
`format == "png"` — and both DPI inputs read it, so:

- **PNG**: DPI is live in *every* sizing mode. A preset, an exact pixel pair and
  an inches pair all resolve through `width_in × dpi`, and the resolved line
  beneath the grid names the DPI in all three cases. Changing it on a preset or
  a pixel size is a legitimate thing to want and the field does not go dead.
- **SVG / PDF**: both DPI inputs disable and carry the §5 reason *"Vector
  formats don't use DPI — they scale to any size."*

One flag, computed once on the server, honoured by the Custom… panel and the
Advanced row alike — the alternative is two client-side rules that disagree the
first time somebody switches format inside the custom panel. `→ comprehensive`

**Why cards, not a dropdown.** Size is a shape decision, and shape is visual. A
proportion glyph tells you `a3` is tall and `hd` is wide without you knowing
either number. Twelve items also sits right at the edge of where a dropdown
becomes a scroll-and-hunt. `→ simple`

**Why banded into Print / Screen / Social.** It converts "which of twelve" into
"which of three, then which of four or five" — and the bands map to what the
user is going to *do* with the file, which is the only reason they care.
`→ simple`

**Why a3 as default rather than the CLI's 12×16 in.** 12 × 16 in @ 300 = 17.3 MP;
a3 = 17.4 MP. Practically identical output budget, but "A3" is a thing a person
can picture and buy a frame for, and it puts the default on the same control
type as every other choice (a card, not a hidden inches field). Documented
deviation. `→ simple`

### 2.3 Theme

| Capability | CLI | Control | Tier | Default |
|---|---|---|---|---|
| Theme | `--theme -t` | 26 paint-chip swatches, 6 columns, 52 px, 2 px radius. Selection ring + contrast-safe check glyph. Caption line beneath the grid shows the hovered-or-focused-or-selected theme's `name` and `description` | P | **terracotta** |
| All themes | `--all-themes` | — | — | not exposed (§8) |

**Swatch construction** — each chip is a miniature poster, drawn from the JSON,
no render required:

```
┌────────┐   bg          → fill
│▂▂▂▂▂▂▂▂│   water       → bottom-left blob, ~30% of the chip
│ ╱  ╱   │   parks       → small notch, top-right
│╱  ╱  ╱ │   road_motorway, road_primary, road_secondary,
│  ╱  ╱  │   road_residential → four diagonal strokes at the
└────────┘   real widths (1.2 / 1.0 / 0.8 / 0.4 scaled)
```

That uses 7 of the 11 colour keys and makes each theme's *road hierarchy
contrast* — the thing that actually differentiates them — visible at 52 px.
Brutalist's single orange motorway and Riso Print's fluorescent red read
instantly. `→ both`

**Why swatches, not rendered thumbnails.** Rendering 26 thumbnails is 26 full
renders per city — 30–60 s of work for a decision that takes 3 s. The chips are
instant, city-independent (they work before any city is loaded — see §3.1), and
truthful about colour, which is the only thing a theme is. `→ simple`

**Why no search field over 26 items.** Five rows, all visible without scrolling.
A search box would imply the grid is too big to scan, which it isn't. `→ simple`

**Selected-theme caption** reuses the JSON `description` verbatim — these are
already well written ("Two inks on cream stock — federal blue flooded for water
and stepped down in halftone tints for the street grid, fluorescent red saved
for the motorways"). Do not paraphrase them. `→ comprehensive`

### 2.4 Text

| Capability | CLI | Control | Tier | Default |
|---|---|---|---|---|
| Text position | `--text-position` | Segmented: `Bottom` / `Top` / `None`. `None` shows §5's hint, verbatim: `Wallpaper mode — the map fills the whole poster.` | P | Bottom |
| Font family | `--font-family` | Select: `Roboto (bundled)` + ~10 curated Google families known to pair well and to cover non-Latin scripts (Inter, Playfair Display, Libre Baskerville, Space Grotesk, DM Sans, Cormorant Garamond, IBM Plex Sans, Noto Sans JP, Noto Sans KR, Noto Sans Arabic) + `Custom family name…` | P / D | Roboto |
| Custom family | `--font-family` | `Custom family name…` reveals a text input, placeholder `e.g. Josefin Sans` | D | — |
| Edge fade | `--no-fade` | Checkbox `Edge fade`, with one line of help under it | P | on |
| Fade height | `--fade-height` | Slider + paired mono number, 25–200, readout `{n}% of standard` | P | **100%** |
| Fade opacity | `--fade-opacity` | Slider + paired mono number, 0–100, readout `{n}%` | P | **100%** |
| Display city | `--display-city -dc` | Disclosure "Rename the labels" → text input, placeholder = the entered city | D | — |
| Display country | `--display-country -dC` | Same disclosure, second input | D | — |
| Country label | `--country-label` | — | — | not exposed (§8) |

**The fade is three controls, not one.** The gradient scrims were fixed for the
whole life of the CLI — always on, always the 4 in extent, always full alpha —
and they are the difference between a legible title and a title lying across a
motorway junction. On a sparse coastal poster the same scrim is a smudge. So:
a toggle, a height (a multiplier on `layout._GRADIENT_EXTENT_IN`, 0.25–2.0) and
an opacity (a scale on the ramp's maximum alpha; the ramp stays linear, so a
weaker fade is the same gradient seen through the map rather than a different
curve). **The three defaults — on, 100%, 100% — reproduce the shipped poster
exactly**, which is the whole licence for adding them to a released renderer.

Height above 100% is deliberately allowed past the third that `gradient_frac`
otherwise never exceeds, and past the half where the two edges start to overlap.
A control that accepts 200% and quietly gives a third is a control that lies.

Switching the fade off is **not** wallpaper mode: `gradient_locations` returns
no edges either way, but the title block still prints. That is why the toggle
lives here rather than being folded into `None`.

With `None` selected the whole fade block is **hidden**, not disabled — the
§2.4 ruling above stands, wallpaper mode has no fade whatever these three say,
and there is nothing to switch on. With the fade merely *off*, the two sliders
are **disabled and still visible**: what they hold is what the fade will be when
it comes back, and a control that vanishes takes its value out of sight with it.
Per §4.7 they carry the reason in words as well as in a tooltip:

> Turn Edge fade on to adjust it.

And one line of help under the checkbox, so "Edge fade" names a purpose rather
than only an effect:

> The soft scrim the title sits on, at the top and bottom edges.

`→ comprehensive`

**What wallpaper mode actually removes.** `None` drops the whole title block —
title, divider rule, country line, coordinate line — *and* the gradient scrims:
`render.gradient_locations` returns no edges when there is no text layout,
because a scrim with nothing to sit on is a smudge over the map. The map fills
the poster edge to edge, which is what §5's hint says and why that sentence is
the one that ships. **Attribution is still drawn.** `render.py` draws
`© OpenStreetMap contributors` unconditionally — ODbL credit is not a text
setting (§8.11), so "no title block" never means "no text on the poster".
`→ comprehensive`

Inside the "Rename the labels" disclosure, one line of help:

> Changes only what's printed on the poster. The map stays where it is — useful
> for local spellings, like リスボン or Lisboa.

(Grounded: `is_latin_script` leaves non-Latin text un-letterspaced, so this
genuinely works.) `→ comprehensive`

**Font is not fully local.** A new Google family triggers a download of up to
three weights with a 10 s timeout, then caches. States are covered in §4.6.

### 2.5 Logo

| Capability | CLI | Control | Tier | Default |
|---|---|---|---|---|
| Logo file | `--logo` | Drop zone / file picker, PNG + JPEG. Once set: 40 px thumbnail chip, filename, `Replace`, `Remove` | P | none |
| Position | `--logo-position` | **Two equal controls:** drag the logo on the preview (snaps to 6 anchors), or the 6-cell anchor picker in the panel. Same state, either direction | P | above-title |
| Size | `--logo-size` | Slider 4 %–40 %, paired mono number, label `Width — 12% of poster` | P | 12 % (0.12) |
| Opacity | `--logo-opacity` | Slider 0–100 %, paired mono number | P | 100 % |

The size and opacity sliders and the anchor picker **do not exist until a logo
is loaded.** Before that the group is one drop zone, 3 lines tall. This is the
single biggest simplicity win in the panel: four controls collapse to zero for
the ~70 % of users who never add a logo. `→ simple`

Anchor picker (see §3.5 for the drag interaction):

```
   ┌───────────────────┐
   │ ◉      ○       ○  │   top-left  top-center  top-right
   │                   │
   │                   │
   │        ○          │   above-title
   │      ─────        │   (the line = the title block)
   │ ○             ○   │   bottom-left        bottom-right
   └───────────────────┘
```

The picker is a scale drawing of the poster at the current aspect ratio, so it
reshapes when the size changes. **It is a schematic, not a second preview: it is
bounded** (shipped) — the panel gives it a 200 px height budget and derives its
width from the resolved aspect, with `max-width: 100%` clamping a very wide
poster to the column. At full panel width a portrait poster drew 479 px tall and
pushed `Width` and `Opacity` — the two controls most people reach for straight
after dropping a logo — off the bottom of the panel. Bounding the height and
letting `aspect-ratio` derive the rest keeps the drawing exactly the poster's
shape in both orientations, which is the property that makes it a scale drawing
at all. `→ both`

### 2.6 Export bar

| Capability | CLI | Control | Tier | Default |
|---|---|---|---|---|
| Format | `--format -f` | Select: `PNG` / `SVG` / `PDF`, with sublabels `Image` / `Vector` / `Vector` | P | PNG |
| Render | (invocation) | Primary button `Export poster`, shortcut ⌘↵ / Ctrl+Enter | P | — |
| Preview mode | `--preview` | — | — | never user-facing; the preview panel always renders at `PREVIEW_DPI = 96`, exports never do |
| Vector-size advisory | — | One line inside the bar, between the dimensions and the spacer. Appears only for SVG/PDF above ~50,000 edges (§3.7) | P | hidden |

The bar is one row, left to right: format select · resolved dimensions · vector
advisory · **spacer** · progress line / result row / disabled reason · `Export
poster`. Everything before the spacer is a fact about what will be exported;
everything after it is the action and its consequences. The spacer is the only
thing that stretches, so the primary action is always in the same corner. The
bar is a fixed 68 px and cannot wrap, so its two variable-width runs are
bounded: the advisory is capped at `40ch`, and the exported filename — the only
genuinely unbounded string in the app, since it carries a city the user typed —
is the one item allowed to shrink and truncate with an ellipsis.

### 2.7 Advanced accordion

| Row | Control | Notes |
|---|---|---|
| Output DPI | Number, min 1, default 300 | Disabled with a note when format is SVG or PDF |
| Exact pixel size | `W × H` mono inputs | Mirrors the Custom… card; here for people who arrive knowing the number they want |
| Orientation lock | Segmented `Natural` / `Portrait` / `Landscape` | The `⇄` button is the fast path; this is the explicit one |
| Output folder | Read-only path `~/…/maptoposter/posters` + `Open` | Local app; the file already exists on disk after export |
| Cached map data | `412 MB · Clear cache` | The pickle cache in `cache/` is unbounded and OSM graphs are large. One row, prevents a slow-burn disk problem. `→ comprehensive` |

### 2.8 Not exposed anywhere

`--all-themes`, `--country-label`, `--list-themes`, `--preview`, attribution
toggle (there isn't one, and there shouldn't be). Reasoning in §8.

---

## 3. Interaction flows, state by state

### 3.1 First launch — the empty state

Nothing is loaded. Crucially, **the preview is not empty.**

```
┌───────────────────────┬─────────────────────────────────────────────────┐
│ ╔═══════════════════╗ │                                                 │
│ ║ MAP DATA          ║ │              ┌─────────────────┐                │
│ ║ City              ║ │              │                 │                │
│ ║ [ Lisbon        ]⌶║ │              │                 │                │
│ ║ Country           ║ │              │   (theme bg)    │                │
│ ║ [ Portugal      ] ║ │              │                 │                │
│ ║ …                 ║ │              │                 │                │
│ ║ [   Load city   ] ║ │              │   C  I  T  Y    │                │
│ ╚═══════════════════╝ │              │      ─────      │                │
│                       │              │    COUNTRY      │                │
│  Try one of these     │              │ 00.0000°N/00.0000°E              │
│  ⌗ Venice · 4 km      │              └─────────────────┘                │
│  ⌗ Paris · 10 km      │                                                 │
│  ⌗ Tokyo · 15 km      │        Type a city, then load it.               │
│  ⌗ New York · 12 km   │        Themes and sizes work right now.         │
│  ⌗ Amsterdam · 6 km   │                                                 │
│                       │                                                 │
│  Recently loaded      │                                                 │
│  ⌗ Lisbon  ⌗ Venice   │                                                 │
└───────────────────────┴─────────────────────────────────────────────────┘
```

**The placeholder poster is real, not a mockup.** It renders the actual title
furniture — letterspaced title, divider rule, country line, coordinate line,
attribution — in the selected theme's real `bg` and `text` colours, at the
selected size's real aspect ratio. No fake roads are drawn, because inventing a
city would be a lie the user would notice the moment they loaded a real one.

The payoff: **theme switching, size switching, text position, font, and even
logo placement all work before a single network request.** A first-time user can
spend two minutes finding a look they love and only then decide where they live.
That converts the app's slowest moment (a cold 20 s fetch) from "the first thing
that happens" to "the thing you do once you're already invested." `→ both`

**Suggestion chips** come straight from the curated examples already in
`print_examples()`, each carrying its tuned distance. Clicking one fills city,
country and distance, then moves focus to `Load city` — it does not auto-load,
because auto-loading on a click that looks like a filter would be a surprise
20 s commitment. `→ simple`

**Recently loaded chips** are derived from `coords_*.pkl` in the cache
directory. They exist only when the cache does. Clicking one fills the fields;
loading them is near-instant because the graph pickle is usually there too.
`→ comprehensive`

Empty-state copy:

- Stage headline: **Type a city, then load it.**
- Stage subline: *Themes and sizes work right now — the map arrives when you load one.*
- City placeholder: `Lisbon`
- Country placeholder: `Portugal`
- Chips heading: `Try one of these`
- Recents heading: `Recently loaded`

### 3.2 Load-city flow

Triggered by `Load city`, ⌘↵ is *not* bound to it (that is export), Enter in
the city or country field is.

The button is disabled with tooltip **"Add a city and country first."** until
both fields have content, or both coordinate fields do.

**Stage during load** — the progress list replaces the placeholder poster,
centred, on the same neutral stage. No modal, no scrim, no spinner over the
poster. The settings panel stays fully interactive for local settings; the Map
data card and its inputs are disabled for the duration (only one OSM job may be
in flight — the public Overpass endpoint grants two concurrent slots per IP and
punishes overrun with escalating server-side pauses).

```
                     ┌─────────────────────────────┐
                     │                             │
                     │   Loading Lisbon, Portugal  │
                     │                             │
                     │   ✓  Found the city         │
                     │   ✓  Water                  │
                     │   ◐  Streets                │
                     │   ·  Parks — waiting        │
                     │                             │
                     │   ▓▓▓▓▓▓▓▓░░░░░░░░░░        │
                     │   00:14                     │
                     │                             │
                     │        [ Cancel ]           │
                     └─────────────────────────────┘
```

**Six stages**, mapped one-to-one onto the real pipeline. Six, not four: the
three fetch layers are three separate completions the server reports separately
and the list draws as three separate rows, so counting them as one "fetch phase"
would mean a bar that sits still through the slowest two-thirds of the job.

| # | Real code | Label | Notes |
|---|---|---|---|
| 1 | `get_coordinates` | `Finding the city` → `✓ Found the city` | If the coords pickle hits, this shows `✓ Used saved coordinates` and completes in under 100 ms — do not animate it, just show it done |
| 2 | `fetch_all` → `fetch_graph` | `Streets` | The slow one. Usually last to finish |
| 3 | `fetch_all` → `fetch_features(WATER_TAGS)` | `Water` | |
| 4 | `fetch_all` → `fetch_features(PARK_TAGS)` | `Parks` | |
| 5 | `project_graph` + edge colouring + `plot_graph` | `Drawing 84,213 roads` | Edge count from `g.number_of_edges()` — a real number, available the moment the graph lands |
| 6 | preview `savefig` | `Finishing` | Sub-second |

Rows 2–4 are drawn in that order but *numbered* only for the bar's arithmetic —
they complete in whatever order the pool frees (see below), and a layer that
comes back `failed` (§4.4) still counts as settled: the bar measures how much of
the job is over, not how much of it worked.

The three fetches complete **out of order** (they are `as_completed` futures
over a 2-worker pool), so the list must support any completion order and must
show the third as `· waiting` until a worker frees. Faking a sequential order
would produce visible lies. `→ comprehensive`

Cached items announce themselves: `✓ Streets — from cache`. When everything is
cached the whole flow finishes in ~1 s; in that case **do not flash the progress
list at all** — if the job settles within 400 ms, cross-fade straight to the
poster. A progress UI that blinks is worse than none. `→ simple`

**Progress honesty.** The bar is determinate only across the six *stages* — it is
a `progressbar` with `aria-valuemin="0"` and `aria-valuemax="6"`, and every
increment of `aria-valuenow` is a completion the server actually reported. Never
within a fetch: Overpass reports no byte totals, and a bar that sticks at 90 %
for 15 s trains people to distrust every bar you'll ever show them. After 8 s,
add a line beneath the timer:

> Big cities take a while. This gets cached, so next time is instant.

After 45 s:

> Still going. Large areas with all road types can take a few minutes.
> **[Load driving roads instead]**

`→ both`

**Cancel** returns the UI to its previous state immediately. The server job is
abandoned by the UI but *allowed to finish* so the cache still warms. Toast:

> **Stopped waiting.** The download is finishing in the background — it'll be
> ready next time you load Lisbon.

Honest about what actually happens, and turns a dead end into a deposit.
`→ comprehensive`

### 3.3 Theme switching

Click or arrow-key onto a swatch → the preview re-renders. Target: under 1 s,
because edge widths are theme-independent (`get_edge_widths_by_type(g)` takes no
theme) and only the colour array is rebuilt.

During the re-render: the previous poster stays on screen at 100 % opacity with
a 2 px indeterminate progress line along the **top edge of the stage** (not over
the poster). When the new image arrives, cross-fade 160 ms. There is no spinner,
no skeleton, no dimming — dimming a poster while judging its colours is
actively counterproductive. `→ simple`

Hovering a swatch updates the caption line (name + description) but **does not**
preview the theme. Hover-preview on a 1 s render would produce a strobing
preview as the pointer crosses the grid. Keyboard focus behaves identically to
hover. `→ simple`

### 3.4 Local-change re-render (all non-map-data settings)

Size, theme, text position, font, name overrides, logo, and everything in
Advanced are local. Behaviour:

- 180 ms debounce on continuous inputs (sliders, text fields).
- A superseded render is cancelled; only the latest wins.
- Renders are serialized — one at a time, newest queued, older dropped.
- Preview stays visible throughout, top-edge progress line, cross-fade in.
- If a local re-render exceeds **4 s** (large graph, big aspect change), promote
  the top-edge line into the full progress list with just the `Drawing N roads`
  stage. Below 4 s people wait; above 4 s they wonder if it broke. `→ both`

**A note the implementation must honour, or this model breaks.**
`render.create_poster` computes
`compensated_dist = dist * (max(h,w)/min(h,w)) / 4`, and the OSM cache key is
`graph_{lat}_{lon}_{compensated_dist}_{network_type}`. Changing the *aspect
ratio* therefore changes the fetch radius and misses the cache — which would
make "size" a network setting and put it inside the Map data box, wrecking the
central metaphor. The fix is to fetch once at the widest supported aspect
(16 : 9 → `dist × 0.444`) and let `get_crop_limits` crop locally for everything
narrower. **The UI must also not hardcode the list of network-affecting fields**;
it should render staleness from a server-reported `needs_fetch` flag, so the
rule survives whatever the implementation decides. `→ comprehensive`

### 3.5 Logo: upload, drag, snap

**Upload.** Drop anywhere on the drop zone or on the preview stage; both accept.
Dropping on the stage is the discoverable path and places the logo at the
default anchor. Accepted: PNG, JPEG. On accept, the panel group expands to
reveal thumbnail, anchor picker, size, opacity.

If the file is a **JPEG**, show a one-line hint under the thumbnail:

> JPEGs have no transparency — the logo will sit on a solid rectangle. Export a
> PNG for a clean edge.

(Grounded: `Image.open(...).convert("RGBA")` on a JPEG yields fully opaque
pixels.) `→ comprehensive`

**Drag.** The logo on the preview gets a hover affordance: a 1 px outline and a
move cursor. On pointer-down:

- The six anchor targets appear on the poster as 24 px dashed circles at their
  true computed positions (from `compute_logo_box` at the current size fraction
  and aspect) — the user sees exactly where it can go, not a guess.
- The dragged logo follows the pointer at 70 % opacity.
- The nearest anchor within a 15 %-of-poster-width radius highlights: its circle
  fills, and a ghost of the logo renders at full size in that slot.
- On release the logo snaps to the highlighted anchor with a 120 ms ease-out. If
  no anchor was in range, it returns to where it started — nothing is ever
  dropped into a position the app cannot represent. `→ both`
- The panel's anchor picker updates in the same frame.

There is no free positioning, because the pipeline has exactly six anchors.
Showing a continuous drag that quietly quantises to six positions would be
dishonest; showing the six targets *during* the drag makes the constraint feel
like a design decision rather than a limitation. `→ simple`

**The above-title anchor and text position.** `compute_logo_box` anchors
`above-title` to `lay.title_y`, which only exists when the title block is at the
bottom; with `top` or `none` it silently falls back to y ≈ 0.07. Rather than
ship that surprise:

- When `Text position` is `Top` or `None`, the `above-title` anchor is
  **disabled** in the picker and omitted from the drag targets, tooltip:
  *"Available when the title block is at the bottom."*
- If it was the current anchor when the user switches, the logo moves to
  **bottom-left** and an inline note appears in the LOGO group:
  *"Moved to bottom left — 'Above title' needs the title at the bottom."*
  with an `Undo` link that restores both the anchor and the text position.
  (Shipped: an earlier draft said *bottom centre*, which is not a place
  `layout.LOGO_POSITIONS` has — the six anchors are TL, TC, TR, above-title, BL,
  BR, and there is no bottom-centre among them. `session.FALLBACK_ANCHOR` is
  `"bottom-left"`, the closest thing the pipeline can express, and the sentence
  names it: the entire job of this notice is to say where to look for the logo,
  so a notice naming a place it did not go is worse than a corrected one.)

Five clean anchors beat six with an asterisk. This is a case where simple wins
outright and the capability loss is nil. `→ simple`

**Size and opacity** re-render locally like any other setting; the drag targets
recompute on size change because `compute_logo_box` depends on `w_frac`.

### 3.6 Stale preview

Four distinct states, four distinct treatments. Never conflate them.

| State | Cause | Treatment |
|---|---|---|
| **Fresh** | preview matches settings | Nothing. No badge, no checkmark, no "up to date" chrome. Silence is the success state. |
| **Re-rendering** | local change in flight | Poster stays, 2 px indeterminate line on the stage's top edge. No text. Resolves itself. |
| **Needs new map data** | any Map data field is dirty | See below — the only staleness that requires the user to act, so the only one with words |
| **Blocked** | invalid input (size over cap, empty city) | Inline field error; Export disabled with a reason |

The "needs new map data" treatment, at the top of the stage. **A pill, not a
full-bleed banner** (shipped: a documented deviation, decided at Task 14):

```
┌─────────────────────────────────────────────────────────────────────────┐
│                                                                         │
│      ╭──────────────────────────────────────────────────────────╮       │
│      │ Showing Lisbon at 18 km. Your changes need a new download.│       │
│      │                                             [ Update ]   │       │
│      ╰──────────────────────────────────────────────────────────╯       │
│                                                                         │
│                        (previous poster, unchanged)                     │
```

A centred, shrink-to-fit card — 1 px `line-strong` border, `surface` fill,
`radius-card`, absolutely positioned 16 px from the top of the stage and capped
at the stage width less its inset. It is absolute rather than in flow because
the alternative is a banner that reflows the stage and moves the poster down the
instant a field goes dirty — the poster shifting is a louder signal than the
words, and it lands on the one object the user is trying to judge. Shrinking to
its sentence also keeps it reading as a *notice about* the poster rather than a
new chrome region above it. `#partial-notice` (§4.4) is the same object pinned
to the bottom, for the same reason.

Simultaneously the Map data card shows a `●` in its header, gets a 1 px accent
border, and its button relabels from `Load city` to **`Update map`**. Three
coordinated signals — the pill where the eye is, the dot where the change was
made, the verb change on the button — so it is unmissable without being loud.
The poster itself is never dimmed or crossed out; it is still a valid poster of
a real place. `→ both`

**Export is never stale.** Exports re-render from current settings at full
resolution; they never upscale the preview. State this once in the export bar's
tooltip: *"Exports render fresh at full size — the preview is just a preview."*
That single sentence removes an entire class of anxiety. `→ simple`

### 3.7 Export flow

```
READY
┌─────────────────────────────────────────────────────────────────────────┐
│ [ PNG  Image ▾ ]   A3 · 3508 × 4961 px · 300 DPI     [ Export poster ⌘↵]│
└─────────────────────────────────────────────────────────────────────────┘

RENDERING   (same row, same occupants — the dimensions run stays put and is
             elided here for width; the timer joins them, the button greys
             out, and there is no Cancel)
┌─────────────────────────────────────────────────────────────────────────┐
│ [ PNG ▾ ] Rendering 3,508 × 4,961 px at 300 DPI… 00:09 [ Export poster ]│
└─────────────────────────────────────────────────────────────────────────┘

DONE
┌─────────────────────────────────────────────────────────────────────────┐
│ ✓ lisbon_terracotta_20260802_143012.png · 24.1 MB                       │
│   in posters/            [ Show in folder ]  [ Download ]  [ Export again]│
└─────────────────────────────────────────────────────────────────────────┘
```

- The filename shown is exactly what `generate_output_filename` produces:
  `{city_slug}_{theme}_{YYYYMMDD_HHMMSS}.{ext}`, no `_preview` suffix.
- Because the server is local, the file **already exists on disk**. `Show in
  folder` reveals it; `Download` is the browser-download convenience for people
  who think in browsers. Offering both costs one button and serves two mental
  models. `→ both`
- The DONE state persists until the next settings change, then collapses to a
  quiet one-liner: `Last export: lisbon_terracotta_20260802_143012.png`.

**The RENDERING state, as shipped.** One mono line in the bar, ticking four
times a second, and **no Cancel**:

> `Rendering 3,508 × 4,961 px at 300 DPI… 00:09`

Three amendments to the original mock, each deliberate:

- **No progress bar.** A determinate bar wants stages to advance it, and an
  export has one stage that matters — matplotlib inside `savefig` — which
  reports nothing until it returns. The mock's `▓▓▓▓▓▓▓▓▓░░░░░░` would be an
  animation, not a measurement, and §8.18 already rules that out for the fetch
  for the same reason. The elapsed clock is the honest half of that mock, so it
  is the half that ships.
- **No Cancel, and no cancel endpoint to back one.** `POST /api/export` is a
  single request that returns the written file; there is nothing to cancel it
  with, and a button that only stopped the *browser* from listening would leave
  a full-resolution render running and a file appearing in `posters/` minutes
  after the user said stop — the exact opposite of §3.2's cancel, which is
  honest precisely because the thing it abandons is a download that warms a
  cache. Exports are never dropped by the render queue either (see the design
  doc): the only way one ends without a file is shutdown, which says so.
- **The line names pixels, not the preset.** `Rendering A3…` is the label the
  user picked; `3,508 × 4,961 px at 300 DPI` is what is actually being drawn,
  and it is the same number the READY row shows — so the bar does not change
  vocabulary at the moment it starts working. It is also the only wording that
  still means something for a custom pixel size, which has no preset name.
  `→ comprehensive`

**Export progress does not reuse the §3.2 stage list** (shipped). The stage list
belongs to the load: it is mounted on the *stage*, it narrates geocode and the
three fetch layers, and putting it back on screen for an export would replace
the finished poster with a spinner listing stages that already happened. The
export reports in the bar that owns the action. For a2 / 24×36 at 300 DPI the
write is genuinely slow — which is why the clock is the one thing that keeps
running.

**Format-dependent behaviour:**

| Format | Effects |
|---|---|
| PNG | Both DPI inputs active, in every sizing mode (§2.2). Nothing special. |
| SVG | Both DPI inputs — the Custom… panel's and Advanced's — disable with note *"Vector formats don't use DPI — they scale to any size."* Preview badge changes to *"Preview shown as PNG · SVG exports as vector."* |
| PDF | Same as SVG. |

When SVG or PDF is selected **and** the loaded graph exceeds ~50,000 edges, show
a one-line advisory **inline in the export bar**, immediately after the resolved
dimensions and before the spacer that pushes the button to the right edge
(shipped: an earlier draft said *above the export button*):

> Heads up — this city has 84,213 road segments. A vector file will be large
> (tens of MB) and slow to open in some apps.

The bar is one fixed-height row that cannot wrap (§2.6), so "above the button"
would have meant a second row — a bar that changes height when you pick SVG,
shoving the stage up under it. Inline, the sentence sits next to the two facts
it is about (the format select and the dimensions it is warning about the size
of) and the button never moves. Capped at `40ch` so it cannot crowd the primary
action off the right edge.

Grounded: every edge becomes a path element. Advisory, not a block. `→ comprehensive`

---

## 4. Every UI state

### 4.1 Loading and long-fetch

Covered in §3.2. Key rules restated:

- Sub-400 ms operations show nothing.
- 0.4–4 s local operations show the top-edge line only.
- OSM fetches always show the stage list, even when fast, *unless* they settle
  under 400 ms.
- Elapsed time appears at 5 s. Reassurance copy at 8 s. Escape hatch at 45 s.
- No percentage is ever shown for a network fetch.

### 4.2 Geocoding failure

Source: `get_coordinates` raises
`ValueError("Could not find coordinates for {city}, {country}: …")`.

Inline, attached beneath the Country field, red left rule, not a toast:

> **Couldn't find "Bruges, Belgum".**
> Check the spelling, or try the country's usual English name.
> **[Set coordinates manually]**

The link opens the coordinate disclosure and focuses Latitude. The failed values
stay in the fields. The stage keeps the previous poster (or the placeholder) and
shows nothing — errors belong next to the input that caused them. `→ simple`

### 4.3 Network / OSM failure

Source: `fetch_graph` returns `None` → `create_poster` raises
`RuntimeError("Failed to retrieve street network data.")`.

Three distinguishable causes, three messages. The server should classify;
if it cannot, fall through to the generic one.

**Offline**
> **No internet connection.** maptoposter needs to download map data from
> OpenStreetMap. **[Try again]**

**Throttled** (429, or an Overpass pause longer than ~30 s)
> **OpenStreetMap is throttling this connection.**
> Wait a minute and try again — loading several cities back-to-back triggers
> this. **[Try again]**

Grounded directly in the `MAX_FETCH_WORKERS` comment in `osm_fetch.py`: the
public endpoint grants two slots per IP and accumulates rate-limit debt. Telling
people *why* stops them from hammering the retry button and making it worse.
`→ comprehensive`

**Generic**
> **Couldn't download the map data.** Something went wrong between here and
> OpenStreetMap. **[Try again]**  ·  `Details ▾` (reveals the exception text)

All three render in the stage, replacing the progress list, with the previous
poster (if any) still available behind a `Keep previous poster` dismiss.

### 4.4 Partial data — the state nobody expects

`fetch_features` catches its own exceptions and returns `None`; `_plot_polygons`
no-ops on `None`. So **water and parks can silently fail while the poster
renders perfectly happily.** From the CLI you'd never notice. The UI must:

> **Loaded — but water and parks didn't come back.** The map is drawn without
> them. **[Retry those layers]**  ·  **[Dismiss]**

A quiet, non-blocking notice pinned under the stage, styled as information not
error. Retrying refetches only the two feature queries (cheap — they are the
fast ones) and re-renders. `→ comprehensive`

### 4.5 Bad logo file

- **Unreadable / unsupported:**
  > **Can't read that file.** maptoposter takes PNG and JPEG. Try exporting it
  > again as a PNG.
- **Wrong type dropped (SVG, PDF, HEIC):**
  > **PNG or JPEG only.** `logo.svg` isn't supported yet.
- **Enormous file (> 20 MB or > 8000 px on a side):**
  > **That's a very large image.** It'll work, but it'll slow every re-render.
  > **[Use it anyway]** · **[Choose another]**

All three appear inside the LOGO group, replacing the drop zone's idle copy,
and the drop zone stays ready to accept a replacement.

### 4.6 Font states

`load_fonts` downloads up to three weights with a 10 s timeout and silently
falls back to Roboto on failure.

- **Downloading:** the select shows an inline spinner and
  `Downloading Noto Sans JP…` beneath it. The preview keeps rendering in the old
  font; it swaps when the download lands.
- **Not found / failed:** informational, not an error, because the poster still
  renders:
  > Couldn't find "Helvetica Now" on Google Fonts — using Roboto.
  The select visibly reverts to `Roboto (bundled)`. Never leave the UI claiming
  a font that isn't being used. `→ simple`
- **Cached:** instant, no state shown.
- **Partial weights:** `download_google_font` substitutes the nearest weight
  and duplicates regular for missing light/bold. Show nothing — this is a
  reasonable automatic behaviour and surfacing it would be noise. `→ simple`

### 4.7 Validation and disabled states

| Condition | Treatment |
|---|---|
| Pixel side > 12,000 | Field turns error, inline: `Maximum is 12,000 px per side.` Export disabled: `Fix the size first.` |
| Inches > 20 | Number input hard-caps at 20; hint `Maximum 20 in.` appears on the attempt (the CLI clamps silently — the UI should not) |
| DPI ≤ 0 | `DPI must be at least 1.` |
| Inches × DPI > 12,000 px | Same as pixel cap, with the computed number named: `20 in at 700 DPI is 14,000 px — over the 12,000 px limit.` |
| No city loaded | Export disabled, tooltip `Load a city first.` Theme/size/text/logo all remain fully active (§3.1) |
| Map data dirty | Export stays **enabled** — exporting the currently-loaded city is a legitimate thing to want. The stage banner already says which city that is |
| Format = SVG/PDF | **Both** DPI inputs — the Custom… panel's and Advanced's — disable with the note. One server flag (`dpi_enabled`), never a client-side rule (§2.2) |
| Text position = None | The "Rename the labels" disclosure disables: `No text to rename in wallpaper mode.` The logo `above-title` anchor disables (§3.5) |
| OSM job in flight | Map data card inputs and `Load city` disabled; everything else stays live |
| Broken theme JSON | Themes failing `validate_theme` are omitted from the grid; a footnote under the grid reads `1 theme file couldn't be read` with the filename and the validation errors on hover |

**Disabled controls always carry a reason** — as a tooltip on hover/focus and as
`aria-describedby` text. A disabled control with no explanation is the single
most common way a "comprehensive" tool becomes unusable. `→ both`

### 4.8 Success

- Load complete: cross-fade to the poster. No toast, no confetti. The poster
  appearing *is* the success message.
- Export complete: the export bar's DONE state (§3.7). One line, two actions.

---

## 5. Microcopy

Complete, verbatim. Sentence case throughout except the 11 px group labels,
which are uppercase. No exclamation marks anywhere. No "Oops". No "Please".

### Buttons and actions

| Context | Label |
|---|---|
| Primary load, first time | `Load city` |
| Primary load, map data dirty | `Update map` |
| Loading in progress | `Loading…` (disabled) + separate `Cancel` |
| Export | `Export poster` |
| Export in progress | no button — `Export poster` disables and the bar shows `Rendering {W} × {H} px at {N} DPI… {mm:ss}` (§3.7) |
| After export | `Show in folder` · `Download` · `Export again` |
| Custom size card | `Custom…` |
| Size unit toggle | `Pixels` / `Inches` |
| Orientation swap | icon only, tooltip `Swap width and height` |
| Logo empty | `Drop a PNG or JPEG here` / `or browse` |
| Logo present | `Replace` · `Remove` |
| Disclosures | `+ Set coordinates manually` · `+ Choose which roads to include` · `+ Rename the labels` |
| Advanced | `› Advanced` |
| Cache | `Clear cache` |

### Group labels

`MAP DATA` · `SIZE` · `THEME` · `TEXT` · `LOGO` · `ADVANCED`

### Field labels and placeholders

| Field | Label | Placeholder / help |
|---|---|---|
| City | `City` | `Lisbon` |
| Country | `Country` | `Portugal` |
| Distance | `Area` | value in mono: `18,000 m` · caption per §2.1 |
| Latitude | `Latitude` | `38.7077 or 38°42'27"N` |
| Longitude | `Longitude` | `-9.1366 or 9°08'12"W` |
| Network | `Roads to include` | `All` / `Driving` / `Cycling` / `Walking` |
| Text position | `Title block` | `Bottom` / `Top` / `None` |
| Font | `Font` | — |
| Custom font | `Google Fonts family` | `e.g. Josefin Sans` |
| Display city | `City label` | placeholder mirrors the entered city |
| Display country | `Country label` | placeholder mirrors the entered country |
| Logo size | `Width` | `12% of poster` |
| Logo opacity | `Opacity` | `100%` |
| DPI | `Output DPI` | `300` |

### Helper text

- Under `Load city`: *Takes about 20 seconds the first time. Cached after that.*
- Under the coordinate disclosure: *When set, these replace the city lookup. The
  city and country names are still printed on the poster.*
- Under `Roads to include`: *Driving is much faster for large cities.*
- Under `Title block: None`: *Wallpaper mode — the map fills the whole poster.*
- Under `Rename the labels`: *Changes only what's printed on the poster. The map
  stays where it is — useful for local spellings, like リスボン or Lisboa.*
- Under the preview: *Preview · 96 DPI · not export resolution*
- Under the preview, SVG/PDF selected: *Preview shown as PNG · SVG exports as vector*
- Somewhere quiet in Advanced: *Every poster credits © OpenStreetMap
  contributors. OpenStreetMap data requires it.*

### Empty states

- Stage: **Type a city, then load it.** / *Themes and sizes work right now — the
  map arrives when you load one.*
- No recents: the Recently loaded block simply doesn't render. No "You have no
  recent cities" — an empty state for an empty state is clutter.
- Window too narrow: **maptoposter Studio needs a window at least 900 px wide.**
  / *Resize the window and it'll come right back.*

### Errors — the complete set

| Situation | Message |
|---|---|
| Geocode fail | **Couldn't find "Bruges, Belgum".** Check the spelling, or try the country's usual English name. |
| Offline | **No internet connection.** maptoposter needs to download map data from OpenStreetMap. |
| Throttled | **OpenStreetMap is throttling this connection.** Wait a minute and try again — loading several cities back-to-back triggers this. |
| Generic fetch fail | **Couldn't download the map data.** Something went wrong between here and OpenStreetMap. |
| Partial layers | **Loaded — but water and parks didn't come back.** The map is drawn without them. |
| Bad logo | **Can't read that file.** maptoposter takes PNG and JPEG. Try exporting it again as a PNG. |
| Wrong logo type | **PNG or JPEG only.** `logo.svg` isn't supported yet. |
| Huge logo | **That's a very large image.** It'll work, but it'll slow every re-render. |
| Over pixel cap | **Maximum is 12,000 px per side.** |
| Over inch cap | **Maximum 20 in.** |
| Bad DPI | **DPI must be at least 1.** |
| Font not found | Couldn't find "Helvetica Now" on Google Fonts — using Roboto. |
| Broken theme file | 1 theme file couldn't be read — `mytheme.json` |
| Export write fail | **Couldn't save the file.** Check that `posters/` exists and is writable. |

#### Added during implementation

Ten failures the drafted table did not contemplate. Each one is a state the
server can genuinely reach and had no words for, so it was written during
implementation rather than designed here — and **`ui/copy.py` is the source of
truth for all ten**: they are reproduced below verbatim, and a change to the
wording is a change to that module, echoed back here. `{detail}` interpolates
the underlying exception or errno text, which in each case is the only
actionable thing there is to say.

| Situation | Message | `ui.copy` |
|---|---|---|
| Logo temp-write fail | **Couldn't save the logo.** {detail} | `LOGO_STORE_FAIL` |
| Cross-origin write | **Blocked a request from another site.** Studio only accepts changes from its own page. | `CROSS_ORIGIN` |
| Zero or negative pixels | **Width and height must be at least 1 px.** | `PIXELS_POSITIVE` |
| Unparseable latitude | **That isn't a latitude.** Use 38.7077 or 38°42'27"N. | `BAD_LATITUDE` |
| Unparseable longitude | **That isn't a longitude.** Use -9.1366 or 9°08'12"W. | `BAD_LONGITUDE` |
| Latitude out of range | **Latitude must be between -90 and 90.** | `LATITUDE_RANGE` |
| Longitude out of range | **Longitude must be between -180 and 180.** | `LONGITUDE_RANGE` |
| Clear cache during an export | **An export is still running.** Clearing the cache now would empty the poster it's drawing. Try again when it's finished. | `CACHE_BUSY` |
| Export refused at shutdown | **Studio is shutting down.** The export didn't run — nothing was written. | `EXPORT_CANCELLED` |
| Render fail | **Couldn't draw the poster.** {detail} | `RENDER_FAIL` |

Why each one exists, since none of them is a wording choice:

- **Logo temp-write fail** — a full disk or a read-only temp dir is not
  something the user's *file* caused, so none of the three §4.5 verdicts fits;
  "try exporting it again as a PNG" would send them to fix a file that is fine.
- **Cross-origin write** — the answer to another site's page posting into the
  Studio server through the user's browser. Nobody using Studio should ever see
  it (see `ui.server.WriteGuard`).
- **Zero or negative pixels** — §2.5's controls cannot produce a zero, but a
  hand-edited request can.
- **The four coordinate messages** — §2.1's fields accept decimal *or* DMS, so
  they are the only free-text fields in the app that can be wrong in a way the
  user has to fix. Without them an unparseable latitude reaches
  `lat_lon_parser` inside the load job and returns as *"Couldn't find Lisbon,
  Portugal"* attached to the Country field — an error pointing at the one field
  that had nothing to do with it. The bodies repeat §5's own placeholders, so
  the accepted formats are stated where the mistake was made.
- **Clear cache during an export** — clearing drops the session's fetched data
  while `export_poster` is still reading it on the render worker, minutes after
  the click, so a clear that went through would answer `200` and leave a real
  filename holding a poster with no map on it. Refused rather than queued: a
  clear that landed the moment the user stopped watching is the same silent
  surprise.
- **Export refused at shutdown** — the render queue only refuses work while the
  server is shutting down. An export is never superseded (§3.7), so this is the
  one way one can end without either a file or a failure, and it has to say so
  rather than answer an empty success.
- **Render fail** — matplotlib itself failing is either a bug or an unreadable
  font/logo file. There is nothing more useful to say and nothing for the user
  to fix.

### Notices

| Situation | Message |
|---|---|
| Large area nudge | **Large area.** Switching to *Driving* roads loads several times faster and still reads as a city. |
| 8 s into a fetch | Big cities take a while. This gets cached, so next time is instant. |
| 45 s into a fetch | Still going. Large areas with all road types can take a few minutes. |
| Cancelled | **Stopped waiting.** The download is finishing in the background — it'll be ready next time you load Lisbon. |
| Vector size | Heads up — this city has 84,213 road segments. A vector file will be large (tens of MB) and slow to open in some apps. |
| JPEG logo | JPEGs have no transparency — the logo will sit on a solid rectangle. Export a PNG for a clean edge. |
| Logo anchor moved | Moved to bottom left — "Above title" needs the title at the bottom. |
| Stale map data | Showing Lisbon at 18 km. Your changes need a new download. |
| Area past the slider † | **Beyond the slider's range.** Above 30 km the download is far larger — expect minutes rather than seconds, and OpenStreetMap may refuse the request outright. |

† *Added during implementation* (`ui.copy.HUGE_AREA`), on the same terms as the
ten errors above: `ui/copy.py` is the source of truth and a change to the
wording is a change to that module, echoed back here. The drafted Area control
stopped at the slider's 30 km, so nothing here contemplated a number typed past
it. The large-area nudge does not cover it — that one offers a *fix* (switch to
Driving roads) for a download that is merely big, and above 30 km the honest
thing to say is how long it will take and that Overpass may not do it at all.

### Tooltips

| Target | Tooltip |
|---|---|
| Export button | Renders fresh at full size — the preview is just a preview. ⌘↵ |
| `⇄` | Swap width and height |
| Approximate dimensions | Approximate — inch sizes are trimmed to the artwork, so the final file is usually a few pixels off. Use pixel sizes if you need an exact number. |
| Disabled `above-title` | Available when the title block is at the bottom. |
| Disabled DPI | Vector formats don't use DPI — they scale to any size. |
| Disabled export, no city | Load a city first. |
| Theme swatch | `{name} — {description}` (verbatim from the JSON) |
| Cache row | Downloaded map data, kept so cities you've loaded before open instantly. |

---

## 6. Visual style — a quiet gallery

The UI frames posters that are, variously, pure black, fluorescent orange,
champagne on lacquer, and 80s airbrush violet. It cannot have a personality of
its own without fighting all of them. The brief is: **warm neutral, one shadow,
two accent colours total, mono for numbers.**

### 6.1 Palette

Light (default) — warm-tinted greys, so cool posters (Blueprint, Deep Sea) read
as deliberately cool rather than as the UI's own tint:

| Token | Value | Use |
|---|---|---|
| `stage` | `#F4F3F1` | Preview stage background |
| `surface` | `#FFFFFF` | Panel, cards, bars |
| `surface-sunken` | `#FAF9F7` | Map data card interior, disclosure bodies |
| `line` | `#E4E2DE` | Hairlines, group dividers, control borders |
| `line-strong` | `#CBC8C2` | Input borders, ≥ 3:1 against surface |
| `text` | `#1B1A18` | Primary |
| `text-muted` | `#6B6862` | Secondary, help text — 5.55:1 on surface |
| `text-faint` | `#767068` | Group labels, units — 4.90:1 on surface, 4.65:1 on surface-sunken (shipped: the first draft pinned `#94908A`, which measured 3.17:1 / 3.02:1 and failed WCAG AA on every group label in the panel) |
| `accent` | `#2B2A27` | Primary button fill (near-black, not a brand colour) |
| `focus` | `#3C6DF0` | Focus rings and selection only. Never decorative. |
| `danger` | `#A4361F` | Error text and left rules |

Dark:

| Token | Value |
|---|---|
| `stage` | `#141312` |
| `surface` | `#1C1B19` |
| `surface-sunken` | `#171614` |
| `line` | `#2C2A27` |
| `line-strong` | `#403D39` |
| `text` | `#F2F0EC` |
| `text-muted` | `#A19D96` |
| `text-faint` | `#8A857E` (shipped: the first draft pinned `#706C66`, 3.30:1 / 3.47:1) |
| `accent` | `#F2F0EC` (dark text on it) |
| `focus` | `#6C97FF` |
| `danger` | `#E2836C` |

**Both inks clear WCAG AA in both themes, on both surfaces.** `text-muted` and
`text-faint` are the 11 px and 12 px type in the panel — exactly the text 4.5:1
is asked of — so neither is allowed to be decorative. The ramp still reads as a
ramp: faint sits between muted and the background, never past it.

**Both themes ship; the app follows the system preference and defaults to
light.** A toggle sits in the top bar. This is not a vanity feature: a Noir
poster is invisible on a white stage and a Nordic Light poster is invisible on a
black one. One toggle does double duty as a theme switch and as a *matting*
choice for judging the work. `→ both`

**Two chromatic colours in the entire UI**: the focus blue and the error rust.
No success green (success is the poster appearing), no warning amber (notices
use a hairline card with an icon, not a colour wash), no brand hue. Anything
coloured on screen either has keyboard focus, is broken, or is the poster.

### 6.2 Type

```
Sans:  ui-sans-serif, -apple-system, "SF Pro Text", "Segoe UI",
       Inter, system-ui, sans-serif
Mono:  ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace
```

| Role | Size / weight / spacing |
|---|---|
| Group label | 11 px / 600 / `0.08em` / uppercase / `text-faint` |
| Field label | 12 px / 500 / `text-muted` |
| Body, controls | 13 px / 400 / `text` |
| Help, captions | 12 px / 400 / `text-muted` / line-height 1.45 |
| Card titles | 13 px / 500 |
| Empty-state headline | 20 px / 450 / `text` |
| **Numbers** | 12 px mono, `font-variant-numeric: tabular-nums`, `text` |

Every dimension, coordinate, percentage, file size and elapsed time is set in
mono with tabular figures: `3508 × 4961 px`, `38.7078° N`, `24.1 MB`, `00:14`.
Two reasons. Practically, tabular figures stop the export bar and the timer from
jittering as digits change. Thematically, the poster itself prints its
coordinates in a mono-fallback face — the UI quotes its own output. That echo is
the only "styling" in the interface, and it costs nothing. `→ both`

The uppercase letterspaced group labels are a second, quieter echo: the poster's
title is rendered as `L  I  S  B  O  N`. The UI does the same thing at 11 px,
once per group. Two small rhymes, no third.

### 6.3 Spacing, shape, elevation

- **Base unit 4 px.** Rhythm: 4 / 8 / 12 / 16 / 24 / 32.
- Panel padding: 20 px horizontal, 20 px top.
- Group separation: 24 px above the divider, 20 px below the label.
- Control height 32 px. Buttons 34 px. Primary buttons 38 px.
- Gutters: 8 px between size cards, 6 px between theme swatches.
- **Radii:** 6 px controls and buttons, 8 px cards and the Map data box, 2 px
  theme swatches. Swatches stay nearly square because they are paint chips, not
  buttons — the shape carries the metaphor.
- **Exactly one shadow exists in the app**, and it is on the poster:
  `0 1px 2px rgba(0,0,0,.06), 0 12px 32px rgba(0,0,0,.10)` (light);
  `0 1px 2px rgba(0,0,0,.5), 0 16px 40px rgba(0,0,0,.45)` (dark).
  Panels, cards, dropdowns and toasts are separated by hairlines only. The
  poster is the only object in the room; everything else is architecture.
  `→ simple`
- The poster also gets a 1 px inset hairline at 8 % of `text`, so a pure-white
  Contrast Zones poster still has an edge on the light stage.

### 6.4 Motion

| Transition | Duration / easing |
|---|---|
| Hover, focus, control state | 120 ms `ease-out` |
| Disclosure and accordion | 180 ms `cubic-bezier(.2,0,.2,1)` |
| Preview cross-fade | 160 ms `linear` |
| Logo snap | 120 ms `ease-out` |
| Banner / notice enter | 160 ms, fade + 4 px rise |
| Progress line | 1.2 s indeterminate sweep |

Nothing bounces, nothing overshoots, nothing scales up from 0.9. The preview
cross-fade is `linear` rather than eased because an eased cross-fade between two
images of the same poster reads as a flicker.

`prefers-reduced-motion: reduce` → all durations to 0, the preview swaps
instantly, the indeterminate sweep becomes a static filled bar with the text
`Working…`, and the progress stage list is the primary indicator.

---

## 7. Accessibility

**Drag is an accelerator, never the only way.** The anchor picker is the primary
control and is present whether or not you ever touch the preview. This is stated
first because "drag the logo on the preview" was a decided interaction, and the
spec's obligation is to make sure it is never the *only* path.

| Concern | Specification |
|---|---|
| **Logo positioning, keyboard** | The anchor picker is a `radiogroup` of 6 radios in DOM order TL, TC, TR, above-title, BL, BR. Arrow keys move spatially (Left/Right along a row, Up/Down between rows), Space/Enter selects, Tab exits the group. Disabled anchors are skipped by arrows but remain in the accessibility tree with their reason. |
| **Logo positioning, from the preview** | The preview logo is focusable (`tabindex=0`, role `button`, name `Logo position: above title`). With it focused, arrow keys move to the nearest anchor in that direction; Escape moves focus to the panel picker. Same six destinations, no hidden capability. |
| **Focus visibility** | 2 px `focus` ring at 2 px offset, never removed. On theme swatches — which may be `#000000` or `#FFFFFF` — the ring is doubled: 2 px `surface` inner ring plus 2 px `focus` outer, so it is visible against any swatch. |
| **Selection without colour** | The selected theme swatch carries a check glyph, not just a ring. Its colour is computed per swatch with `themes.contrast_ratio()` against that theme's `bg` — black or white, whichever clears 4.5:1. The repo already has this function; reuse it. |
| **Accessible names** | Theme swatch: `"{name}. {description}"` — e.g. *"Noir. Pure black background with white/gray roads — modern gallery aesthetic."* Size card: `"A3, 3508 by 4961 pixels, portrait."` Preview image: `"Preview of Lisbon, Portugal in the Terracotta theme, A3 portrait."` — regenerated on every render so a screen reader user always knows what is on screen. |
| **Live regions** | Progress stages announce via `aria-live="polite"`: *"Found the city. Water loaded. Streets loaded. Drawing 84,213 roads."* Errors announce via `aria-live="assertive"`. The re-render top-line does **not** announce — it fires too often. |
| **Contrast** | Body and help text ≥ 4.5:1. Interactive borders and the slider track ≥ 3:1. **Every ink in §6.1 clears 4.5:1, `text-faint` included** — the original carve-out (*"used only for group labels that duplicate information available elsewhere"*) is no longer load-bearing and no longer relied on: the group labels are the smallest type in the app, so they were the exact text the exemption would have been claimed for. Both palettes are asserted, because an audit only ever sees the theme the page happens to be in. Poster colours are exempt — they are content, not interface. |
| **Every slider has a number** | Distance, logo size, logo opacity each pair a slider with a mono number input. Sliders are hostile to precision, to switch access, and to anyone who already knows the value they want. `→ both` |
| **Target sizes** | Minimum 32 × 32 px for all controls; theme swatches are 52 px; drag snap targets are 24 px circles with a 15 %-of-width capture radius, which is far larger than the visual dot. |
| **Reduced motion** | §6.4. |
| **Keyboard shortcuts** | Only three: ⌘↵ / Ctrl+Enter export, ⌘L / Ctrl+L focus the city field, Esc close drawer or dismiss a notice. Documented in the export tooltip and the `?` menu. No shortcut modal — a tool with three shortcuts does not need a cheat sheet. `→ simple` |
| **Zoom** | Layout holds to 200 % browser zoom by falling through the responsive breakpoints (§1.3); at 200 % on a 1440 px display the panel becomes the drawer, which is the correct behaviour. |
| **Never state-by-preview-alone** | Every stale, error, and disabled state has words. A user who cannot see the preview must still be able to tell that the map is out of date. |

---

## 8. What NOT to build

Ruthless list. Each entry names what it would have cost and what already covers
the need.

1. **An interactive map picker (Leaflet/MapLibre) for choosing the centre.**
   Needs a tile provider, a second attribution obligation, offline handling, and
   teaches a whole second map paradigm inside a map app. The manual coordinate
   fields — which already accept DMS via `lat_lon_parser` — cover the real need
   (nudging the centre off the geocoder's pin) at 2 % of the cost.

2. **`--all-themes` batch export.** 26 full-resolution renders is minutes of
   work and 26 files nobody asked for. The swatch grid plus sub-second theme
   switching already solves the discovery problem it was invented for.

3. **Rendered theme thumbnails.** 26 renders per city, invalidated on every
   distance and size change. JSON-derived chips are instant, honest about
   colour, and work before any city is loaded — which is strictly more useful.

4. **A theme editor / colour pickers.** Eleven colour keys × a picker × contrast
   validation × save-as is a second product. The 26 curated themes *are* the
   taste of this tool. The power path already exists for free: drop a JSON into
   `themes/` and it appears in the grid.

5. **Undo/redo and a version history.** Every setting is a visible, directly
   reversible control, and every export is already timestamped on disk. A undo
   stack would exist purely to undo things you can see.

6. **Saved projects, named setting presets, "recent configurations".** The whole
   document is nine visible values. Saving it is heavier than retyping it.

7. **Accounts, sharing, cloud sync, a print-service checkout.** It is a local
   server that writes a PNG to a folder. That is the entire product.

8. **Phone and tablet layouts (< 900 px).** The renderer runs on the same
   machine as the browser. Nobody is running a matplotlib pipeline from a phone.
   One honest message beats a compromised layout.

9. **Preview zoom and pan.** The preview is a 96 DPI proxy; zooming into it
   shows preview artefacts, not export quality, so the feature would actively
   mislead. Judge the composition at fit; judge the detail in the exported file.

10. **A separate field for `--country-label`.** The code settles it:
    `display_country = display_country or country_label or country`. It is a
    lower-priority legacy alias of `--display-country`. Two fields that fight
    over one output is a bug generator.

11. **An attribution toggle.** OpenStreetMap data is ODbL; credit is required.
    `render.py` draws it unconditionally and correctly. Making it a setting
    invites the wrong answer. One explanatory line in Advanced instead.

12. **A multi-city batch queue.** The public Overpass endpoint grants two
    concurrent slots per IP and punishes overrun — the repo's own comment
    documents 3 workers being *seven times slower* than sequential. A queue UI
    would be an elegant wrapper around getting rate-limited.

13. **Live as-you-type geocoding autocomplete.** Every keystroke is a Nominatim
    request against a rate-limited service that this app already leans on. The
    explicit `Load city` button is the honest gate; suggestion chips and cached
    recents cover the discovery need at zero network cost.

14. **A preferences or settings screen.** Everything lives on one screen. The
    only genuinely global concerns — the output folder and the cache — are two
    rows in Advanced.

15. **An in-app Google Fonts browser.** An API key, thumbnail rendering, search,
    and a licensing surface. Ten curated families plus a free-text field covers
    the real distribution of what people will type.

16. **Dragging the title block to arbitrary positions.** `layout.py` computes
    fixed metrics for three positions. Free positioning means a real layout
    engine, collision handling with the gradient fade, and a way to express the
    result on the command line. Bottom / Top / None is the honest surface.

17. **Multiple logos, logo rotation, logo tinting, logo drop shadows.**
    `place_logo` draws one image at one anchor. Everything beyond size and
    opacity is a compositing tool, and there are good ones already.

18. **Percentage progress for the OSM fetch.** Overpass returns no content
    length. A bar that sticks at 90 % is a bar nobody believes again. Real
    stage names and an honest elapsed timer.

19. **Auto-loading the city on blur or on chip click.** A 20 s network
    commitment must be a deliberate act. Everything cheap is automatic;
    everything expensive is a button. That asymmetry is the whole design.

20. **A "compare themes side by side" split view.** Splitting the stage halves
    the size of both posters, which is exactly the wrong trade for a
    colour-and-density judgement. Sub-second switching is a better comparison
    tool than simultaneity.

---

## 9. Implementation notes the UX depends on

Not code — constraints. If these are not honoured, specific parts of this spec
stop being true.

1. **Over-fetch so aspect changes stay local.**
   `compensated_dist = dist × (max(w,h)/min(w,h)) / 4`, and it is part of the
   cache key. Fetch once at the widest supported aspect (16 : 9 → `dist × 0.444`)
   and let `get_crop_limits` crop for everything narrower. Otherwise changing
   size hits the network and the Map data box stops being the whole truth
   (§3.4).

2. **The UI must not hardcode which fields are network-affecting.** The server
   returns `needs_fetch` with each settings diff; the UI renders staleness from
   that flag. This keeps §3.6 correct regardless of what (1) decides.

3. **Keep the projected graph and the edge-width array in session memory.**
   `get_edge_widths_by_type(g)` takes no theme, so a theme change only rebuilds
   the colour array — a pure map over edges. This is what makes §3.3 feel
   instant.

4. **Serialize renders; cancel superseded ones.** One matplotlib render at a
   time, newest queued, intermediates dropped.

5. **One OSM job in flight, ever.** Overpass grants two slots per IP; the fetch
   already uses both.

6. **Stage callbacks, not stdout scraping.** The pipeline currently `print`s and
   uses `tqdm`. §3.2 needs real progress events streamed over SSE or WebSocket:
   `geocode_start/done`, `fetch_start`, `fetch_layer_done{layer, cached}`,
   `render_start{edge_count}`, `save_start`, `done`, `error{kind, message}`.

7. **`create_poster` needs a variant that takes pre-fetched data and returns
   bytes**, rather than refetching and writing a file. The preview path needs
   bytes; the export path needs the file.

8. **`g.number_of_edges()`** supplies the "Drawing 84,213 roads" copy and the
   vector-size advisory threshold.

9. **`themes.contrast_ratio()`** picks the check-glyph colour per swatch
   (§7). Already in the repo.

10. **The preview renders the same inches at 96 DPI** — a3 at 96 DPI is
    1122 × 1584 px, comfortable for the stage at any supported window size.

---

## 10. Where each decision lands on the tension

| Decision | Serves |
|---|---|
| One bordered box owns every network-affecting input | **both** — teaches the cost model wordlessly; keeps advanced coordinate/network controls in reach |
| Three tiers of disclosure instead of two | **both** — group-local reveals keep contracts intact; the Advanced accordion absorbs the rest |
| Placeholder poster renders theme + typography before any city | **both** — newcomers play for free; the slow moment stops being first |
| Size as proportion cards, banded Print/Screen/Social | **simple** |
| Theme as 26 JSON-derived paint chips, no search, no thumbnails | **simple** |
| Selected-theme caption reuses the JSON descriptions verbatim | **comprehensive** |
| Logo controls hidden until a logo exists | **simple** |
| Drag on the preview, with all six targets shown during the drag | **both** |
| `above-title` disabled when the title isn't at the bottom | **simple** — five clean anchors over six with an asterisk |
| Out-of-order fetch stages, cached items labelled, no fake percentage | **comprehensive** |
| Cancel lets the download finish and warm the cache | **comprehensive** |
| 18,000 m default kept, with a one-tap "use driving roads" nudge | **both** |
| Partial-data notice when water/parks silently fail | **comprehensive** |
| Every slider paired with a mono number input | **both** |
| Light/dark toggle doubles as poster matting | **both** |
| Exactly one shadow, two chromatic colours, mono for all numbers | **simple** |
| Three keyboard shortcuts, no shortcuts modal | **simple** |
| Twenty features deliberately not built (§8) | **simple**, so that §2 can afford to be comprehensive |
