// §2.6 -- the export bar. Export is a property of the whole document rather
// than of any one group, so it spans the full width under both panes: the
// format, the resolved dimensions, and one primary action.
//
// §3.7's three states live here (READY, RENDERING, DONE) and all three of them
// come from the POST that wrote the file. The same result also arrives on the
// event bus as `done {kind: "export"}` -- app.js's terminal dedupe suppresses
// it against view.lastExport, and nothing in this file listens for it. The
// request that asked for the export is the one that gets to report it; a second
// listener here would be a second DONE row for one file.

import { api } from "./api.js";
import { el, message, setText } from "./dom.js";
import { bytes, elapsed, thousands } from "./format.js";
import { errorPayload, pushSettings, store } from "./app.js";

// §2.6: the sublabel is the whole reason the select is not three bare acronyms
// -- "Vector" is what tells someone who does not know what an SVG is why they
// might want one.
const FORMATS = [["png", "PNG", "Image"], ["svg", "SVG", "Vector"],
                 ["pdf", "PDF", "Vector"]];

// Roughly where a vector export stops being a file other apps open happily.
// Advisory only: the export is never blocked, because a 300,000-segment SVG is
// a legitimate thing to want and the app has no business refusing it.
const VECTOR_EDGE_ADVISORY = 50000;

const TICK_MS = 250;

// §5's tooltip, and the one sentence that removes an entire class of anxiety:
// the preview is a 96 DPI approximation and every export re-renders from
// scratch at full size, so nothing on screen is what gets written.
const EXPORT_TOOLTIP = "Renders fresh at full size — the preview is just a "
  + "preview. ⌘↵";
// §4.7's two reasons for the one disabled state this bar has. Both are §5's.
const REASON_NO_CITY = "Load a city first.";
const REASON_BLOCKED = "Fix the size first.";

// ui.copy.VECTOR_SIZE, word for word. It has no endpoint to come from: the
// edge count and the format are both in the settings echo, and the sentence is
// drawn from them here rather than being sent -- so, like §3.2's cancel toast,
// it lives in two places and a test keeps them one sentence.
const vectorAdvisory = (edges) =>
  `Heads up — this city has ${thousands(edges)} road segments. A vector file `
  + "will be large (tens of MB) and slow to open in some apps.";

export function mountExportBar(root) {
  /* ------------------------------------------------------------ the row */

  const options = FORMATS.map(([value, label, sub]) =>
    el("option", { value, textContent: `${label} · ${sub}` }));
  const formatSelect = el("select", {
    id: "format-select", "aria-label": "Export format",
    onchange: (event) => {
      store.patchSettings({ format: event.target.value });
      // The same round trip every other control makes. The echo is what moves
      // the preview caption and the DPI rows, so the format may not be a local
      // fact even for a moment (§9.2).
      pushSettings().catch(() => {});
    },
  }, options);

  const dims = el("span", { id: "export-dims", class: "num" });
  const advisory = el("span", { id: "vector-advisory", class: "help", hidden: true });
  const spacer = el("span", { class: "spacer" });
  // Outside any live region: it changes four times a second, and §7 wants the
  // export announced when it finishes rather than narrated while it runs.
  const progress = el("span", { id: "export-progress", class: "num", hidden: true,
                                "aria-hidden": "true" });
  // aria-live, because this is the only thing that says the file exists and the
  // click that produced it happened a minute ago.
  const result = el("div", { id: "export-result", hidden: true, "aria-live": "polite" });
  // §4.7: a disabled control carries its reason as words, not only as a title.
  // A disabled button gets no pointer events in Firefox, so the tooltip is the
  // one explanation the people most likely to need it never see.
  const reason = el("p", { id: "export-reason", class: "help", hidden: true });
  // Created disabled, because paint() early-returns while `server` is null and
  // there is no state before the first settings echo in which exporting means
  // anything: the session has no city, and /api/export answers a placeholder
  // poster with a real filename rather than refusing. It stays disabled for
  // good if boot's pushSettings fatals, which is the right answer to a server
  // that never spoke. paint() re-enables on the first echo that allows it.
  const button = el("button", {
    id: "export-button", type: "button", class: "primary", title: EXPORT_TOOLTIP,
    "aria-describedby": "export-reason", textContent: "Export poster",
    disabled: true,
    onclick: () => runExport(),
  });

  root.replaceChildren(formatSelect, dims, advisory, spacer, progress, result,
                       reason, button);

  /* -------------------------------------------------------- the states */

  let timer = null;
  let running = false;
  // The DONE row collapses on the next settings change and stays collapsed:
  // rewriting the same one-liner on every echo is a mutation inside a live
  // region for no news at all.
  let collapsed = false;

  function stopTimer() {
    if (timer !== null) clearInterval(timer);
    timer = null;
  }

  function showDone(payload) {
    collapsed = false;
    result.replaceChildren(
      // A template literal into textContent, not into markup: the filename is
      // the server's echo of a city the user typed and it is never parsed.
      el("span", { textContent: `✓ ${payload.filename} · ${bytes(payload.bytes)}` }),
      el("span", { class: "help", textContent: "in posters/" }),
      el("button", { type: "button", id: "show-in-folder",
                     textContent: "Show in folder",
                     // A reveal that fails says nothing: the file is written
                     // either way and there is nothing for the user to do about
                     // a file manager that would not open.
                     onclick: () => api.reveal(payload.filename).catch(() => {}) }),
      el("a", { id: "download-link", download: true,
                href: `/api/download/${encodeURIComponent(payload.filename)}`,
                textContent: "Download" }),
      el("button", { type: "button", id: "export-again", textContent: "Export again",
                     onclick: () => runExport() }),
    );
    result.hidden = false;
  }

  function showFailure(payload) {
    collapsed = true;             // there is nothing to collapse to
    result.replaceChildren(message(payload.title, payload.body, "error-text"));
    result.hidden = false;
  }

  async function runExport() {
    // The ⌘↵ shortcut reaches this without going through the button, so the
    // button's own verdict has to be honoured here rather than at the click.
    if (running || button.disabled) return;
    const started = Date.now();
    running = true;
    store.patchView({ exporting: true });
    result.hidden = true;
    progress.hidden = false;
    paint();

    const line = () => {
      const server = store.get().server ?? {};
      setText(progress, `Rendering ${thousands(server.width_px)} × `
        + `${thousands(server.height_px)} px at ${server.dpi} DPI… `
        + `${elapsed(Date.now() - started)}`);
    };
    line();
    timer = setInterval(line, TICK_MS);

    try {
      const payload = await api.exportPoster();
      // Set before the row is drawn: app.js dedupes the bus copy of this
      // result against view.lastExport, and the `done` frame can arrive while
      // this promise is still settling.
      store.patchView({ lastExport: payload });
      showDone(payload);
    } catch (error) {
      // 409 is a state, not an error (§4.5): an export is already running and
      // its own response is the one that will report the file. Saying anything
      // here would be a failure message for an export that is about to succeed.
      if (error.status !== 409) showFailure(errorPayload(error));
    } finally {
      stopTimer();
      progress.hidden = true;
      running = false;
      store.patchView({ exporting: false });
      paint();
    }
  }

  document.addEventListener("studio:export", () => runExport());

  /* -------------------------------------------------------- the render */

  function paint() {
    const { server, bootstrap, view } = store.get();
    if (!server) return;

    formatSelect.value = server.settings.format;

    const preset = (bootstrap?.presets ?? [])
      .find((entry) => entry.key === server.settings.preset);
    setText(dims, `${preset ? `${preset.label} · ` : ""}`
      + `${thousands(server.width_px)} × ${thousands(server.height_px)} px · `
      + `${server.dpi} DPI`);

    // §2.6: export stays enabled while the map data is dirty. Exporting the
    // city that is on screen is a legitimate thing to want, and §3.6's banner
    // already says which city that is.
    const blocked = (server.errors ?? []).length > 0;
    const noCity = !server.loaded;
    const why = noCity ? REASON_NO_CITY : (blocked ? REASON_BLOCKED : "");
    button.disabled = Boolean(why) || view.exporting;
    button.title = why || EXPORT_TOOLTIP;
    setText(reason, why);
    reason.hidden = !why;

    const edges = Number(server.loaded?.edge_count) || 0;
    const advise = server.settings.format !== "png" && edges > VECTOR_EDGE_ADVISORY;
    advisory.hidden = !advise;
    if (advise) setText(advisory, vectorAdvisory(edges));
  }

  // Not a store subscriber: the DONE row collapses on a *settings change*, and
  // a subscriber cannot tell one of those from the view patch that ends the
  // export itself -- which would collapse the row the moment it appeared.
  document.addEventListener("studio:settings", () => {
    paint();
    const { view } = store.get();
    if (collapsed || view.exporting || !view.lastExport || result.hidden) return;
    collapsed = true;
    result.replaceChildren(el("span", { class: "help",
                                        textContent: `Last export: ${view.lastExport.filename}` }));
  });

  paint();
}
