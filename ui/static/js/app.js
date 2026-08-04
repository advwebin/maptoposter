import { api } from "./api.js";
import { createStore, DEFAULTS, debounce } from "./store.js";
import { thousands } from "./format.js";
import { mountExportBar } from "./exportbar.js";
import { mountLogoDrag } from "./logo-drag.js";
import { mountAdvanced } from "./panel-advanced.js";
import { mountLogo } from "./panel-logo.js";
import { mountMapData } from "./panel-mapdata.js";
import { mountSize } from "./panel-size.js";
import { mountText } from "./panel-text.js";
import { mountTheme } from "./panel-theme.js";
import { mountShortcuts } from "./shortcuts.js";
import { mountStage } from "./stage.js";

export const store = createStore();

const PREVIEW_DEBOUNCE_MS = 180;      // §3.4
const PROMOTE_PROGRESS_MS = 4000;     // §3.4: below 4 s people wait, above it they worry
const THEME_KEY = "maptoposter:interface-theme";

// The two strings this file invents; §5 has wording for neither, because both
// are about the server failing to speak rather than about anything the user
// did. Every other message on screen is the server's own.
//
// The request never got an answer at all -- nothing was listening.
const TRANSPORT_ERROR = {
  kind: "transport",
  title: "Studio isn't responding.",
  body: "The server may have stopped. Restart it, then reload this page.",
};
// Something answered, with a status and a body we could not read: an HTML 500
// from a proxy, a plain-text refusal. Telling the user the server may have
// stopped would send them to restart a server that is plainly running.
const SERVER_ERROR = {
  kind: "server",
  title: "Something went wrong on the server.",
  body: "It answered with an error it couldn't explain. Try again.",
};

// A rejection carrying a status reached the server; one without it did not.
// Exported because every module that calls the API needs the same verdict for
// the same rejection -- three copies of this would be three different messages.
export function errorPayload(error) {
  return error.payload ?? (error.status ? SERVER_ERROR : TRANSPORT_ERROR);
}

const el = (id) => document.getElementById(id);
const emit = (name, detail) =>
  document.dispatchEvent(new CustomEvent(name, { detail }));

/* ------------------------------------------------------------------ preview */

const posters = () => [el("poster-a"), el("poster-b")];
let front = 0;
let currentObjectUrl = null;    // what the front image is showing
let pendingObjectUrl = null;    // what the back image is still decoding
let previewSeq = 0;             // newest preview wins, however they arrive
let renderTimer = null;

function setProgressLine(active) {
  el("progress-line").dataset.active = String(active);
}

// §3.3: the previous poster stays at 100% opacity until the new one is decoded,
// then a 160ms linear cross-fade. Linear, because an eased cross-fade between
// two images of the same poster reads as a flicker.
function showPoster(url) {
  const images = posters();
  const back = images[1 - front];

  // A newer poster arrived while this buffer was still decoding the last one;
  // that one is never going to be shown, and an object URL nobody revokes is
  // a full-size PNG held in memory for the life of the tab.
  if (pendingObjectUrl && pendingObjectUrl !== url) URL.revokeObjectURL(pendingObjectUrl);
  pendingObjectUrl = url;

  const settle = (ok) => {
    back.onload = null;
    back.onerror = null;
    if (pendingObjectUrl === url) pendingObjectUrl = null;
    if (!ok) {
      URL.revokeObjectURL(url);
      return;
    }
    // The incoming image becomes the one that sizes the frame *before* the
    // fade: a poster that changed shape must never be shown stretched into the
    // outgoing one's box. The outgoing one is the one that distorts, for 160ms,
    // on its way out.
    back.classList.remove("poster-back", "poster-hidden");
    images[front].classList.add("poster-back", "poster-hidden");
    // Opacity 0 is invisible, not absent: without this both stacked images sit
    // in the accessibility tree and the poster is announced twice, once with a
    // description of the poster before last.
    images[front].alt = "";
    front = 1 - front;
    if (currentObjectUrl) URL.revokeObjectURL(currentObjectUrl);
    currentObjectUrl = url;
    el("poster-frame").dataset.ready = "true";
    // The image's own pixels, not the settings: the render rounds down, so an
    // A4 at 96 DPI is 793x1122. Every overlay that maps a fraction onto the
    // preview (§3.5) scales by this.
    store.patchView({
      previewSize: { width: back.naturalWidth, height: back.naturalHeight },
    });
    updatePosterAltText();
  };

  back.onload = () => settle(true);
  back.onerror = () => settle(false);
  back.src = url;
}

function themeName(key) {
  const { bootstrap } = store.get();
  const theme = bootstrap?.themes?.find((entry) => entry.key === key);
  return theme?.name ?? key;
}

// "A3", or the true pixels when the size is custom -- §1.1's context line and
// §7's accessible name both want the name the user chose, not a synonym.
function sizeLabel() {
  const { settings, bootstrap, server } = store.get();
  const preset = bootstrap?.presets?.find((entry) => entry.key === settings.preset);
  if (preset) return preset.label;
  if (!server) return "—";
  return `${thousands(server.width_px)} × ${thousands(server.height_px)} px`;
}

function posterPlace(empty) {
  const { settings } = store.get();
  const city = settings.display_city || settings.city;
  const country = settings.display_country || settings.country;
  if (!city) return empty;
  return [city, country].filter(Boolean).join(", ");
}

// §7: regenerated on every render, so a screen reader user always knows what is
// on screen. Assigned as a property, never interpolated into markup -- city
// names are the user's text and this file never builds HTML from it.
function updatePosterAltText() {
  const { settings, server } = store.get();
  const shape = server && server.width_px > server.height_px ? "landscape" : "portrait";
  posters()[front].alt = `Preview of ${posterPlace("an empty poster")} in the `
    + `${themeName(settings.theme)} theme, ${sizeLabel()} ${shape}.`;
}

async function runPreview() {
  const seq = ++previewSeq;
  store.patchView({ rendering: true });
  setProgressLine(true);
  clearTimeout(renderTimer);
  renderTimer = setTimeout(() => emit("studio:slow-render"), PROMOTE_PROGRESS_MS);
  try {
    const url = await api.preview();
    // A render that was already running when a newer one arrived still answers
    // 200 with its own -- now stale -- pixels, and it can answer after the newer
    // one did. Only the newest request may paint.
    if (seq !== previewSeq) {
      if (url) URL.revokeObjectURL(url);
      return;
    }
    if (url) showPoster(url);            // null means the server dropped this one
  } catch (error) {
    if (seq === previewSeq) emit("studio:error", errorPayload(error));
  } finally {
    if (seq === previewSeq) {
      clearTimeout(renderTimer);
      setProgressLine(false);
      store.patchView({ rendering: false });
    }
  }
}

export const requestPreview = debounce(runPreview, PREVIEW_DEBOUNCE_MS);

/* ----------------------------------------------------------------- settings */

let settingsSeq = 0;
let hydrated = false;

// Adopt a settings response as the truth, wherever it came from.
//
// Two endpoints answer with one: POST /api/settings, and POST /api/cache/clear
// -- which retires the session's loaded map and so changes needs_fetch, the
// stale banner and the Load button along with it. Both are the server's verdict
// on the same state, so both land here rather than one of them teaching a panel
// to work the consequences out for itself (§9.2).
export function adoptSettings(server) {
  // Any settings POST still in flight is now older news than this, and adopting
  // its echo afterwards would put the retired state back.
  settingsSeq += 1;
  const view = store.get().view;
  store.set({
    server,
    // §9.2: the panel renders the server's echo, never the local draft. The
    // server normalises -- an unknown preset becomes the custom-inches path, a
    // theme that isn't on disk falls back to terracotta -- and rendering the
    // draft would make every one of those corrections invisible.
    settings: { ...server.settings },
    view: {
      ...view,
      // The first response hydrates: a page opened while a job is running has
      // to know. After that the event stream owns the transition, because a
      // response computed before the job started would un-set it.
      loading: server.loading || (hydrated && view.loading),
    },
  });
  hydrated = true;
  emit("studio:settings", server);
  requestPreview();
  return server;
}

export async function pushSettings() {
  const seq = ++settingsSeq;
  let server;
  try {
    server = await api.settings(store.get().settings);
  } catch (error) {
    if (seq === settingsSeq) emit("studio:error", errorPayload(error));
    throw error;
  }
  // Two POSTs from one debounced panel really do land on two threadpool
  // threads, and the older one can answer last. Adopting its echo would put
  // back the value the user has already replaced.
  if (seq !== settingsSeq) return server;
  return adoptSettings(server);
}

/* ---------------------------------------------------------------- the jobs */

// /api/events replays its last 64 frames to every subscriber, unconditionally,
// and EventSource reconnects by itself -- so a dropped connection re-delivers
// every `done` this page has already acted on. Acting twice means a second
// "exported" banner, a resurrected partial-data notice, and a re-render storm
// if the connection flaps. Nothing below is allowed to depend on being told
// once.
// One entry per job the tab has seen finish, kept for its lifetime. Bounded by
// how many times a person clicks Load or Export, so it never needs pruning
// here; it would if a session ever outlived the tab.
const handledTerminals = new Set();

function terminalKey(name, payload) {
  // Two exports a second apart share a filename; two loads of the same city
  // produce byte-identical payloads down to the edge count. The server marks
  // both -- export_id for exports, run_id for load and layer jobs -- and those
  // markers are the only thing that tells this job's ending from a replay of
  // the last one's.
  if (name === "done" && payload?.kind === "export") return `export:${payload.export_id}`;
  if (payload?.run_id !== undefined) return `${name}:run:${payload.run_id}`;
  // Nothing on the bus should reach here. Kept so an unmarked terminal event is
  // deduped by content rather than being handled on every reconnect forever.
  return `${name}:${JSON.stringify(payload ?? null)}`;
}

function alreadyHandled(name, payload) {
  if (name === "done" && payload?.kind === "export") {
    // The POST /api/export response carried this same result to whoever asked
    // for it. The event is the copy, not the news.
    const last = store.get().view.lastExport;
    if (last && last.export_id === payload.export_id) return true;
  }
  const key = terminalKey(name, payload);
  if (handledTerminals.has(key)) return true;
  handledTerminals.add(key);
  return false;
}

function handleEvent(name, payload) {
  if ((name === "done" || name === "error") && alreadyHandled(name, payload)) return;
  emit(`studio:${name}`, payload);
}

function connectEvents() {
  const source = api.events(handleEvent);
  source.addEventListener("open", () => store.patchView({ connected: true }));
  // Not fatal and not ours to fix: the browser reconnects on its own, and the
  // replay buffer is what makes that recovery whole.
  source.addEventListener("error", () => store.patchView({ connected: false }));
  return source;
}

/* ------------------------------------------------------------------ topbar */

const darkMedia = window.matchMedia("(prefers-color-scheme: dark)");

// localStorage throws outright in a few configurations rather than quietly
// doing nothing, and losing the whole interface over a remembered preference
// would be a poor trade.
function storedTheme() {
  try {
    const value = localStorage.getItem(THEME_KEY);
    return value === "light" || value === "dark" ? value : null;
  } catch {
    return null;
  }
}

function rememberTheme(mode) {
  try {
    localStorage.setItem(THEME_KEY, mode);
  } catch {
    /* the choice holds for this session and is forgotten on reload */
  }
}

// Follows the system until the toggle says otherwise; light when the system
// expresses no preference.
function effectiveTheme() {
  return storedTheme() ?? (darkMedia.matches ? "dark" : "light");
}

function applyInterfaceTheme() {
  const chosen = storedTheme();
  if (chosen) document.documentElement.dataset.theme = chosen;
  else delete document.documentElement.dataset.theme;
  const dark = effectiveTheme() === "dark";
  const button = el("theme-toggle");
  button.textContent = dark ? "☀" : "☾";
  button.setAttribute("aria-label",
                      dark ? "Switch to light interface" : "Switch to dark interface");
}

function wireTopBar() {
  applyInterfaceTheme();
  el("theme-toggle").addEventListener("click", () => {
    rememberTheme(effectiveTheme() === "dark" ? "light" : "dark");
    applyInterfaceTheme();
  });
  // Only reaches the glyph while the user has expressed no choice of their own.
  darkMedia.addEventListener("change", applyInterfaceTheme);
}

// §1.3: under 1024px the panel is a drawer over the stage, dismissed with Esc
// or a click on the stage. The export bar stays pinned and the preview never
// hides, so the drawer is the only thing that moves.
function setDrawer(open) {
  el("panel").dataset.open = String(open);
  el("panel-toggle").setAttribute("aria-expanded", String(open));
}

// The Escape half of §1.3, called from shortcuts.js rather than bound here.
// Escape does one of three things and only one, so a single listener has to
// decide between them -- two handlers on the same key would close the drawer
// *and* dismiss whatever notice was behind it. Answers whether it acted.
export function closeDrawer() {
  if (el("panel").dataset.open !== "true") return false;
  setDrawer(false);
  el("panel-toggle").focus();
  return true;
}

function wireDrawer() {
  setDrawer(false);
  el("panel-toggle").addEventListener("click", () => {
    setDrawer(el("panel").dataset.open !== "true");
  });
  el("stage").addEventListener("click", () => {
    if (el("panel").dataset.open === "true") setDrawer(false);
  });
}

function updateContextLine() {
  const { settings } = store.get();
  const node = el("context-line");
  const line = `${posterPlace("No city yet")} · ${themeName(settings.theme)} · ${sizeLabel()}`;
  // It is aria-live="polite" and this runs on every store notification, so an
  // unconditional assignment announces the same unchanged sentence over and
  // over -- a drag on the slider would narrate itself once per frame.
  if (node.textContent !== line) node.textContent = line;
}

/* -------------------------------------------------------------------- boot */

function fatal(payload) {
  const message = el("stage-message");
  const title = document.createElement("p");
  title.className = "headline";
  title.textContent = payload.title;
  const body = document.createElement("p");
  body.className = "help";
  body.textContent = payload.body;
  message.replaceChildren(title, body);
  message.hidden = false;
}

async function boot() {
  // The palette first: it depends on nothing, and a flash of the wrong one
  // while the bootstrap request is in flight is the one thing every user sees.
  wireTopBar();
  wireDrawer();
  store.subscribe(updateContextLine);

  let bootstrap;
  try {
    bootstrap = await api.bootstrap();
  } catch (error) {
    fatal(errorPayload(error));
    return;
  }
  store.set({ bootstrap, settings: { ...DEFAULTS, ...bootstrap.defaults } });

  // --- mount point: Tasks 14-17 each add one mountX(...) call here. Everything
  // must be mounted before the first pushSettings(), because every group paints
  // itself from a store subscription, and the first thing that POST does is
  // replace the settings with the server's echo of them. ---
  mountStage(el("stage"));
  mountMapData(el("group-mapdata"));
  mountSize(el("group-size"));
  mountTheme(el("group-theme"));
  mountText(el("group-text"));
  mountLogo(el("group-logo"));
  mountAdvanced(el("group-advanced"));
  mountExportBar(el("exportbar"));
  // The preview's half of §2.5, mounted with the panel rather than with the
  // stage: they are two views of one decision and neither is the other's owner.
  mountLogoDrag(el("poster-frame"));
  // Last, because its Escape defers to owners the mounts above install.
  mountShortcuts();

  store.patchView({ booted: true });
  try {
    // Server truth before the event stream: the replay that lands the moment
    // the stream opens is read against a session state that is already known,
    // rather than being the thing that invents it.
    await pushSettings();
  } catch (error) {
    fatal(errorPayload(error));
  } finally {
    connectEvents();
  }
}

boot();
