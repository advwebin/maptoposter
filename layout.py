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
    # = 4*min(w, h)/(12*h), i.e. exactly 1/3 when h <= w and strictly
    # less when h > w, so no artificial upper cap is needed.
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
