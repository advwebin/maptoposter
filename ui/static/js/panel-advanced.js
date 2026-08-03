// §2.7 -- Advanced. It holds only what is rare *and* independent of every group
// above it: output DPI, exact pixels, the orientation lock, the folder posters
// land in, and the cache row that stops a slow-burn disk problem nobody would
// otherwise find. It never auto-expands, and it remembers whether it was open.

import { api } from "./api.js";
import { el, message, segmented, setText, setValue } from "./dom.js";
import { bytes } from "./format.js";
import { DPI_VECTOR_REASON } from "./panel-size.js";
import { adoptSettings, errorPayload, pushSettings, store } from "./app.js";

const OPEN_KEY = "maptoposter:advanced";

// "" is the absence of a lock rather than a third orientation, which is why the
// label is Natural: the poster keeps whatever shape its size gives it.
const ORIENTATIONS = [["", "Natural"], ["portrait", "Portrait"],
                      ["landscape", "Landscape"]];

// §5's tooltip. It is the whole explanation of what the button deletes, which
// matters because "cache" means nothing and "twenty seconds per city" does.
const CACHE_TOOLTIP = "Downloaded map data, kept so cities you've loaded before "
  + "open instantly.";
// §2.7's attribution line. Not negotiable and not a preference: the ODbL
// requires it, so the row says why rather than offering a switch.
const ATTRIBUTION = "Every poster credits © OpenStreetMap contributors. "
  + "OpenStreetMap data requires it.";
// §4.7 wants a reason on every disabled control and §5 has none for this one:
// Open reveals the last file this tab exported, and before the first export
// there is no file to reveal.
const REVEAL_REASON = "Available once you've exported a poster.";

// ui.settings.MAX_PIXELS_PER_SIDE, mirrored so the field never offers a number
// the echo will move.
const MAX_PIXELS = 12000;

const number = (value) => (value === "" ? null : Number(value));

// localStorage throws outright in a few configurations rather than quietly
// doing nothing, and losing the panel over a remembered disclosure state would
// be a poor trade (app.js takes the same care over the interface theme).
function remembered() {
  try {
    return localStorage.getItem(OPEN_KEY) === "open";
  } catch {
    return false;
  }
}

function remember(open) {
  try {
    localStorage.setItem(OPEN_KEY, open ? "open" : "closed");
  } catch {
    /* the disclosure holds for this session and is forgotten on reload */
  }
}

export function mountAdvanced(root) {
  const commit = (patch) => {
    store.patchSettings(patch);
    // The rejection is announced on the bus by pushSettings itself; an uncaught
    // one here would be an unhandled rejection per keystroke.
    pushSettings().catch(() => {});
  };

  /* ---------------------------------------------------------------- DPI */

  const dpiInput = el("input", {
    id: "adv-dpi", class: "num", type: "number", min: "1", placeholder: "300",
    "aria-describedby": "adv-dpi-note",
    oninput: (event) => commit({ dpi: number(event.target.value) }),
  });
  const dpiNote = el("p", { id: "adv-dpi-note", class: "help", hidden: true,
                            textContent: DPI_VECTOR_REASON });

  /* ------------------------------------------------------------- pixels */

  // Both sides go with every commit. The two fields show the *resolved* size,
  // so typing into one while the other carries only a preset's width would
  // send a half-specified custom size -- which resolves to a 1 px side and an
  // error under a field nobody touched.
  const pixels = () => ({ preset: null, width_in: null, height_in: null,
                          pixels_w: number(pxW.value), pixels_h: number(pxH.value) });
  const pixelField = (id, label) => el("input", {
    id, class: "num", type: "number", min: "1", max: String(MAX_PIXELS),
    "aria-label": label, oninput: () => commit(pixels()),
  });
  const pxW = pixelField("adv-px-w", "Width in pixels");
  const pxH = pixelField("adv-px-h", "Height in pixels");

  /* -------------------------------------------------------- orientation */

  // dom.js's shared segmented control, so the arrows move the selection and Tab
  // leaves the group exactly as they do in the other four radiogroups (§7).
  const orientation = segmented({
    id: "adv-orientation", label: "Orientation lock", options: ORIENTATIONS,
    onSelect: (value) => commit({ orientation: value || null }),
  });

  /* ------------------------------------------------------------- folder */

  const folder = el("p", { id: "output-folder", class: "num" });
  const reveal = el("button", {
    type: "button", id: "reveal-folder", textContent: "Open",
    "aria-describedby": "reveal-reason",
    // A reveal that fails says nothing: there is nothing for the user to do
    // about a file manager that would not open.
    onclick: () => {
      const last = store.get().view.lastExport;
      if (last) api.reveal(last.filename).catch(() => {});
    },
  });
  const revealReason = el("p", { id: "reveal-reason", class: "help", hidden: true,
                                 textContent: REVEAL_REASON });

  /* -------------------------------------------------------------- cache */

  const cacheSize = el("span", { id: "cache-size", class: "num" });
  const cacheError = el("div", { id: "cache-error", class: "error-text", hidden: true });
  const clear = el("button", {
    type: "button", id: "clear-cache", title: CACHE_TOOLTIP,
    textContent: "Clear cache",
    onclick: async () => {
      let payload;
      try {
        payload = await api.clearCache();
      } catch (error) {
        const detail = errorPayload(error);
        cacheError.replaceChildren(message(detail.title, detail.body));
        cacheError.hidden = false;
        return;
      }
      cacheError.hidden = true;
      setText(cacheSize, bytes(payload.cache_bytes));
      // The files this map was downloaded from are the ones that were just
      // deleted, so the session no longer claims the city is loaded (§2.7).
      // The echo carries that verdict; adopting it is what puts "Load city"
      // back on the button instead of leaving it disabled forever.
      if (payload.server) adoptSettings(payload.server);
    },
  });

  /* ----------------------------------------------------------- assembly */

  const details = el("details", { id: "advanced" }, [
    el("summary", { class: "group-label", textContent: "Advanced" }),
    el("label", { class: "field-label", for: "adv-dpi", textContent: "Output DPI" }),
    dpiInput, dpiNote,
    el("p", { class: "field-label", textContent: "Exact pixel size" }),
    el("div", { class: "pixel-pair" },
       [pxW, el("span", { class: "times", "aria-hidden": "true", textContent: "×" }), pxH]),
    el("p", { class: "field-label", textContent: "Orientation lock" }),
    orientation.node,
    el("p", { class: "field-label", textContent: "Output folder" }),
    folder, reveal, revealReason,
    el("p", { class: "field-label", textContent: "Cached map data" }),
    el("div", { class: "cache-row" }, [cacheSize, clear]),
    cacheError,
    el("p", { class: "help", textContent: ATTRIBUTION }),
  ]);
  root.replaceChildren(details);

  // §2.7: never auto-expanded, and it remembers across sessions.
  details.open = remembered();
  details.addEventListener("toggle", () => remember(details.open));

  const bootstrap = store.get().bootstrap ?? {};
  setText(folder, bootstrap.posters_dir ?? "");
  setText(cacheSize, bytes(bootstrap.cache_bytes));

  /* ------------------------------------------------------------- render */

  // Pure DOM, like every other panel's: this reads the store and writes nothing
  // back (store.js's notify contract).
  function render(state) {
    const server = state.server;

    // Open reveals the last file this tab wrote, which before the first export
    // does not exist.
    const last = state.view.lastExport;
    reveal.disabled = !last;
    reveal.title = last ? "" : REVEAL_REASON;
    revealReason.hidden = Boolean(last);

    orientation.render(state.settings.orientation ?? "");

    if (!server) return;
    // §9.2: every field below shows the server's resolved answer, so a DPI it
    // corrected is the DPI on screen.
    setValue(dpiInput, server.dpi);
    dpiInput.disabled = !server.dpi_enabled;
    dpiInput.title = server.dpi_enabled ? "" : DPI_VECTOR_REASON;
    dpiNote.hidden = server.dpi_enabled;
    setValue(pxW, server.width_px);
    setValue(pxH, server.height_px);
  }

  store.subscribe(render);
  render(store.get());
}
