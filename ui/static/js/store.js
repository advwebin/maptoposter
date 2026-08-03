// One state object, unidirectional: control change -> POST /api/settings ->
// server verdict -> DOM update -> debounced preview.
//
// `settings` is never authoritative on its own. It is a draft that the panel
// writes into and app.js posts; what comes back replaces it, because the server
// normalises (an unknown preset becomes the custom-inches path, a theme that
// isn't on disk falls back). Rendering the draft would make that silent.

export const DEFAULTS = {
  city: "", country: "", distance: 18000,
  latitude: null, longitude: null, network_type: "all",
  preset: "a3", pixels_w: null, pixels_h: null,
  width_in: null, height_in: null, dpi: 300, orientation: null,
  theme: "terracotta", text_position: "bottom", font_family: null,
  display_city: null, display_country: null,
  logo_position: "above-title", logo_size: 0.12, logo_opacity: 1.0,
  format: "png",
};

const INITIAL_VIEW = {
  booted: false,
  // Two separate facts, because Cancel (§3.2) separates them: `loading` is the
  // server's -- a job is in flight, so the Map data card stays disabled and one
  // job stays one job -- and `watching` is this browser's, which the user is
  // allowed to give up on while the download finishes and warms the cache.
  loading: false,
  watching: false,
  stages: {},            // layer -> "pending" | "running" | "done" | "cached" | "failed"
  loadStartedAt: null,
  rendering: false,
  // The preview's true pixel size, read off the decoded image. Overlay maths
  // (§3.5) scales by this and never by width_px/height_px: the render rounds
  // down, so an A4 at 96 DPI is 793x1122, not 794x1123.
  previewSize: null,
  connected: false,
  logo: null,
  logoNotices: [],
  error: null,           // {kind, title, body, field?}
  notice: null,
  lastExport: null,
  exporting: false,
  dismissedLargeArea: false,
};

export function createStore(initial = {}) {
  let state = {
    bootstrap: null,
    settings: { ...DEFAULTS },
    server: null,          // the last /api/settings response
    view: { ...INITIAL_VIEW },
    ...initial,
  };
  const subscribers = new Set();
  let notifying = false;
  let dirty = false;

  // The contract, because subscribers legitimately write to the store -- a
  // settings response arrives, a subscriber notices and patches the view:
  //
  //   * A write made during a notification pass does not start a nested pass.
  //     It marks the state dirty, and the loop below runs one more pass once
  //     the current one finishes.
  //   * So no subscriber is ever re-entered, no subscriber is called twice for
  //     one write, and every subscriber sees the final state at least once --
  //     rather than the earlier ones running twice while the later ones are
  //     handed state newer than the notification they were called for.
  //   * A subscriber that writes on *every* notification, unconditionally, will
  //     spin here. That is the subscriber's bug; guard the write on a change.
  //
  // Iterating a copy is the other half: a subscriber that unsubscribes itself,
  // or subscribes another, must not mutate the set being walked.
  const notify = () => {
    if (notifying) {
      dirty = true;
      return;
    }
    notifying = true;
    try {
      do {
        dirty = false;
        [...subscribers].forEach((fn) => fn(state));
      } while (dirty);
    } finally {
      notifying = false;
    }
  };

  return {
    get: () => state,
    set(patch) {
      state = { ...state, ...patch };
      notify();
    },
    patchSettings(patch) {
      state = { ...state, settings: { ...state.settings, ...patch } };
      notify();
    },
    patchView(patch) {
      state = { ...state, view: { ...state.view, ...patch } };
      notify();
    },
    subscribe(fn) {
      subscribers.add(fn);
      return () => subscribers.delete(fn);
    },
  };
}

export function debounce(fn, ms) {
  let timer = null;
  return (...args) => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      fn(...args);
    }, ms);
  };
}
