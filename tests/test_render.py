import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import networkx as nx  # noqa: E402
import pytest  # noqa: E402

import render  # noqa: E402
from layout import compute_text_layout  # noqa: E402
from presets import SizeSpec  # noqa: E402
from render import (  # noqa: E402
    compensated_distance,
    create_gradient_fade,
    create_poster,
    get_edge_colors_by_type,
    get_edge_widths_by_type,
    gradient_locations,
    poster_scale_factor,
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


def test_edge_widths_default_scale_matches_legacy():
    # scale defaults to 1.0 so the 12x16 in CLI default renders byte-identically.
    g = _graph("motorway", "primary", "secondary", "tertiary", "residential")
    assert get_edge_widths_by_type(g) == [1.2, 1.0, 0.8, 0.6, 0.4]


@pytest.mark.parametrize("scale,expected", [
    (1.0, [1.2, 1.0, 0.8, 0.6, 0.4]),
    (2.5, [3.0, 2.5, 2.0, 1.5, 1.0]),
    (0.3, [0.36, 0.3, 0.24, 0.18, 0.12]),
])
def test_edge_widths_scale_linearly(scale, expected):
    g = _graph("motorway", "primary", "secondary", "tertiary", "residential")
    assert get_edge_widths_by_type(g, scale=scale) == pytest.approx(expected)


def test_edge_widths_scale_applies_to_the_default_bucket():
    g = _graph("footway")
    assert get_edge_widths_by_type(g, scale=2.0) == pytest.approx([0.8])


@pytest.mark.parametrize("width_in,height_in,expected", [
    (12.0, 16.0, 1.0),            # CLI default -- must stay exactly 1.0
    (16.0, 12.0, 1.0),            # landscape of the same poster
    (11.693333, 16.536667, 0.974),  # preset a3
    (30.0, 40.0, 2.5),            # --pixels 9000x12000, the reported bug
    (24.0, 32.0, 2.0),            # --pixels 7200x9600
    (4.0, 5.333333, 0.3333),      # --pixels 1200x1600, muddy in the other direction
    (3.6, 6.4, 0.3),              # presets mobile / instagram-story
])
def test_poster_scale_factor_table(width_in, height_in, expected):
    assert poster_scale_factor(width_in, height_in) == pytest.approx(expected, rel=1e-3)


def _plot_graph_kwargs(monkeypatch, tmp_path, size):
    """
    Drive create_poster far enough to capture the ox.plot_graph call, offline.

    Every collaborator that would touch the network, a real CRS or the font cache
    is stubbed. text_position="none" skips the typography block entirely, so no
    renderer and no font files are needed.
    """
    g = _graph("motorway", "primary", "secondary", "tertiary", "residential")
    captured = {}

    monkeypatch.setattr(render, "fetch_all", lambda *a, **kw: (g, None, None))
    monkeypatch.setattr(render.ox, "project_graph", lambda graph: graph)
    monkeypatch.setattr(render, "get_crop_limits", lambda *a, **kw: ((0.0, 1.0), (0.0, 1.0)))
    monkeypatch.setattr(render.ox, "plot_graph", lambda *a, **kw: captured.update(kw))
    monkeypatch.setattr(render.plt, "savefig", lambda *a, **kw: None)

    create_poster(
        "Testville", "Testland", (45.0, 12.0), 1000.0,
        tmp_path / "out.png", "png", THEME, size,
        text_position="none",
    )
    return captured


def test_create_poster_scales_edge_widths_to_poster_size(monkeypatch, tmp_path):
    # Regression guard on the *wiring*: dropping scale= at the call site must fail
    # here even though get_edge_widths_by_type and poster_scale_factor stay green.
    kwargs = _plot_graph_kwargs(monkeypatch, tmp_path, SizeSpec(30.0, 40.0, 300, exact_pixels=False))
    assert kwargs["edge_linewidth"] == pytest.approx([3.0, 2.5, 2.0, 1.5, 1.0])


def test_create_poster_leaves_the_default_size_at_legacy_widths(monkeypatch, tmp_path):
    kwargs = _plot_graph_kwargs(monkeypatch, tmp_path, SizeSpec(12.0, 16.0, 300, exact_pixels=False))
    assert kwargs["edge_linewidth"] == [1.2, 1.0, 0.8, 0.6, 0.4]


@pytest.mark.parametrize("dist,width_in,height_in,expected", [
    (2000, 12.0, 16.0, 667),                      # CLI default aspect
    (2000, 10.0, 13.333333333333334, 667),        # --pixels 3000x4000, same 3:4 poster
    (2000, 20.0, 26.666666666666668, 667),        # --pixels 6000x8000, same 3:4 poster
    (2000, 16.0, 9.0, 889),                       # the 16:9 over-fetch aspect
    (2000, 12.0, 12.0, 500),                      # square
    (18000, 12.0, 16.0, 6000),                    # the CLI default distance
])
def test_compensated_distance_rounds_to_whole_metres(dist, width_in, height_in, expected):
    result = compensated_distance(dist, width_in, height_in)
    assert result == expected
    assert isinstance(result, int)


def test_compensated_distance_is_orientation_symmetric():
    assert compensated_distance(2000, 12.0, 16.0) == compensated_distance(2000, 16.0, 12.0)


def test_same_aspect_different_pixels_share_a_cache_key():
    # These three are the same 3:4 poster. Before rounding they produced
    # 666.6666666666666 vs 666.6666666666667 and refetched identical data.
    keys = {
        compensated_distance(2000, 3600 / 300, 4800 / 300),
        compensated_distance(2000, 3000 / 300, 4000 / 300),
        compensated_distance(2000, 12.0, 16.0),
    }
    assert keys == {667}


def test_create_poster_fetches_at_a_whole_metre_radius(monkeypatch, tmp_path):
    seen = {}

    def fake_fetch_all(point, dist, network_type="all"):
        seen["dist"] = dist
        return None, None, None

    monkeypatch.setattr(render, "fetch_all", fake_fetch_all)
    with pytest.raises(RuntimeError, match="street network"):
        create_poster(
            "Venice", "Italy", (45.4371908, 12.3345898), 2000,
            str(tmp_path / "out.png"), "png", THEME,
            SizeSpec(3000 / 300, 4000 / 300, 300, exact_pixels=True),
        )
    assert seen["dist"] == 667
    assert isinstance(seen["dist"], int)
