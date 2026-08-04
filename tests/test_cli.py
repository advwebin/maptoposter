"""End-to-end CLI argument tests.

Every case here must fail fast during argument validation, before any
geocoding or Overpass call, so the suite stays offline.
"""

import json
import os
import subprocess
import sys

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_cli(*argv):
    return subprocess.run(
        [sys.executable, "create_map_poster.py", *argv],
        capture_output=True, text=True, cwd=REPO_ROOT,
    )


@pytest.fixture
def fake_logo(tmp_path):
    """A path that exists on disk (contents never read during validation)."""
    path = tmp_path / "logo.png"
    path.write_bytes(b"")
    return str(path)


def test_help_lists_new_flags():
    result = run_cli("--help")
    for flag in ("--preset", "--pixels", "--dpi", "--orientation", "--network-type",
                 "--preview", "--logo", "--logo-position", "--logo-size",
                 "--logo-opacity", "--text-position", "--no-fade", "--fade-height",
                 "--fade-opacity"):
        assert flag in result.stdout


@pytest.mark.parametrize("flag,bad", [
    ("--fade-height", "24"),
    ("--fade-height", "201"),
    ("--fade-height", "-10"),
    ("--fade-opacity", "-1"),
    ("--fade-opacity", "101"),
])
def test_bad_fade_percentages_fail_fast(flag, bad):
    # Validated without --no-fade and without a logo: both are percentages of
    # their own, checked on every run rather than only when something enables them.
    result = run_cli("-c", "Paris", "-C", "France", flag, bad)
    assert result.returncode == 1
    assert flag in result.stdout + result.stderr
    assert "Traceback" not in result.stdout + result.stderr


def test_unknown_preset_fails_fast():
    result = run_cli("-c", "Paris", "-C", "France", "--preset", "bogus")
    assert result.returncode == 1
    assert "mobile" in result.stdout + result.stderr


def test_bad_pixels_fails_fast():
    result = run_cli("-c", "Paris", "-C", "France", "--pixels", "abc")
    assert result.returncode == 1
    assert "1920x1080" in result.stdout + result.stderr


def test_oversized_pixels_fails_fast():
    result = run_cli("-c", "Paris", "-C", "France", "--pixels", "20000x1080")
    assert result.returncode == 1
    assert "12000" in result.stdout + result.stderr


def test_missing_logo_file_fails_fast():
    result = run_cli("-c", "Paris", "-C", "France", "--logo", "no_such_file.png")
    assert result.returncode == 1
    assert "no_such_file.png" in result.stdout + result.stderr


def test_non_positive_dpi_fails_fast():
    result = run_cli("-c", "Paris", "-C", "France", "--dpi", "0")
    result_neg = run_cli("-c", "Paris", "-C", "France", "--dpi", "-300")
    for res in (result, result_neg):
        assert res.returncode == 1
        assert "--dpi" in res.stdout + res.stderr
        assert "Traceback" not in res.stdout + res.stderr


def test_inches_times_dpi_over_pixel_cap_fails_fast():
    result = run_cli("-c", "Paris", "-C", "France", "-W", "20", "-H", "20", "--dpi", "900")
    assert result.returncode == 1
    assert "12000" in result.stdout + result.stderr


def test_bad_logo_opacity_fails_fast(fake_logo):
    result = run_cli("-c", "Paris", "-C", "France", "--logo", fake_logo,
                     "--logo-opacity", "1.5")
    assert result.returncode == 1
    assert "--logo-opacity" in result.stdout + result.stderr


@pytest.mark.parametrize("bad_size", ["0", "-0.2", "1.5"])
def test_bad_logo_size_fails_fast(fake_logo, bad_size):
    result = run_cli("-c", "Paris", "-C", "France", "--logo", fake_logo,
                     "--logo-size", bad_size)
    assert result.returncode == 1
    assert "--logo-size" in result.stdout + result.stderr


def test_invalid_theme_reports_validation_error_without_traceback():
    theme_path = os.path.join(REPO_ROOT, "themes", "_pytest_broken.json")
    with open(theme_path, "w", encoding="utf-8") as handle:
        json.dump({"name": "Broken", "bg": "not-a-color"}, handle)
    try:
        result = run_cli("-c", "Paris", "-C", "France", "-t", "_pytest_broken")
    finally:
        os.remove(theme_path)
    combined = result.stdout + result.stderr
    assert result.returncode == 1
    assert "Invalid theme" in combined
    assert "Traceback" not in combined


def test_malformed_json_theme_reports_error_without_traceback():
    """A theme file that is not valid JSON must fail as a friendly message,
    not as a raw json.JSONDecodeError traceback."""
    theme_path = os.path.join(REPO_ROOT, "themes", "_pytest_malformed.json")
    with open(theme_path, "w", encoding="utf-8") as handle:
        handle.write("{ not json")
    try:
        result = run_cli("-c", "Paris", "-C", "France", "-t", "_pytest_malformed")
    finally:
        os.remove(theme_path)
    combined = result.stdout + result.stderr
    assert result.returncode == 1
    assert "Traceback" not in combined
    assert "Error:" in combined


def test_generate_output_filename_preview_suffix():
    from create_map_poster import generate_output_filename

    plain = generate_output_filename("Venice", "noir", "png")
    preview = generate_output_filename("Venice", "noir", "png", preview=True)
    assert plain.endswith(".png")
    assert not plain.endswith("_preview.png")
    assert preview.endswith("_preview.png")
