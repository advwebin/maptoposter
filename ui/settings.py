"""One settings object, its validation, and the two questions the client must not
answer for itself: what will be exported, and does this need a new download."""

from dataclasses import dataclass, field, fields
from typing import Any

from layout import compute_text_layout
from presets import DEFAULT_DPI, MAX_PIXELS_PER_SIDE, PRESETS, SizeSpec, resolve_size
from render import compensated_distance
from ui import copy

# §9.1 -- fetch once at the widest aspect any size can ask for (16:9) and let
# get_crop_limits crop locally for everything narrower. Costs ~78% more fetched
# area on the first load; buys size, orientation and pixel changes that never
# touch the network, which is what keeps the Map data card honest.
OVERFETCH_WIDTH_IN = 16.0
OVERFETCH_HEIGHT_IN = 9.0

MIN_DISTANCE_M = 1000
MAX_DISTANCE_M = 30000
MAX_INCHES_PER_SIDE = 20.0

# Fallbacks when the preset and the pixel inputs are both cleared -- the CLI's
# own --width/--height defaults, so the two front ends agree.
DEFAULT_WIDTH_IN = 12.0
DEFAULT_HEIGHT_IN = 16.0

TEXT_POSITIONS = ("bottom", "top", "none")
NETWORK_TYPES = ("all", "drive", "bike", "walk")
FORMATS = ("png", "svg", "pdf")
ORIENTATIONS = ("portrait", "landscape")

DEFAULT_SETTINGS: dict[str, Any] = {
    "city": "", "country": "", "distance": 18000,
    "latitude": None, "longitude": None, "network_type": "all",
    "preset": "a3", "pixels_w": None, "pixels_h": None,
    "width_in": None, "height_in": None, "dpi": DEFAULT_DPI, "orientation": None,
    "theme": "terracotta", "text_position": "bottom", "font_family": None,
    "display_city": None, "display_country": None,
    "logo_position": "above-title", "logo_size": 0.12, "logo_opacity": 1.0,
    "format": "png",
}


def _clamp(value, low, high):
    return max(low, min(high, value))


# The endpoint takes arbitrary JSON, so every coercion below degrades rather
# than raises: a hand-edited or half-typed field must not 500 the panel.
def _opt_int(value):
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _opt_float(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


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
            # The slider is the control of record (§2.1); the paired number input
            # accepts any integer inside its range, so clamp rather than reject.
            distance=_clamp(_int_or(merged["distance"], DEFAULT_SETTINGS["distance"]),
                            MIN_DISTANCE_M, MAX_DISTANCE_M),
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
            theme=str(merged["theme"]),
            text_position=_choice(merged["text_position"], TEXT_POSITIONS, "bottom"),
            font_family=_opt_str(merged["font_family"]),
            display_city=_opt_str(merged["display_city"]),
            display_country=_opt_str(merged["display_country"]),
            logo_position=str(merged["logo_position"]),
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


def resolve_settings(s: Settings) -> Resolved:
    """
    Turn a Settings into a SizeSpec plus everything the panel has to display:
    resolved pixels, per-field errors (§4.7), notices (§2.1), the text-layout
    metrics the drag targets need (§3.5), and the two disabled-state flags.
    """
    errors: list[dict] = []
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
        if width_in > MAX_INCHES_PER_SIDE or height_in > MAX_INCHES_PER_SIDE:
            # The CLI clamps silently; the UI says so (§4.7).
            errors.append(_error("width_in", copy.OVER_INCH_CAP))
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
    when a custom size is wider than 16:9 and needs more.
    """
    return max(
        compensated_distance(s.distance, OVERFETCH_WIDTH_IN, OVERFETCH_HEIGHT_IN),
        compensated_distance(s.distance, size.width_in, size.height_in),
    )


def distance_caption(distance: int) -> str:
    """The live zone caption under the Area slider (§2.1)."""
    for upper, caption in copy.DISTANCE_ZONES:
        if upper is None or distance < upper:
            return caption
    return copy.DISTANCE_ZONES[-1][1]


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
        "distance_caption": distance_caption(s.distance),
        "fetch_radius": fetch_radius(s, resolved.size),
        "needs_fetch": session.needs_fetch(),
        "loading": session.is_loading(),
        "loaded": session.loaded_summary(),
    }
