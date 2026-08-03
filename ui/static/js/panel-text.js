// §2.4 -- the title block, the font, and the two names that are printed rather
// than looked up. Three of these four controls are one line each; the fourth is
// behind a disclosure, because renaming Lisbon to リスボン is a thing about ten
// people in a hundred want and none of them want to scroll past.

import { el, segmented, setText, setValue, sliderPair } from "./dom.js";
import { percent } from "./format.js";
import { pushSettings, store } from "./app.js";

const POSITIONS = [["bottom", "Bottom"], ["top", "Top"], ["none", "None"]];

// ui.settings clamps both to the same bounds (FADE_HEIGHT_MIN/MAX and 0..1), as
// percentages here because that is the unit the controls are calibrated in.
// Constants rather than the inputs' own min/max, for panel-logo's reason: a
// control that reads its bounds off its own DOM stops clamping the day somebody
// edits the markup.
const FADE_HEIGHT_MIN = 25;
const FADE_HEIGHT_MAX = 200;
const FADE_OPACITY_MIN = 0;
const FADE_OPACITY_MAX = 100;

// ui.catalog.CURATED_FONTS[0]. The bundled Roboto is not a Google family and
// must never be downloaded, so the string is compared, not retyped.
const BUNDLED = "Roboto (bundled)";
const CUSTOM = "Custom family name…";

// §5 helper text and §4.7's disabled reason, verbatim.
const WALLPAPER_HINT = "Wallpaper mode — the map fills the whole poster.";
const RENAME_HELP = "Changes only what's printed on the poster. The map stays where "
  + "it is — useful for local spellings, like リスボン or Lisboa.";
const RENAME_REASON = "No text to rename in wallpaper mode.";

// §2.4's fade rows. Invented wording: the fade was never a control before, so
// §5 has no line for it. The help sentence says what the scrim is *for*, because
// "Edge fade" on its own describes an effect rather than a reason to want one;
// the reason is the one below it, in §4.7's shape -- a disabled control says in
// words what would bring it back, not only in a tooltip.
const FADE_HELP = "The soft scrim the title sits on, at the top and bottom edges.";
const FADE_OFF_REASON = "Turn Edge fade on to adjust it.";

// §4.6's downloading state. Invented wording, because nothing on the wire knows
// that this browser has just asked for a family it has not seen resolved yet --
// the server only speaks about a font once it has tried to load one.
const downloading = (family) => `Downloading ${family}…`;

export function mountText(root) {
  const commit = (patch) => {
    store.patchSettings(patch);
    pushSettings().catch(() => {});
  };

  const fonts = store.get().bootstrap?.fonts ?? [BUNDLED];
  // §4.6: "Cached: instant, no state shown". The server listed the families
  // already on disk at boot; anything that resolves during this session joins
  // them, so switching away and back is silent the second time too.
  const cached = new Set(store.get().bootstrap?.cached_fonts ?? []);

  /* ----------------------------------------------------------- title block */

  const positions = segmented({
    id: "text-position", label: "Title block", options: POSITIONS,
    onSelect: (value) => commit({ text_position: value }),
  });
  const wallpaperHint = el("p", { id: "wallpaper-hint", class: "help", hidden: true,
                                  textContent: WALLPAPER_HINT });

  /* ------------------------------------------------------------------ font */

  const customFont = el("input", {
    id: "font-custom", type: "text", placeholder: "e.g. Josefin Sans", hidden: true,
    "aria-label": "Google Fonts family",
    onchange: (e) => selectFamily(e.target.value.trim() || null),
  });
  const fontSelect = el("select", {
    id: "font-select",
    onchange: (e) => {
      if (e.target.value === CUSTOM) {
        // Nothing to commit yet: the family is whatever gets typed next, and
        // until then the disclosure is open on the user's say-so, not on state.
        wantsCustom = true;
        customFont.hidden = false;
        customFont.focus();
        return;
      }
      selectFamily(e.target.value);
    },
  }, [...fonts, CUSTOM].map((family) =>
    el("option", { value: family, textContent: family })));
  const fontState = el("p", { id: "font-state", class: "help", "aria-live": "polite" });

  /* -------------------------------------------------------------- the fade */

  // A checkbox, not a segmented control: this is one thing that is on or off,
  // and the three-option idiom next to it is what the title *position* uses.
  const fadeToggle = el("input", {
    id: "fade-enabled", type: "checkbox", "aria-describedby": "fade-help",
    onchange: (event) => commit({ fade_enabled: event.target.checked }),
  });
  const fadeHeight = sliderPair({
    id: "fade-height", label: "Height",
    low: FADE_HEIGHT_MIN, high: FADE_HEIGHT_MAX,
    ariaLabel: "Fade height as a percentage of standard",
    caption: (v) => `${v}% of standard`,
    onCommit: (v) => commit({ fade_height: v / 100 }),
  });
  const fadeOpacity = sliderPair({
    id: "fade-opacity", label: "Opacity",
    low: FADE_OPACITY_MIN, high: FADE_OPACITY_MAX,
    ariaLabel: "Fade opacity percentage", caption: (v) => `${v}%`,
    onCommit: (v) => commit({ fade_opacity: v / 100 }),
  });
  const fadeReason = el("p", { id: "fade-reason", class: "help", hidden: true,
                               textContent: FADE_OFF_REASON });
  // One node for the whole block, so wallpaper mode hides it in one place. The
  // two pairs are *disabled* rather than hidden when the toggle is off (§4.7):
  // what they hold is still what the fade will be when it comes back, and a
  // control that vanishes takes its value out of sight with it.
  const fadeBlock = el("div", { id: "fade-controls" }, [
    el("div", { class: "toggle-row" }, [
      fadeToggle,
      el("label", { class: "field-label", for: "fade-enabled",
                    textContent: "Edge fade" }),
    ]),
    el("p", { id: "fade-help", class: "help", textContent: FADE_HELP }),
    ...fadeHeight.nodes, ...fadeOpacity.nodes, fadeReason,
  ]);

  /* ------------------------------------------------------------- the names */

  const cityLabel = el("input", {
    id: "display-city", type: "text", "aria-describedby": "rename-reason",
    oninput: (e) => commit({ display_city: e.target.value || null }),
  });
  const countryLabel = el("input", {
    id: "display-country", type: "text", "aria-describedby": "rename-reason",
    oninput: (e) => commit({ display_country: e.target.value || null }),
  });
  const renameReason = el("p", { id: "rename-reason", class: "help", hidden: true,
                                 textContent: RENAME_REASON });
  const renameSummary = el("summary", { textContent: "Rename the labels" });
  const disclosure = el("details", { id: "disclosure-labels" }, [
    renameSummary,
    el("label", { class: "field-label", for: "display-city", textContent: "City label" }),
    cityLabel,
    el("label", { class: "field-label", for: "display-country",
                  textContent: "Country label" }),
    countryLabel,
    renameReason,
    el("p", { class: "help", textContent: RENAME_HELP }),
  ]);

  root.replaceChildren(
    el("span", { class: "group-label", textContent: "Text" }),
    el("p", { class: "field-label", textContent: "Title block" }),
    positions.node, wallpaperHint,
    el("label", { class: "field-label", for: "font-select", textContent: "Font" }),
    fontSelect, customFont, fontState,
    fadeBlock,
    disclosure,
  );

  /* ------------------------------------------------------------- the fonts */

  // §4.6: a family this browser has asked for and not yet seen the render make
  // up its mind about. The download takes up to ten seconds and happens on the
  // render worker, so the settings echo that answers the change cannot know.
  let pending = null;
  // The same verdict as the echo's, arriving on the bus the moment the render
  // hits it -- without this the "Downloading…" line has nothing to end it and
  // the panel would go on claiming a font that is not being used.
  let liveError = null;
  // The custom field is revealed by a choice, not by a setting: it has to stay
  // on screen while it is being typed into, before there is any family to echo.
  let wantsCustom = false;

  function selectFamily(family) {
    // The bundled Roboto is the absence of a family, not a family named after it.
    const chosen = !family || family === BUNDLED ? null : family;
    // Only a family this machine has never fetched is worth a line about it.
    pending = chosen && !cached.has(chosen) ? chosen : null;
    liveError = null;
    wantsCustom = Boolean(chosen) && !fonts.includes(chosen);
    commit({ font_family: chosen });
  }

  function render(state) {
    const s = state.settings;

    // §4.7: with no title block there is nothing to rename, and the disclosure
    // says so rather than merely going grey.
    const wallpaper = s.text_position === "none";
    positions.render(s.text_position);
    wallpaperHint.hidden = !wallpaper;
    disclosure.toggleAttribute("data-disabled", wallpaper);
    renameReason.hidden = !wallpaper;
    renameSummary.title = wallpaper ? RENAME_REASON : "";
    [cityLabel, countryLabel].forEach((node) => {
      node.disabled = wallpaper;
      node.title = wallpaper ? RENAME_REASON : "";
    });

    // §2.4: wallpaper mode has no fade at all -- render.gradient_locations
    // returns no edges without a text layout, whatever these three say -- so the
    // whole block goes rather than sitting there disabled. It is the one control
    // in this group whose *absence* is the honest state: there is nothing to
    // turn on. Everything below reads the echo, never the checkbox's own memory.
    fadeBlock.hidden = wallpaper;
    fadeToggle.checked = s.fade_enabled;
    const fadeOff = !s.fade_enabled;
    fadeHeight.render(percent(s.fade_height));
    fadeOpacity.render(percent(s.fade_opacity));
    fadeHeight.disable(fadeOff, FADE_OFF_REASON);
    fadeOpacity.disable(fadeOff, FADE_OFF_REASON);
    fadeReason.hidden = !fadeOff;

    // §5: the placeholder is the name that would be printed if this were empty.
    cityLabel.placeholder = s.city || "Lisbon";
    countryLabel.placeholder = s.country || "Portugal";
    setValue(cityLabel, s.display_city);
    setValue(countryLabel, s.display_country);

    // §4.6: never leave the UI claiming a font that isn't being used. Both the
    // echo and the bus name the family they failed on, so a verdict about the
    // family the user has already moved on from is discarded rather than shown.
    const failed = [state.server?.font_error, liveError]
      .find((error) => error && error.family === s.font_family) ?? null;
    const family = s.font_family;
    const custom = Boolean(family) && !fonts.includes(family);
    customFont.hidden = !(custom || wantsCustom);
    // Only ever written with a family: a field being typed into is never
    // cleared by a render that happened to arrive mid-word.
    if (custom) setValue(customFont, family);
    // The select shows what is being drawn with, which after a failure is the
    // bundled family -- the poster is real and the select has to match it. It is
    // set directly rather than through setValue: a select has no half-typed
    // state to protect, and §4.6's revert has to happen even while it has focus.
    const shown = failed ? BUNDLED
      : (custom || wantsCustom) ? CUSTOM : (family || BUNDLED);
    if (fontSelect.value !== shown) fontSelect.value = shown;
    setText(fontState, failed ? failed.body : (pending ? downloading(pending) : ""));
  }

  // The render worker resolves the font before it draws anything, so by the time
  // the first stage of a render is announced the question is settled: either a
  // failure arrived just before it, or the family loaded.
  document.addEventListener("studio:render_start", () => {
    if (pending === null) return;
    // It drew, so the family is on disk now: the next selection of it is one
    // of §4.6's cached ones and says nothing.
    cached.add(pending);
    pending = null;
    render(store.get());
  });

  document.addEventListener("studio:font_error", (event) => {
    liveError = event.detail ?? null;
    pending = null;
    render(store.get());
  });

  store.subscribe(render);
  render(store.get());
}
