"""
The browser half of Studio, checked without a browser.

`node --check` parses; it does not run. The boot harness runs: it executes the
real modules against index.html's own element tree, drives a whole load, and
fails on an unhandled rejection -- the class of defect that a parse check waves
through and that a person only finds by opening the page.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from ui import copy

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "ui" / "static"
MODULES = sorted((STATIC / "js").glob("*.js"))
HARNESS = ROOT / "tests" / "js" / "boot_harness.mjs"

NODE = shutil.which("node")
requires_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _source(name: str) -> str:
    """
    A module's source with adjacent string literals joined.

    A §5 sentence is wrapped across two lines when it will not fit in 100
    columns, and `"Takes about 20 seconds the first time. " + "Cached after
    that."` is the same sentence as the spec's -- the assertion should not be
    the reason the source has to be laid out badly.
    """
    text = (STATIC / "js" / name).read_text(encoding="utf-8")
    return re.sub(r'"\s*\+\s*"', "", text)


def _code(text: str) -> str:
    """Source with its comments removed, for rules that are about code only."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    # `(?<!:)` so a `https://` inside a string is not mistaken for a comment.
    return re.sub(r"(?<!:)//.*", "", text)


@requires_node
@pytest.mark.parametrize("module", MODULES, ids=lambda path: path.name)
def test_every_module_parses(module):
    result = subprocess.run([NODE, "--check", str(module)],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr


@requires_node
def test_the_app_boots_and_runs_a_load_under_a_stubbed_dom():
    result = subprocess.run([NODE, str(HARNESS)], cwd=ROOT,
                            capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.rstrip().endswith("PASS")


# City names, country names, logo filenames and the server's own error bodies
# are all somebody else's text, and one interpolated innerHTML makes any of them
# executable. The rule is the whole defence, so it is asserted rather than
# reviewed.
FORBIDDEN = ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write")


@pytest.mark.parametrize("construct", FORBIDDEN)
def test_no_module_ever_builds_markup_from_a_string(construct):
    offenders = [module.name for module in MODULES
                 if construct in _code(module.read_text(encoding="utf-8"))]
    assert offenders == []


# §5 is normative and these strings have no server to come from: nothing on the
# wire knows how long this browser has been waiting or that it gave up.
SPEC_COPY = {
    "stage.js": (
        "Big cities take a while. This gets cached, so next time is instant.",
        "Still going. Large areas with all road types can take a few minutes.",
        "Load driving roads instead",
        "Preview · 96 DPI · not export resolution",
        "exports as vector",
        " — from cache",
        " — waiting",
        "Try again",
        "Keep previous poster",
        "Retry those layers",
        "Dismiss",
        "Update",
        "Type a city, then load it.",
        "Themes and sizes work right now — the map arrives when you load one.",
    ),
    "panel-mapdata.js": (
        "Takes about 20 seconds the first time. Cached after that.",
        "Driving is much faster for large cities.",
        "When set, these replace the city lookup. ",
        "The city and country names are still printed on the poster.",
        "Add a city and country first.",
        "Set coordinates manually",
        "Choose which roads to include",
        "Load city",
        "Update map",
        "Loading…",
        "Use driving roads",
        "Try one of these",
        "Recently loaded",
    ),
    "panel-size.js": (
        "Custom…",
        "Swap width and height",
        "Approximate — inch sizes are trimmed to the artwork, so the final file is "
        "usually a few pixels off. Use pixel sizes if you need an exact number.",
        "Vector formats don't use DPI — they scale to any size.",
        "Output DPI",
        "Pixels",
        "Inches",
        "Print",
        "Screen",
        "Social",
    ),
    "panel-theme.js": (
        "Theme",
        # §4.7's footnote. The count and the filenames are the server's.
        "couldn't be read — ",
    ),
    "panel-text.js": (
        "Title block",
        "Bottom",
        "Top",
        "None",
        "Wallpaper mode — the map fills the whole poster.",
        "Changes only what's printed on the poster. The map stays where it is — "
        "useful for local spellings, like リスボン or Lisboa.",
        "No text to rename in wallpaper mode.",
        "Rename the labels",
        "Custom family name…",
        "Google Fonts family",
        "e.g. Josefin Sans",
        "City label",
        "Country label",
        "Roboto (bundled)",
    ),
}


@pytest.mark.parametrize("module,text",
                         [(module, text) for module, texts in SPEC_COPY.items()
                          for text in texts],
                         ids=lambda value: value if isinstance(value, str) else "")
def test_the_ui_says_what_the_spec_says(module, text):
    assert text in _source(module)


def test_the_cancel_notice_is_ui_copy_word_for_word():
    """
    §3.2's toast has no endpoint to come from -- cancelling is something this
    browser does to itself -- so the wording lives in both places and this is
    what keeps them the same sentence.
    """
    text = _source("stage.js")
    assert copy.CANCELLED["title"] in text
    assert copy.CANCELLED["body"].replace("{city}", "${place}") in text


@pytest.mark.parametrize("message", [copy.PARTIAL_LAYERS, copy.LARGE_AREA],
                         ids=["partial_layers", "large_area"])
def test_messages_the_server_sends_are_not_also_written_in_the_client(message):
    """
    The inverse rule. A second copy of a §5 string in JavaScript is a second
    place for it to drift, and the one in Python is the one under test.
    """
    joined = "\n".join(module.read_text(encoding="utf-8") for module in MODULES)
    assert message["title"] not in joined
    assert message["body"] not in joined


TIMING = r"cubic-bezier|steps|ease-in-out|ease-out|ease-in|\bease\b|\blinear\b"


def test_no_animation_declares_two_timing_functions():
    """
    Half the --motion-* tokens carry their easing (`160ms ease-out`) and half do
    not (`1.2s`), so `animation: rise var(--motion-banner) ease-out` expands to
    two timing functions -- an invalid shorthand, which the browser drops in
    silence. The animation simply never plays and nothing anywhere says why.
    """
    css = _code((STATIC / "style.css").read_text(encoding="utf-8"))
    tokens: dict[str, str] = {}
    for name, value in re.findall(r"(--motion-[\w-]+):\s*([^;]+);", css):
        # First definition wins: the later ones are the reduced-motion overrides,
        # which strip the easing and would hide the bug.
        tokens.setdefault(name, value)
    for shorthand in re.findall(r"animation:\s*([^;]+);", css):
        expanded = re.sub(r"var\((--[\w-]+)\)",
                          lambda match: tokens.get(match.group(1), ""), shorthand)
        found = re.findall(TIMING, expanded)
        assert len(found) <= 1, f"{shorthand!r} expands to {expanded!r}"


def test_no_input_grows_a_shadow_on_focus():
    """
    §6.3: exactly one shadow exists in this app and the poster has it. A focus
    shadow on an input is the most common way that rule quietly stops being true.
    """
    css = _code((STATIC / "style.css").read_text(encoding="utf-8"))
    shadows = [line.strip() for line in css.splitlines()
               if "box-shadow" in line and "--poster-shadow" not in line]
    assert shadows == []
