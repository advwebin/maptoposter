import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from layout import (  # noqa: E402
    LogoSpec,
    compute_logo_box,
    compute_text_layout,
    fit_title_size,
    format_coords,
    is_latin_script,
    place_logo,
)


def test_legacy_12x16_bottom_positions():
    lay = compute_text_layout(12, 16, "bottom")
    assert lay.title_y == pytest.approx(0.14)
    assert lay.divider_y == pytest.approx(0.125)
    assert lay.country_y == pytest.approx(0.10)
    assert lay.coords_y == pytest.approx(0.07)
    assert lay.gradient_frac == pytest.approx(0.25)
    assert lay.at_top is False


def test_landscape_text_not_cramped():
    lay = compute_text_layout(16, 12, "bottom")
    # In a 12in-tall landscape the block keeps its physical size,
    # so fractions grow relative to the 12x16 portrait values.
    assert lay.coords_y > 0.07
    assert lay.title_y > lay.divider_y > lay.country_y > lay.coords_y


def test_top_position_mirrors_stack():
    lay = compute_text_layout(12, 16, "top")
    assert lay.at_top is True
    assert lay.title_y > lay.divider_y > lay.country_y > lay.coords_y
    assert lay.coords_y > 0.5


def test_none_returns_none():
    assert compute_text_layout(12, 16, "none") is None


def test_gradient_bounded_by_third():
    # gradient_frac = 4*min(w,h)/(12*h): exactly 1/3 when h <= w,
    # strictly less when h > w — never needs an artificial cap.
    lay = compute_text_layout(19.2, 3.6, "bottom")  # extreme banner, h < w
    assert lay.gradient_frac == pytest.approx(1 / 3)
    portrait = compute_text_layout(12, 16, "bottom")
    assert portrait.gradient_frac < 1 / 3


def test_unknown_position_raises():
    with pytest.raises(ValueError, match="bottom, top, or none"):
        compute_text_layout(12, 16, "middle")


def test_is_latin_script():
    assert is_latin_script("Paris")
    assert is_latin_script("São Paulo")
    assert not is_latin_script("東京")
    assert is_latin_script("123")


def test_format_coords_quadrants():
    assert format_coords(48.8566, 2.3522) == "48.8566° N / 2.3522° E"
    assert format_coords(-33.8688, 151.2093) == "33.8688° S / 151.2093° E"
    assert format_coords(40.7128, -74.0060) == "40.7128° N / 74.0060° W"


def test_fit_title_shrinks_long_names():
    fig, ax = plt.subplots(figsize=(12, 16))
    short = fit_title_size(fig, ax, "R  O  M  E", None, 60)
    long = fit_title_size(fig, ax, "L  L  A  N  F  A  I  R  P  W  L  L  G  W  Y  N  G  Y  L  L", None, 60)
    assert short == 60
    assert long < 60
    plt.close(fig)


def test_logo_box_corners():
    x0, y0 = compute_logo_box("top-left", 0.12, 0.08)
    assert x0 == pytest.approx(0.03) and y0 == pytest.approx(1 - 0.03 - 0.08)
    x0, y0 = compute_logo_box("bottom-right", 0.12, 0.08)
    assert x0 == pytest.approx(1 - 0.03 - 0.12) and y0 == pytest.approx(0.03)
    x0, y0 = compute_logo_box("top-center", 0.12, 0.08)
    assert x0 == pytest.approx((1 - 0.12) / 2)


def test_logo_box_above_title():
    x0, y0 = compute_logo_box("above-title", 0.2, 0.1, title_y=0.14)
    assert x0 == pytest.approx(0.4)
    assert y0 == pytest.approx(0.14 + 0.035)


def test_logo_box_above_title_without_text_block():
    _, y0 = compute_logo_box("above-title", 0.2, 0.1, title_y=None)
    assert y0 == pytest.approx(0.07 + 0.035)


def test_logo_box_rejects_unknown_position():
    with pytest.raises(ValueError, match="top-left"):
        compute_logo_box("middle", 0.1, 0.1)


def test_place_logo_adds_axes(tmp_path):
    logo_path = tmp_path / "logo.png"
    Image.new("RGBA", (200, 100), (255, 0, 0, 128)).save(logo_path)
    fig, ax = plt.subplots(figsize=(12, 16))
    n_axes_before = len(fig.axes)
    place_logo(fig, LogoSpec(path=str(logo_path)), 12, 16, title_y=0.14)
    assert len(fig.axes) == n_axes_before + 1
    # Height fraction = size * (img_h / img_w) * (fig_w / fig_h)
    # = 0.12 * (100/200) * (12/16) = 0.045
    assert fig.axes[-1].get_position().height == pytest.approx(0.12 * 0.5 * (12 / 16))
    plt.close(fig)
