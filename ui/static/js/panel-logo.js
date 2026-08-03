// §2.5 -- the logo. Four controls that do not exist until a logo does, because
// around seven people in ten never add one and the group is a drop zone for all
// of them. Once there is a logo there are two equal ways to place it: the
// six-cell picker here, which is a scale drawing of the poster at the current
// aspect, and dragging on the preview itself (logo-drag.js).

import { api } from "./api.js";
import { el, message, setText, setValue } from "./dom.js";
import { anchorInDirection, FALLBACK_ANCHOR } from "./logo-drag.js";
import { errorPayload, pushSettings, store } from "./app.js";

const ANCHOR_LABELS = {
  "top-left": "Top left", "top-center": "Top centre", "top-right": "Top right",
  "above-title": "Above title", "bottom-left": "Bottom left",
  "bottom-right": "Bottom right",
};

// The picker is a schematic, not a second preview: at full panel width a
// portrait poster made it 479 px tall, which pushed Width and Opacity -- the
// controls most people reach for straight after dropping a logo -- off the
// bottom of the panel. Capping the *width* rather than the height is what keeps
// the drawing honest: aspect-ratio then derives the height, so the shape stays
// exactly the poster's in both orientations, and a landscape poster (whose
// width is clamped by the panel first) is left as it already was.
const PICKER_MAX_HEIGHT = 200;

// DOM order for the radiogroup, spatially arranged (§7), and the grid the arrow
// keys navigate. The cells are the picker's own layout rather than the true
// anchor centres: the picker draws dots on a schematic, so its arrows have to
// move across what is actually on screen. cy grows upward, like a figure
// fraction, so anchorInDirection reads the same here as it does on the preview.
//
// Rows are spaced further apart than columns because on the poster they are:
// without the gap, ArrowRight from the bottom-left dot lands on "Above title"
// -- diagonally up the middle -- rather than on bottom-right.
const ANCHOR_CELLS = [
  { position: "top-left", cx: 0, cy: 6 },
  { position: "top-center", cx: 1, cy: 6 },
  { position: "top-right", cx: 2, cy: 6 },
  { position: "above-title", cx: 1, cy: 2 },
  { position: "bottom-left", cx: 0, cy: 0 },
  { position: "bottom-right", cx: 2, cy: 0 },
];

// ui.settings clamps both to the same bounds (settings.py:188-189); these
// constants mirror them so the panel never offers a value the echo will move.
// Read from constants rather than off the inputs: the min/max attributes are
// the same two numbers, and a control that trusts its own DOM for its bounds is
// a control that stops clamping the day somebody edits the markup.
const SIZE_MIN = 4;
const SIZE_MAX = 40;
const OPACITY_MIN = 0;
const OPACITY_MAX = 100;

// §4.7's reason for the one anchor that can be unavailable. §5 has no wording
// for it, and a disabled control that explains itself only in a tooltip is one
// nobody using a keyboard ever hears -- so it is said in words as well.
const ABOVE_TITLE_REASON = "Available when the title block is at the bottom.";
// §3.5's note, ui.copy.LOGO_ANCHOR_MOVED word for word. It has no endpoint to
// come from: session.logo_spec substitutes the anchor at render time and the
// settings echo never carries the substitution, only the ingredients for it.
const ANCHOR_MOVED = 'Moved to bottom left — "Above title" needs the title at the bottom.';

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const percent = (fraction) => Math.round((Number(fraction) || 0) * 100);

export function mountLogo(root) {
  const commit = (patch) => {
    store.patchSettings(patch);
    // The rejection is announced on the bus by pushSettings itself; an uncaught
    // one here would be an unhandled rejection per keystroke.
    pushSettings().catch(() => {});
  };

  /* ------------------------------------------------------------- the drop */

  const file = el("input", {
    id: "logo-file", type: "file", accept: "image/png,image/jpeg", hidden: true,
    onchange: (event) => {
      const chosen = event.target.files[0];
      // Cleared so that choosing the same file twice still fires a change --
      // after "Choose another" the second pick is very often the first one.
      event.target.value = "";
      if (chosen) upload(chosen);
    },
  });
  const browse = el("button", { type: "button", id: "logo-browse",
                                textContent: "browse",
                                onclick: () => file.click() });
  const dropzone = el("div", { id: "logo-dropzone", tabindex: "0" }, [
    el("p", { textContent: "Drop a PNG or JPEG here" }),
    el("p", { class: "help" }, ["or ", browse]),
    file,
  ]);
  // A div, not §2.5's <p>: the recoverable verdicts carry two buttons under a
  // title and a body, and dom.js's message() is itself a paragraph.
  const errorBox = el("div", { id: "logo-error", class: "error-text", hidden: true });

  /* ------------------------------------------------------------- the chip */

  const thumb = el("img", { id: "logo-thumb", alt: "", width: "40" });
  // textContent, always: the filename is the user's, echoed by a server that
  // deliberately keeps its angle brackets and its bidi controls (ui.logo strips
  // path separators and control characters and nothing else).
  const name = el("span", { id: "logo-name" });
  const chip = el("div", { id: "logo-chip" }, [
    thumb, name,
    el("button", { type: "button", id: "logo-replace", textContent: "Replace",
                   onclick: () => file.click() }),
    el("button", { type: "button", id: "logo-remove", textContent: "Remove",
                   onclick: () => remove() }),
  ]);
  const notice = el("p", { id: "logo-notice", class: "help", hidden: true });

  /* --------------------------------------------------------- the anchors */

  const radios = ANCHOR_CELLS.map(({ position }) => el("button", {
    type: "button", role: "radio", "aria-checked": "false", tabindex: "-1",
    dataset: { anchor: position }, "aria-label": ANCHOR_LABELS[position],
    onclick: () => commit({ logo_position: position }),
    onkeydown: (event) => keys(event, position),
  }));
  const picker = el("div", { id: "logo-anchors", role: "radiogroup",
                             "aria-label": "Logo position" }, radios);
  const undo = el("button", {
    type: "button", id: "undo-anchor", textContent: "Undo",
    onclick: () => commit({ logo_position: "above-title", text_position: "bottom" }),
  });
  const anchorNote = el("p", { id: "logo-anchor-note", class: "help", hidden: true });

  const unavailable = (position) => position === "above-title"
    && store.get().server?.above_title_enabled === false;

  function keys(event, position) {
    const move = { ArrowLeft: [-1, 0], ArrowRight: [1, 0],
                   ArrowUp: [0, 1], ArrowDown: [0, -1] }[event.key];
    if (!move) return;
    event.preventDefault();
    const cells = ANCHOR_CELLS.filter((cell) => !unavailable(cell.position));
    // Standing on the anchor that was substituted away: the arrows start from
    // where the logo actually is, which is where the handle is drawn too.
    const from = cells.some((cell) => cell.position === position)
      ? position : FALLBACK_ANCHOR;
    const next = anchorInDirection(cells, from, move[0], move[1]);
    if (!next) return;
    // §7: in a radiogroup the arrows select, so the focus ring and the choice
    // never come apart. Focus first -- the commit's echo rewrites the tab stop,
    // and it has to find focus already where it is going.
    radios.find((radio) => radio.dataset.anchor === next.position).focus();
    commit({ logo_position: next.position });
  }

  /* --------------------------------------------------------- the sliders */

  const slider = (id, min, max) => el("input", { id, type: "range",
                                                 min: String(min), max: String(max) });
  const spinner = (id, min, max, label) => el("input", {
    id, class: "num", type: "number", min: String(min), max: String(max),
    "aria-label": label,
  });
  const output = (id) => el("output", { id, class: "num" });

  const sizeSlider = slider("logo-size", SIZE_MIN, SIZE_MAX);
  const sizeNumber = spinner("logo-size-number", SIZE_MIN, SIZE_MAX,
                             "Logo width as a percentage of the poster");
  const sizeValue = output("logo-size-value");
  const opacitySlider = slider("logo-opacity", OPACITY_MIN, OPACITY_MAX);
  const opacityNumber = spinner("logo-opacity-number", OPACITY_MIN, OPACITY_MAX,
                                "Logo opacity percentage");
  const opacityValue = output("logo-opacity-value");

  const pair = ({ range, number, out, key, low, high, caption }) => {
    const sync = (raw) => {
      const value = clamp(Math.round(Number(raw)), low, high);
      range.value = String(value);
      number.value = String(value);
      setText(out, caption(value));
      commit({ [key]: value / 100 });
    };
    range.addEventListener("input", (event) => sync(event.target.value));
    // On change, not input: a number field is half-typed for as long as it takes
    // to type "40", and 4 is a size the poster would be re-rendered at.
    number.addEventListener("change", (event) => {
      if (event.target.value !== "") sync(event.target.value);
    });
  };
  pair({ range: sizeSlider, number: sizeNumber, out: sizeValue, key: "logo_size",
         low: SIZE_MIN, high: SIZE_MAX, caption: (v) => `${v}% of poster` });
  pair({ range: opacitySlider, number: opacityNumber, out: opacityValue,
         key: "logo_opacity", low: OPACITY_MIN, high: OPACITY_MAX,
         caption: (v) => `${v}%` });

  const sliderRow = (id, label, out) => el("div", { class: "slider-row" }, [
    el("label", { class: "field-label", for: id, textContent: label }), out,
  ]);

  const controls = el("div", { id: "logo-controls", hidden: true }, [
    chip, notice, picker, anchorNote,
    sliderRow("logo-size", "Width", sizeValue), sizeSlider, sizeNumber,
    sliderRow("logo-opacity", "Opacity", opacityValue), opacitySlider, opacityNumber,
  ]);

  root.replaceChildren(
    el("span", { class: "group-label", textContent: "Logo" }),
    dropzone, errorBox, controls,
  );

  /* -------------------------------------------------------- the transfer */

  // The preview is a full-size PNG held for the life of the tab if nobody
  // revokes it, and a person trying five logos makes five of them.
  let thumbUrl = null;
  function showThumb(chosen) {
    if (thumbUrl) URL.revokeObjectURL(thumbUrl);
    thumbUrl = chosen ? URL.createObjectURL(chosen) : null;
    if (thumbUrl) thumb.src = thumbUrl;
  }

  // The other source of thumbnail pixels: a session that already had a logo
  // when this page loaded. There is no File to make an object URL from -- the
  // upload happened in a tab that is gone -- so the bytes come back off the
  // server (§2.5, the reload path).
  function showStoredThumb() {
    if (thumbUrl) URL.revokeObjectURL(thumbUrl);
    thumbUrl = null;
    thumb.src = "/api/logo";
  }

  async function upload(chosen, force = false) {
    let result;
    try {
      result = await api.uploadLogo(chosen, { force });
    } catch (error) {
      showError(errorPayload(error), error.payload?.recoverable, chosen);
      return;
    }
    errorBox.hidden = true;
    showThumb(chosen);
    // The four controls only exist once a logo does -- the biggest simplicity
    // win in the panel for everyone who never adds one. They are shown from the
    // store rather than here, so a reload of the panel cannot disagree with it.
    store.patchView({ logo: result.logo, logoNotices: result.notices ?? [] });
    document.dispatchEvent(new CustomEvent("studio:logo"));
    pushSettings().catch(() => {});
  }

  async function remove() {
    try {
      await api.removeLogo();
    } catch (error) {
      showError(errorPayload(error), false, null);
      return;
    }
    showThumb(null);
    errorBox.hidden = true;
    store.patchView({ logo: null, logoNotices: [] });
    document.dispatchEvent(new CustomEvent("studio:logo"));
    pushSettings().catch(() => {});
  }

  // §4.5: the very-large-image verdict is the only recoverable one, and it is
  // recoverable in two directions -- use this file anyway, or go and pick a
  // different one. Both the title and the body are the server's own words.
  function showError(payload, recoverable, chosen) {
    // Filtered rather than passed through: replaceChildren stringifies whatever
    // is not a node, so a null argument reaches the panel as the word "null".
    errorBox.replaceChildren(...[
      message(payload.title, payload.body),
      recoverable && chosen
        ? el("button", { type: "button", id: "use-anyway", textContent: "Use it anyway",
                         onclick: () => upload(chosen, true) })
        : null,
      recoverable
        ? el("button", { type: "button", id: "choose-another",
                         textContent: "Choose another", onclick: () => file.click() })
        : null,
    ].filter(Boolean));
    errorBox.hidden = false;
  }

  /* ------------------------------------------------------------- the drop */

  // Dropping on the stage is the discoverable path; both zones accept.
  [dropzone, document.getElementById("stage")].forEach((zone) => {
    zone.addEventListener("dragover", (event) => event.preventDefault());
    zone.addEventListener("drop", (event) => {
      event.preventDefault();
      const dropped = event.dataTransfer?.files?.[0];
      if (dropped) upload(dropped);
    });
  });
  // Everywhere else on the page, a dropped file is a miss -- and a miss the
  // browser answers by navigating the tab to the file, which throws away the
  // whole session: the city, the theme, the logo, every tuned setting. Both
  // listeners only cancel the default; neither uploads, because a file that
  // landed outside the two zones above is not an instruction to use it. They
  // sit on document, so the zones' own handlers have already run in the target
  // phase by the time either of these is reached -- a real drop is accepted
  // there and merely re-cancelled here.
  document.addEventListener("dragover", (event) => event.preventDefault());
  document.addEventListener("drop", (event) => event.preventDefault());

  // The zone is a tab stop of its own, so it opens the picker from the keyboard
  // too. Guarded on the target: the browse button inside it activates on the
  // same two keys, and an unguarded handler would open the picker twice.
  dropzone.addEventListener("keydown", (event) => {
    if (event.target !== dropzone) return;
    if (event.key !== "Enter" && event.key !== " ") return;
    // The other half of panel-mapdata's rule: this handler acts in the target
    // phase, before the same keydown reaches shortcuts.js on document, so
    // without this ⌘↵ with the zone focused opens a native file dialog on top
    // of the export it asked for. Every *button* in the app is safe from this
    // by construction -- shortcuts.js preventDefaults, which cancels the
    // activation the browser would otherwise perform -- but a hand-written
    // Enter listener has already run by then.
    if (event.metaKey || event.ctrlKey) return;
    event.preventDefault();
    file.click();
  });

  /* ----------------------------------------------------------- the render */

  function render(state) {
    const logo = state.view.logo;
    controls.hidden = !logo;
    if (logo) setText(name, logo.filename);
    const notices = state.view.logoNotices ?? [];
    notice.hidden = notices.length === 0;
    setText(notice, notices.map((entry) => entry.body).filter(Boolean).join(" "));

    // §9.2: every value below is the server's echo, so a size the server
    // normalised is the size the slider shows.
    const s = state.settings;
    const size = clamp(percent(s.logo_size), SIZE_MIN, SIZE_MAX);
    setValue(sizeSlider, size);
    setValue(sizeNumber, size);
    setText(sizeValue, `${size}% of poster`);
    const opacity = clamp(percent(s.logo_opacity), OPACITY_MIN, OPACITY_MAX);
    setValue(opacitySlider, opacity);
    setValue(opacityNumber, opacity);
    setText(opacityValue, `${opacity}%`);

    const server = state.server;
    if (!server) return;
    // §2.5: the picker is a scale drawing of the poster, so it reshapes with it.
    picker.style.aspectRatio = `${server.width_px} / ${server.height_px}`;
    picker.style.width =
      `${PICKER_MAX_HEIGHT * (server.width_px / server.height_px)}px`;

    const selected = s.logo_position;
    radios.forEach((radio) => {
      const off = unavailable(radio.dataset.anchor);
      radio.disabled = off;
      radio.title = off ? ABOVE_TITLE_REASON : "";
      radio.setAttribute("aria-checked", String(radio.dataset.anchor === selected));
    });
    // One tab stop for the whole group, and it is the selected anchor -- unless
    // that is the one anchor the poster cannot draw, in which case Tab lands on
    // the anchor it was substituted with. Tab has to arrive where the logo is,
    // and where the logo is, is where the handle on the preview is too.
    const reachable = (anchor) => radios.find(
      (radio) => !radio.disabled && radio.dataset.anchor === anchor);
    const stop = reachable(selected) ?? reachable(FALLBACK_ANCHOR)
      ?? radios.find((radio) => !radio.disabled);
    radios.forEach((radio) =>
      radio.setAttribute("tabindex", radio === stop ? "0" : "-1"));

    // §3.5: five clean anchors beat six with an asterisk. While the title block
    // is anywhere but the bottom the note carries the reason; once the logo has
    // actually been moved off above-title it carries where it went, and the way
    // back.
    const moved = selected === "above-title" && !server.above_title_enabled;
    anchorNote.hidden = server.above_title_enabled;
    if (!anchorNote.hidden) {
      anchorNote.replaceChildren(...[moved ? `${ANCHOR_MOVED} ` : ABOVE_TITLE_REASON,
                                     moved ? undo : null].filter(Boolean));
    }
  }

  // §2.5 on a reload: the session outlives the tab, so the poster can arrive
  // already carrying a logo this page never uploaded. Without this the four
  // controls stay hidden behind an empty drop zone while the preview plainly
  // shows the logo -- and "Remove" is unreachable for the thing on screen.
  //
  // An event listener rather than a store subscriber, because it writes: the
  // notify contract forbids a subscriber patching the store.
  document.addEventListener("studio:settings", (event) => {
    const next = event.detail?.logo ?? null;
    const current = store.get().view.logo ?? null;
    const same = Boolean(next) === Boolean(current)
      && (!next || (next.filename === current.filename
                    && next.width === current.width
                    && next.height === current.height));
    if (same) return;
    // Only the logos this page did not upload need their pixels fetching; an
    // upload has already put the file's own object URL in the chip.
    if (next) showStoredThumb();
    store.patchView({ logo: next, logoNotices: event.detail?.logo_notices ?? [] });
  });

  store.subscribe(render);
  render(store.get());
}
