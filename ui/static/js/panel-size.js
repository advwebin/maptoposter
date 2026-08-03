// §2.2 -- size is a shape decision, and shape is visual. Twelve true-proportion
// cards in three bands turn "which of twelve" into "which of three, then which
// of four or five", and the bands are named for what the file is going to be
// used for, which is the only reason anyone cares. The mono line under the grid
// is the single source of truth about what will be exported; everything above it
// is a way of choosing that number.

import { el, message, segmented, setText, setValue } from "./dom.js";
import { thousands } from "./format.js";
import { pushSettings, store } from "./app.js";

const BANDS = [["print", "Print"], ["screen", "Screen"], ["social", "Social"]];

// The long edge of a proportion glyph, in px. It is deliberately small: the
// glyph's job is to say "tall" or "wide", not "1.41".
const GLYPH_LONG_EDGE = 34;

// ui.settings.MAX_INCHES_PER_SIDE. §4.7: the inch inputs hard-cap on commit
// rather than clamping silently, so the field shows what was actually applied.
const MAX_INCHES = 20;
const MIN_INCHES = 0.1;

// Last-resort custom size, only reachable before the first settings echo: A3,
// the default, so Custom… never opens onto a shape nobody chose.
const FALLBACK_PIXELS = [3508, 4961];
const FALLBACK_INCHES = [12, 16];

// The fields ui.settings can attach a validation error to that belong here.
const SIZE_FIELDS = ["pixels_w", "pixels_h", "width_in", "height_in", "dpi"];

// §5 tooltips, verbatim.
const SWAP_TOOLTIP = "Swap width and height";
const APPROX_NOTE = "Approximate — inch sizes are trimmed to the artwork, so the "
  + "final file is usually a few pixels off. Use pixel sizes if you need an exact number.";
// Exported because §2.7's Advanced group has the same DPI row for the same
// reason, and two copies of a §5 sentence are two chances for one of them to
// drift out of the spec.
export const DPI_VECTOR_REASON = "Vector formats don't use DPI — they scale to "
  + "any size.";

// §4.7 wants a reason on every disabled control and §5 has none for this one:
// the swap is disabled exactly when it would change nothing.
const SWAP_REASON = "A square poster is the same both ways round.";

// §7's accessible name for a size card is "A3, 3508 by 4961 pixels, portrait."
// Square is neither of the two words the spec uses, and calling a square poster
// portrait would make the one word that carries the shape the wrong one.
function shape(width, height) {
  if (width > height) return "landscape";
  if (width < height) return "portrait";
  return "square";
}

// A true-proportion rectangle: it tells you a3 is tall and hd is wide without
// your knowing either number.
function glyph(entry) {
  const ratio = entry.width_px / entry.height_px;
  const width = ratio >= 1 ? GLYPH_LONG_EDGE : GLYPH_LONG_EDGE * ratio;
  const height = ratio >= 1 ? GLYPH_LONG_EDGE / ratio : GLYPH_LONG_EDGE;
  return el("span", {
    class: "glyph", "aria-hidden": "true",
    style: `width:${width.toFixed(1)}px;height:${height.toFixed(1)}px`,
  });
}

const number = (value) => (value === "" ? null : Number(value));
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

export function mountSize(root) {
  const commit = (patch) => {
    store.patchSettings(patch);
    // The rejection is announced on the bus by pushSettings itself; an uncaught
    // one here would be an unhandled rejection per keystroke.
    pushSettings().catch(() => {});
  };

  /* ------------------------------------------------------- the custom panel */

  const pixelField = (id, key, label) => el("input", {
    id, class: "num", type: "number", min: "1", "aria-label": label,
    "aria-describedby": "size-errors",
    oninput: (e) => commit({ [key]: number(e.target.value) }),
  });
  const pxW = pixelField("px-w", "pixels_w", "Width in pixels");
  const pxH = pixelField("px-h", "pixels_h", "Height in pixels");

  // §4.7 draws a distinction the two caps do not share: a pixel side over 12,000
  // is an error the user has to see and fix, an inch side over 20 is capped on
  // the spot. So the inch fields commit on input and correct themselves on
  // change, which is the moment the user has finished saying the number.
  const inchField = (id, key, label) => el("input", {
    id, class: "num", type: "number", min: String(MIN_INCHES), max: String(MAX_INCHES),
    step: "0.1", "aria-label": label, "aria-describedby": "size-errors",
    oninput: (e) => commit({ [key]: number(e.target.value) }),
    onchange: (e) => {
      if (e.target.value === "") return;
      const inches = clamp(Number(e.target.value), MIN_INCHES, MAX_INCHES);
      e.target.value = String(inches);
      commit({ [key]: inches });
    },
  });
  const inW = inchField("in-w", "width_in", "Width in inches");
  const inH = inchField("in-h", "height_in", "Height in inches");

  const dpiInput = el("input", {
    id: "size-dpi", class: "num", type: "number", min: "1", placeholder: "300",
    "aria-describedby": "size-dpi-reason size-errors",
    oninput: (e) => commit({ dpi: number(e.target.value) }),
  });
  // §4.7: a disabled control always carries its reason as words, not only as a
  // title -- a disabled input gets no pointer events in Firefox, so a tooltip is
  // the one explanation the people most likely to need it never see.
  const dpiReason = el("p", { id: "size-dpi-reason", class: "help", hidden: true,
                              textContent: DPI_VECTOR_REASON });

  const units = segmented({
    id: "unit-toggle", label: "Custom size units",
    options: [["pixels", "Pixels"], ["inches", "Inches"]],
    onSelect: (unit) => {
      const { server } = store.get();
      if (unit === "inches") {
        commit({ preset: null, pixels_w: null, pixels_h: null,
                 width_in: number(inW.value) ?? FALLBACK_INCHES[0],
                 height_in: number(inH.value) ?? FALLBACK_INCHES[1] });
      } else {
        commit({ preset: null, width_in: null, height_in: null,
                 pixels_w: number(pxW.value) ?? server?.width_px ?? FALLBACK_PIXELS[0],
                 pixels_h: number(pxH.value) ?? server?.height_px ?? FALLBACK_PIXELS[1] });
      }
    },
  });

  const times = () => el("span", { class: "times", "aria-hidden": "true",
                                   textContent: "×" });
  const pixelRow = el("div", { id: "custom-pixels", class: "dim-row" },
                      [pxW, times(), pxH]);
  const inchRow = el("div", { id: "custom-inches", class: "dim-row", hidden: true },
                     [inW, times(), inH]);
  const customPanel = el("div", { id: "custom-size", hidden: true }, [
    units.node, pixelRow, inchRow,
    el("label", { class: "field-label", for: "size-dpi", textContent: "Output DPI" }),
    dpiInput, dpiReason,
  ]);

  /* -------------------------------------------------------------- the cards */

  const customCard = el("button", {
    type: "button", class: "size-card", id: "custom-card", "aria-pressed": "false",
    textContent: "Custom…",
    onclick: () => {
      // Opens on the size that is already on screen, so the panel starts from
      // what the user can see rather than from a remembered number.
      const { server } = store.get();
      commit({ preset: null, width_in: null, height_in: null,
               pixels_w: server?.width_px ?? FALLBACK_PIXELS[0],
               pixels_h: server?.height_px ?? FALLBACK_PIXELS[1] });
      pxW.focus();
    },
  });

  const cards = [];
  const bands = BANDS.flatMap(([band, label]) => {
    const buttons = (store.get().bootstrap?.presets ?? [])
      .filter((preset) => preset.band === band)
      .map((preset) => el("button", {
        type: "button", class: "size-card", dataset: { preset: preset.key },
        "aria-pressed": "false",
        "aria-label": `${preset.label}, ${thousands(preset.width_px)} by `
          + `${thousands(preset.height_px)} pixels, `
          + `${shape(preset.width_px, preset.height_px)}.`,
        onclick: () => commit({ preset: preset.key, pixels_w: null, pixels_h: null,
                                width_in: null, height_in: null }),
      }, [
        glyph(preset),
        el("span", { class: "card-title", textContent: preset.label }),
        // Compact, and without the thousands separators the resolved line
        // below the grid uses: a 4K portrait card is 63 px wide inside its
        // padding, and "2,160 × 3,840" wraps onto two lines in it. The card is
        // a glance, the line under the grid is the number, and the accessible
        // name (above) is the sentence.
        el("span", { class: "num card-dims",
                     textContent: `${preset.width_px}×${preset.height_px}` }),
      ]));
    cards.push(...buttons);
    // §1.2's mock puts Custom… at the end of the Print row, where it reads as
    // one more shape to choose rather than as a mode.
    if (band === "print") buttons.push(customCard);
    return [
      el("p", { id: `band-${band}`, class: "band-label help", textContent: label }),
      el("div", { class: "size-cards", dataset: { band }, role: "group",
                  "aria-labelledby": `band-${band}` }, buttons),
    ];
  });

  /* ---------------------------------------------------- the header and foot */

  const swap = el("button", {
    type: "button", id: "orientation-swap", title: SWAP_TOOLTIP,
    "aria-label": SWAP_TOOLTIP, "aria-describedby": "swap-reason",
    textContent: "⇄",
    onclick: () => {
      // The resolved dimensions already carry whatever orientation is in force,
      // so the swap is always "the other way up" from what is on screen.
      const { server } = store.get();
      commit({ orientation: server && server.width_px > server.height_px
        ? "portrait" : "landscape" });
    },
  });
  const swapReason = el("p", { id: "swap-reason", class: "help", hidden: true,
                               textContent: SWAP_REASON });

  // Not a live region: it changes on every keystroke in the pixel fields, and
  // the top bar's context line already announces the size that was chosen.
  const dims = el("p", { id: "resolved-dims", class: "num" });
  const approx = el("p", { id: "approx-note", class: "help", hidden: true,
                           textContent: APPROX_NOTE });
  const errorBox = el("div", { id: "size-errors", class: "error-text", hidden: true });

  root.replaceChildren(
    el("div", { class: "group-head" },
       [el("span", { class: "group-label", textContent: "Size" }), swap]),
    swapReason,
    ...bands,
    customPanel,
    errorBox,
    dims,
    approx,
  );

  /* ------------------------------------------------------------- the render */

  const ERROR_FIELDS = [[pxW, "pixels_w"], [pxH, "pixels_h"], [inW, "width_in"],
                        [inH, "height_in"], [dpiInput, "dpi"]];

  function render(state) {
    const s = state.settings;
    const server = state.server;

    // §9.2: the panel renders the server's echo. An unknown preset comes back
    // as the custom path, and the card that is lit has to be the one that is
    // actually in force.
    const custom = s.preset === null || s.preset === undefined;
    cards.forEach((card) =>
      card.setAttribute("aria-pressed", String(card.dataset.preset === s.preset)));
    customCard.setAttribute("aria-pressed", String(custom));
    customPanel.hidden = !custom;

    const usingPixels = s.pixels_w !== null || s.pixels_h !== null;
    units.render(usingPixels ? "pixels" : "inches");
    pixelRow.hidden = !usingPixels;
    inchRow.hidden = usingPixels;

    setValue(pxW, s.pixels_w);
    setValue(pxH, s.pixels_h);
    setValue(inW, s.width_in);
    setValue(inH, s.height_in);
    setValue(dpiInput, s.dpi);

    if (!server) return;

    // The single source of truth about what will be exported.
    const approximate = !server.exact_pixels;
    setText(dims, `${approximate ? "≈ " : ""}${thousands(server.width_px)} × `
                  + `${thousands(server.height_px)} px · ${server.dpi} DPI`);
    dims.title = approximate ? APPROX_NOTE : "";
    approx.hidden = !approximate;

    // §2.2: the swap only means something for a non-square poster.
    swap.disabled = server.width_px === server.height_px;
    swapReason.hidden = !swap.disabled;
    swap.title = swap.disabled ? SWAP_REASON : SWAP_TOOLTIP;

    // §4.7: the DPI field is dead for a vector format, and says why.
    dpiInput.disabled = !server.dpi_enabled;
    dpiReason.hidden = server.dpi_enabled;
    dpiInput.title = server.dpi_enabled ? "" : DPI_VECTOR_REASON;

    const errors = (server.errors ?? []).filter((e) => SIZE_FIELDS.includes(e.field));
    errorBox.hidden = errors.length === 0;
    errorBox.replaceChildren(...errors.map((e) => message(e.title, e.body)));
    ERROR_FIELDS.forEach(([node, field]) => node.setAttribute(
      "aria-invalid", String(errors.some((e) => e.field === field))));
  }

  store.subscribe(render);
  render(store.get());
}
