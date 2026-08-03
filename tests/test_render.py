import io

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import networkx as nx  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402

import render  # noqa: E402
from layout import LogoSpec, compute_text_layout  # noqa: E402
from presets import SizeSpec  # noqa: E402
from progress import emit  # noqa: E402
from render import (  # noqa: E402
    ATTRIBUTION_TEXT,
    PREVIEW_DPI,
    FetchedData,
    RenderOptions,
    compensated_distance,
    create_gradient_fade,
    create_poster,
    get_edge_colors_by_type,
    get_edge_widths_by_type,
    gradient_locations,
    poster_scale_factor,
    render_poster_figure,
    save_figure,
)
from tests.conftest import THEME  # noqa: E402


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


def test_the_fade_toggle_removes_both_edges():
    # §2.4's Edge fade, off: no edges at all, so no artists rather than invisible
    # ones -- and the answer does not depend on where the title block is.
    lay = compute_text_layout(12, 16, "bottom")
    assert gradient_locations(lay, False) == ()
    assert gradient_locations(compute_text_layout(12, 16, "top"), False) == ()
    assert gradient_locations(lay, True) == ("bottom", "top")
    # Wallpaper mode is unconditional: the toggle cannot put a fade back.
    assert gradient_locations(None, True) == ()


def _gradient_alphas(location, opacity):
    fig, ax = plt.subplots()
    try:
        ax.set_xlim(0.0, 10.0)
        ax.set_ylim(0.0, 100.0)
        create_gradient_fade(ax, "#FFFFFF", location=location, opacity=opacity)
        # The image's data runs 0..1 through the colormap, so the ramp is read
        # off the map itself rather than off the pixels it was drawn into.
        return ax.images[-1].get_cmap()(np.linspace(0, 1, 256))[:, 3]
    finally:
        plt.close(fig)


def test_fade_opacity_defaults_to_the_legacy_full_ramp():
    alphas = _gradient_alphas("bottom", 1.0)
    assert alphas[0] == pytest.approx(1.0)
    assert alphas[-1] == pytest.approx(0.0)


@pytest.mark.parametrize("opacity", [0.0, 0.25, 0.5, 1.0])
def test_fade_opacity_scales_the_maximum_without_reshaping_the_ramp(opacity):
    for location, flat_end in (("bottom", 0), ("top", -1)):
        alphas = _gradient_alphas(location, opacity)
        assert alphas[flat_end] == pytest.approx(opacity)
        assert alphas[-1 - flat_end] == pytest.approx(0.0)
        # Still linear: every step is the same size, so a weaker fade is the
        # same gradient seen through the map rather than a different curve.
        steps = np.diff(alphas)
        assert steps.max() - steps.min() == pytest.approx(0.0, abs=1e-12)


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
    # save_figure writes through the figure it is handed, not through pyplot's
    # current-figure shim, so the write is stubbed on Figure itself. Without this
    # the 30x40 in case really encodes a 9000x12000 px PNG.
    monkeypatch.setattr(render.plt.Figure, "savefig", lambda self, *a, **kw: None)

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


def _options(**overrides):
    base = dict(theme=THEME, size=SizeSpec(12.0, 16.0, 300, exact_pixels=True), dist=2000,
                display_city="Venice", display_country="Italy")
    base.update(overrides)
    return RenderOptions(**base)


def test_render_poster_figure_returns_a_correctly_sized_figure(stub_osm, tiny_graph):
    data = FetchedData(graph=tiny_graph, water=None, parks=None, point=(45.4371908, 12.3345898))
    fig = render_poster_figure(data, _options())
    try:
        assert tuple(fig.get_size_inches()) == (12.0, 16.0)
        assert stub_osm["plot_graph"]["edge_linewidth"] == pytest.approx([0.4, 1.2])
        assert stub_osm["plot_graph"]["edge_color"] == ["#4A4A4A", "#0A0A0A"]
    finally:
        plt.close(fig)


def test_render_poster_figure_scales_road_widths_with_the_poster(stub_osm, tiny_graph):
    data = FetchedData(graph=tiny_graph, water=None, parks=None, point=(45.4371908, 12.3345898))
    fig = render_poster_figure(data, _options(size=SizeSpec(30.0, 40.0, 300, exact_pixels=True)))
    try:
        assert stub_osm["plot_graph"]["edge_linewidth"] == pytest.approx([1.0, 3.0])
    finally:
        plt.close(fig)


def test_render_poster_figure_crops_to_the_aspect_compensated_radius(stub_osm, tiny_graph):
    data = FetchedData(graph=tiny_graph, water=None, parks=None, point=(45.4371908, 12.3345898))
    fig = render_poster_figure(data, _options())
    try:
        ax = fig.axes[0]
        half_x = (ax.get_xlim()[1] - ax.get_xlim()[0]) / 2
        half_y = (ax.get_ylim()[1] - ax.get_ylim()[0]) / 2
        assert half_y == pytest.approx(667)          # compensated_distance(2000, 12, 16)
        assert half_x == pytest.approx(667 * 12 / 16)
    finally:
        plt.close(fig)


def test_render_poster_figure_reuses_a_supplied_projection(monkeypatch, stub_osm, tiny_graph):
    projections = []
    monkeypatch.setattr(render.ox, "project_graph",
                        lambda g: projections.append(g) or g)
    data = FetchedData(graph=tiny_graph, water=None, parks=None,
                       point=(45.4371908, 12.3345898), graph_proj=tiny_graph)
    fig = render_poster_figure(data, _options())
    plt.close(fig)
    assert projections == []


def test_placeholder_renders_typography_without_a_graph(stub_osm):
    data = FetchedData(graph=None, water=None, parks=None, point=(0.0, 0.0))
    fig = render_poster_figure(data, _options(display_city="City", display_country="Country"))
    try:
        texts = [t.get_text() for t in fig.axes[0].texts]
        assert "C  I  T  Y" in texts
        assert "COUNTRY" in texts
        assert "0.0000° N / 0.0000° E" in texts
        assert ATTRIBUTION_TEXT in texts
        assert "plot_graph" not in stub_osm
        # Both axes are asserted: the empty frame's inward cut to the poster
        # aspect only shows up in x, and x alone pins _empty_map_frame's aspect
        # branch (dropping it leaves the y assert green).
        ax = fig.axes[0]
        assert (ax.get_ylim()[1] - ax.get_ylim()[0]) / 2 == pytest.approx(667)
        assert (ax.get_xlim()[1] - ax.get_xlim()[0]) / 2 == pytest.approx(667 * 12 / 16)
    finally:
        plt.close(fig)


def test_placeholder_honours_text_position_none(stub_osm):
    data = FetchedData(graph=None, water=None, parks=None, point=(0.0, 0.0))
    fig = render_poster_figure(data, _options(text_position="none"))
    try:
        # Wallpaper mode: attribution only, and no gradient scrims.
        assert [t.get_text() for t in fig.axes[0].texts] == [ATTRIBUTION_TEXT]
        # ax.images is an ArtistList, which never compares equal to a plain list.
        assert list(fig.axes[0].images) == []
    finally:
        plt.close(fig)


def _poster_pixels(tiny_graph, **fade):
    """The rendered poster's actual pixels, small enough to render six times."""
    size = SizeSpec(4.0, 6.0, 100, exact_pixels=True)
    data = FetchedData(graph=tiny_graph, water=None, parks=None,
                       point=(45.4371908, 12.3345898))
    fig = render_poster_figure(data, _options(size=size, **fade))
    try:
        buffer = io.BytesIO()
        save_figure(fig, buffer, size, "png", facecolor=THEME["bg"])
    finally:
        plt.close(fig)
    return Image.open(io.BytesIO(buffer.getvalue())).convert("RGBA").tobytes()


def test_the_fade_defaults_render_the_legacy_poster(stub_osm, tiny_graph):
    # The pin on "the defaults change nothing". Comparing decoded pixels rather
    # than PNG bytes on purpose: the encoder's metadata is not the poster, and a
    # test that could fail on it would be a test nobody trusts.
    default = _poster_pixels(tiny_graph)
    spelled_out = _poster_pixels(tiny_graph, fade_enabled=True, fade_height=1.0,
                                 fade_opacity=1.0)
    assert default == spelled_out
    # And it is not vacuously green: each of the three genuinely moves pixels,
    # so an implementation that quietly stopped drawing the fade would fail here
    # rather than pass by drawing nothing twice.
    assert _poster_pixels(tiny_graph, fade_enabled=False) != default
    assert _poster_pixels(tiny_graph, fade_opacity=0.5) != default
    assert _poster_pixels(tiny_graph, fade_height=2.0) != default


def test_the_fade_toggle_keeps_the_text_block(stub_osm, tiny_graph):
    # The whole difference between switching the fade off and wallpaper mode:
    # no scrims either way, but the title, country and coordinates still print.
    data = FetchedData(graph=tiny_graph, water=None, parks=None,
                       point=(45.4371908, 12.3345898))
    fig = render_poster_figure(data, _options(fade_enabled=False))
    try:
        assert list(fig.axes[0].images) == []
        texts = [t.get_text() for t in fig.axes[0].texts]
        assert "V  E  N  I  C  E" in texts
        assert "ITALY" in texts
    finally:
        plt.close(fig)


def test_the_fade_extent_reaches_the_figure_through_the_layout(stub_osm, tiny_graph):
    # Regression guard on the *wiring*: fade_height has to arrive at
    # compute_text_layout, and the resulting frac at create_gradient_fade. Both
    # unit tests stay green if either call site drops its argument.
    data = FetchedData(graph=tiny_graph, water=None, parks=None,
                       point=(45.4371908, 12.3345898))
    for height, expected in ((1.0, 0.25), (2.0, 0.5)):
        fig = render_poster_figure(data, _options(fade_height=height))
        try:
            ax = fig.axes[0]
            y_range = ax.get_ylim()[1] - ax.get_ylim()[0]
            bottom = next(image for image in ax.images
                          if image.get_extent()[2] == ax.get_ylim()[0])
            covered = (bottom.get_extent()[3] - bottom.get_extent()[2]) / y_range
            assert covered == pytest.approx(expected)
        finally:
            plt.close(fig)


def test_render_poster_figure_places_a_logo(stub_osm, tmp_path):
    logo_path = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (255, 0, 0, 255)).save(logo_path)
    data = FetchedData(graph=None, water=None, parks=None, point=(0.0, 0.0))
    fig = render_poster_figure(
        data, _options(logo=LogoSpec(path=str(logo_path), position="top-right")))
    try:
        assert len(fig.axes) == 2
    finally:
        plt.close(fig)


def test_save_figure_writes_png_bytes_to_a_buffer():
    fig, _ = plt.subplots(figsize=(1, 1))
    buffer = io.BytesIO()
    save_figure(fig, buffer, SizeSpec(1.0, 1.0, 96, exact_pixels=True), "png",
                facecolor="#FFFFFF")
    plt.close(fig)
    assert buffer.getvalue()[:8] == b"\x89PNG\r\n\x1a\n"


def test_save_figure_preview_uses_preview_dpi(tmp_path):
    fig, _ = plt.subplots(figsize=(2, 3))
    out = tmp_path / "preview.png"
    save_figure(fig, str(out), SizeSpec(2.0, 3.0, 300, exact_pixels=True), "png",
                facecolor="#FFFFFF", preview=True)
    plt.close(fig)
    assert Image.open(out).size == (2 * PREVIEW_DPI, 3 * PREVIEW_DPI)


def test_save_figure_keeps_the_tight_bbox_path_for_inch_sizes(tmp_path):
    fig, ax = plt.subplots(figsize=(2, 3))
    # A poster's axes is full-bleed and unframed; with the default axes the tight
    # bbox would shrink to the tick labels instead and measure nothing useful.
    ax.set_position((0.0, 0.0, 1.0, 1.0))
    ax.set_axis_off()
    out = tmp_path / "tight.png"
    save_figure(fig, str(out), SizeSpec(2.0, 3.0, 100, exact_pixels=False), "png",
                facecolor="#FFFFFF")
    plt.close(fig)
    # bbox_inches="tight", pad_inches=0.05 => 0.1 in of padding on each axis.
    assert Image.open(out).size == (210, 310)


def test_create_poster_fetches_renders_and_writes(monkeypatch, stub_osm, tiny_graph, tmp_path):
    monkeypatch.setattr(render, "fetch_all",
                        lambda point, dist, network_type="all": (tiny_graph, None, None))
    out = tmp_path / "venice.png"
    create_poster("Venice", "Italy", (45.4371908, 12.3345898), 2000, str(out), "png",
                  THEME, SizeSpec(4.0, 6.0, 100, exact_pixels=True))
    assert out.exists()
    assert not plt.get_fignums(), "create_poster must close the figure it opened"


def test_save_figure_normalises_an_uppercase_format(tmp_path):
    # A server caller passing "PNG" must still get the dpi branch, and must be
    # able to hand over a Path rather than a str.
    fig, _ = plt.subplots(figsize=(2, 3))
    out = tmp_path / "upper.png"
    save_figure(fig, out, SizeSpec(2.0, 3.0, 300, exact_pixels=True), "PNG",
                facecolor="#FFFFFF", preview=True)
    plt.close(fig)
    assert Image.open(out).size == (2 * PREVIEW_DPI, 3 * PREVIEW_DPI)


def test_render_poster_figure_reports_the_edge_count_it_drew(
    stub_osm, tiny_graph, progress_recorder
):
    data = FetchedData(graph=tiny_graph, water=None, parks=None, point=(45.4371908, 12.3345898))
    fig = render_poster_figure(data, _options(), progress=progress_recorder)
    plt.close(fig)
    assert progress_recorder.events == ["render_start"]
    assert progress_recorder.payload("render_start") == {
        "edge_count": tiny_graph.number_of_edges()
    }


def test_placeholder_reports_a_zero_edge_count(stub_osm, progress_recorder):
    data = FetchedData(graph=None, water=None, parks=None, point=(0.0, 0.0))
    fig = render_poster_figure(data, _options(), progress=progress_recorder)
    plt.close(fig)
    assert progress_recorder.payload("render_start") == {"edge_count": 0}


def test_save_figure_reports_the_save_stage(progress_recorder):
    fig, _ = plt.subplots(figsize=(1, 1))
    save_figure(fig, io.BytesIO(), SizeSpec(1.0, 1.0, 96, exact_pixels=True), "png",
                facecolor="#FFFFFF", progress=progress_recorder)
    plt.close(fig)
    assert progress_recorder.events == ["save_start"]
    assert progress_recorder.payload("save_start") == {"fmt": "png", "preview": False}


def test_emit_without_a_callback_is_a_no_op():
    emit(None, "render_start", edge_count=3)


def test_a_failing_progress_callback_never_aborts_the_pipeline(stub_osm, tiny_graph, capsys):
    # The Studio client closing its tab mid-render leaves an SSE queue whose
    # put() raises. That must cost a stderr line, not the poster.
    def boom(event, payload):
        raise RuntimeError("SSE client vanished")

    data = FetchedData(graph=tiny_graph, water=None, parks=None, point=(45.4371908, 12.3345898))
    fig = render_poster_figure(data, _options(), progress=boom)
    buffer = io.BytesIO()
    try:
        save_figure(fig, buffer, SizeSpec(1.0, 1.0, 96, exact_pixels=True), "png",
                    facecolor="#FFFFFF", progress=boom)
    finally:
        plt.close(fig)
    assert buffer.getvalue()[:8] == b"\x89PNG\r\n\x1a\n"
    stderr = capsys.readouterr().err
    assert "SSE client vanished" in stderr
    assert "render_start" in stderr and "save_start" in stderr
