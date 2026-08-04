// The stage's own state: the progress list a load draws (§3.2), the three
// network failures (§4.3), the partial-data notice (§4.4), and the stale
// banner (§3.6).

import { api } from "./api.js";
import { el, message, setText } from "./dom.js";
import { elapsed, thousands } from "./format.js";
import { errorPayload, pushSettings, requestPreview, store } from "./app.js";

// §3.2, one row per real pipeline stage. osm_fetch.fetch_all submits these
// three into a two-worker pool in this order, so they finish in any order and
// the third one really is waiting for a slot -- the list says so rather than
// faking a sequence nobody is running.
const LAYERS = ["streets", "water", "parks"];
const LAYER_LABELS = { streets: "Streets", water: "Water", parks: "Parks" };
const WORKERS = 2;                              // osm_fetch.MAX_FETCH_WORKERS

const GLYPHS = { pending: "·", waiting: "·", running: "◐", done: "✓", cached: "✓",
                 failed: "✗" };
// "— waiting" and "— from cache" are §3.2 verbatim. "— didn't load" is this
// file's own: §5 has no per-row wording for a layer that failed, and a ✗ with
// no words is exactly the state-by-glyph-alone that §7 forbids.
const SUFFIXES = { waiting: " — waiting", cached: " — from cache",
                   failed: " — didn't load" };

const FLASH_THRESHOLD_MS = 400;   // a job that settles faster shows nothing at all
const ELAPSED_AT_MS = 5000;
const REASSURE_AT_MS = 8000;
const ESCAPE_AT_MS = 45000;
const TICK_MS = 250;
// The render that follows a load is not on the bus until it starts. If it never
// does -- a superseded preview, a server that stopped answering -- the list must
// not sit there claiming to be drawing something.
const DRAW_GIVE_UP_MS = 5000;

// §5 notices. These three have no server owner: nothing on the wire knows that
// this browser gave up waiting, or how long it has been waiting.
const REASSURE = "Big cities take a while. This gets cached, so next time is instant.";
const ESCAPE = "Still going. Large areas with all road types can take a few minutes.";
const CANCELLED_TITLE = "Stopped waiting.";
const cancelledBody = (place) =>
  `The download is finishing in the background — it'll be ready next time you load ${place}.`;
// Also this file's own, and needed: §3.2's escape hatch cannot escape
// immediately. One OSM job runs at a time -- Overpass grants two slots per IP
// and the fetch pool already uses both -- so the switch is a promise about the
// next moment, and a button that looks like it did nothing is worse than the
// wait it was offered to end.
const SWITCH_PENDING = "Switching when the current download stops.";

// §3.1's empty state, verbatim from §5. It says the true thing about this app:
// everything except the map already works.
const EMPTY_HEADLINE = "Type a city, then load it.";
const EMPTY_SUBLINE = "Themes and sizes work right now — the map arrives when you "
  + "load one.";

// The only error kinds that end a load. Everything else on the bus is a preview
// or a settings failure, and answering one of those with a button that spends
// twenty seconds re-downloading a city is answering a question nobody asked.
const LOAD_ERROR_KINDS = new Set(["geocode", "coordinates", "offline", "throttled",
                                  "generic"]);

const PREVIEW_CAPTION = "Preview · 96 DPI · not export resolution";

// Wired by mountStage. The Map data card's button, the stale banner's Update
// and the §4.3 retry all start a load the same way, and only the stage knows
// how to show one.
let start = () => {};
export function beginLoad(options) { start(options); }

// §7's Escape, which is shortcuts.js's to hear and this file's to act on: the
// notice and the message box are the stage's own state, and reaching in from
// another module to set .hidden would be a second owner for it. Deliberately
// not the progress list -- that one has Cancel, and a job in flight is not a
// notice to be dismissed.
let dismiss = () => {};
export function dismissStageNotices() { dismiss(); }

function placeName(settings, fallback) {
  const city = (settings.city || "").trim();
  const country = (settings.country || "").trim();
  return [city, country].filter(Boolean).join(", ") || fallback;
}

// One row of the stage list. Built once and updated in place: rebuilding it
// would re-announce the whole list on every tick of the clock.
function stageRow() {
  const glyph = el("span", { "aria-hidden": "true" });
  const label = el("span");
  const li = el("li", {}, [glyph, " ", label]);
  return {
    li,
    set(state, text) {
      if (li.dataset.state !== state) li.dataset.state = state;
      setText(glyph, GLYPHS[state] ?? GLYPHS.pending);
      setText(label, `${text}${SUFFIXES[state] ?? ""}`);
    },
  };
}

export function mountStage(root) {
  const progress = root.querySelector("#stage-progress");
  const messageBox = root.querySelector("#stage-message");
  const banner = root.querySelector("#stale-banner");
  const notice = root.querySelector("#partial-notice");
  const inner = root.querySelector("#stage-inner");
  const caption = root.querySelector("#preview-caption");

  let phase = "idle";           // idle | fetch | draw
  let visible = false;          // is the list actually on screen
  let cancelled = false;        // this browser stopped watching a job still running
  let pendingSwitch = false;    // §3.2's escape hatch, waiting for the slot
  let showTimer = null;
  let ticker = null;
  let drawStartedAt = 0;
  let sawRender = false;        // the follow-up preview reached the server
  let drawDone = false;
  let finishDone = false;

  /* ------------------------------------------------------------- the list */

  const headline = el("p", { class: "headline" });
  const geocodeRow = stageRow();
  const layerRows = Object.fromEntries(LAYERS.map((layer) => [layer, stageRow()]));
  const drawRow = stageRow();
  const finishRow = stageRow();
  const baseRows = () => [geocodeRow.li, ...LAYERS.map((layer) => layerRows[layer].li)];
  const list = el("ul", { class: "stage-list" }, baseRows());
  const fill = el("span");
  // §3.2: determinate across the pipeline's stages, never inside one. Every
  // increment below is a completion the server actually reported -- Overpass
  // publishes no byte totals, and a bar that sits at 90% for fifteen seconds
  // teaches people to distrust every bar you will ever show them.
  const bar = el("div", { class: "bar", role: "progressbar", "aria-valuemin": "0",
                          "aria-valuemax": "6", "aria-valuenow": "0" }, fill);
  // Outside the announcement: §7 wants the stages read out, not a clock that
  // changes every second inside an aria-live region.
  const clock = el("p", { class: "num", "aria-hidden": "true" });
  const reassurance = el("p", { class: "help" });
  const escapeButton = el("button", {
    type: "button", id: "switch-drive", hidden: true,
    textContent: "Load driving roads instead",
    onclick: () => {
      // The settings change lands now -- the panel and the next fetch both read
      // it -- but the fetch itself cannot start while this job holds the slot.
      store.patchSettings({ network_type: "drive" });
      pushSettings().catch(() => {});
      pendingSwitch = true;
      paint();
    },
  });
  const switchNote = el("p", { id: "switch-note", class: "help", hidden: true,
                               textContent: SWITCH_PENDING });
  const cancelButton = el("button", { type: "button", id: "cancel-load",
                                      textContent: "Cancel", onclick: cancel });
  // One block, so §3.2's list sits centred on the stage where the poster was
  // rather than pinned to the left inset, while its own rows stay left-aligned.
  progress.replaceChildren(el("div", { class: "stage-block" },
                              [headline, list, bar, clock, reassurance, escapeButton,
                               switchNote, cancelButton]));

  // §3.1: the stage is never empty -- the placeholder poster is a real render --
  // but it does have to say what happens next.
  const emptyState = el("div", { class: "stage-empty" }, [
    el("p", { class: "headline", textContent: EMPTY_HEADLINE }),
    el("p", { class: "help", textContent: EMPTY_SUBLINE }),
  ]);
  inner.append(emptyState);

  /* ----------------------------------------------------------- the render */

  function layerState(stages, layer) {
    if (stages[layer]) return stages[layer];
    if (!stages.fetch) return "pending";
    // Two workers, three queries: the unsettled ones take the free slots in
    // submission order, and the rest are honestly waiting.
    return LAYERS.filter((name) => !stages[name]).indexOf(layer) < WORKERS
      ? "running" : "waiting";
  }

  // Pure DOM, on purpose: this runs as a store subscriber, and a subscriber that
  // writes to the store is the one thing store.js's notify contract forbids.
  function paint() {
    const { settings, view } = store.get();
    const stages = view.stages || {};
    setText(headline, `Loading ${placeName(settings, "the map")}`);

    const geocode = stages.geocode ?? "running";
    geocodeRow.set(geocode, geocode === "done"
      ? (stages.geocodeCached ? "Used saved coordinates" : "Found the city")
      : "Finding the city");

    let done = geocode === "done" ? 1 : 0;
    LAYERS.forEach((layer) => {
      const state = layerState(stages, layer);
      layerRows[layer].set(state, LAYER_LABELS[layer]);
      if (state === "done" || state === "cached" || state === "failed") done += 1;
    });
    if (drawDone) done += 1;
    if (finishDone) done += 1;
    bar.setAttribute("aria-valuenow", String(done));
    fill.style.width = `${(done / 6) * 100}%`;

    const age = Date.now() - (view.loadStartedAt || Date.now());
    setText(clock, age >= ELAPSED_AT_MS ? elapsed(age) : "");
    const late = phase === "fetch" && age >= ESCAPE_AT_MS;
    setText(reassurance, late ? ESCAPE
      : (phase === "fetch" && age >= REASSURE_AT_MS ? REASSURE : ""));
    escapeButton.hidden = !late || pendingSwitch;
    switchNote.hidden = !pendingSwitch;
  }

  // Painted on every store change as well as on the clock, because a layer that
  // landed has landed: waiting up to 250 ms for the next tick to say so is a
  // list that is quietly always a moment out of date.
  function tick() {
    paint();
    if (phase === "draw") advanceDraw();
  }

  /* -------------------------------------------------------------- the run */

  function armProgress() {
    clearTimeout(showTimer);
    // Do not flash: with everything cached the whole flow settles in about a
    // second, and a progress UI that blinks is worse than none.
    showTimer = setTimeout(() => {
      visible = true;
      progress.hidden = false;
      inner.hidden = true;
      clearInterval(ticker);
      ticker = setInterval(tick, TICK_MS);
      tick();
    }, FLASH_THRESHOLD_MS);
  }

  function hideProgress() {
    clearTimeout(showTimer);
    clearInterval(ticker);
    showTimer = null;
    ticker = null;
    visible = false;
    progress.hidden = true;
    inner.hidden = false;
    list.replaceChildren(...baseRows());
  }

  function drawingLabel(edges) {
    // §3.2's label carries a real number -- g.number_of_edges(), known the
    // moment the graph lands. A retry of the feature layers alone reports none,
    // so the last known count stands in and the label drops the number rather
    // than inventing one.
    const known = Number(edges) || Number(store.get().server?.loaded?.edge_count) || 0;
    return known ? `Drawing ${thousands(known)} roads` : "Drawing the poster";
  }

  function beginDraw(edges) {
    phase = "draw";
    sawRender = false;
    drawDone = false;
    finishDone = false;
    drawStartedAt = Date.now();
    // Replace rather than append: a second load's `done` landing while the
    // first is still drawing must not leave two Drawing rows behind.
    list.replaceChildren(...baseRows(), drawRow.li, finishRow.li);
    drawRow.set("running", drawingLabel(edges));
    finishRow.set("pending", "Finishing");
    paint();
  }

  // The poster is what ends this stage, not a message: the load's own `done`
  // arrives before a single pixel has been drawn, and hiding the list there
  // would put the placeholder back on screen for the length of a render.
  function advanceDraw() {
    const view = store.get().view;
    if (view.rendering) sawRender = true;
    const settled = sawRender && !view.rendering;
    if (!settled && Date.now() - drawStartedAt < DRAW_GIVE_UP_MS) return;
    phase = "idle";
    drawDone = true;
    finishDone = true;
    finishRow.set("done", "Finishing");
    paint();
    hideProgress();
  }

  function cancel() {
    // §3.2: this browser stops waiting; the server job is left to finish so the
    // cache still warms. view.loading stays true, so the Map data card stays
    // disabled and its button keeps saying Loading -- the job really is running.
    phase = "idle";
    cancelled = true;
    // Giving up on the wait gives up on the switch too: starting a second
    // twenty-second download for someone who just said stop is not an escape.
    pendingSwitch = false;
    hideProgress();
    store.patchView({ watching: false });
    showNotice(CANCELLED_TITLE,
               cancelledBody(placeName(store.get().settings, "this place")));
  }

  dismiss = () => {
    notice.hidden = true;
    messageBox.hidden = true;
  };

  start = ({ layers = false } = {}) => {
    if (store.get().view.loading) return;
    messageBox.hidden = true;
    notice.hidden = true;
    phase = "fetch";
    cancelled = false;
    pendingSwitch = false;
    // A feature-layer retry re-runs two queries against coordinates and a graph
    // the session already holds, so those rows start where they really are.
    const stages = layers
      ? { fetch: true, geocode: "done", geocodeCached: true, streets: "done" }
      : {};
    store.patchView({ loading: true, watching: true, stages, error: null,
                      loadStartedAt: Date.now() });
    armProgress();
    (layers ? api.loadLayers() : api.load()).catch((error) => {
      // 409 is a state, not an error: a job is already in flight, and its own
      // terminal event is what ends this wait.
      if (error.status === 409) return;
      phase = "idle";
      hideProgress();
      store.patchView({ loading: false, watching: false });
      // The request that failed is the one to try again -- a dead server or a
      // 500 from /api/load says nothing about the settings endpoint.
      showError(errorPayload(error), () => beginLoad({ layers }));
    });
  };

  // True while this browser should be drawing the stage list. A page opened
  // while a job was already running adopts it: the server said `loading`, the
  // events are arriving, and the clock starts now because nothing on the wire
  // says when the job began.
  function watching() {
    const view = store.get().view;
    if (view.watching) return true;
    if (!view.loading || cancelled) return false;
    phase = "fetch";
    store.patchView({ watching: true, loadStartedAt: view.loadStartedAt || Date.now() });
    armProgress();
    return true;
  }

  /* ---------------------------------------------------------- the notices */

  function showNotice(title, body, action) {
    // Filtered rather than passed through: replaceChildren stringifies whatever
    // is not a node, so an absent action reaches the stage as the word "null"
    // -- which is exactly what §3.2's cancel toast, the one caller with no
    // action, used to put on screen.
    notice.replaceChildren(...[
      message(title, body),
      action ?? null,
      el("button", { type: "button", textContent: "Dismiss",
                     onclick: () => { notice.hidden = true; } }),
    ].filter(Boolean));
    notice.hidden = false;
  }

  // `retry` is the caller's, because only the caller knows which request
  // failed: the same "Studio isn't responding" payload means re-POST the load
  // when /api/load produced it and re-POST the settings when the panel did.
  function showError(payload, retry) {
    messageBox.replaceChildren(el("div", { class: "stage-block" }, [
      message(payload.title, payload.body),
      el("button", { type: "button", class: "primary", textContent: "Try again",
                     onclick: () => { messageBox.hidden = true; retry(); } }),
      el("button", { type: "button", textContent: "Keep previous poster",
                     onclick: () => { messageBox.hidden = true; } }),
      payload.detail
        ? el("details", {}, [el("summary", { textContent: "Details" }),
                             el("pre", { class: "num", textContent: payload.detail })])
        : null,
    ]));
    messageBox.hidden = false;
  }

  /* ----------------------------------------------------------- the events */

  const patchStages = (patch) =>
    store.patchView({ stages: { ...store.get().view.stages, ...patch } });

  document.addEventListener("studio:geocode_start", () => {
    if (watching()) patchStages({ geocode: "running" });
  });

  document.addEventListener("studio:geocode_done", (event) => {
    if (watching()) {
      patchStages({ geocode: "done", geocodeCached: Boolean(event.detail?.cached) });
    }
  });

  document.addEventListener("studio:fetch_start", () => {
    if (watching()) patchStages({ fetch: true });
  });

  document.addEventListener("studio:fetch_layer_done", (event) => {
    const { layer, cached, ok } = event.detail ?? {};
    if (!LAYERS.includes(layer) || !watching()) return;
    patchStages({ fetch: true, [layer]: ok ? (cached ? "cached" : "done") : "failed" });
  });

  document.addEventListener("studio:render_start", (event) => {
    if (phase !== "draw") return;
    drawRow.set("running", drawingLabel(event.detail?.edge_count));
  });

  document.addEventListener("studio:save_start", () => {
    if (phase !== "draw") return;
    drawRow.set("done", drawingLabel(0));
    finishRow.set("running", "Finishing");
    drawDone = true;
    paint();
  });

  document.addEventListener("studio:done", (event) => {
    const payload = event.detail ?? {};
    if (payload.kind === "export") return;
    const partial = payload.partial ?? [];
    const stages = { ...store.get().view.stages, fetch: true, geocode: "done" };
    // The terminal payload is the authority on how the layers ended: a layer
    // event lost to a reconnect must not leave a row spinning forever.
    LAYERS.forEach((layer) => {
      if (partial.includes(layer)) stages[layer] = "failed";
      else if (!stages[layer]) stages[layer] = "done";
    });
    store.patchView({ loading: false, watching: false, stages });

    // §3.2's escape hatch, delivered: the settings already say `drive`, and this
    // is the moment the Overpass slot frees. One POST, and the new run takes
    // over the stage the old one was using.
    if (pendingSwitch) {
      pendingSwitch = false;
      beginLoad();
      return;
    }

    if (cancelled) {
      // The download finished and the cache is warm, which is exactly what the
      // toast promised. It did not promise to swap the poster out from under
      // someone who has already gone back to what they were doing -- the new
      // map arrives on their next action, which is when they asked for it.
      phase = "idle";
      hideProgress();
      return;
    }

    if (visible) beginDraw(payload.edge_count);
    else { phase = "idle"; hideProgress(); }

    if (partial.length) {
      // §4.4's wording arrives with the event, from ui/copy.PARTIAL_LAYERS.
      showNotice(payload.title, payload.body,
                 el("button", { type: "button", textContent: "Retry those layers",
                                onclick: () => beginLoad({ layers: true }) }));
    } else {
      notice.hidden = true;
    }
    // The panel's needs_fetch/loaded summary is only true again once the server
    // has been asked, and the poster only exists once it has been drawn.
    pushSettings().catch(() => {});
    requestPreview();
  });

  document.addEventListener("studio:error", (event) => {
    const payload = event.detail ?? {};
    if (LOAD_ERROR_KINDS.has(payload.kind)) {
      phase = "idle";
      cancelled = false;
      // A job that failed is not a slot about to free for the switch: show the
      // failure and let the user decide, rather than starting a second download
      // into the same broken connection.
      pendingSwitch = false;
      hideProgress();
      store.patchView({ loading: false, watching: false, error: payload });
    }
    // §4.2 and §4.7: a failure that names a field belongs under that field. The
    // stage keeps whatever poster it had and says nothing.
    if (payload.field) return;
    showError(payload, LOAD_ERROR_KINDS.has(payload.kind)
      ? () => beginLoad()
      // A transport or server failure did not come from the OSM job, so trying
      // again means asking the server the question that failed rather than
      // spending twenty seconds re-downloading a city.
      : () => pushSettings().catch(() => {}));
  });

  /* ------------------------------------------------- §3.6 the stale banner */

  const bannerText = el("span");
  banner.replaceChildren(bannerText,
                         el("button", { type: "button", id: "banner-update",
                                        textContent: "Update",
                                        onclick: () => beginLoad() }));

  store.subscribe((state) => {
    const server = state.server;
    if (!server) return;
    // Staleness is the server's verdict (§9.2), including its wording: the
    // banner names the city and the area that are on screen, not the ones in
    // the panel -- those are precisely what has changed.
    banner.hidden = !server.stale;
    if (server.stale) setText(bannerText, server.stale.body);
    // §3.1: the invitation goes away the moment there is a real map to look at.
    // The stage never scrolls, so the poster's own ceiling has to know this
    // block is there -- otherwise the subline is simply cut off.
    emptyState.hidden = Boolean(server.loaded);
    inner.dataset.empty = String(!server.loaded);
    const format = server.settings?.format ?? "png";
    setText(caption, format === "png" ? PREVIEW_CAPTION
      : `Preview shown as PNG · ${format.toUpperCase()} exports as vector`);
  });

  store.subscribe(tick);
  paint();
}
