// §2.3 -- 26 paint chips, six columns, and a caption that follows the pointer or
// the focus ring. A theme is a colour decision, so the control is colour: no
// names to read, no dropdown to open, nothing to render before it can be shown.

import { paintChip } from "./chips.js";
import { el, setText } from "./dom.js";
import { pushSettings, store } from "./app.js";

// Mirrors the two #theme-grid rules in style.css. The arrow keys move by a row,
// and a row is a different number of swatches on a narrow window.
const NARROW = "(max-width: 1180px)";
const COLUMNS = 6;
const COLUMNS_NARROW = 5;

function columns() {
  const query = typeof window !== "undefined" && window.matchMedia
    ? window.matchMedia(NARROW) : null;
  return query && query.matches ? COLUMNS_NARROW : COLUMNS;
}

export function mountTheme(root) {
  const bootstrap = store.get().bootstrap ?? {};
  const themes = bootstrap.themes ?? [];

  const grid = el("div", { id: "theme-grid", role: "radiogroup",
                           "aria-label": "Theme" });
  // §1.2's mock: the theme's name on its own line, its description under it.
  const captionName = el("strong");
  const captionBody = el("span");
  // Not a live region. The caption follows the pointer, so announcing it turned
  // one sweep across the grid into 26 queued announcements of themes nobody
  // chose. Nothing is lost by staying quiet: every swatch already carries
  // "<name>. <description>" as its own accessible name, so focus reads the same
  // sentence from the control itself, and choosing one is announced as the
  // radio's own state change.
  const caption = el("p", { id: "theme-caption", class: "help" },
                     [captionName, captionBody]);
  const brokenNote = el("p", { id: "theme-errors", class: "help", hidden: true });

  // Hovering or focusing a swatch updates the caption but never previews the
  // theme (§3.3): hover-preview on a one-second render strobes as the pointer
  // crosses the grid, and §7 says keyboard focus behaves identically to hover.
  // The description is the JSON's own, verbatim -- these are already well
  // written, and a paraphrase would be a worse sentence in more places.
  const describe = (key) => {
    const theme = themes.find((entry) => entry.key === key);
    if (!theme) return;
    setText(captionName, theme.name);
    setText(captionBody, theme.description);
  };
  const describeSelected = () => describe(store.get().settings.theme);

  // What the caption is currently about. Last intent wins -- a pointer resting
  // on one swatch while the arrows move across another would otherwise fight
  // over the line.
  let hovered = null;
  const focusInside = () => buttons.includes(document.activeElement);

  const focusAt = (position) => {
    const target = buttons[Math.min(buttons.length - 1, Math.max(0, position))];
    if (!target) return;
    // One tab stop for the grid, and while the user is arrowing around inside it
    // that stop is wherever they have got to.
    buttons.forEach((button) =>
      button.setAttribute("tabindex", button === target ? "0" : "-1"));
    target.focus();
    describe(target.dataset.theme);
  };

  const keys = (event, position) => {
    const step = {
      ArrowLeft: -1, ArrowRight: 1,
      ArrowUp: -columns(), ArrowDown: columns(),
    }[event.key];
    if (step !== undefined) {
      event.preventDefault();
      focusAt(position + step);
      return;
    }
    // The two keys worth having across five rows of swatches. Space and Enter
    // are left to the button itself, and they are what selects (§3.3): moving
    // the focus ring is not a decision, and it must not cost a render.
    if (event.key === "Home" || event.key === "End") {
      event.preventDefault();
      focusAt(event.key === "Home" ? 0 : buttons.length - 1);
    }
  };

  const buttons = themes.map((theme, position) => {
    const check = el("span", { class: "swatch-check", "aria-hidden": "true",
                               textContent: "✓" });
    // §7: selection is never colour-only, and the glyph's own colour is chosen
    // per swatch against that theme's background -- black or white, whichever
    // clears best (ui.catalog.check_glyph_color, over themes.contrast_ratio).
    check.style.color = theme.check_color;
    return el("button", {
      type: "button", class: "swatch", role: "radio", "aria-checked": "false",
      tabindex: "-1", dataset: { theme: theme.key },
      // §7's accessible name, and §5's tooltip, both verbatim from the JSON.
      "aria-label": `${theme.name}. ${theme.description}`,
      title: `${theme.name} — ${theme.description}`,
      onclick: () => {
        store.patchSettings({ theme: theme.key });
        pushSettings().catch(() => {});
      },
      onkeydown: (event) => keys(event, position),
      onpointerenter: () => {
        hovered = theme.key;
        describe(theme.key);
      },
      onfocus: () => describe(theme.key),
    }, [paintChip(theme), check]);
  });
  grid.append(...buttons);

  // The pointer leaving the grid puts the caption back on whatever still has a
  // claim on it: the focus ring if it is in here, the selection otherwise.
  grid.addEventListener("pointerleave", () => {
    hovered = null;
    if (!focusInside()) describeSelected();
  });
  grid.addEventListener("focusout", (event) => {
    if (event.relatedTarget && buttons.includes(event.relatedTarget)) return;
    if (hovered) describe(hovered);
    else describeSelected();
  });

  // §4.7: a theme that fails validate_theme is left out of the grid rather than
  // crashing boot, and the grid says so -- with the filenames in the sentence
  // and the validation errors on hover.
  const broken = bootstrap.theme_errors ?? [];
  if (broken.length) {
    brokenNote.hidden = false;
    setText(brokenNote, `${broken.length} theme file${broken.length === 1 ? "" : "s"} `
                        + `couldn't be read — ${broken.map((b) => b.file).join(", ")}`);
    brokenNote.title = broken.map((b) => `${b.file}: ${b.message}`).join("\n");
  }

  root.replaceChildren(
    el("span", { class: "group-label", textContent: "Theme" }),
    grid, caption, brokenNote,
  );

  function render(state) {
    const selected = state.settings.theme;
    const inside = focusInside();
    // The single tab stop belongs wherever the user is standing: the focused
    // swatch while they are inside the grid, the selected one otherwise. It is
    // rewritten on every render rather than only when focus is outside --
    // mousedown focuses a swatch before the click selects it, so skipping the
    // update left the stop behind on the last chip the arrows had reached.
    // This never moves focus; it only says where Tab would come back to.
    const stop = (inside ? document.activeElement
      : buttons.find((button) => button.dataset.theme === selected)) ?? buttons[0];
    buttons.forEach((button) => {
      button.setAttribute("aria-checked", String(button.dataset.theme === selected));
      button.setAttribute("tabindex", button === stop ? "0" : "-1");
    });
    // A render is not an intent: it only rewrites the caption when nothing on
    // screen is pointing at a different theme.
    if (!inside && !hovered) describeSelected();
  }

  store.subscribe(render);
  render(store.get());
}
