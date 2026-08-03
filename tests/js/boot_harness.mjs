// Runs the real ui/static/js under a stubbed DOM, because `node --check` only
// parses: it cannot see a call to a function that no longer exists, a module
// that mounts before the element it queries exists, or a listener that throws
// on the first event the server sends. This boots the app against index.html's
// own element tree, drives one whole load, and fails on any unhandled rejection.
//
// No npm, no build step. Run it directly:  node tests/js/boot_harness.mjs

import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const STATIC = path.join(REPO, "ui", "static");

const failures = [];
const fail = (message) => failures.push(message);
const check = (ok, message) => { if (!ok) fail(message); };
process.on("unhandledRejection", (e) => fail(`unhandledRejection: ${e?.stack ?? e}`));
process.on("uncaughtException", (e) => fail(`uncaughtException: ${e?.stack ?? e}`));

/* ------------------------------------------------------------ the DOM stub */

const VOID_TAGS = new Set(["meta", "link", "img", "input", "br", "hr", "source"]);
// Attributes the browser exposes as properties and this app writes as such.
const REFLECTED = new Set(["id", "type", "value", "placeholder", "title", "alt", "src"]);

class Text {
  constructor(data) { this.data = String(data); }
  get textContent() { return this.data; }
}

class Element {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.parentNode = null;
    this.attributes = new Map();
    // A browser keeps dataset and the data-* attributes in step in both
    // directions, so `node.dataset.preset = "a3"` is matched by
    // `[data-preset="a3"]`. Without the write-through, a selector over
    // something this app set through dataset finds nothing -- and finds it
    // quietly, which is the failure mode a test double must not have.
    this.dataset = new Proxy({}, {
      set: (target, key, value) => {
        target[key] = String(value);
        const name = `data-${String(key).replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}`;
        this.attributes.set(name, String(value));
        return true;
      },
    });
    this.style = {};
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.id = "";
    this._listeners = new Map();
    const self = this;
    this.classList = {
      add(...names) { names.forEach((n) => self._classes().add(n)); self._writeClasses(); },
      remove(...names) { names.forEach((n) => self._classes().delete(n)); self._writeClasses(); },
      contains(name) { return self._classes().has(name); },
    };
  }

  // The one rule this whole harness exists to keep honest (§ client carry 1):
  // nothing in this app may build markup from a string.
  set innerHTML(_value) { throw new Error(`innerHTML assigned on <${this.tagName}>`); }
  get innerHTML() { throw new Error(`innerHTML read on <${this.tagName}>`); }

  _classes() {
    return new Set((this.attributes.get("class") ?? "").split(/\s+/).filter(Boolean));
  }

  _writeClasses() { /* _classes() rebuilds from the attribute; nothing to cache */ }

  get className() { return this.attributes.get("class") ?? ""; }
  set className(value) { this.attributes.set("class", String(value)); }

  setAttribute(name, value) {
    this.attributes.set(name, String(value));
    if (name.startsWith("data-")) {
      this.dataset[name.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = String(value);
    }
    if (REFLECTED.has(name)) this[name] = String(value);
    if (name === "hidden") this.hidden = true;
  }

  getAttribute(name) {
    return this.attributes.has(name) ? this.attributes.get(name) : null;
  }

  removeAttribute(name) { this.attributes.delete(name); }
  hasAttribute(name) { return this.attributes.has(name); }

  toggleAttribute(name, force) {
    const on = force === undefined ? !this.attributes.has(name) : Boolean(force);
    if (on) this.setAttribute(name, "");
    else this.attributes.delete(name);
    if (name === "disabled") this.disabled = on;
    return on;
  }

  append(...items) {
    for (const item of items) {
      if (item === null || item === undefined) continue;
      const node = item instanceof Element || item instanceof Text ? item : new Text(item);
      if (node instanceof Element) node.parentNode = this;
      this.children.push(node);
    }
  }

  appendChild(node) { this.append(node); return node; }

  replaceChildren(...items) {
    this.children.forEach((child) => { if (child instanceof Element) child.parentNode = null; });
    this.children = [];
    this.append(...items);
  }

  remove() {
    if (!this.parentNode) return;
    this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
    this.parentNode = null;
  }

  get textContent() { return this.children.map((c) => c.textContent).join(""); }
  set textContent(value) { this.replaceChildren(new Text(value)); }

  get descendants() {
    const out = [];
    for (const child of this.children) {
      if (!(child instanceof Element)) continue;
      out.push(child, ...child.descendants);
    }
    return out;
  }

  matches(selector) {
    return selector.split(/(?=[.#[])|(?<=\])/).filter(Boolean).every((part) => {
      if (part.startsWith("#")) return this.id === part.slice(1);
      if (part.startsWith(".")) return this.classList.contains(part.slice(1));
      if (part.startsWith("[")) {
        // Groups: 1 name, 2 the whole `=value`, 3 the quote character if any,
        // 4 the value. Reading group 3 as the value made every `[a=b]` selector
        // match nothing, silently, which is the worst way for a test double to
        // be wrong.
        const [, name, , , value] = /\[([^=\]]+)(=("?)([^\]"]*)\3)?\]/.exec(part) ?? [];
        if (value === undefined) return this.attributes.has(name);
        return this.getAttribute(name) === value;
      }
      return this.tagName === part.toUpperCase();
    });
  }

  querySelectorAll(selector) {
    return selector.split(",").map((s) => s.trim()).flatMap((one) => {
      const parts = one.split(/\s+/);
      const last = parts[parts.length - 1];
      return this.descendants.filter((node) => {
        if (!node.matches(last)) return false;
        let ancestor = node.parentNode;
        for (let i = parts.length - 2; i >= 0; i -= 1) {
          while (ancestor && !ancestor.matches(parts[i])) ancestor = ancestor.parentNode;
          if (!ancestor) return false;
        }
        return true;
      });
    });
  }

  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }

  addEventListener(type, fn) {
    if (!this._listeners.has(type)) this._listeners.set(type, []);
    this._listeners.get(type).push(fn);
  }

  dispatchEvent(event) {
    event.target = event.target ?? this;
    let node = this;
    while (node) {
      event.currentTarget = node;
      (node._listeners?.get(event.type) ?? []).forEach((fn) => fn.call(node, event));
      if (event.cancelBubble) break;
      node = node.parentNode ?? (node === documentElement ? document : null);
    }
    return !event.defaultPrevented;
  }

  focus() { document.activeElement = this; }
  blur() { if (document.activeElement === this) document.activeElement = null; }
  // A disabled control fires nothing in a browser, so neither does this one:
  // a scenario that "passes" by clicking a button the user cannot press is
  // testing a page that does not exist.
  click() { if (!this.disabled) fire(this, "click"); }
  // Enough of a box for the drag maths in later tasks; nothing here reads it yet.
  getBoundingClientRect() { return { top: 0, left: 0, width: 100, height: 100 }; }
}

class StubEvent {
  constructor(type, options = {}) {
    this.type = type;
    this.detail = options.detail;
    this.key = options.key;
    this.metaKey = Boolean(options.metaKey);
    this.ctrlKey = Boolean(options.ctrlKey);
    this.cancelBubble = false;
    this.defaultPrevented = false;
  }

  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this.cancelBubble = true; }
}

function fire(node, type, options) {
  return node.dispatchEvent(new StubEvent(type, options));
}

// index.html is the contract: every id app.js and the panels look up has to be
// in it. Parsing it (rather than inventing elements on demand) is what makes a
// missing element a failure here instead of in a browser.
function parseHTML(html) {
  const root = new Element("html");
  const stack = [root];
  const pattern = /<!--[\s\S]*?-->|<\/([a-zA-Z0-9-]+)\s*>|<([a-zA-Z0-9-]+)((?:"[^"]*"|'[^']*'|[^>])*?)(\/?)>/g;
  let match;
  while ((match = pattern.exec(html)) !== null) {
    const [, closing, opening, attrs = "", selfClosed] = match;
    if (closing) {
      if (stack.length > 1 && stack[stack.length - 1].tagName === closing.toUpperCase()) stack.pop();
      continue;
    }
    if (!opening) continue;
    const node = new Element(opening);
    const attrPattern = /([a-zA-Z0-9-]+)(?:=("([^"]*)"|'([^']*)'))?/g;
    let attr;
    while ((attr = attrPattern.exec(attrs)) !== null) {
      node.setAttribute(attr[1], attr[3] ?? attr[4] ?? "");
    }
    stack[stack.length - 1].append(node);
    if (!selfClosed && !VOID_TAGS.has(opening.toLowerCase())) stack.push(node);
  }
  return root;
}

const documentElement = parseHTML(await readFile(path.join(STATIC, "index.html"), "utf8"));

const document = {
  documentElement,
  activeElement: null,
  _listeners: new Map(),
  getElementById(id) {
    return documentElement.querySelector(`#${id}`);
  },
  createElement: (tag) => new Element(tag),
  // The paint chips are SVG, and an SVG element is an Element with a namespace
  // this stub has no use for: what matters here is that the chip is built node
  // by node rather than out of a string.
  createElementNS: (_ns, tag) => new Element(tag),
  createTextNode: (data) => new Text(data),
  querySelector: (selector) => documentElement.querySelector(selector),
  querySelectorAll: (selector) => documentElement.querySelectorAll(selector),
  addEventListener: Element.prototype.addEventListener,
  dispatchEvent: Element.prototype.dispatchEvent,
};
documentElement.parentNode = null;

globalThis.document = document;
globalThis.Event = StubEvent;
globalThis.CustomEvent = StubEvent;
globalThis.window = {
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  addEventListener() {},
};
globalThis.matchMedia = globalThis.window.matchMedia;
globalThis.localStorage = {
  map: new Map(),
  getItem(key) { return this.map.has(key) ? this.map.get(key) : null; },
  setItem(key, value) { this.map.set(key, String(value)); },
  removeItem(key) { this.map.delete(key); },
};

let sse = null;
globalThis.EventSource = class {
  constructor(url) {
    this.url = url;
    this.handlers = new Map();
    sse = this;
  }

  addEventListener(name, fn) {
    if (!this.handlers.has(name)) this.handlers.set(name, []);
    this.handlers.get(name).push(fn);
  }

  emit(name, payload) {
    (this.handlers.get(name) ?? []).forEach((fn) => fn({ data: JSON.stringify(payload) }));
  }
};
globalThis.URL.createObjectURL = () => `blob:stub-${Math.random().toString(36).slice(2)}`;
globalThis.URL.revokeObjectURL = () => {};

/* ------------------------------------------------------------- the server */

// Eleven colour keys, because paintChip reads seven of them and a chip built
// from an empty object would prove nothing about the one it draws in a browser.
const COLORS = {
  bg: "#F5EDE4", text: "#8B4513", gradient_color: "#F5EDE4", water: "#A8C5D6",
  parks: "#C9D9C0", road_motorway: "#C1440E", road_primary: "#D2691E",
  road_secondary: "#CD853F", road_tertiary: "#DEB887", road_residential: "#E8C9A0",
  road_default: "#E8C9A0",
};

const BOOTSTRAP = {
  themes: [
    { key: "terracotta", name: "Terracotta",
      description: "Mediterranean warmth - burnt orange and clay tones on cream",
      colors: COLORS, check_color: "#000000" },
    { key: "noir", name: "Noir",
      description: "Pure black background with white/gray roads",
      colors: { ...COLORS, bg: "#000000" }, check_color: "#FFFFFF" },
    { key: "blueprint", name: "Blueprint", description: "White lines on drafting blue",
      colors: { ...COLORS, bg: "#0B3D6B" }, check_color: "#FFFFFF" },
  ],
  theme_errors: [{ file: "mytheme.json", message: "missing key 'water'" }],
  presets: [
    { key: "a4", label: "A4", band: "print", width_px: 2480, height_px: 3508 },
    { key: "a3", label: "A3", band: "print", width_px: 3508, height_px: 4961 },
    { key: "a2", label: "A2", band: "print", width_px: 4961, height_px: 7016 },
    { key: "18x24", label: "18×24", band: "print", width_px: 5400, height_px: 7200 },
    { key: "24x36", label: "24×36", band: "print", width_px: 7200, height_px: 10800 },
    { key: "mobile", label: "Mobile", band: "screen", width_px: 1080, height_px: 1920 },
    { key: "hd", label: "HD", band: "screen", width_px: 1920, height_px: 1080 },
    { key: "4k", label: "4K", band: "screen", width_px: 3840, height_px: 2160 },
    { key: "4k-portrait", label: "4K portrait", band: "screen",
      width_px: 2160, height_px: 3840 },
    { key: "square", label: "Square", band: "screen", width_px: 2048, height_px: 2048 },
    { key: "instagram-post", label: "IG post", band: "social",
      width_px: 1080, height_px: 1350 },
    { key: "instagram-story", label: "IG story", band: "social",
      width_px: 1080, height_px: 1920 },
  ],
  fonts: ["Roboto (bundled)", "Inter", "Noto Sans JP", "Noto Sans KR"],
  // §4.6: already on this machine's disk, so choosing it shows nothing at all.
  cached_fonts: ["Noto Sans KR"],
  logo_positions: ["above-title"],
  suggestions: [{ city: "Venice", country: "Italy", distance: 4000 },
                { city: "Paris", country: "France", distance: 10000 }],
  recents: [{ city: "Lisbon", country: "Portugal" }],
  cache_bytes: 0,
  posters_dir: "/tmp/posters",
  defaults: { city: "", country: "", theme: "terracotta", preset: "a3" },
};

// What the server would echo. The scenario edits `server` between requests, the
// way a real POST /api/settings changes its answer as the session changes.
const server = {
  settings: { ...BOOTSTRAP.defaults, distance: 18000, network_type: "all", format: "png",
              latitude: null, longitude: null },
  width_px: 3508, height_px: 4961, dpi: 300, exact_pixels: true, aspect: 0.707,
  errors: [], notices: [], layout: null, dpi_enabled: true, above_title_enabled: true,
  font_error: null,
  distance_caption: "Whole metro area — Tokyo, Mumbai", fetch_radius: 8000,
  needs_fetch: true, loading: false, loaded: null, stale: null,
};

// A stand-in for ui.settings.resolve_settings, small enough to read and honest
// about the one thing the size panel is not allowed to work out for itself:
// what will actually be exported. Precedence is the real one, pixels > preset >
// inches, and only the inches path is inexact.
function resolveSize() {
  const s = server.settings;
  const dpi = Number(s.dpi) || 300;
  let width;
  let height;
  if (s.pixels_w || s.pixels_h) {
    [width, height] = [s.pixels_w || 1, s.pixels_h || 1];
    server.exact_pixels = true;
  } else if (s.preset) {
    const preset = BOOTSTRAP.presets.find((entry) => entry.key === s.preset);
    [width, height] = [preset.width_px, preset.height_px];
    server.exact_pixels = true;
  } else {
    [width, height] = [Math.round((s.width_in ?? 12) * dpi),
                       Math.round((s.height_in ?? 16) * dpi)];
    server.exact_pixels = false;
  }
  if ((s.orientation === "portrait" && width > height)
      || (s.orientation === "landscape" && height > width)) {
    [width, height] = [height, width];
  }
  server.width_px = width;
  server.height_px = height;
  server.dpi = dpi;
}

const calls = [];
globalThis.fetch = async (url, options) => {
  calls.push(`${options?.method ?? "GET"} ${url}`);
  if (url === "/api/bootstrap") return { ok: true, status: 200, json: async () => BOOTSTRAP };
  if (url === "/api/settings") {
    // The echo is the server's, not the client's draft -- but it agrees with the
    // draft here, because the real one normalises rather than invents.
    Object.assign(server.settings, JSON.parse(options.body));
    resolveSize();
    return { ok: true, status: 200, json: async () => structuredClone(server) };
  }
  if (url === "/api/preview") {
    return { ok: true, status: 200, blob: async () => ({}) };
  }
  return { ok: true, status: 202, json: async () => ({ kind: "started" }) };
};

/* ---------------------------------------------------------------- the run */

const work = await mkdtemp(path.join(tmpdir(), "maptoposter-boot-"));
// Node decides a .js file is CommonJS without a package.json saying otherwise,
// and `import` inside one is a syntax error. The app ships no package.json --
// it is served to a browser, which needs none -- so the harness supplies it.
await cp(path.join(STATIC, "js"), work, { recursive: true });
await writeFile(path.join(work, "package.json"), '{"type":"module"}\n');

const settle = (ms = 60) => new Promise((resolve) => setTimeout(resolve, ms));

try {
  await import(pathToFileURL(path.join(work, "app.js")).href);
  await settle(250);                       // let boot()'s awaits and the first preview land

  const id = (name) => document.getElementById(name);
  const textOf = (name) => id(name)?.textContent ?? null;

  check(calls.includes("GET /api/bootstrap"), "boot never asked for /api/bootstrap");
  check(calls.includes("POST /api/settings"), "boot never posted /api/settings");
  check(textOf("context-line") === "No city yet · Terracotta · A3",
        `context line: ${JSON.stringify(textOf("context-line"))}`);
  check(sse !== null, "boot never opened the event stream");

  /* --- the Map data card ------------------------------------------------- */

  const city = id("city");
  const country = id("country");
  const load = id("load-button");
  check(Boolean(city && country && load), "the Map data card did not mount");
  check(load.disabled === true, "Load city is enabled with no city typed");
  check(load.textContent === "Load city", `load label: ${load.textContent}`);
  check(textOf("distance-caption") === "Whole metro area — Tokyo, Mumbai",
        `distance caption: ${textOf("distance-caption")}`);
  check(id("distance-value").textContent === "18,000 m",
        `area value: ${id("distance-value").textContent}`);

  /* --- §3.1 chips ---------------------------------------------------------- */

  const chips = document.querySelectorAll(".chip").map((node) => node.textContent);
  check(chips[0] === "Venice · 4 km", `first chip: ${JSON.stringify(chips[0])}`);
  check(chips.includes("Lisbon"), `recents chip missing: ${JSON.stringify(chips)}`);
  const empty = document.querySelector(".stage-empty");
  check(empty !== null && empty.hidden === false, "the empty state never showed");

  document.querySelectorAll(".chip").find((node) => node.textContent === "Venice · 4 km")
    .click();
  await settle();
  check(city.value === "Venice" && country.value === "Italy",
        `chip did not fill the fields: ${city.value} / ${country.value}`);
  check(id("distance-value").textContent === "4,000 m",
        `chip did not carry its distance: ${id("distance-value").textContent}`);
  check(document.activeElement === load, "focus never moved to Load city");
  check(!calls.includes("POST /api/load"), "a chip started a load by itself");

  city.value = "Venice";
  fire(city, "input");
  country.value = "Italy";
  fire(country, "input");
  await settle();
  check(load.disabled === false, "Load city stayed disabled with a city and country");
  check(textOf("context-line") === "Venice, Italy · Terracotta · A3",
        `context line after typing: ${JSON.stringify(textOf("context-line"))}`);

  // The number input is the control of record for anyone who knows the value.
  const number = id("distance-number");
  number.value = "2000";
  fire(number, "change");
  await settle();
  check(id("distance").value === 2000 || id("distance").value === "2000",
        `slider did not follow the number input: ${id("distance").value}`);
  check(id("distance-value").textContent === "2,000 m",
        `area value after typing: ${id("distance-value").textContent}`);
  check(server.settings.distance === 2000, "the server was never told the new distance");

  /* --- a load, with the layers finishing out of order --------------------- */

  const progress = id("stage-progress");
  load.click();
  await settle(30);
  check(progress.hidden === true, "the progress list flashed before 400 ms");

  sse.emit("geocode_start", {});
  sse.emit("geocode_done", { cached: true, lat: 45.4372, lon: 12.3346 });
  sse.emit("fetch_start", {});
  await settle(450);
  check(progress.hidden === false, "the progress list never appeared");

  const readRows = () =>
    progress.querySelectorAll(".stage-list li").map((li) => li.textContent.trim());
  const rows = readRows();
  check(rows.length === 4, `stage rows: ${JSON.stringify(rows)}`);
  check(rows[0].includes("Used saved coordinates"), `geocode row: ${rows[0]}`);
  // Two workers, three queries: streets and water hold the slots and parks is
  // honestly waiting for one.
  check(!rows[1].includes("waiting") && !rows[2].includes("waiting"),
        `streets and water should be running: ${JSON.stringify(rows)}`);
  check(rows[3] === "· Parks — waiting", `parks row: ${JSON.stringify(rows[3])}`);
  check(progress.textContent.includes("Loading Venice, Italy"),
        `headline: ${progress.textContent.slice(0, 60)}`);
  check(id("city").disabled === true, "the Map data inputs stayed live during a load");

  sse.emit("fetch_layer_done", { layer: "water", cached: false, ok: true, error: null });
  const running = readRows();
  check(running[2] === "✓ Water", `water row: ${JSON.stringify(running[2])}`);
  check(!running[3].includes("waiting"), `parks should have taken the free slot: ${running[3]}`);

  sse.emit("fetch_layer_done", { layer: "parks", cached: true, ok: true, error: null });
  sse.emit("fetch_layer_done", { layer: "streets", cached: false, ok: false, error: "generic" });
  await settle();
  const settled = readRows();
  check(settled[3] === "✓ Parks — from cache", `cached parks row: ${JSON.stringify(settled[3])}`);
  check(settled[1] === "✗ Streets — didn't load", `failed row: ${JSON.stringify(settled[1])}`);
  check(progress.querySelector(".bar").getAttribute("aria-valuenow") === "4",
        `bar: ${progress.querySelector(".bar").getAttribute("aria-valuenow")}`);

  sse.emit("done", { kind: "load", run_id: 1, label: "Venice, Italy", edge_count: 84213,
                     partial: ["water", "parks"],
                     title: "Loaded — but water and parks didn't come back.",
                     body: "The map is drawn without them." });
  await settle();
  check(progress.textContent.includes("Drawing 84,213 roads"),
        "the drawing stage never appeared");
  sse.emit("save_start", { fmt: "png", preview: true });
  await settle(400);
  check(progress.hidden === true, "the progress list never left after the render");
  check(id("partial-notice").hidden === false, "the partial-data notice never appeared");
  check(id("partial-notice").textContent.includes("water and parks didn't come back"),
        `partial notice: ${id("partial-notice").textContent}`);
  check(id("city").disabled === false, "the Map data inputs stayed disabled after the load");

  /* --- staleness: three signals at once ---------------------------------- */

  server.loaded = { label: "Venice, Italy", edge_count: 84213, partial_layers: [],
                    distance: 2000 };
  server.needs_fetch = false;
  server.stale = null;
  number.value = "4000";
  fire(number, "change");
  await settle();
  check(id("stale-banner").hidden === true, "a fresh map raised the stale banner");
  check(load.textContent === "Update map", `fresh-map label: ${load.textContent}`);
  check(empty.hidden === true, "the empty state survived a loaded map");

  server.needs_fetch = true;
  server.stale = { title: "", body: "Showing Venice at 2 km. Your changes need a new download." };
  number.value = "6000";
  fire(number, "change");
  await settle();
  check(id("stale-banner").hidden === false, "the stale banner never appeared");
  check(id("stale-banner").textContent.includes("Showing Venice at 2 km"),
        `banner: ${id("stale-banner").textContent}`);
  check(id("mapdata-dot").hidden === false, "the dirty dot never appeared");
  check(id("mapdata-card").dataset.dirty === "true", "the card never took its accent border");
  check(load.textContent === "Update map", `dirty label: ${load.textContent}`);

  /* --- a load that settles inside 400 ms shows nothing at all ------------- */

  check(load.disabled === false, "Update map is disabled with a dirty map loaded");
  load.click();
  await settle(30);
  sse.emit("geocode_start", {});
  sse.emit("geocode_done", { cached: true, lat: 45.4372, lon: 12.3346 });
  sse.emit("done", { kind: "load", run_id: 2, label: "Venice, Italy", edge_count: 90,
                     partial: [] });
  await settle(500);
  check(progress.hidden === true, "an everything-cached load still flashed the list");
  check(id("partial-notice").hidden === true, "a clean load left a partial-data notice");

  /* --- §3.2 escape hatch: the switch waits for the Overpass slot ---------- */

  const loadCount = () => calls.filter((call) => call === "POST /api/load").length;
  const previewCount = () => calls.filter((call) => call === "POST /api/preview").length;
  const beforeSwitch = loadCount();
  load.click();
  await settle(450);
  check(progress.hidden === false, "the third load never showed its list");
  // Hidden until 45 s in a browser; clicking it here tests the wiring, which is
  // the part that was doing nothing.
  id("switch-drive").click();
  await settle();
  check(server.settings.network_type === "drive",
        "the escape hatch never switched the roads");
  check(id("switch-note").hidden === false,
        "the escape hatch said nothing about waiting for the slot");
  check(loadCount() === beforeSwitch + 1,
        "the escape hatch started a second job while the first held the slot");
  sse.emit("done", { kind: "load", run_id: 3, label: "Venice, Italy", edge_count: 90,
                     partial: [] });
  await settle();
  check(loadCount() === beforeSwitch + 2, "the switch never started when the slot freed");

  /* --- Cancel: the download finishes, the poster does not change ---------- */

  await settle(450);
  check(progress.hidden === false, "the switched load never showed its list");
  id("cancel-load").click();
  await settle();
  check(progress.hidden === true, "Cancel left the progress list up");
  check(id("partial-notice").textContent.includes("Stopped waiting."),
        `cancel toast: ${id("partial-notice").textContent}`);
  check(id("city").disabled === true,
        "Cancel re-enabled the card while the job still held the slot");
  const previews = previewCount();
  sse.emit("done", { kind: "load", run_id: 4, label: "Venice, Italy", edge_count: 90,
                     partial: [] });
  await settle(300);
  check(previewCount() === previews, "a cancelled load swapped the poster anyway");
  check(id("partial-notice").textContent.includes("Stopped waiting."),
        "the cancel toast was replaced by the job it warned about");
  check(id("city").disabled === false, "the card stayed disabled after the job ended");

  /* --- errors ------------------------------------------------------------ */

  sse.emit("error", { kind: "geocode", field: "country", run_id: 2,
                      title: 'Couldn\'t find "Venice, Italy".',
                      body: "Check the spelling, or try the country's usual English name." });
  await settle();
  check(id("geocode-error").hidden === false, "the geocode error never appeared");
  check(id("stage-message").hidden === true, "a geocode failure took over the stage");
  id("geocode-error").querySelector("button").click();
  check(id("disclosure-coords").open === true, "the coordinate disclosure never opened");
  check(document.activeElement === id("latitude"), "focus never moved to Latitude");

  sse.emit("error", { kind: "throttled", run_id: 3,
                      title: "OpenStreetMap is throttling this connection.",
                      body: "Wait a minute and try again.", detail: "HTTP 429" });
  await settle();
  check(id("stage-message").hidden === false, "the fetch error never reached the stage");
  check(id("stage-message").textContent.includes("throttling"),
        `stage message: ${id("stage-message").textContent}`);
  check(id("stage-message").textContent.includes("HTTP 429"), "the details were dropped");

  /* --- §2.1 label-only demotion ------------------------------------------ */

  const typeCoords = async (lat, lon) => {
    id("latitude").value = lat;
    fire(id("latitude"), "input");
    id("longitude").value = lon;
    fire(id("longitude"), "input");
    await settle();
  };
  await typeCoords("45.4372", "12.3346");
  check(id("city").dataset.demoted === "true", "the city field was never demoted");
  check(id("label-only-note").hidden === false, "the label-only note never appeared");
  check(id("city").getAttribute("aria-describedby") === "label-only-note",
        "the demotion was visual only");

  /* --- validation errors land on their own field ------------------------- */

  server.errors = [{ field: "latitude", kind: "validation", title: "That isn't a latitude.",
                     body: "Use 38.7077 or 38°42'27\"N." }];
  id("latitude").value = "north-ish";
  fire(id("latitude"), "input");
  await settle();
  check(id("latitude-error").hidden === false, "the latitude error never rendered");
  check(id("latitude-error").textContent.includes("That isn't a latitude"),
        `latitude error: ${id("latitude-error").textContent}`);
  check(id("latitude").getAttribute("aria-invalid") === "true",
        "the field was never marked invalid");
  check(load.disabled === true, "Load stayed pressable with an unreadable coordinate");

  // The same failure arriving from the load job rather than a settings echo.
  server.errors = [];
  sse.emit("error", { kind: "coordinates", field: "longitude", run_id: 5,
                      title: "That isn't a longitude.",
                      body: "Use -9.1366 or 9°08'12\"W." });
  await settle();
  check(id("longitude-error").hidden === false,
        "a coordinates failure from the load job showed nowhere");
  check(id("stage-message").textContent.includes("longitude") === false,
        "a field failure took over the stage");

  await typeCoords("", "");
  check(id("city").dataset.demoted === "false", "the demotion never lifted");
  check(id("longitude-error").hidden === true, "the coordinate error outlived its text");

  /* --- the shared segmented control -------------------------------------- */

  const roads = document.querySelectorAll("#network-type [role=radio]");
  check(roads.length === 4, `roads options: ${roads.length}`);
  // The §3.2 escape hatch switched to driving roads earlier in this run.
  check(roads[1].getAttribute("aria-checked") === "true", "the roads control lost its state");
  check(roads[1].getAttribute("tabindex") === "0", "the roads group has no tab stop");
  fire(roads[1], "keydown", { key: "ArrowRight" });
  await settle();
  check(server.settings.network_type === "bike", "arrowing the roads control changed nothing");
  check(document.activeElement === roads[2], "the roads selection left focus behind");
  roads[0].click();
  await settle();
  check(server.settings.network_type === "all", "clicking a roads option changed nothing");

  /* --- §2.2 size ---------------------------------------------------------- */

  const settingsCount = () => calls.filter((call) => call === "POST /api/settings").length;
  const preset = (key) => document.querySelector(`[data-preset="${key}"]`);

  check(document.querySelectorAll(".size-card").length === 13,
        `size cards: ${document.querySelectorAll(".size-card").length}`);
  check(preset("a3").getAttribute("aria-pressed") === "true",
        "the default size card was never lit");
  check(preset("a3").getAttribute("aria-label")
        === "A3, 3,508 by 4,961 pixels, portrait.",
        `size card name: ${preset("a3").getAttribute("aria-label")}`);
  check(textOf("resolved-dims") === "3,508 × 4,961 px · 300 DPI",
        `resolved dims: ${textOf("resolved-dims")}`);
  check(id("approx-note").hidden === true, "a pixel-exact preset claimed to be approximate");

  preset("hd").click();
  await settle();
  check(server.settings.preset === "hd", "a size card never reached the server");
  check(textOf("resolved-dims") === "1,920 × 1,080 px · 300 DPI",
        `resolved dims after hd: ${textOf("resolved-dims")}`);
  check(preset("a3").getAttribute("aria-pressed") === "false", "two size cards stayed lit");

  // §2.2: the swap only means something for a non-square poster, and says so.
  preset("square").click();
  await settle();
  check(id("orientation-swap").disabled === true, "the swap stayed live on a square poster");
  check(id("swap-reason").hidden === false, "the disabled swap carried no reason");
  preset("hd").click();
  await settle();
  check(id("orientation-swap").disabled === false, "the swap never came back");
  id("orientation-swap").click();
  await settle();
  check(textOf("resolved-dims") === "1,080 × 1,920 px · 300 DPI",
        `resolved dims after the swap: ${textOf("resolved-dims")}`);

  // Custom… opens on the size that is already on screen.
  id("custom-card").click();
  await settle();
  check(id("custom-size").hidden === false, "Custom… never opened its panel");
  check(id("px-w").value === "1080" && id("px-h").value === "1920",
        `custom opened on ${id("px-w").value}x${id("px-h").value}`);
  check(document.activeElement === id("px-w"), "focus never moved into the custom panel");

  // §4.7: over the pixel cap is an error to see and fix, not a silent clamp.
  server.errors = [{ field: "pixels_w", kind: "validation",
                     title: "Maximum is 12,000 px per side.", body: "" }];
  id("px-w").value = "13000";
  fire(id("px-w"), "input");
  await settle();
  check(id("size-errors").hidden === false, "the pixel cap error never rendered");
  check(id("size-errors").textContent.includes("Maximum is 12,000 px per side."),
        `size errors: ${id("size-errors").textContent}`);
  check(id("px-w").getAttribute("aria-invalid") === "true",
        "the field over the cap was never marked invalid");
  server.errors = [];

  // Inches, where the same mistake hard-caps instead (§4.7).
  document.querySelector('#unit-toggle [data-value="inches"]').click();
  await settle();
  check(id("custom-inches").hidden === false, "the inches row never appeared");
  check(id("size-errors").hidden === true, "the pixel error outlived the pixel fields");
  // Focused, because that is where the cap has to hold: an echo may not write
  // into the field somebody is standing in, so only the control itself can put
  // the corrected number on screen.
  id("in-w").focus();
  id("in-w").value = "25";
  fire(id("in-w"), "change");
  await settle();
  check(id("in-w").value === "20", `inches did not hard-cap: ${id("in-w").value}`);
  check(server.settings.width_in === 20, "the inch cap was visual only");
  check(textOf("resolved-dims").startsWith("≈ "),
        `an inch size never admitted it was approximate: ${textOf("resolved-dims")}`);
  check(id("approx-note").hidden === false, "the approximate note never appeared");

  preset("a3").click();
  await settle();
  check(id("custom-size").hidden === true, "the custom panel outlived the preset");

  /* --- §2.3 theme --------------------------------------------------------- */

  const swatches = document.querySelectorAll(".swatch");
  check(swatches.length === 3, `swatches: ${swatches.length}`);
  check(swatches[0].getAttribute("aria-checked") === "true",
        "the selected theme was never checked");
  check(swatches[0].querySelector("rect").getAttribute("fill") === "#F5EDE4",
        "the paint chip is not drawn from the theme's own colours");
  check(swatches[1].querySelector(".swatch-check").style.color === "#FFFFFF",
        "the check glyph ignored the per-theme contrast colour");
  check(textOf("theme-caption").startsWith("Terracotta"),
        `theme caption: ${textOf("theme-caption")}`);

  // §3.3: hover and focus move the caption and nothing else.
  const beforeHover = settingsCount();
  fire(swatches[1], "pointerenter");
  check(textOf("theme-caption").startsWith("Noir"),
        `the caption never followed the pointer: ${textOf("theme-caption")}`);
  check(settingsCount() === beforeHover, "a hover re-rendered the poster");
  fire(id("theme-grid"), "pointerleave");
  check(textOf("theme-caption").startsWith("Terracotta"),
        "the caption never went back to the selected theme");
  fire(swatches[0], "keydown", { key: "ArrowRight" });
  check(document.activeElement === swatches[1], "the arrow key never moved focus");
  check(swatches[1].getAttribute("tabindex") === "0", "the tab stop never moved with focus");
  check(textOf("theme-caption").startsWith("Noir"), "the caption never followed focus");
  check(settingsCount() === beforeHover, "an arrow key re-rendered the poster");

  swatches[1].click();
  await settle();
  check(server.settings.theme === "noir", "clicking a swatch never reached the server");
  check(swatches[1].getAttribute("aria-checked") === "true",
        "the clicked swatch was never checked");
  check(swatches[0].getAttribute("aria-checked") === "false", "two swatches stayed checked");
  check(textOf("context-line").includes("Noir"),
        `context line after the theme change: ${textOf("context-line")}`);
  check(id("theme-errors").hidden === false, "the broken-theme footnote never appeared");

  // §7: the roving tab stop has to follow a mouse selection too. A browser
  // focuses a button on mousedown, so by the time the click lands, focus is
  // already inside the grid -- a render that only rewrites the stop when focus
  // is outside leaves it on whichever chip the arrows last reached.
  fire(swatches[1], "keydown", { key: "ArrowRight" });
  check(document.activeElement === swatches[2], "the arrow key never moved focus");
  swatches[0].focus();
  swatches[0].click();
  await settle();
  check(server.settings.theme === "terracotta", "the mouse selection never landed");
  check(swatches[0].getAttribute("tabindex") === "0",
        "the tab stop did not follow the mouse selection");
  check(swatches[2].getAttribute("tabindex") === "-1",
        "the tab stop was left behind on the last arrowed-to swatch");
  check(textOf("theme-errors").includes("mytheme.json"),
        `theme footnote: ${textOf("theme-errors")}`);

  /* --- §2.4 text ---------------------------------------------------------- */

  const positions = document.querySelectorAll("#text-position [role=radio]");
  check(positions.length === 3, `title block options: ${positions.length}`);
  check(positions[0].getAttribute("aria-checked") === "true", "Bottom was not the default");
  positions[2].click();
  await settle();
  check(server.settings.text_position === "none", "the title block never changed");
  check(id("wallpaper-hint").hidden === false, "the wallpaper hint never appeared");
  check(id("display-city").disabled === true,
        "the rename fields stayed live in wallpaper mode");
  check(id("rename-reason").hidden === false, "the disabled disclosure carried no reason");
  check(id("disclosure-labels").querySelector("summary").title
        === "No text to rename in wallpaper mode.",
        "the disclosure's reason was not on its summary");
  positions[0].click();
  await settle();
  check(id("display-city").disabled === false, "the rename fields never came back");
  check(id("display-city").placeholder === "Venice",
        `the rename placeholder does not mirror the city: ${id("display-city").placeholder}`);

  id("display-city").value = "リスボン";
  fire(id("display-city"), "input");
  await settle();
  check(server.settings.display_city === "リスボン", "the printed name never reached the server");

  // §4.6: the UI must never end up claiming a font that is not being used.
  const select = id("font-select");
  select.value = "Noto Sans JP";
  fire(select, "change");
  await settle();
  check(server.settings.font_family === "Noto Sans JP", "the font never reached the server");
  check(textOf("font-state") === "Downloading Noto Sans JP…",
        `font state: ${textOf("font-state")}`);
  sse.emit("font_error", { family: "Noto Sans JP", title: "",
                           body: 'Couldn\'t find "Noto Sans JP" on Google Fonts '
                                 + "— using Roboto." });
  await settle();
  check(textOf("font-state").includes("using Roboto"), `font state: ${textOf("font-state")}`);
  check(select.value === "Roboto (bundled)",
        `the select went on claiming ${select.value}`);

  select.value = "Inter";
  fire(select, "change");
  await settle();
  check(textOf("font-state") === "Downloading Inter…",
        `font state after switching: ${textOf("font-state")}`);
  // The render worker resolves the font before it draws anything, so the first
  // stage of a render is the answer to "did it load".
  sse.emit("render_start", { edge_count: 0 });
  await settle();
  check(textOf("font-state") === "",
        `the downloading line never ended: ${textOf("font-state")}`);

  // §4.6: "Cached: instant, no state shown." A family the server listed as
  // already on disk never claims to be downloading.
  select.value = "Noto Sans KR";
  fire(select, "change");
  await settle();
  check(server.settings.font_family === "Noto Sans KR",
        "the cached family never reached the server");
  check(textOf("font-state") === "",
        `a cached family announced itself: ${textOf("font-state")}`);

  // And one that resolved a moment ago is cached now, so going back to it is
  // silent too -- the first selection of Inter above did say "Downloading".
  select.value = "Inter";
  fire(select, "change");
  await settle();
  check(server.settings.font_family === "Inter", "the font never reached the server");
  check(textOf("font-state") === "",
        `a family that already drew announced itself again: ${textOf("font-state")}`);

  console.log("requests:", calls.join(", "));
} catch (error) {
  fail(`threw: ${error?.stack ?? error}`);
} finally {
  await rm(work, { recursive: true, force: true });
}

if (failures.length) {
  console.log(`FAIL (${failures.length})`);
  failures.forEach((message) => console.log(`  - ${message}`));
  process.exit(1);
}
console.log("PASS");
