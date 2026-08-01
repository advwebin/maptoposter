import pytest

from presets import PRESETS, SizeSpec, parse_pixels, resolve_size


def test_default_matches_legacy():
    spec = resolve_size()
    assert spec == SizeSpec(12.0, 16.0, 300, exact_pixels=False)


def test_explicit_inches_passthrough():
    spec = resolve_size(width_in=10, height_in=20, dpi=150)
    assert (spec.width_in, spec.height_in, spec.dpi) == (10, 20, 150)
    assert spec.exact_pixels is False


def test_preset_mobile():
    spec = resolve_size(preset="mobile")
    assert spec.exact_pixels is True
    assert spec.dpi == 300
    assert spec.width_in == pytest.approx(1080 / 300)
    assert spec.height_in == pytest.approx(1920 / 300)


def test_preset_orientation_flip():
    spec = resolve_size(preset="hd", orientation="portrait")
    assert spec.width_in < spec.height_in


def test_orientation_noop_when_already_matching():
    spec = resolve_size(preset="hd", orientation="landscape")
    assert spec.width_in == pytest.approx(1920 / 300)


def test_pixels_override_preset():
    spec = resolve_size(preset="4k", pixels="100x200")
    assert spec.width_in == pytest.approx(100 / 300)
    assert spec.height_in == pytest.approx(200 / 300)


def test_pixels_with_custom_dpi():
    spec = resolve_size(pixels="960x960", dpi=96)
    assert spec.width_in == pytest.approx(10.0)


def test_parse_pixels_variants():
    assert parse_pixels("1920x1080") == (1920, 1080)
    assert parse_pixels("1920X1080") == (1920, 1080)
    assert parse_pixels("1920×1080") == (1920, 1080)


@pytest.mark.parametrize("bad", ["1920", "axb", "1920x", "0x100", "-5x100", "1x2x3"])
def test_parse_pixels_rejects(bad):
    with pytest.raises(ValueError):
        parse_pixels(bad)


def test_unknown_preset_lists_available():
    with pytest.raises(ValueError, match="mobile"):
        resolve_size(preset="bogus")


def test_pixel_cap():
    with pytest.raises(ValueError, match="12000"):
        resolve_size(pixels="13000x100")


def test_all_presets_resolve():
    for name in PRESETS:
        spec = resolve_size(preset=name)
        assert spec.width_in > 0 and spec.height_in > 0
