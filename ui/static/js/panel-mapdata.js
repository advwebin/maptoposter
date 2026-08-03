// §2.1 -- the one box that costs twenty seconds. Everything inside it
// invalidates the OSM fetch; everything outside it is free and instant, and the
// border is how that promise is taught in one glance.

import { el, message, segmented, setText, setValue } from "./dom.js";
import { km, thousands } from "./format.js";
import { beginLoad } from "./stage.js";
import { pushSettings, store } from "./app.js";

const MIN_DISTANCE = 1000;              // ui.settings.MIN_DISTANCE_M
const MAX_DISTANCE = 30000;             // ui.settings.MAX_DISTANCE_M -- the SLIDER's max
const MAX_MANUAL_DISTANCE = 100000;     // ui.settings.MAX_MANUAL_DISTANCE_M
const DISTANCE_STEP = 500;
const TICKS = [5000, 10000, 15000, 20000, 25000];
const NETWORKS = [["all", "All"], ["drive", "Driving"], ["bike", "Cycling"],
                  ["walk", "Walking"]];

// §4.7: a disabled control always carries its reason. The first is §3.2
// verbatim; the other three are this file's own, because §5 has no wording for
// them -- each names the one thing that would enable the button.
const REASON_INCOMPLETE = "Add a city and country first.";
const REASON_LOADING = "This map is already loading.";
const REASON_COORDS = "Fix the coordinates first.";
const REASON_FRESH = "This map is already loaded.";

// §2.1: with both coordinates set the geocoder is never consulted, so the two
// text fields stop deciding where the map is and only decide what is printed on
// it. §5 has no wording for saying so; leaving it unsaid would make the city
// field look broken.
const LABEL_ONLY = "Used as the printed label only, while coordinates are set.";

// §3.1's two chip headings, verbatim.
const SUGGESTIONS_HEADING = "Try one of these";
const RECENTS_HEADING = "Recently loaded";

// Two bounds, because there are two controls over one value and they no longer
// share a range. The slider keeps 1-30 km, where its ticks and its feel are
// calibrated; the number input goes to 100 km, which is the server's own cap.
// Each control is clamped to its own bounds -- the same rule the logo pairs
// follow -- so a distance past the slider pins it at the top while the number
// beside it goes on showing what is actually in force.
const clampDistance = (value) =>
  Math.min(MAX_MANUAL_DISTANCE, Math.max(MIN_DISTANCE, Math.round(Number(value) || 0)));
const clampSlider = (value) => Math.min(MAX_DISTANCE, clampDistance(value));

export function mountMapData(root) {
  const commit = (patch) => {
    store.patchSettings(patch);
    // The rejection is already announced on the bus by pushSettings itself; an
    // uncaught one here would be an unhandled rejection per keystroke.
    pushSettings().catch(() => {});
  };

  /* ------------------------------------------------------------ the fields */

  const dot = el("span", { id: "mapdata-dot", class: "dirty-dot", hidden: true,
                           "aria-hidden": "true", textContent: "●" });
  const cityInput = el("input", { id: "city", type: "text", placeholder: "Lisbon",
                                  autocomplete: "off",
                                  oninput: (e) => commit({ city: e.target.value }) });
  const countryInput = el("input", { id: "country", type: "text",
                                     placeholder: "Portugal", autocomplete: "off",
                                     oninput: (e) => commit({ country: e.target.value }) });
  const geocodeError = el("div", { id: "geocode-error", class: "error-text",
                                   hidden: true });
  const labelOnly = el("p", { id: "label-only-note", class: "help", hidden: true,
                              textContent: LABEL_ONLY });

  const enterLoads = (event) => {
    // §3.2: Enter here loads. ⌘↵ is export, and it is never *bound* in this
    // card -- but a keydown on this input reaches this handler in the target
    // phase and then bubbles to shortcuts.js's on document, so without the
    // modifier check one press does both. That is the worst pair to run
    // together: ⌘L focuses this very field, so the two documented shortcuts in
    // sequence would start a twenty-second Overpass download alongside the
    // export, and the load's own start() would wipe the stage notices with it.
    if (event.key !== "Enter" || event.metaKey || event.ctrlKey) return;
    if (!loadButton.disabled) beginLoad();
  };
  cityInput.addEventListener("keydown", enterLoads);
  countryInput.addEventListener("keydown", enterLoads);

  const distanceValue = el("output", { id: "distance-value", class: "num" });
  const rangeInput = el("input", {
    id: "distance", type: "range", min: String(MIN_DISTANCE), max: String(MAX_DISTANCE),
    step: String(DISTANCE_STEP), list: "distance-ticks",
    "aria-describedby": "distance-caption",
    oninput: (e) => commit({ distance: clampSlider(e.target.value) }),
  });
  const numberInput = el("input", {
    id: "distance-number", class: "num", type: "number", min: String(MIN_DISTANCE),
    max: String(MAX_MANUAL_DISTANCE), step: String(DISTANCE_STEP),
    "aria-label": "Area in metres",
    "aria-describedby": "huge-area-advisory",
    onchange: (e) => {
      // §4.7: the number input hard-caps rather than clamping silently, so the
      // field shows what was actually applied even while it still has focus.
      const metres = clampDistance(e.target.value);
      e.target.value = String(metres);
      commit({ distance: metres });
    },
  });
  const ticks = el("datalist", { id: "distance-ticks" },
                   TICKS.map((metres) => el("option", { value: String(metres),
                                                        label: km(metres) })));
  // Firefox and Safari draw no tick labels for a datalist, and §1.2's card has
  // them under the track, so they are drawn here. Decorative: the number input
  // beside the slider is the accessible way to read and set this value.
  const tickLabels = el("div", { class: "ticks", "aria-hidden": "true" },
                        TICKS.map((metres) => el("span", {
                          textContent: km(metres),
                          style: `left:${((metres - MIN_DISTANCE)
                                          / (MAX_DISTANCE - MIN_DISTANCE)) * 100}%`,
                        })));
  const caption = el("p", { id: "distance-caption", class: "help" });
  // §2.1's advisory for a distance typed past the slider. A help row, not a
  // nudge: there is no one-tap remedy to offer, and the person who typed 50,000
  // has already said what they want. The server writes the sentence (ui.copy
  // HUGE_AREA) for the same reason it writes every other one.
  const hugeTitle = el("strong");
  const hugeBody = el("span");
  const hugeAdvisory = el("p", { id: "huge-area-advisory", class: "help", hidden: true },
                         [hugeTitle, " ", hugeBody]);

  const nudgeTitle = el("strong");
  const nudgeBody = el("span");
  const nudgeButtons = [
    el("button", { type: "button", id: "use-driving", textContent: "Use driving roads",
                   onclick: () => commit({ network_type: "drive" }) }),
    el("button", { type: "button", id: "dismiss-nudge", "aria-label": "Dismiss",
                   textContent: "×",
                   onclick: () => store.patchView({ dismissedLargeArea: true }) }),
  ];
  const nudge = el("div", { id: "large-area-notice", class: "notice", hidden: true },
                   [nudgeTitle, " ", nudgeBody, ...nudgeButtons]);

  // Editing a coordinate retires the load job's verdict on it: that verdict was
  // about the text that is no longer there.
  const latInput = el("input", {
    id: "latitude", type: "text", placeholder: "38.7077 or 38°42'27\"N",
    "aria-describedby": "latitude-error",
    oninput: (e) => {
      coordinateError = null;
      commit({ latitude: e.target.value || null });
    },
  });
  const lonInput = el("input", {
    id: "longitude", type: "text", placeholder: "-9.1366 or 9°08'12\"W",
    "aria-describedby": "longitude-error",
    oninput: (e) => {
      coordinateError = null;
      commit({ longitude: e.target.value || null });
    },
  });
  const latError = el("p", { id: "latitude-error", class: "error-text", hidden: true });
  const lonError = el("p", { id: "longitude-error", class: "error-text", hidden: true });
  const coords = el("details", { id: "disclosure-coords" }, [
    el("summary", { textContent: "Set coordinates manually" }),
    el("label", { class: "field-label", for: "latitude", textContent: "Latitude" }),
    latInput, latError,
    el("label", { class: "field-label", for: "longitude", textContent: "Longitude" }),
    lonInput, lonError,
    el("p", { class: "help", textContent: "When set, these replace the city lookup. "
              + "The city and country names are still printed on the poster." }),
  ]);

  // A radiogroup, so arrows move the selection and Tab leaves the group (§7).
  // Space and Enter are left to the button itself.
  const network = segmented({
    id: "network-type", label: "Roads to include", options: NETWORKS,
    onSelect: (value) => commit({ network_type: value }),
  });
  const roads = el("details", { id: "disclosure-network" }, [
    el("summary", { textContent: "Choose which roads to include" }),
    network.node,
    el("p", { class: "help", textContent: "Driving is much faster for large cities." }),
  ]);

  const loadButton = el("button", {
    id: "load-button", class: "primary", disabled: true,
    "aria-describedby": "load-help load-reason", textContent: "Load city",
    onclick: () => beginLoad(),
  });
  const loadHelp = el("p", { id: "load-help", class: "help",
                             textContent: "Takes about 20 seconds the first time. "
                                          + "Cached after that." });
  // §4.7: every disabled control carries its reason as words, not only as a
  // title -- a disabled button gets no pointer events in Firefox, so a tooltip
  // is the one explanation the people most likely to need it never see.
  const loadReason = el("p", { id: "load-reason", class: "help", hidden: true });

  const card = el("div", { class: "card", id: "mapdata-card" }, [
    el("div", { class: "card-head" },
       [el("span", { class: "group-label", textContent: "Map data" }), dot]),
    el("label", { class: "field-label", for: "city", textContent: "City" }), cityInput,
    el("label", { class: "field-label", for: "country", textContent: "Country" }),
    countryInput, labelOnly, geocodeError,
    el("div", { class: "slider-row" },
       [el("label", { class: "field-label", for: "distance", textContent: "Area" }),
        distanceValue]),
    rangeInput, ticks, tickLabels, numberInput, caption, hugeAdvisory, nudge,
    coords, roads,
    loadButton, loadHelp, loadReason,
  ]);
  // §3.1: a chip fills the fields and moves focus to Load city. It never loads
  // by itself -- a click that looks like a filter must not turn out to have been
  // a twenty-second commitment.
  const chipButtons = [];
  const pick = (entry) => {
    const patch = { city: entry.city, country: entry.country };
    if (entry.distance) patch.distance = clampDistance(entry.distance);
    commit(patch);
    loadButton.focus();
  };
  const chipRow = (heading, entries, label) => {
    if (!entries || !entries.length) return null;
    const buttons = entries.map((entry) => el("button", {
      type: "button", class: "chip", textContent: label(entry),
      onclick: () => pick(entry),
    }));
    chipButtons.push(...buttons);
    return el("div", { class: "chips" }, [
      el("p", { class: "field-label", textContent: heading }),
      el("div", { class: "chip-row" }, buttons),
    ]);
  };

  const bootstrap = store.get().bootstrap ?? {};
  root.replaceChildren(...[
    card,
    chipRow(SUGGESTIONS_HEADING, bootstrap.suggestions,
            (entry) => `${entry.city} · ${km(entry.distance)}`),
    // §3.1: no cache, no recents, no block. An empty state for an empty state
    // is clutter, so this one simply does not render.
    chipRow(RECENTS_HEADING, bootstrap.recents, (entry) => entry.city),
  ].filter(Boolean));

  // ⌘L / Ctrl+L, one of §7's three shortcuts. Bound here because this is the
  // field it names.
  document.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key && event.key.toLowerCase() === "l") {
      event.preventDefault();
      cityInput.focus();
      if (cityInput.select) cityInput.select();
    }
  });

  /* ----------------------------------------------------------- the render */

  // The load job's verdict on a coordinate, which arrives on the bus rather than
  // in a settings echo. Cleared when the next run starts.
  let coordinateError = null;

  const fieldError = (node, input, error) => {
    node.hidden = !error;
    if (error) setText(node, [error.title, error.body].filter(Boolean).join(" "));
    input.setAttribute("aria-invalid", error ? "true" : "false");
  };

  function loadState(state) {
    const s = state.settings;
    const server = state.server;
    const ready = Boolean((s.city || "").trim() && (s.country || "").trim())
      || Boolean((s.latitude || "").trim() && (s.longitude || "").trim());
    const badCoords = (server?.errors ?? [])
      .some((error) => error.field === "latitude" || error.field === "longitude");
    if (state.view.loading) return REASON_LOADING;
    if (!ready) return REASON_INCOMPLETE;
    if (badCoords) return REASON_COORDS;
    if (server && !server.needs_fetch) return REASON_FRESH;
    return "";
  }

  function render(state) {
    const s = state.settings;
    const view = state.view;
    const server = state.server;

    setValue(cityInput, s.city);
    setValue(countryInput, s.country);
    setValue(latInput, s.latitude);
    setValue(lonInput, s.longitude);

    // Each control clamped to its own range: past 30 km the slider sits pinned
    // at its maximum while the number input and the readout carry the real
    // value. The readout is what makes the pinned slider legible rather than
    // wrong -- it is never the slider that says what the area is.
    const metres = clampDistance(s.distance);
    setValue(rangeInput, clampSlider(metres));
    setValue(numberInput, metres);
    setText(distanceValue, `${thousands(metres)} m`);
    setText(caption, server?.distance_caption ?? "");

    // §2.1: the server decides when this is warranted, like every other notice.
    const huge = (server?.notices ?? []).find((notice) => notice.kind === "huge_area");
    hugeAdvisory.hidden = !huge;
    if (huge) {
      setText(hugeTitle, huge.title);
      setText(hugeBody, huge.body);
    }

    network.render(s.network_type);

    // The settings echo is the authority, with the load job's own verdict as a
    // fallback: /api/load can fail on a coordinate the panel has not re-posted.
    const errors = server?.errors ?? [];
    const errorFor = (field) => errors.find((e) => e.field === field)
      ?? (coordinateError?.field === field ? coordinateError : undefined);
    fieldError(latError, latInput, errorFor("latitude"));
    fieldError(lonError, lonInput, errorFor("longitude"));

    // §2.1: with both coordinates set the city lookup is skipped entirely, so
    // the two fields are demoted to what they still do -- print a label.
    const byCoords = Boolean((s.latitude || "").trim() && (s.longitude || "").trim());
    labelOnly.hidden = !byCoords;
    [cityInput, countryInput].forEach((node) => {
      node.dataset.demoted = String(byCoords);
      if (byCoords) node.setAttribute("aria-describedby", "label-only-note");
      else node.removeAttribute("aria-describedby");
    });

    // §2.1: the nudge is dismissible and stays dismissed for the session.
    const large = (server?.notices ?? []).find((notice) => notice.kind === "large_area");
    nudge.hidden = !large || view.dismissedLargeArea;
    if (large && !view.dismissedLargeArea) {
      setText(nudgeTitle, large.title);
      setText(nudgeBody, large.body);
    }

    // §3.6, two of the three coordinated staleness signals; the third is the
    // banner on the stage. All of them read the server's needs_fetch verdict.
    const dirty = Boolean(server?.loaded) && Boolean(server?.needs_fetch);
    dot.hidden = !dirty;
    card.dataset.dirty = String(dirty);

    const reason = loadState(state);
    setText(loadButton, view.loading ? "Loading…"
      : (server?.loaded ? "Update map" : "Load city"));
    loadButton.disabled = Boolean(reason);
    loadButton.title = reason;
    setText(loadReason, reason);
    loadReason.hidden = !reason;

    // §4.7: one OSM job may be in flight, so the whole card goes quiet for the
    // duration. Everything outside it stays live -- that is the point of it.
    [cityInput, countryInput, rangeInput, numberInput, latInput, lonInput,
     ...network.buttons, ...nudgeButtons, ...chipButtons].forEach((node) => {
      node.disabled = view.loading;
    });

    // §4.2's message is about the attempt that just failed; a new one clears it.
    if (view.loading) {
      geocodeError.hidden = true;
      coordinateError = null;
    }
  }

  /* ----------------------------------------------------------- the events */

  const openCoords = el("button", {
    type: "button", id: "open-coords", textContent: "Set coordinates manually",
    onclick: () => {
      coords.open = true;
      latInput.focus();
    },
  });

  document.addEventListener("studio:error", (event) => {
    const payload = event.detail ?? {};
    // §4.2: geocoding failed on what was typed, so it is answered where it was
    // typed -- never as a toast, and never on the stage.
    if (payload.field === "country") {
      geocodeError.replaceChildren(message(payload.title, payload.body), openCoords);
      geocodeError.hidden = false;
      return;
    }
    // §4.7, the same rule for the other two fields that can be wrong. The stage
    // deliberately shows nothing for these, so without this the job would end in
    // silence.
    if (payload.field === "latitude" || payload.field === "longitude") {
      coordinateError = payload;
      render(store.get());
    }
  });

  // A load that worked answers the failed one. An export finishing says nothing
  // about whether the city was ever found.
  document.addEventListener("studio:done", (event) => {
    if (event.detail?.kind !== "export") geocodeError.hidden = true;
  });

  store.subscribe(render);
  render(store.get());
}
