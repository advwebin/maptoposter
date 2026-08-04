"""One settings object, its validation, and the two questions the client must not
answer for itself: what will be exported, and does this need a new download."""

import math
from dataclasses import dataclass, field, fields
from typing import Any

from lat_lon_parser import parse

from layout import LOGO_POSITIONS, compute_text_layout
from presets import (
    DEFAULT_DPI,
    DEFAULT_HEIGHT_IN,
    DEFAULT_WIDTH_IN,
    MAX_PIXELS_PER_SIDE,
    PRESETS,
    SizeSpec,
    resolve_size,
)
from render import compensated_distance
from themes import get_available_themes
from ui import copy

# §9.1 -- fetch once at the widest aspect any size can ask for (16:9) and let
# get_crop_limits crop locally for everything narrower. Costs ~78% more fetched
# area on the first load; buys size, orientation and pixel changes that never
# touch the network, which is what keeps the Map data card honest.
OVERFETCH_WIDTH_IN = 16.0
OVERFETCH_HEIGHT_IN = 9.0

MIN_DISTANCE_M = 1000
# The Area *slider's* maximum, and nothing else's. Its ticks and its feel are
# calibrated for this range, so it keeps it -- but the paired number input is
# the control of record for anyone who knows the number they want, and refusing
# to type 50 km into it was a cap on the poster rather than on the widget.
MAX_DISTANCE_M = 30000
# What the number input will accept, and therefore what validation clamps to.
# A hard ceiling rather than none at all: `distance` reaches Overpass through
# fetch_radius, and an unbounded one is a continent-sized query.
MAX_MANUAL_DISTANCE_M = 100000
MAX_INCHES_PER_SIDE = 20.0

# Ceiling on what one OSM job may ask for: the largest distance the panel will
# accept, at the 16:9 over-fetch, rounded up.
#
# THE INVARIANT, and the reason this is computed rather than typed: for every
# accepted distance and every size at most as wide as 16:9,
#
#     fetch_radius(s, size) >= compensated_distance(s.distance, w, h)
#
# -- the fetch always covers what get_crop_limits will crop to. It holds because
# compensated_distance is monotone in both the distance and the aspect, so the
# widest over-fetch of the largest legal distance bounds every one of them, and
# ceil() keeps the bound on the right side of compensated_distance's round().
# Raise MAX_MANUAL_DISTANCE_M without this line following it and the poster's
# outer edges render blank: fetched less than the frame shows.
#
# Aspects *wider* than 16:9 are the one documented exception -- 12000x100 px is
# inside every other cap and would otherwise compute a ~3,000 km radius and hand
# it straight to Overpass. Those posters get a fetch that is cropped rather than
# country-sized: the extreme edges of the frame run out of roads before the
# download runs out of patience.
FETCH_RADIUS_MAX_M = math.ceil(
    MAX_MANUAL_DISTANCE_M * (OVERFETCH_WIDTH_IN / OVERFETCH_HEIGHT_IN) / 4
)

DEFAULT_THEME = "terracotta"
DEFAULT_LOGO_POSITION = "above-title"

# §2.4's Edge fade. Multipliers, not metrics: 1.0 is layout._GRADIENT_EXTENT_IN
# and the legacy full-alpha ramp, so the defaults render exactly what shipped.
FADE_HEIGHT_MIN = 0.25
FADE_HEIGHT_MAX = 2.0

TEXT_POSITIONS = ("bottom", "top", "none")
NETWORK_TYPES = ("all", "drive", "bike", "walk")
FORMATS = ("png", "svg", "pdf")
ORIENTATIONS = ("portrait", "landscape")

DEFAULT_SETTINGS: dict[str, Any] = {
    "city": "", "country": "", "distance": 18000,
    "latitude": None, "longitude": None, "network_type": "all",
    "preset": "a3", "pixels_w": None, "pixels_h": None,
    "width_in": None, "height_in": None, "dpi": DEFAULT_DPI, "orientation": None,
    "theme": DEFAULT_THEME, "text_position": "bottom", "font_family": None,
    "fade_enabled": True, "fade_height": 1.0, "fade_opacity": 1.0,
    "display_city": None, "display_country": None,
    "logo_position": DEFAULT_LOGO_POSITION, "logo_size": 0.12, "logo_opacity": 1.0,
    "format": "png",
}


def _clamp(value, low, high):
    return max(low, min(high, value))


# The endpoint takes arbitrary JSON, so every coercion below degrades rather
# than raises: a hand-edited or half-typed field must not 500 the panel.
#
# OverflowError is in every except tuple because it is an ArithmeticError, not a
# ValueError: `{"distance": 1e400}` decodes to float('inf') and int(inf) raises
# it. Non-finite floats are then rejected outright -- NaN compares False against
# everything, so it slips through _clamp unchanged and lands in the response as
# a value no JSON decoder is obliged to accept.
def _finite(value):
    return value if isinstance(value, float) and math.isfinite(value) else None


def _opt_int(value):
    if value in (None, ""):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed


def _opt_float(value):
    if value in (None, ""):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return _finite(parsed)


def _opt_str(value):
    if value in (None, ""):
        return None
    return str(value)


def _int_or(value, default):
    parsed = _opt_int(value)
    return default if parsed is None else parsed


def _float_or(value, default):
    parsed = _opt_float(value)
    return default if parsed is None else parsed


def _choice(value, allowed, default):
    return value if value in allowed else default


def _theme_choice(value):
    """
    Normalise to a theme that exists on disk.

    Nothing here loads the file, so a bogus name is a deferred failure rather
    than an immediate one -- and `../../etc/passwd` would reach os.path.join in
    themes.load_theme. Normalising at the door closes both.
    """
    return _choice(value, tuple(get_available_themes()), DEFAULT_THEME)


@dataclass(frozen=True)
class Settings:
    city: str = ""
    country: str = ""
    distance: int = 18000
    latitude: str | None = None
    longitude: str | None = None
    network_type: str = "all"
    preset: str | None = "a3"
    pixels_w: int | None = None
    pixels_h: int | None = None
    width_in: float | None = None
    height_in: float | None = None
    dpi: int = DEFAULT_DPI
    orientation: str | None = None
    theme: str = "terracotta"
    text_position: str = "bottom"
    font_family: str | None = None
    fade_enabled: bool = True
    fade_height: float = 1.0
    fade_opacity: float = 1.0
    display_city: str | None = None
    display_country: str | None = None
    logo_position: str = "above-title"
    logo_size: float = 0.12
    logo_opacity: float = 1.0
    format: str = "png"

    @classmethod
    def from_payload(cls, payload: dict) -> "Settings":
        """Coerce a JSON body into a Settings, ignoring anything unrecognised."""
        merged = {**DEFAULT_SETTINGS, **{k: v for k, v in (payload or {}).items()
                                         if k in DEFAULT_SETTINGS}}
        return cls(
            city=str(merged["city"] or ""),
            country=str(merged["country"] or ""),
            # Clamped to what the *number input* accepts, not to the slider's
            # range (§2.1): above 30 km the slider pins at its maximum and the
            # number carries the true value. Clamp rather than reject, because
            # both controls hand over whatever they hold.
            distance=_clamp(_int_or(merged["distance"], DEFAULT_SETTINGS["distance"]),
                            MIN_DISTANCE_M, MAX_MANUAL_DISTANCE_M),
            latitude=_opt_str(merged["latitude"]),
            longitude=_opt_str(merged["longitude"]),
            network_type=_choice(merged["network_type"], NETWORK_TYPES, "all"),
            # An unknown preset falls back to the custom-inches path rather than
            # letting resolve_size raise on a value the panel can never produce.
            preset=_choice(_opt_str(merged["preset"]), tuple(PRESETS), None),
            pixels_w=_opt_int(merged["pixels_w"]),
            pixels_h=_opt_int(merged["pixels_h"]),
            width_in=_opt_float(merged["width_in"]),
            height_in=_opt_float(merged["height_in"]),
            dpi=_int_or(merged["dpi"], DEFAULT_DPI),
            orientation=_choice(_opt_str(merged["orientation"]), ORIENTATIONS, None),
            theme=_theme_choice(merged["theme"]),
            text_position=_choice(merged["text_position"], TEXT_POSITIONS, "bottom"),
            font_family=_opt_str(merged["font_family"]),
            # §2.4's three fade fields are render-only: none of them is in
            # place_key or fetch_radius, so changing one can never make the map
            # stale. bool() rather than a check -- like every other coercion
            # here it degrades instead of raising, and the panel sends a real
            # boolean; a hand-edited one is simply read for its truthiness.
            fade_enabled=bool(merged["fade_enabled"]),
            fade_height=_clamp(_float_or(merged["fade_height"], 1.0),
                               FADE_HEIGHT_MIN, FADE_HEIGHT_MAX),
            fade_opacity=_clamp(_float_or(merged["fade_opacity"], 1.0), 0.0, 1.0),
            display_city=_opt_str(merged["display_city"]),
            display_country=_opt_str(merged["display_country"]),
            # layout.compute_logo_box raises on an unknown anchor, so an unchecked
            # value here is a 500 deferred to the first render.
            logo_position=_choice(merged["logo_position"], LOGO_POSITIONS,
                                  DEFAULT_LOGO_POSITION),
            logo_size=_clamp(_float_or(merged["logo_size"], 0.12), 0.04, 0.40),
            logo_opacity=_clamp(_float_or(merged["logo_opacity"], 1.0), 0.0, 1.0),
            format=_choice(merged["format"], FORMATS, "png"),
        )

    def as_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}

    @property
    def has_coordinates(self) -> bool:
        return bool(self.latitude) and bool(self.longitude)

    @property
    def poster_city(self) -> str:
        return self.display_city or self.city or "City"

    @property
    def poster_country(self) -> str:
        return self.display_country or self.country or "Country"


@dataclass(frozen=True)
class Resolved:
    size: SizeSpec
    width_px: int
    height_px: int
    errors: list = field(default_factory=list)
    notices: list = field(default_factory=list)
    layout: dict | None = None
    dpi_enabled: bool = True
    above_title_enabled: bool = True


def _error(field_name: str, message: dict, **values) -> dict:
    return {"field": field_name, "kind": "validation",
            **copy.formatted(message, **values)}


# lat_lon_parser accepts decimal, DMS and a good deal in between, which is why
# §2.1 offers one free-text field rather than three number inputs per axis.
# What it does not do is say which of the two fields was wrong, or notice a
# latitude of 95: it is a parser, not a validator.
_COORDINATE_RULES = (
    ("latitude", 90.0, copy.BAD_LATITUDE, copy.LATITUDE_RANGE),
    ("longitude", 180.0, copy.BAD_LONGITUDE, copy.LONGITUDE_RANGE),
)


def coordinate_errors(s: Settings) -> list[dict]:
    """
    §4.7: an unreadable coordinate reddens its own field, not the country's.

    Checked here rather than in the load job because the panel has to be able to
    say so before the button is pressed -- and because the job's only channel
    for a failure is the geocode error, which attaches to Country and would send
    someone to re-spell a city name that was never the problem.
    """
    errors: list[dict] = []
    for name, limit, unreadable, out_of_range in _COORDINATE_RULES:
        raw = getattr(s, name)
        if raw is None or not str(raw).strip():
            continue
        try:
            value = parse(raw)
        except Exception:
            # ValueError in every case seen, but the parser is regex-driven over
            # arbitrary user text and this is a validator: it may not raise.
            errors.append(_error(name, unreadable))
            continue
        if abs(value) > limit:
            errors.append(_error(name, out_of_range))
    return errors


def resolve_settings(s: Settings) -> Resolved:
    """
    Turn a Settings into a SizeSpec plus everything the panel has to display:
    resolved pixels, per-field errors (§4.7), notices (§2.1), the text-layout
    metrics the drag targets need (§3.5), and the two disabled-state flags.
    """
    errors: list[dict] = coordinate_errors(s)
    notices: list[dict] = []

    dpi = s.dpi
    if dpi < 1:
        errors.append(_error("dpi", copy.BAD_DPI))
        dpi = DEFAULT_DPI

    preset = s.preset
    pixels = None
    width_in, height_in = s.width_in, s.height_in

    if s.pixels_w is not None or s.pixels_h is not None:
        px_w, px_h = s.pixels_w or 0, s.pixels_h or 0
        for name, value in (("pixels_w", px_w), ("pixels_h", px_h)):
            if value < 1:
                errors.append(_error(name, copy.PIXELS_POSITIVE))
            elif value > MAX_PIXELS_PER_SIDE:
                errors.append(_error(name, copy.OVER_PIXEL_CAP))
        px_w = _clamp(px_w or 1, 1, MAX_PIXELS_PER_SIDE)
        px_h = _clamp(px_h or 1, 1, MAX_PIXELS_PER_SIDE)
        pixels = f"{px_w}x{px_h}"
        preset = None
    elif preset is None:
        width_in = width_in or DEFAULT_WIDTH_IN
        height_in = height_in or DEFAULT_HEIGHT_IN
        # The CLI clamps silently; the UI says so (§4.7) -- and says it against
        # the side that is actually too long, so the right input goes red.
        for side, length in (("width_in", width_in), ("height_in", height_in)):
            if length > MAX_INCHES_PER_SIDE:
                errors.append(_error(side, copy.OVER_INCH_CAP))
        width_in = _clamp(width_in, 0.1, MAX_INCHES_PER_SIDE)
        height_in = _clamp(height_in, 0.1, MAX_INCHES_PER_SIDE)
        biggest = round(max(width_in, height_in) * dpi)
        if biggest > MAX_PIXELS_PER_SIDE:
            errors.append(_error("dpi", copy.OVER_COMPUTED_CAP,
                                 inches=max(width_in, height_in), dpi=dpi,
                                 pixels=f"{biggest:,}",
                                 cap=f"{MAX_PIXELS_PER_SIDE:,}"))

    size = resolve_size(preset=preset, pixels=pixels,
                        width_in=width_in if width_in is not None else DEFAULT_WIDTH_IN,
                        height_in=height_in if height_in is not None else DEFAULT_HEIGHT_IN,
                        dpi=dpi, orientation=s.orientation)

    # §2.1: a distance typed past the slider is a deliberate choice, so this
    # says what it costs rather than offering to undo it. First, because it is
    # the more consequential of the two and they can both be up at once.
    if s.distance > MAX_DISTANCE_M:
        notices.append({"kind": "huge_area", **copy.formatted(copy.HUGE_AREA)})
    if s.distance > 12000 and s.network_type == "all":
        notices.append({"kind": "large_area", "action": "use_driving_roads",
                        **copy.formatted(copy.LARGE_AREA)})

    lay = compute_text_layout(size.width_in, size.height_in, s.text_position)
    layout = None if lay is None else {"title_y": lay.title_y, "at_top": lay.at_top}

    return Resolved(
        size=size,
        width_px=round(size.width_in * size.dpi),
        height_px=round(size.height_in * size.dpi),
        errors=errors,
        notices=notices,
        layout=layout,
        dpi_enabled=(s.format == "png"),
        above_title_enabled=(s.text_position == "bottom"),
    )


def place_key(s: Settings) -> tuple:
    """
    Identity of the OSM job these settings would run.

    Everything outside this tuple is free and instant -- that is the promise the
    Map data card makes (§0). Manual coordinates win over the city name, because
    when they are set the geocoder is never consulted.
    """
    if s.has_coordinates:
        return ("coords", (s.latitude or "").strip(), (s.longitude or "").strip(),
                s.distance, s.network_type)
    return ("place", s.city.strip().lower(), s.country.strip().lower(),
            s.distance, s.network_type)


def fetch_radius(s: Settings, size: SizeSpec) -> int:
    """
    Metres to fetch: the 16:9 over-fetch, or the poster's own compensated radius
    when a custom size is wider than 16:9 and needs more -- never more than
    FETCH_RADIUS_MAX_M, whatever the aspect asks for.
    """
    wanted = max(
        compensated_distance(s.distance, OVERFETCH_WIDTH_IN, OVERFETCH_HEIGHT_IN),
        compensated_distance(s.distance, size.width_in, size.height_in),
    )
    return min(wanted, FETCH_RADIUS_MAX_M)


def distance_caption(distance: int) -> str:
    """The live zone caption under the Area slider (§2.1)."""
    for upper, caption in copy.DISTANCE_ZONES:
        if upper is None or distance < upper:
            return caption
    return copy.DISTANCE_ZONES[-1][1]


def stale_message(session) -> dict | None:
    """
    §3.6's banner, worded here rather than in the browser.

    The sentence names the city and the area *on screen*, and the panel no
    longer holds either of those -- they are precisely what the user changed.
    Only the session knows what was actually downloaded, so only the session can
    write this line without guessing.
    """
    loaded = session.loaded
    if loaded is None or not session.needs_fetch():
        return None
    return copy.formatted(copy.STALE_MAP, city=loaded.city,
                          distance=f"{loaded.distance / 1000:g}")


def settings_response(session) -> dict:
    """The exact body POST /api/settings returns."""
    s, resolved = session.settings, session.resolved
    return {
        "settings": s.as_dict(),
        "width_px": resolved.width_px,
        "height_px": resolved.height_px,
        "dpi": resolved.size.dpi,
        "exact_pixels": resolved.size.exact_pixels,
        "aspect": resolved.size.width_in / resolved.size.height_in,
        "errors": resolved.errors,
        "notices": resolved.notices,
        "layout": resolved.layout,
        "dpi_enabled": resolved.dpi_enabled,
        "above_title_enabled": resolved.above_title_enabled,
        # §4.6: the durable half of the font verdict. The timely half is the
        # font_error event -- the download happens on the render worker, long
        # after the POST that asked for the family was answered.
        "font_error": session.font_error(),
        # §2.5: the session owns the upload, so the panel's four controls are
        # restored from here on a reload rather than from the upload response
        # the reloaded page never saw. The bytes behind it are GET /api/logo.
        "logo": session.logo_summary(),
        "logo_notices": session.logo_notices(),
        "distance_caption": distance_caption(s.distance),
        "fetch_radius": fetch_radius(s, resolved.size),
        "needs_fetch": session.needs_fetch(),
        "loading": session.is_loading(),
        "loaded": session.loaded_summary(),
        "stale": stale_message(session),
    }
