import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import networkx as nx  # noqa: E402
import pytest  # noqa: E402

from layout import compute_text_layout  # noqa: E402
from render import (  # noqa: E402
    create_gradient_fade,
    get_edge_colors_by_type,
    get_edge_widths_by_type,
    gradient_locations,
)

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


def _gradient_extent(location, extent_frac):
    fig, ax = plt.subplots()
    try:
        ax.set_xlim(0.0, 10.0)
        ax.set_ylim(0.0, 100.0)
        create_gradient_fade(ax, "#FFFFFF", location=location, extent_frac=extent_frac)
        return ax.images[-1].get_extent()[2:]
    finally:
        plt.close(fig)


def test_gradient_bottom_extent_starts_at_axis_floor():
    # Legacy default: bottom fade covers the lowest 25% of the axes.
    bottom, top = _gradient_extent("bottom", 0.25)
    assert bottom == pytest.approx(0.0)
    assert top == pytest.approx(25.0)


def test_gradient_top_extent_ends_at_axis_ceiling():
    bottom, top = _gradient_extent("top", 0.3)
    assert bottom == pytest.approx(70.0)
    assert top == pytest.approx(100.0)


def test_visible_text_frames_the_poster_with_both_fades():
    # Legacy frame: both edges fade whenever a text block is drawn, wherever it sits.
    assert gradient_locations(compute_text_layout(12, 16, "bottom")) == ("bottom", "top")
    assert gradient_locations(compute_text_layout(12, 16, "top")) == ("bottom", "top")


def test_no_text_means_no_fades():
    # text_position="none" is the wallpaper case: nothing for a scrim to sit under.
    assert compute_text_layout(12, 16, "none") is None
    assert gradient_locations(None) == ()
