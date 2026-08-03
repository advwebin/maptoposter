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
    // A checkbox starts unchecked in a browser, and the fade toggle is read
    // back off this property by its own change handler.
    this.checked = false;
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

  // Faithful about null on purpose. A browser stringifies whatever is not a
  // node, so `replaceChildren(a, null, b)` puts the word "null" on screen --
  // and a stub that quietly skipped it hid exactly that from §3.2's cancel
  // toast for a whole task. Code that means to append nothing says so by
  // filtering before it calls (dom.js's el() and every panel do).
  append(...items) {
    for (const item of items) {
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

  // A disabled control cannot take focus in a browser, and neither can this
  // one: an Escape that "lands" on a button the user cannot press is a keyboard
  // trap that a stub without this guard reports as a pass.
  focus() { if (!this.disabled) document.activeElement = this; }
  blur() { if (document.activeElement === this) document.activeElement = null; }
  // A disabled control fires nothing in a browser, so neither does this one:
  // a scenario that "passes" by clicking a button the user cannot press is
  // testing a page that does not exist.
  click() { if (!this.disabled) fire(this, "click"); }
  // A 400x600 poster with its top-left corner at (20, 10) on the page. Every
  // element reports the same box, which is exactly what the real page does for
  // #poster-frame and the image inside it -- the frame shrink-wraps the image --
  // and it is enough for the §3.5 drag maths to be checked against real numbers
  // rather than against zeroes.
  getBoundingClientRect() { return { top: 10, left: 20, width: 400, height: 600,
                                     right: 420, bottom: 610 }; }

  // Pointer capture is a no-op here: the harness delivers every pointer event to
  // the element the scenario names, which is what capture guarantees in a
  // browser. Present at all because the drag calls both, and a missing method is
  // a TypeError in the middle of a pointerdown.
  setPointerCapture() {}
  releasePointerCapture() {}
}

class StubEvent {
  constructor(type, options = {}) {
    this.type = type;
    this.detail = options.detail;
    this.key = options.key;
    this.metaKey = Boolean(options.metaKey);
    this.ctrlKey = Boolean(options.ctrlKey);
    // Pointer and drag events. clientX/clientY are page coordinates, read
    // against getBoundingClientRect above.
    this.pointerId = options.pointerId ?? 1;
    this.clientX = options.clientX ?? 0;
    this.clientY = options.clientY ?? 0;
    this.dataTransfer = options.dataTransfer;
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
  // layout.LOGO_POSITIONS, in its own order: §3.5's drag draws one target per
  // entry, so a short list here would test a picker nobody ships.
  logo_positions: ["top-left", "top-center", "top-right", "bottom-left",
                   "bottom-right", "above-title"],
  suggestions: [{ city: "Venice", country: "Italy", distance: 4000 },
                { city: "Paris", country: "France", distance: 10000 }],
  recents: [{ city: "Lisbon", country: "Portugal" }],
  cache_bytes: 4096,
  posters_dir: "/tmp/posters",
  defaults: { city: "", country: "", theme: "terracotta", preset: "a3" },
};

// What the server would echo. The scenario edits `server` between requests, the
// way a real POST /api/settings changes its answer as the session changes.
const server = {
  settings: { ...BOOTSTRAP.defaults, distance: 18000, network_type: "all", format: "png",
              latitude: null, longitude: null,
              // §2.4's fade, at the defaults that reproduce the legacy poster.
              fade_enabled: true, fade_height: 1.0, fade_opacity: 1.0 },
  width_px: 3508, height_px: 4961, dpi: 300, exact_pixels: true, aspect: 3508 / 4961,
  errors: [], notices: [], dpi_enabled: true,
  // layout.compute_text_layout's title_y at the 12x16 unit scale, and the two
  // §3.5 facts that hang off it.
  layout: { title_y: 0.14, at_top: false }, above_title_enabled: true,
  font_error: null,
  distance_caption: "Whole metro area — Tokyo, Mumbai", fetch_radius: 8000,
  needs_fetch: true, loading: false, loaded: null, stale: null,
  // §2.5: the session owns the upload, so a reloaded page learns about it here.
  logo: null, logo_notices: [],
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
  // The drag's snap radius is measured in poster-width units, so this is not a
  // decoration: it is what makes 15% mean the same thing on A3 and on HD.
  server.aspect = width / height;
}

// resolve_settings' two logo-facing outputs. compute_logo_box anchors
// above-title to the text layout's title_y, which only exists while the title
// block is at the bottom -- §3.5's whole disabled state hangs off this.
function resolveText() {
  const position = server.settings.text_position ?? "bottom";
  server.above_title_enabled = position === "bottom";
  server.layout = position === "none"
    ? null : { title_y: 0.14, at_top: position === "top" };
}

// ui.settings.Resolved.dpi_enabled. A vector format has no DPI to set, and both
// DPI rows (§2.2's custom panel and §2.7's Advanced) go dead on this one flag.
function resolveFormat() {
  server.dpi_enabled = (server.settings.format ?? "png") === "png";
}

// §2.1's two distance notices, and the clamp that owns the value. The slider
// stops at 30 km; the number input goes to 100 km and validation clamps there,
// so the panel is tested against the server's bounds rather than its own. Both
// notices can be up at once and the panel shows them in two different places,
// which is exactly what a single-notice stub would have hidden.
function resolveDistance() {
  const wanted = Math.round(Number(server.settings.distance) || 0);
  const distance = Math.min(100000, Math.max(1000, wanted));
  server.settings.distance = distance;
  server.notices = [];
  if (distance > 30000) {
    server.notices.push({
      kind: "huge_area", title: "Beyond the slider's range.",
      body: "Above 30 km the download is far larger — expect minutes rather than "
            + "seconds, and OpenStreetMap may refuse the request outright.",
    });
  }
  if (distance > 12000 && server.settings.network_type === "all") {
    server.notices.push({
      kind: "large_area", action: "use_driving_roads", title: "Large area.",
      body: "Switching to Driving roads loads several times faster and still reads "
            + "as a city.",
    });
  }
}

// What POST /api/logo answers. The scenario swaps the verdict in to exercise
// §4.5's recoverable branch without inventing a second endpoint.
const LOGO = { filename: "<img src=x onerror=alert(1)>.png", width: 200, height: 100,
               format: "PNG" };
let logoVerdict = null;
let logoNotices = [];

// §3.7's export. The gate is what makes the RENDERING state observable at all:
// a full-resolution export takes a minute in the real app and no time here.
let exportGate = null;
let exportVerdict = null;
let exports = 0;

// The same trick one endpoint earlier: every panel mounts before the first
// settings echo lands, and holding that echo is the only way to look at the UI
// in the state a user sees while the server is still answering.
let settingsGate = null;
// §2.7's Open sends a name or does not, and the server's two branches are the
// whole of what it accepts -- so what the button actually posts is the contract.
const reveals = [];
// §4.5: an export in flight makes Clear cache a 409, and the panel has to say
// so rather than swallowing it.
let cacheVerdict = null;

const calls = [];
globalThis.fetch = async (url, options) => {
  calls.push(`${options?.method ?? "GET"} ${url}`);
  if (url === "/api/bootstrap") return { ok: true, status: 200, json: async () => BOOTSTRAP };
  if (url === "/api/settings") {
    if (settingsGate) await settingsGate;
    // The echo is the server's, not the client's draft -- but it agrees with the
    // draft here, because the real one normalises rather than invents.
    Object.assign(server.settings, JSON.parse(options.body));
    resolveSize();
    resolveText();
    resolveFormat();
    resolveDistance();
    return { ok: true, status: 200, json: async () => structuredClone(server) };
  }
  if (url === "/api/preview") {
    return { ok: true, status: 200, blob: async () => ({}) };
  }
  if (url === "/api/logo") {
    if (options?.method === "DELETE") {
      server.logo = null;
      server.logo_notices = [];
      return { ok: true, status: 200, json: async () => ({ logo: null }) };
    }
    if (logoVerdict) {
      return { ok: false, status: 400, json: async () => logoVerdict };
    }
    // The session is what outlives the tab, so the echo carries it from here on.
    server.logo = { ...LOGO };
    server.logo_notices = logoNotices;
    return { ok: true, status: 200,
             json: async () => ({ logo: { ...LOGO }, notices: logoNotices }) };
  }
  if (url === "/api/export") {
    if (exportGate) await exportGate;
    if (exportVerdict) {
      return { ok: false, status: exportVerdict.status,
               json: async () => exportVerdict.payload };
    }
    exports += 1;
    const filename = `venice_terracotta_2026010${exports}_120000`
      + `.${server.settings.format}`;
    return { ok: true, status: 200,
             json: async () => ({ filename, path: `/tmp/posters/${filename}`,
                                  bytes: 2481011, format: server.settings.format,
                                  export_id: exports }) };
  }
  if (url === "/api/reveal") {
    reveals.push(JSON.parse(options.body));
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  }
  if (url === "/api/cache/clear") {
    // ui.server.cache_clear: refused while an export is running, because
    // forget_loaded blanks the data that export is about to render from.
    if (cacheVerdict) {
      return { ok: false, status: cacheVerdict.status,
               json: async () => cacheVerdict.payload };
    }
    // ui.session.forget_loaded: the download this map came from is what was
    // just deleted, so the session stops claiming the city is loaded.
    server.loaded = null;
    server.needs_fetch = true;
    server.stale = null;
    return { ok: true, status: 200,
             json: async () => ({ removed: 3, freed_bytes: 4096, cache_bytes: 0,
                                  server: structuredClone(server) }) };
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
  const id = (name) => document.getElementById(name);
  const textOf = (name) => id(name)?.textContent ?? null;

  /* --- what the page is while the server is still answering --------------- */

  // Every panel mounts before the first settings echo, and several of them
  // early-return until it arrives. This is the window a user really sees on a
  // slow first request -- and the one boot lands in for good if pushSettings
  // fatals -- so it is asserted rather than settled through.
  let releaseSettings;
  settingsGate = new Promise((resolve) => { releaseSettings = resolve; });
  await import(pathToFileURL(path.join(work, "app.js")).href);
  await settle(250);
  check(calls.includes("POST /api/settings"), "boot never posted /api/settings");
  check(id("export-button") !== null, "the export bar did not mount");
  // §2.6: exportbar.paint() early-returns while `server` is null, so a button
  // created enabled is pressable against a session with nothing in it -- and
  // /api/export answers that with a placeholder poster under a real filename.
  check(id("export-button").disabled === true,
        "Export was pressable before the first settings echo");
  // §2.7: Open always works, including here -- it opens the folder named right
  // above it, which exists whether or not anything has been exported into it.
  check(id("reveal-folder").disabled === false,
        "Open was disabled before the first export");
  id("reveal-folder").click();
  await settle();
  check(JSON.stringify(reveals[0]) === "{}",
        `Open sent ${JSON.stringify(reveals[0])} with nothing exported yet`);

  releaseSettings();
  settingsGate = null;
  await settle(250);                       // let boot()'s awaits and the first preview land

  check(calls.includes("GET /api/bootstrap"), "boot never asked for /api/bootstrap");
  check(textOf("context-line") === "No city yet · Terracotta · A3",
        `context line: ${JSON.stringify(textOf("context-line"))}`);
  check(sse !== null, "boot never opened the event stream");

  /* --- §2.6 the export bar, before there is anything to export ----------- */

  check(id("format-select") !== null, "the export bar did not mount");
  check(id("export-button").disabled === true,
        "Export was pressable with no city loaded");
  check(id("export-button").title === "Load a city first.",
        `export tooltip with no city: ${id("export-button").title}`);
  // §4.7: a disabled control carries its reason as words, not only as a title.
  check(textOf("export-reason") === "Load a city first.",
        `export reason: ${JSON.stringify(textOf("export-reason"))}`);
  check(textOf("export-dims") === "A3 · 3,508 × 4,961 px · 300 DPI",
        `export dims: ${JSON.stringify(textOf("export-dims"))}`);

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

  /* --- §2.1 manual entry past the slider ---------------------------------- */

  // NOTHING here presses Load. A >30 km fetch is a real Overpass job; this
  // whole block stops at the validation and advisory layer, which is where the
  // feature actually lives.
  check(number.getAttribute("max") === "100000",
        `the number input still caps at ${number.getAttribute("max")}`);
  check(id("distance").getAttribute("max") === "30000",
        `the slider's calibrated range moved to ${id("distance").getAttribute("max")}`);

  number.value = "50000";
  fire(number, "change");
  await settle();
  check(server.settings.distance === 50000,
        `a manual 50,000 m reached the server as ${server.settings.distance}`);
  check(number.value === "50000",
        `the number input was clamped back to ${number.value}`);
  // The two controls no longer share a range, so the slider pins at its top
  // while the number and the readout carry what is actually in force.
  check(id("distance").value === "30000" || id("distance").value === 30000,
        `the slider did not pin at its maximum: ${id("distance").value}`);
  check(id("distance-value").textContent === "50,000 m",
        `the readout followed the pinned slider: ${id("distance-value").textContent}`);
  check(id("huge-area-advisory").hidden === false,
        "a distance past the slider raised no advisory");
  check(textOf("huge-area-advisory").startsWith("Beyond the slider's range."),
        `advisory: ${JSON.stringify(textOf("huge-area-advisory"))}`);
  check(textOf("huge-area-advisory").includes("minutes"),
        "the advisory never says what it costs");

  // Past the hard ceiling it caps in the field, exactly as it always did at 30 km.
  number.value = "999999";
  fire(number, "change");
  await settle();
  check(server.settings.distance === 100000,
        `the manual cap let ${server.settings.distance} past`);
  check(number.value === "100000", `the field showed ${number.value} after the cap`);

  // The slider still owns its own range, and the advisory leaves with the
  // distance that raised it.
  id("distance").value = "20000";
  fire(id("distance"), "input");
  await settle();
  check(server.settings.distance === 20000,
        `the slider reached ${server.settings.distance}`);
  check(id("huge-area-advisory").hidden === true,
        "the advisory outlived the distance that raised it");
  check(id("large-area-notice").hidden === false,
        "20 km of all-roads raised no driving-roads nudge");

  number.value = "2000";
  fire(number, "change");
  await settle();
  check(server.settings.distance === 2000, "the distance never came back for the load");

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
  // showNotice is called here without an action, and replaceChildren stringifies
  // whatever is not a node -- so an unfiltered `null` argument reaches the stage
  // as the word "null", between the sentence and the Dismiss button.
  check(!id("partial-notice").textContent.includes("null"),
        `the cancel toast rendered a literal null: ${id("partial-notice").textContent}`);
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

  // §7: the caption follows the pointer, so it must not also announce -- one
  // sweep across the grid would queue 26 announcements of themes nobody chose.
  // Each swatch already names itself "<name>. <description>", so focus reads
  // the same sentence from the control it is actually on.
  check(!id("theme-caption").hasAttribute("aria-live"),
        "the theme caption announces on hover");
  check(/^Noir\. \S/.test(swatches[1].getAttribute("aria-label")),
        `swatch label: ${swatches[1].getAttribute("aria-label")}`);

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

  // §2.4's edge fade, at the defaults that reproduce the legacy poster.
  check(id("fade-controls").hidden === false, "the fade block never mounted");
  check(id("fade-enabled").checked === true, "the fade did not open switched on");
  check(id("fade-height").value === "100" && id("fade-opacity").value === "100",
        `fade sliders opened at ${id("fade-height").value} / ${id("fade-opacity").value}`);
  check(textOf("fade-height-value") === "100% of standard",
        `fade height readout: ${textOf("fade-height-value")}`);
  check(id("fade-height").disabled === false,
        "the fade sliders were dead while the fade was on");
  check(id("fade-reason").hidden === true,
        "an enabled fade still carried its disabled reason");

  positions[2].click();
  await settle();
  check(server.settings.text_position === "none", "the title block never changed");
  check(id("wallpaper-hint").hidden === false, "the wallpaper hint never appeared");
  // §2.4: wallpaper mode has no fade at all, so the block goes rather than
  // sitting there offering three controls over something that is not drawn.
  check(id("fade-controls").hidden === true,
        "the fade block survived wallpaper mode");
  check(id("display-city").disabled === true,
        "the rename fields stayed live in wallpaper mode");
  check(id("rename-reason").hidden === false, "the disabled disclosure carried no reason");
  check(id("disclosure-labels").querySelector("summary").title
        === "No text to rename in wallpaper mode.",
        "the disclosure's reason was not on its summary");
  positions[0].click();
  await settle();
  check(id("fade-controls").hidden === false, "the fade block never came back");
  check(id("display-city").disabled === false, "the rename fields never came back");
  check(id("display-city").placeholder === "Venice",
        `the rename placeholder does not mirror the city: ${id("display-city").placeholder}`);

  // §4.7: the toggle takes the two pairs down with it rather than hiding them --
  // what they hold is still what the fade will be when it comes back -- and it
  // says in words what would bring them back, not only in a tooltip.
  const fadeToggle = id("fade-enabled");
  fadeToggle.checked = false;
  fire(fadeToggle, "change");
  await settle();
  check(server.settings.fade_enabled === false, "the fade toggle never reached the server");
  check(id("fade-height").disabled === true && id("fade-opacity").disabled === true,
        "the fade sliders stayed live with the fade switched off");
  check(id("fade-height-number").disabled === true,
        "the number half of the pair stayed live with the fade switched off");
  check(id("fade-controls").hidden === false,
        "switching the fade off hid the controls instead of disabling them");
  check(textOf("fade-reason") === "Turn Edge fade on to adjust it.",
        `fade reason: ${JSON.stringify(textOf("fade-reason"))}`);
  check(id("fade-height").title === "Turn Edge fade on to adjust it.",
        `fade slider tooltip: ${id("fade-height").title}`);
  fadeToggle.checked = true;
  fire(fadeToggle, "change");
  await settle();
  check(server.settings.fade_enabled === true, "the fade never came back on");
  check(id("fade-height").disabled === false, "the fade sliders never came back");
  check(id("fade-reason").hidden === true, "the disabled reason outlived the disabled state");

  // The same slider+number pair as the logo group's, so it hard-caps the same way.
  id("fade-height").value = "150";
  fire(id("fade-height"), "input");
  await settle();
  check(server.settings.fade_height === 1.5, `fade height reached ${server.settings.fade_height}`);
  check(id("fade-height-number").value === "150",
        `the number field did not follow the fade slider: ${id("fade-height-number").value}`);
  check(textOf("fade-height-value") === "150% of standard",
        `fade height readout: ${textOf("fade-height-value")}`);
  id("fade-height-number").value = "500";
  fire(id("fade-height-number"), "change");
  await settle();
  check(server.settings.fade_height === 2,
        `the fade height cap let ${server.settings.fade_height} past`);
  id("fade-opacity").value = "40";
  fire(id("fade-opacity"), "input");
  await settle();
  check(server.settings.fade_opacity === 0.4,
        `fade opacity reached ${server.settings.fade_opacity}`);
  check(textOf("fade-opacity-value") === "40%",
        `fade opacity readout: ${textOf("fade-opacity-value")}`);
  // Back to the defaults, so the rest of the run is about the poster it started with.
  id("fade-height-number").value = "100";
  fire(id("fade-height-number"), "change");
  id("fade-opacity-number").value = "100";
  fire(id("fade-opacity-number"), "change");
  await settle();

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

  /* --- §2.5 logo: nothing until there is one ------------------------------ */

  check(id("logo-dropzone") !== null, "the Logo group did not mount");
  check(id("logo-controls").hidden === true,
        "the logo controls existed before a logo did");
  check(id("poster-logo").hidden === true, "the drag handle existed before a logo did");

  // §7: the zone is a tab stop, so it opens the file picker from the keyboard
  // too -- and exactly once. The browse button inside it activates on the same
  // two keys, so an unguarded handler on the zone would open the picker twice
  // for one press.
  let picks = 0;
  id("logo-file").addEventListener("click", () => { picks += 1; });
  fire(id("logo-dropzone"), "keydown", { key: "Enter" });
  check(picks === 1, `Enter on the drop zone opened the picker ${picks} times`);
  fire(id("logo-dropzone"), "keydown", { key: " " });
  check(picks === 2, `Space on the drop zone opened the picker ${picks - 1} times`);
  fire(id("logo-dropzone"), "keydown", { key: "Tab" });
  check(picks === 2, "Tab through the drop zone opened the file picker");
  // Bubbles to the zone, but it is the button's press, not the zone's.
  fire(id("logo-browse"), "keydown", { key: "Enter" });
  check(picks === 2, "one Enter on the browse button opened the picker twice");
  id("logo-browse").click();
  check(picks === 3, "the browse button did not open the picker");

  // A file dropped anywhere but the two zones is a miss, and a browser answers
  // a miss by navigating the tab to the file -- which throws away the city, the
  // theme, the logo and every tuned setting in the session. Cancelled, never
  // uploaded: landing outside the zone is not an instruction to use it.
  const uploads = () => calls.filter((call) => call === "POST /api/logo").length;
  const strays = uploads();
  const missed = { name: "elsewhere.png", type: "image/png" };
  check(fire(id("panel"), "dragover") === false,
        "a dragover outside the drop zones was left to the browser");
  check(fire(id("panel"), "drop", { dataTransfer: { files: [missed] } }) === false,
        "a drop outside the drop zones was left to navigate the tab to the file");
  await settle();
  check(uploads() === strays, "a drop outside the drop zones uploaded the file");
  check(id("logo-controls").hidden === true, "a stray drop installed a logo");

  // The stage is the discoverable drop target, and the browser hands over a
  // File the panel never parses -- it goes straight back out as multipart.
  const png = { name: "logo.png", type: "image/png" };
  fire(id("stage"), "drop", { dataTransfer: { files: [png] } });
  await settle();
  check(calls.includes("POST /api/logo"), "dropping on the stage uploaded nothing");
  check(id("logo-controls").hidden === false, "the logo controls never appeared");
  // The server keeps the angle brackets on purpose (ui.logo strips path
  // separators and control characters, nothing else), so this is the assertion
  // that the name went through textContent. The harness throws on innerHTML,
  // which is the other half.
  check(id("logo-name").textContent === "<img src=x onerror=alert(1)>.png",
        `logo name: ${JSON.stringify(id("logo-name").textContent)}`);

  const anchors = document.querySelectorAll("#logo-anchors [data-anchor]");
  check(anchors.length === 6, `anchor radios: ${anchors.length}`);
  check(id("logo-anchors").getAttribute("role") === "radiogroup",
        "the anchor picker is not a radiogroup");
  const anchorAt = (position) =>
    anchors.find((node) => node.dataset.anchor === position);
  check(anchorAt("above-title").getAttribute("aria-checked") === "true",
        "the default anchor was never checked");
  check(anchorAt("above-title").getAttribute("tabindex") === "0",
        "the anchor group has no tab stop");
  // §2.5: the schematic keeps the poster's shape, but it is sized from a height
  // cap rather than from the panel's width -- at full width an A3 portrait ran
  // 479 px tall and pushed the two sliders below it off the fold. Capping the
  // width is what preserves the shape: aspect-ratio derives the height from it.
  check(id("logo-anchors").style.aspectRatio === "3508 / 4961",
        `picker aspect: ${id("logo-anchors").style.aspectRatio}`);
  check(id("logo-anchors").style.width === `${200 * (3508 / 4961)}px`,
        `picker width: ${id("logo-anchors").style.width}`);

  check(id("logo-size").value === "12" && id("logo-opacity").value === "100",
        `sliders opened at ${id("logo-size").value} / ${id("logo-opacity").value}`);
  check(textOf("logo-size-value") === "12% of poster",
        `size readout: ${textOf("logo-size-value")}`);

  /* --- the handle sits where compute_logo_box would draw it --------------- */

  // The stub reports one 400x600 box for the frame and the image inside it, and
  // the poster is A3: w_frac .12, h_frac .12 * (100/200) * (3508/4961).
  const px = (value) => Number.parseFloat(value);
  const near = (value, want, what) =>
    check(Math.abs(px(value) - want) < 0.5, `${what}: ${value}, wanted ${want}`);
  const handle = id("poster-logo");
  check(handle.hidden === false, "the drag handle never appeared with a logo");
  near(handle.style.left, 176, "handle left at above-title");        // .44 * 400
  near(handle.style.top, 469.54, "handle top at above-title");
  near(handle.style.width, 48, "handle width");                      // .12 * 400
  near(handle.style.height, 25.46, "handle height");
  check(handle.getAttribute("aria-label") === "Logo position: above title",
        `handle name: ${handle.getAttribute("aria-label")}`);
  near(id("anchor-targets").style.width, 400, "target overlay width");

  /* --- drag: six true targets, the nearest one fills, release snaps ------- */

  const targets = id("anchor-targets");
  check(targets.hidden === true, "the anchor targets were up before the drag");
  fire(handle, "pointerdown", { clientX: 220, clientY: 280 });
  check(targets.hidden === false, "pointer-down never revealed the anchor targets");
  check(targets.querySelectorAll("circle").length === 6,
        `anchor targets: ${targets.querySelectorAll("circle").length}`);
  check(px(handle.style.opacity) === 0.7, `drag opacity: ${handle.style.opacity}`);

  // Poster fraction (.10, .06): a hair off bottom-left's true centre, which is
  // (.09, .0512). clientY counts down the page, figure fractions count up.
  fire(handle, "pointermove", { clientX: 20 + 0.10 * 400, clientY: 10 + 0.94 * 600 });
  const lit = targets.querySelectorAll(".anchor-target--on");
  check(lit.length === 1, `highlighted targets: ${lit.length}`);
  fire(handle, "pointerup", { clientX: 20 + 0.10 * 400, clientY: 10 + 0.94 * 600 });
  await settle();
  check(server.settings.logo_position === "bottom-left",
        `drag landed on ${server.settings.logo_position}`);
  check(targets.hidden === true, "the anchor targets outlived the drag");
  near(handle.style.left, 12, "handle left after the snap");          // .03 * 400
  check(anchorAt("bottom-left").getAttribute("aria-checked") === "true",
        "the panel picker never followed the drag");

  /* --- dropped in open water: back where it started ----------------------- */

  fire(handle, "pointerdown", { clientX: 40, clientY: 570 });
  // The middle of the poster is more than 15% of its width from every anchor.
  fire(handle, "pointermove", { clientX: 220, clientY: 280 });
  check(targets.querySelectorAll(".anchor-target--on").length === 0,
        "an anchor lit up with the pointer nowhere near it");
  fire(handle, "pointerup", { clientX: 220, clientY: 280 });
  await settle();
  check(server.settings.logo_position === "bottom-left",
        `a drop in open water moved the logo to ${server.settings.logo_position}`);
  near(handle.style.left, 12, "handle left after an empty drop");

  /* --- a capture lost to a system gesture is not a drop ------------------- */

  fire(handle, "pointerdown", { clientX: 40, clientY: 570 });
  // Over bottom-right, which would have been the landing anchor had this been
  // a real release.
  fire(handle, "pointermove", { clientX: 20 + 0.91 * 400, clientY: 10 + 0.94 * 600 });
  check(targets.querySelectorAll(".anchor-target--on").length === 1,
        "the drag never highlighted the anchor it was over");
  fire(handle, "pointercancel", { clientX: 20 + 0.91 * 400, clientY: 10 + 0.94 * 600 });
  await settle();
  check(server.settings.logo_position === "bottom-left",
        `a cancelled drag landed on ${server.settings.logo_position}`);
  check(targets.hidden === true, "the anchor targets outlived a cancelled drag");
  check(handle.style.opacity === "", "the handle stayed faded after a cancelled drag");
  near(handle.style.left, 12, "handle left after a cancelled drag");

  /* --- §7: the arrows do the same thing from the keyboard ----------------- */

  fire(handle, "keydown", { key: "ArrowUp" });
  await settle();
  check(server.settings.logo_position === "above-title",
        `ArrowUp from bottom-left reached ${server.settings.logo_position}`);
  fire(handle, "keydown", { key: "ArrowLeft" });
  await settle();
  check(server.settings.logo_position === "bottom-left",
        `ArrowLeft from above-title reached ${server.settings.logo_position}`);

  // And the picker in the panel navigates the same way.
  anchorAt("bottom-left").focus();
  fire(anchorAt("bottom-left"), "keydown", { key: "ArrowRight" });
  await settle();
  check(server.settings.logo_position === "bottom-right",
        `ArrowRight in the picker reached ${server.settings.logo_position}`);
  check(document.activeElement === anchorAt("bottom-right"),
        "the picker's arrow key left focus behind");
  anchorAt("above-title").click();
  await settle();
  check(server.settings.logo_position === "above-title",
        "clicking an anchor never reached the server");

  /* --- §3.5: above-title needs the title block at the bottom -------------- */

  positions[1].click();                                    // Title block -> Top
  await settle();
  check(anchorAt("above-title").disabled === true,
        "above-title stayed live with the title block at the top");
  check(anchorAt("above-title").title === "Available when the title block is at the bottom.",
        `disabled anchor tooltip: ${anchorAt("above-title").title}`);
  check(id("logo-anchor-note").hidden === false, "the moved-anchor note never appeared");
  check(id("logo-anchor-note").textContent.startsWith("Moved to bottom left"),
        `moved note: ${id("logo-anchor-note").textContent}`);
  // The poster really does draw it at session.FALLBACK_ANCHOR, so the handle has
  // to be there rather than at the anchor the setting still names.
  near(handle.style.left, 12, "handle left after the substitution");
  near(handle.style.top, 556.54, "handle top after the substitution");
  check(targets.querySelectorAll("circle").length === 5,
        `targets with above-title unavailable: ${targets.querySelectorAll("circle").length}`);
  check(anchorAt("bottom-left").getAttribute("tabindex") === "0",
        "the tab stop was left on the anchor that cannot be pressed");

  // §7: Escape leaves the overlay for the panel. This is the state where the
  // obvious target is the wrong one -- the checked anchor is above-title, which
  // is disabled here, and focusing a disabled button does nothing at all. The
  // handle would keep focus and there would be no way out of it by keyboard.
  handle.focus();
  fire(handle, "keydown", { key: "Escape" });
  check(document.activeElement === anchorAt("bottom-left"),
        "Escape from the handle stranded focus in the overlay: "
        + `${document.activeElement?.dataset?.anchor ?? "nothing"} has focus`);

  id("undo-anchor").click();
  await settle();
  check(server.settings.text_position === "bottom"
        && server.settings.logo_position === "above-title",
        "Undo did not put the title block back under the logo");
  check(id("logo-anchor-note").hidden === true, "the moved note outlived the move");
  check(anchorAt("above-title").disabled === false, "above-title never came back");

  /* --- the two slider pairs ---------------------------------------------- */

  id("logo-size").value = "30";
  fire(id("logo-size"), "input");
  await settle();
  check(server.settings.logo_size === 0.3, `logo size reached ${server.settings.logo_size}`);
  check(id("logo-size-number").value === "30",
        `the number field did not follow the slider: ${id("logo-size-number").value}`);
  check(textOf("logo-size-value") === "30% of poster",
        `size readout: ${textOf("logo-size-value")}`);
  near(handle.style.width, 120, "handle width after the size change");   // .30 * 400

  // §4.7: the number field is the control of record, and it hard-caps.
  id("logo-size-number").value = "90";
  fire(id("logo-size-number"), "change");
  await settle();
  check(server.settings.logo_size === 0.4, `the size cap let ${server.settings.logo_size} past`);
  id("logo-opacity").value = "40";
  fire(id("logo-opacity"), "input");
  await settle();
  check(server.settings.logo_opacity === 0.4,
        `logo opacity reached ${server.settings.logo_opacity}`);
  check(textOf("logo-opacity-value") === "40%", `opacity readout: ${textOf("logo-opacity-value")}`);

  /* --- §4.5: the one recoverable verdict ---------------------------------- */

  logoVerdict = { field: "logo", kind: "huge", recoverable: true,
                  title: "That's a very large image.",
                  body: "It'll work, but it'll slow every re-render." };
  fire(id("logo-dropzone"), "drop", { dataTransfer: { files: [png] } });
  await settle();
  check(id("logo-error").hidden === false, "the oversized-image verdict showed nowhere");
  check(id("logo-error").textContent.includes("very large image"),
        `logo error: ${id("logo-error").textContent}`);
  check(id("use-anyway") !== null && id("choose-another") !== null,
        "the recoverable verdict offered no way out");
  logoVerdict = null;
  logoNotices = [{ title: "", body: "JPEGs have no transparency." }];
  id("use-anyway").click();
  await settle();
  check(id("logo-error").hidden === true, "the verdict outlived the retry");
  check(textOf("logo-notice") === "JPEGs have no transparency.",
        `logo notice: ${textOf("logo-notice")}`);

  /* --- removing it takes the four controls with it ------------------------ */

  id("logo-remove").click();
  await settle();
  check(calls.includes("DELETE /api/logo"), "Remove never reached the server");
  check(id("logo-controls").hidden === true, "the controls outlived the logo");
  check(handle.hidden === true, "the drag handle outlived the logo");

  /* --- §2.5 on a reload: the echo restores a logo this page never uploaded */

  // The session outlives the tab, so a page that boots into one with a logo in
  // it has the logo on the poster and no File to draw the chip from. Exactly
  // this state: view.logo empty, the settings echo carrying one.
  server.logo = { ...LOGO };
  server.logo_notices = [{ title: "", body: "JPEGs have no transparency." }];
  preset("a3").click();                                  // any settings round trip
  await settle();
  check(id("logo-controls").hidden === false,
        "a logo already in the session left the panel showing an empty drop zone");
  check(id("logo-name").textContent === LOGO.filename,
        `restored logo name: ${JSON.stringify(id("logo-name").textContent)}`);
  check(id("logo-thumb").src === "/api/logo",
        `the restored thumbnail came from ${id("logo-thumb").src}`);
  check(textOf("logo-notice") === "JPEGs have no transparency.",
        `restored logo notice: ${JSON.stringify(textOf("logo-notice"))}`);
  check(handle.hidden === false, "the drag handle never came back with the logo");
  id("logo-remove").click();
  await settle();
  check(id("logo-controls").hidden === true, "Remove did not clear the restored logo");

  /* --- §2.6 / §3.7 the export bar's three states -------------------------- */

  const exportButton = id("export-button");
  const formatSelect = id("format-select");
  check(formatSelect.children.length === 3,
        `format options: ${formatSelect.children.length}`);
  check(formatSelect.children[1].textContent === "SVG · Vector",
        `format option: ${formatSelect.children[1].textContent}`);
  check(exportButton.disabled === false, "Export stayed disabled with a city loaded");
  check(exportButton.title
        === "Renders fresh at full size — the preview is just a preview. ⌘↵",
        `export tooltip: ${exportButton.title}`);
  check(id("export-reason").hidden === true,
        "an enabled Export still carried a disabled reason");

  let releaseExport;
  exportGate = new Promise((resolve) => { releaseExport = resolve; });
  exportButton.click();
  await settle(300);
  check(exportButton.disabled === true,
        "a second export could be started while the first was running");
  check(id("export-progress").hidden === false, "the RENDERING state never appeared");
  check(textOf("export-progress")
        === "Rendering 3,508 × 4,961 px at 300 DPI… 00:00",
        `export progress: ${JSON.stringify(textOf("export-progress"))}`);
  releaseExport();
  exportGate = null;
  await settle();
  check(id("export-progress").hidden === true, "the RENDERING line outlived the export");
  check(id("export-result").hidden === false, "the DONE state never appeared");
  check(id("export-result").textContent.includes("venice_terracotta_20260101_120000.png"),
        `export result: ${id("export-result").textContent}`);
  check(id("export-result").textContent.includes("2.4 MB"),
        `export size: ${id("export-result").textContent}`);
  check(id("show-in-folder") !== null && id("export-again") !== null,
        "the DONE state offered neither Show in folder nor Export again");
  check(id("download-link").getAttribute("href")
        === "/api/download/venice_terracotta_20260101_120000.png",
        `download link: ${id("download-link").getAttribute("href")}`);
  check(exportButton.disabled === false, "Export never came back after the export");

  // The same result also arrives on the bus, because the server publishes it
  // for anyone reconnecting. app.js dedupes it against view.lastExport and
  // nothing in the export bar listens for it: one file, one row.
  const doneRow = id("export-result").textContent;
  sse.emit("done", { kind: "export", export_id: 1, bytes: 2481011, format: "png",
                     filename: "venice_terracotta_20260101_120000.png" });
  await settle();
  check(id("export-result").textContent === doneRow,
        `the bus copy of the export was rendered again: ${id("export-result").textContent}`);

  // §7: ⌘↵ exports rather than loading -- and it is fired from the city field
  // on purpose. That is the field ⌘L focuses and the field where a bare Enter
  // loads, so it is the one place where one keypress could reach two handlers:
  // the input's own, in the target phase, and shortcuts.js's on document. Both
  // running means an unwanted twenty-second Overpass download alongside the
  // export, reached by two documented shortcuts in a row.
  const exportCalls = () => calls.filter((call) => call === "POST /api/export").length;
  const loadCalls = () => calls.filter((call) => call === "POST /api/load").length;
  const before = exportCalls();
  const beforeLoads = loadCalls();
  check(load.disabled === false,
        "this check is only meaningful while Load is pressable");
  id("city").focus();
  fire(id("city"), "keydown", { key: "Enter", metaKey: true });
  await settle();
  check(exportCalls() === before + 1, "⌘↵ did not export");
  check(loadCalls() === beforeLoads,
        "⌘↵ in the city field started a load as well as an export");
  check(id("export-result").textContent.includes("venice_terracotta_20260102_120000.png"),
        `second export: ${id("export-result").textContent}`);

  // §3.7: DONE collapses to a quiet one-liner on the next settings change.
  preset("a4").click();
  await settle();
  check(textOf("export-result")
        === "Last export: venice_terracotta_20260102_120000.png",
        `collapsed row: ${JSON.stringify(textOf("export-result"))}`);
  check(textOf("export-dims") === "A4 · 2,480 × 3,508 px · 300 DPI",
        `export dims after A4: ${textOf("export-dims")}`);

  // §2.6: a vector format over the advisory threshold says so, and the DPI rows
  // go dead because a vector has no DPI to set.
  formatSelect.value = "svg";
  fire(formatSelect, "change");
  await settle();
  check(server.settings.format === "svg", "the format never reached the server");
  check(id("vector-advisory").hidden === false, "the vector advisory never appeared");
  check(textOf("vector-advisory")
        .startsWith("Heads up — this city has 84,213 road segments."),
        `vector advisory: ${textOf("vector-advisory")}`);
  check(textOf("preview-caption") === "Preview shown as PNG · SVG exports as vector",
        `preview caption: ${textOf("preview-caption")}`);
  check(id("adv-dpi").disabled === true,
        "the Advanced DPI row stayed live for a vector format");
  check(id("adv-dpi-note").hidden === false, "the disabled DPI row carried no reason");
  formatSelect.value = "png";
  fire(formatSelect, "change");
  await settle();
  check(id("vector-advisory").hidden === true,
        "the vector advisory outlived the vector format");
  check(id("adv-dpi").disabled === false, "the DPI row never came back");

  // The same target-phase collision on §2.5's drop zone, which also hand-writes
  // an Enter listener: without a modifier guard ⌘↵ with the zone focused opens
  // a native file dialog on top of the export it asked for. Every *button* in
  // the app is safe from this by construction -- shortcuts.js preventDefaults,
  // which cancels the activation the browser would otherwise perform.
  const picksBefore = picks;
  const exportsBefore = exportCalls();
  id("logo-dropzone").focus();
  fire(id("logo-dropzone"), "keydown", { key: "Enter", metaKey: true });
  await settle();
  check(picks === picksBefore, "⌘↵ on the drop zone opened the file picker as well");
  check(exportCalls() === exportsBefore + 1, "⌘↵ from the drop zone did not export");

  /* --- §2.7 Advanced ------------------------------------------------------ */

  const advanced = id("advanced");
  check(advanced.open === false, "Advanced auto-expanded");
  advanced.open = true;
  fire(advanced, "toggle");
  check(localStorage.getItem("maptoposter:advanced") === "open",
        "Advanced did not remember that it had been opened");

  check(textOf("output-folder") === "/tmp/posters",
        `output folder: ${textOf("output-folder")}`);
  check(id("reveal-folder").disabled === false, "Open stayed disabled after an export");
  id("reveal-folder").click();
  await settle();
  check(calls.includes("POST /api/reveal"), "Open revealed nothing");
  // With an export behind it, the same button points at the file rather than at
  // the folder -- the server's other branch, and the only one that is confined.
  check(/^venice_terracotta_\d{8}_\d{6}\.png$/
    .test(reveals[reveals.length - 1].name ?? ""),
        `Open sent ${JSON.stringify(reveals[reveals.length - 1])} after an export`);

  // §7: a radiogroup, so the arrows move the selection and Tab leaves it.
  const locks = document.querySelectorAll("#adv-orientation [role=radio]");
  check(locks.length === 3, `orientation options: ${locks.length}`);
  check(locks[1].getAttribute("aria-checked") === "true",
        "the orientation lock lost the portrait the swap set");
  check(locks[1].getAttribute("tabindex") === "0",
        "the orientation group has no tab stop");
  locks[1].focus();
  fire(locks[1], "keydown", { key: "ArrowRight" });
  await settle();
  check(server.settings.orientation === "landscape",
        `arrowing the orientation lock reached ${server.settings.orientation}`);
  check(document.activeElement === locks[2],
        "the orientation selection left focus behind");
  locks[0].click();
  await settle();
  check(server.settings.orientation === null,
        `Natural sent ${JSON.stringify(server.settings.orientation)}`);

  check(id("adv-px-w").value === "2480" && id("adv-px-h").value === "3508",
        `advanced pixels showed ${id("adv-px-w").value}x${id("adv-px-h").value}`);
  id("adv-px-w").value = "1200";
  fire(id("adv-px-w"), "input");
  await settle();
  // Both sides go with every commit: half a custom size resolves to a 1 px side
  // and an error under a field nobody touched.
  check(server.settings.pixels_w === 1200 && server.settings.pixels_h === 3508,
        `advanced pixels sent ${server.settings.pixels_w}x${server.settings.pixels_h}`);
  check(server.settings.preset === null, "the exact-pixel row left the preset in force");
  check(textOf("resolved-dims") === "1,200 × 3,508 px · 300 DPI",
        `resolved dims from Advanced: ${textOf("resolved-dims")}`);

  // §2.7's cache row, and the Task 14 carry: the download this map came from is
  // what was just deleted, so the session stops claiming the city is loaded and
  // Load becomes pressable again rather than sitting on "already loaded".
  check(textOf("cache-size") === "4.0 KB", `cache size: ${textOf("cache-size")}`);
  check(id("clear-cache").title === "Downloaded map data, kept so cities you've "
        + "loaded before open instantly.",
        `cache tooltip: ${id("clear-cache").title}`);
  // §4.5 at the other button: a clear that landed mid-export would blank the
  // data that export is about to render from, so the server refuses with a 409
  // -- and the panel's one error path has to show the sentence it came with
  // rather than swallowing a rejection it was not expecting.
  cacheVerdict = {
    status: 409,
    payload: { kind: "busy", title: "An export is still running.",
               body: "Clearing the cache now would empty the poster it's drawing. "
                     + "Try again when it's finished." },
  };
  id("clear-cache").click();
  await settle();
  check(id("cache-error").hidden === false, "a refused Clear cache said nothing");
  check(textOf("cache-error") === "An export is still running. Clearing the cache "
        + "now would empty the poster it's drawing. Try again when it's finished.",
        `refused clear: ${JSON.stringify(textOf("cache-error"))}`);
  check(textOf("cache-size") === "4.0 KB",
        `a refused clear moved the cache size to ${textOf("cache-size")}`);
  cacheVerdict = null;

  id("clear-cache").click();
  await settle();
  check(calls.includes("POST /api/cache/clear"), "Clear cache never reached the server");
  check(id("cache-error").hidden === true, "the refusal outlived the clear that worked");
  check(textOf("cache-size") === "0 B", `cache size after clearing: ${textOf("cache-size")}`);
  check(load.disabled === false, "Clear cache left Load disabled with a cold cache");
  check(load.textContent === "Load city", `load label after clearing: ${load.textContent}`);
  check(id("stale-banner").hidden === true, "clearing the cache raised the stale banner");
  check(id("mapdata-dot").hidden === true, "clearing the cache lit the dirty dot");
  check(exportButton.disabled === true, "Export outlived the map it exports");
  check(empty.hidden === false, "the empty state never came back after a cache clear");

  /* --- §7 the ? popover and what Escape means ----------------------------- */

  const popover = id("help-popover");
  check(popover.children.length === 3, `help lines: ${popover.children.length}`);
  check(popover.textContent.includes("⌘↵ / Ctrl+Enter — Export poster"),
        `help popover: ${popover.textContent}`);
  check(popover.textContent.includes("⌘L / Ctrl+L — Focus the city field"),
        "the popover does not list ⌘L");
  check(popover.textContent.includes("Esc — Close the drawer or dismiss a notice"),
        "the popover does not list Esc");

  id("help").open = true;
  fire(document, "keydown", { key: "Escape" });
  check(id("help").open === false, "Escape never closed the help popover");
  check(document.activeElement === id("help-button"),
        "closing the popover left focus inside it");

  // Four owners, one key, one thing per press. The notices under test are the
  // cancel toast and the throttled-fetch message, both still up from earlier.
  check(id("partial-notice").hidden === false, "the notice under test is not up");
  check(id("stage-message").hidden === false, "the stage message under test is not up");
  // logo-drag.js owns Escape on the drag handle, and that keydown bubbles to
  // document: leaving the overlay must not also dismiss a notice at the other
  // end of the screen.
  fire(handle, "keydown", { key: "Escape" });
  check(id("partial-notice").hidden === false,
        "Escape out of the logo overlay dismissed a notice nobody targeted");
  id("panel").dataset.open = "true";
  fire(document, "keydown", { key: "Escape" });
  check(id("panel").dataset.open === "false", "Escape never closed the drawer");
  check(document.activeElement === id("panel-toggle"),
        "closing the drawer left focus inside it");
  check(id("partial-notice").hidden === false,
        "one Escape closed the drawer and dismissed a notice as well");
  fire(document, "keydown", { key: "Escape" });
  check(id("partial-notice").hidden === true, "Escape never dismissed the notice");
  check(id("stage-message").hidden === true, "Escape never dismissed the stage message");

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
