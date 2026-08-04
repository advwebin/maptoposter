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

import layout
from themes import contrast_ratio
from ui import copy, session

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "ui" / "static"
MODULES = sorted((STATIC / "js").glob("*.js"))
HARNESS = ROOT / "tests" / "js" / "boot_harness.mjs"
GEOMETRY = ROOT / "tests" / "js" / "geometry_test.mjs"

NODE = shutil.which("node")
requires_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _source(name: str) -> str:
    """
    A module's source with adjacent string literals joined.

    A §5 sentence is wrapped across two lines when it will not fit in 100
    columns, and `"Takes about 20 seconds the first time. " + "Cached after
    that."` is the same sentence as the spec's -- the assertion should not be
    the reason the source has to be laid out badly.

    Template literals join the same way: §2.6's vector advisory interpolates a
    formatted edge count into the middle of one of these sentences, so its first
    half is a backtick string and its second half is not.
    """
    text = (STATIC / "js" / name).read_text(encoding="utf-8")
    return re.sub(r'["`]\s*\+\s*["`]', "", text)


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


@requires_node
def test_the_logo_geometry_agrees_with_the_layout_engine():
    """
    §3.5's overlay reimplements compute_logo_box in JavaScript, and nothing
    between the two files would notice them drifting apart. The node side
    asserts the same numbers tests/test_layout.py does.
    """
    result = subprocess.run([NODE, str(GEOMETRY)], cwd=ROOT,
                            capture_output=True, text=True, timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.rstrip().endswith("PASS")


@pytest.mark.parametrize("name,value", [("LOGO_MARGIN", layout._LOGO_MARGIN),
                                        ("ABOVE_TITLE_GAP", layout._ABOVE_TITLE_GAP)],
                         ids=["margin", "above_title_gap"])
def test_the_drag_overlay_uses_the_pipelines_own_margins(name, value):
    """The other half of the mirror: the JS numbers are layout.py's numbers."""
    found = re.search(rf"export const {name} = ([\d.]+);", _source("logo-drag.js"))
    assert found is not None, f"{name} is not declared in logo-drag.js"
    assert float(found.group(1)) == value


def test_the_substituted_anchor_is_the_sessions_own():
    """
    The handle has to be drawn where the poster actually put the logo, which is
    session.FALLBACK_ANCHOR rather than the anchor the setting still names.
    """
    found = re.search(r'export const FALLBACK_ANCHOR = "([^"]+)";',
                      _source("logo-drag.js"))
    assert found is not None and found.group(1) == session.FALLBACK_ANCHOR


def test_the_picker_offers_every_anchor_the_pipeline_has():
    """
    §2.5's picker is the whole inventory or it is a lie: an anchor added to
    layout.LOGO_POSITIONS and left out of here is one the UI cannot reach.
    """
    source = _source("panel-logo.js")
    cells = re.search(r"const ANCHOR_CELLS = \[(.*?)\];", source, re.S)
    labels = re.search(r"const ANCHOR_LABELS = \{(.*?)\};", source, re.S)
    assert cells is not None and labels is not None
    assert sorted(re.findall(r'position: "([^"]+)"', cells.group(1))) \
        == sorted(layout.LOGO_POSITIONS)
    # Every cell also needs a name to be announced by (§7).
    assert sorted(re.findall(r'"([^"]+)":', labels.group(1))) \
        == sorted(layout.LOGO_POSITIONS)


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
    "panel-logo.js": (
        "Logo",
        "Drop a PNG or JPEG here",
        "browse",
        "Replace",
        "Remove",
        "Logo position",
        "Top left",
        "Top centre",
        "Top right",
        "Above title",
        "Bottom left",
        "Bottom right",
        # §4.7's reason for the one anchor that can be unavailable.
        "Available when the title block is at the bottom.",
        "Use it anyway",
        "Choose another",
        "Undo",
        "Width",
        "Opacity",
        "% of poster",
    ),
    "exportbar.js": (
        "Export poster",
        # §5's tooltip, and the sentence that removes an entire class of anxiety.
        "Renders fresh at full size — the preview is just a preview. ⌘↵",
        "Load a city first.",
        "Fix the size first.",
        "Show in folder",
        "Download",
        "Export again",
        "in posters/",
        "Last export: ",
        "PNG",
        "SVG",
        "PDF",
        "Image",
        "Vector",
    ),
    "panel-advanced.js": (
        "Advanced",
        "Output DPI",
        "Exact pixel size",
        "Orientation lock",
        "Natural",
        "Portrait",
        "Landscape",
        "Output folder",
        "Open",
        "Cached map data",
        "Clear cache",
        "Downloaded map data, kept so cities you've loaded before open instantly.",
        "Every poster credits © OpenStreetMap contributors. OpenStreetMap data "
        "requires it.",
    ),
    "shortcuts.js": (
        # §7's three shortcuts, which is the whole of the ? popover.
        "⌘↵ / Ctrl+Enter — Export poster",
        "⌘L / Ctrl+L — Focus the city field",
        "Esc — Close the drawer or dismiss a notice",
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


def test_the_moved_anchor_note_is_ui_copy_word_for_word():
    """
    §3.5's note has no endpoint to come from either: session.logo_spec
    substitutes the anchor at render time, and the settings echo carries the
    ingredients for the sentence rather than the sentence. So it lives in both
    places, and this is what keeps them one sentence -- including the
    documented deviation from §5's "bottom centre", which is a place
    layout.LOGO_POSITIONS cannot express.
    """
    assert copy.LOGO_ANCHOR_MOVED["body"] in _source("panel-logo.js")


def test_the_vector_advisory_is_ui_copy_word_for_word():
    """
    §2.6's advisory has no endpoint to come from: the edge count and the format
    both reach the panel in the settings echo, and the sentence is drawn from
    them in the browser. So it lives in two places, and this is what keeps them
    one sentence.
    """
    assert copy.VECTOR_SIZE["body"].replace("{edges}", "${thousands(edges)}") \
        in _source("exportbar.js")


def test_the_dpi_reason_has_one_home():
    """
    §2.2's custom panel and §2.7's Advanced group show the same §5 sentence for
    the same reason, and two copies of it are two chances for one to drift.
    """
    assert "DPI_VECTOR_REASON" in _source("panel-advanced.js")
    assert "Vector formats don't use DPI" not in _code(_source("panel-advanced.js"))


def test_the_city_shortcut_is_bound_exactly_once():
    """
    §7's ⌘L belongs to the field it names, so panel-mapdata.js binds it. A second
    binding in shortcuts.js would preventDefault twice and focus a field that
    already has focus -- and would be the file that does not own the input.
    """
    binders = [module.name for module in MODULES
               if re.search(r'toLowerCase\(\)\s*===\s*"l"', _code(
                   module.read_text(encoding="utf-8")))]
    assert binders == ["panel-mapdata.js"]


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


@pytest.mark.parametrize("theme,surfaces", [
    ("light", ("--surface", "--surface-sunken")),
    ("dark", ("--surface", "--surface-sunken")),
])
def test_secondary_ui_text_clears_wcag_aa_on_both_surfaces(theme, surfaces):
    """
    §6.1: the group labels and help text are the smallest type in the app (11px
    and 12px), so they are exactly the text WCAG asks 4.5:1 of. `--text-faint`
    shipped at 3.17:1 in light and 3.30:1 in dark -- a Lighthouse contrast
    failure on every MAP DATA / SIZE / THEME label in the panel.

    Both themes are checked because the audit only ever sees the one the page
    happens to be in, and the app opens in dark.
    """
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    if theme == "light":
        block = re.search(r":root \{(.*?)\n\}", css, re.S).group(1)
    else:
        block = re.search(r':root\[data-theme="dark"\] \{(.*?)\n\}', css, re.S).group(1)

    def token(name):
        found = re.search(rf"{name}:\s*(#[0-9A-Fa-f]{{6}});", block)
        assert found, f"{name} missing from the {theme} palette"
        return found.group(1)

    for ink in ("--text-muted", "--text-faint"):
        for ground in surfaces:
            ratio = contrast_ratio(token(ink), token(ground))
            assert ratio >= 4.5, (
                f"{theme}: {ink} {token(ink)} on {ground} {token(ground)} is {ratio:.2f}:1")
    # The ramp still has to read as a ramp: faint sits between muted and the
    # background, never past it.
    assert (contrast_ratio(token("--text-faint"), token("--surface"))
            < contrast_ratio(token("--text-muted"), token("--surface")))


def test_the_export_bar_can_give_before_the_primary_action_leaves_the_screen():
    """
    §2.7: the export bar is one fixed-height row, so it cannot wrap -- and
    `#exportbar > * { flex: 0 0 auto }` also stopped anything from shrinking.
    A DONE row with a real filename then measured 1160 px inside a 1024 px
    window and carried the Export button off the right edge. The filename is
    the only variable-width run in the bar, so it is the part that must be
    allowed to shrink and truncate.
    """
    css = _code((STATIC / "style.css").read_text(encoding="utf-8"))
    block = re.search(r"#export-result\s*\{([^}]*)\}", css)
    assert block, "#export-result must still be styled"
    body = block.group(1)
    assert re.search(r"flex:\s*0\s+1\s", body), "the filename run must be allowed to shrink"
    assert re.search(r"min-width:\s*0", body), "a flex item needs min-width:0 to shrink below content"
    truncation = re.search(r"#export-result\s*>\s*span:first-child\s*\{([^}]*)\}", css)
    assert truncation and "ellipsis" in truncation.group(1), "the filename must truncate, not clip"


def test_no_input_grows_a_shadow_on_focus():
    """
    §6.3: exactly one shadow exists in this app and the poster has it. A focus
    shadow on an input is the most common way that rule quietly stops being true.
    """
    css = _code((STATIC / "style.css").read_text(encoding="utf-8"))
    shadows = [line.strip() for line in css.splitlines()
               if "box-shadow" in line and "--poster-shadow" not in line]
    assert shadows == []
