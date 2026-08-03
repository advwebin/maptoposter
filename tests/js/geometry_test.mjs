// The §3.5 geometry, checked as arithmetic.
//
// logo-drag.js mirrors layout.compute_logo_box and layout.place_logo, and there
// is no build step between the two files that could ever notice them drifting
// apart. So the numbers asserted here are the ones tests/test_layout.py asserts
// on the Python side, written out rather than derived -- a mirror that computes
// itself the same way as the thing it mirrors proves nothing.
//
// No npm, no build step. Run it directly:  node tests/js/geometry_test.mjs

import { cp, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const STATIC = path.join(REPO, "ui", "static");

const failures = [];
const check = (ok, message) => { if (!ok) failures.push(message); };
const close = (value, want, what) =>
  check(Math.abs(value - want) < 1e-9, `${what}: ${value}, wanted ${want}`);
process.on("unhandledRejection",
           (e) => failures.push(`unhandledRejection: ${e?.stack ?? e}`));

/* ------------------------------------------------------------ the not-a-DOM */

// logo-drag.js imports app.js for the store, and app.js boots the whole page
// the moment it is loaded. There is nothing here for it to boot: every property
// of this stub answers with another one of itself, and the bootstrap request is
// refused, which sends boot() straight down its own fatal() path and no
// further. The geometry under test touches none of it.
const anything = () => new Proxy(function stub() {}, {
  // `then` has to stay undefined: a proxy that answers it is a thenable, and an
  // await anywhere near one never resolves.
  get: (target, key) => (key === "then" ? undefined : anything()),
  set: () => true,
  apply: () => anything(),
});

globalThis.document = anything();
globalThis.window = anything();
globalThis.localStorage = anything();
globalThis.CustomEvent = class {
  constructor(type, options) {
    this.type = type;
    this.detail = options?.detail;
  }
};
globalThis.Event = globalThis.CustomEvent;
globalThis.EventSource = class { addEventListener() {} };
globalThis.fetch = async () => { throw new Error("the geometry test serves nothing"); };

/* --------------------------------------------------------------- the module */

// Node reads a .js file as CommonJS unless a package.json says otherwise, and
// `import` inside one is a syntax error. The app ships no package.json -- it is
// served to a browser, which needs none -- so the test supplies one.
const work = await mkdtemp(path.join(tmpdir(), "maptoposter-geometry-"));
await cp(path.join(STATIC, "js"), work, { recursive: true });
await writeFile(path.join(work, "package.json"), '{"type":"module"}\n');

try {
  const drag = await import(pathToFileURL(path.join(work, "logo-drag.js")).href);
  const {
    ABOVE_TITLE_GAP, FALLBACK_ANCHOR, LOGO_MARGIN, SNAP_RADIUS_FRAC,
    anchorCentres, anchorInDirection, logoBox, logoHeightFraction,
    nearestAnchor, pointerFraction,
  } = drag;

  /* --- the constants, which are layout.py's ------------------------------- */

  close(LOGO_MARGIN, 0.03, "LOGO_MARGIN");
  close(ABOVE_TITLE_GAP, 0.035, "ABOVE_TITLE_GAP");
  close(SNAP_RADIUS_FRAC, 0.15, "SNAP_RADIUS_FRAC");
  check(FALLBACK_ANCHOR === "bottom-left", `FALLBACK_ANCHOR: ${FALLBACK_ANCHOR}`);

  /* --- logoBox: tests/test_layout.py's own numbers ------------------------ */

  let [x0, y0] = logoBox("top-left", 0.12, 0.08);
  close(x0, 0.03, "top-left x0");
  close(y0, 1 - 0.03 - 0.08, "top-left y0");

  [x0, y0] = logoBox("bottom-right", 0.12, 0.08);
  close(x0, 1 - 0.03 - 0.12, "bottom-right x0");
  close(y0, 0.03, "bottom-right y0");

  [x0, y0] = logoBox("top-center", 0.12, 0.08);
  close(x0, (1 - 0.12) / 2, "top-center x0");
  close(y0, 1 - 0.03 - 0.08, "top-center y0");

  [x0, y0] = logoBox("top-right", 0.12, 0.08);
  close(x0, 1 - 0.03 - 0.12, "top-right x0");
  close(y0, 1 - 0.03 - 0.08, "top-right y0");

  [x0, y0] = logoBox("bottom-left", 0.12, 0.08);
  close(x0, 0.03, "bottom-left x0");
  close(y0, 0.03, "bottom-left y0");

  [x0, y0] = logoBox("above-title", 0.2, 0.1, 0.14);
  close(x0, 0.4, "above-title x0");
  close(y0, 0.14 + 0.035, "above-title y0");

  // compute_logo_box's own fallback when there is no text block to sit above.
  // The panel never asks for this -- the anchor is disabled instead -- but the
  // two functions have to agree about it or they are not mirrors.
  close(logoBox("above-title", 0.2, 0.1, null)[1], 0.07 + 0.035,
        "above-title y0 without a title");
  close(logoBox("above-title", 0.2, 0.1, undefined)[1], 0.07 + 0.035,
        "above-title y0 with title_y absent");

  let threw = false;
  try {
    logoBox("middle", 0.1, 0.1);
  } catch {
    threw = true;
  }
  check(threw, "logoBox accepted an anchor the pipeline does not have");

  /* --- logoHeightFraction: place_logo's one line -------------------------- */

  // test_place_logo_adds_axes: 0.12 * (100/200) * (12/16) = 0.045.
  close(logoHeightFraction(0.12, { width: 200, height: 100 }, 12 / 16), 0.045,
        "logo height fraction");
  // A square logo on a square poster is its own width.
  close(logoHeightFraction(0.2, { width: 64, height: 64 }, 1), 0.2,
        "square logo height fraction");

  /* --- anchorCentres ------------------------------------------------------ */

  const geometry = { positions: ["top-left", "bottom-right", "above-title"],
                     wFrac: 0.12, hFrac: 0.08, titleY: 0.14 };
  const centres = anchorCentres(geometry);
  check(centres.length === 3, `anchor centres: ${centres.length}`);
  check(centres.map((a) => a.position).join(",") === "top-left,bottom-right,above-title",
        "anchorCentres reordered its input");
  close(centres[0].cx, 0.03 + 0.06, "top-left centre x");
  close(centres[0].cy, 1 - 0.03 - 0.08 + 0.04, "top-left centre y");
  close(centres[1].cx, 1 - 0.03 - 0.12 + 0.06, "bottom-right centre x");
  close(centres[1].cy, 0.03 + 0.04, "bottom-right centre y");
  close(centres[2].cx, 0.5, "above-title centre x");
  close(centres[2].cy, 0.175 + 0.04, "above-title centre y");

  /* --- nearestAnchor: distances in poster-width units --------------------- */

  const square = [{ position: "a", cx: 0.2, cy: 0.2 },
                  { position: "b", cx: 0.8, cy: 0.8 }];
  check(nearestAnchor(square, 0.22, 0.22, 1)?.position === "a",
        "the nearest anchor was not the one next to the pointer");
  check(nearestAnchor(square, 0.5, 0.5, 1) === null,
        "an anchor was captured from outside the snap radius");
  // Exactly on the radius still counts: the boundary is inclusive.
  check(nearestAnchor([{ position: "a", cx: 0, cy: 0 }], SNAP_RADIUS_FRAC, 0, 1)
        ?.position === "a", "a pointer exactly on the radius captured nothing");
  check(nearestAnchor([{ position: "a", cx: 0, cy: 0 }],
                      SNAP_RADIUS_FRAC + 1e-6, 0, 1) === null,
        "a pointer just outside the radius still captured");
  // The whole point of the aspect divisor: 0.1 of the height of a 1:2 poster is
  // 0.05 of its width, so the same vertical gap captures on a tall poster and
  // does not on a wide one.
  const one = [{ position: "a", cx: 0.5, cy: 0.5 }];
  check(nearestAnchor(one, 0.5, 0.3, 0.5) === null,
        "a vertical gap of .2 captured on a portrait poster");
  check(nearestAnchor(one, 0.5, 0.3, 2)?.position === "a",
        "a vertical gap of .2 did not capture on a landscape poster");
  // Ties are not silently random: the first anchor of equal distance wins.
  const tied = [{ position: "first", cx: 0.4, cy: 0.5 },
                { position: "second", cx: 0.6, cy: 0.5 }];
  check(nearestAnchor(tied, 0.5, 0.5, 1)?.position === "first",
        "a tie between two anchors did not resolve to the first");

  /* --- anchorInDirection: the keyboard's version of the same move --------- */

  const grid = [{ position: "top-left", cx: 0, cy: 6 },
                { position: "top-center", cx: 1, cy: 6 },
                { position: "top-right", cx: 2, cy: 6 },
                { position: "above-title", cx: 1, cy: 2 },
                { position: "bottom-left", cx: 0, cy: 0 },
                { position: "bottom-right", cx: 2, cy: 0 }];
  const step = (from, dx, dy) => anchorInDirection(grid, from, dx, dy)?.position ?? null;

  check(step("top-left", 1, 0) === "top-center", `right of top-left: ${step("top-left", 1, 0)}`);
  check(step("top-center", 1, 0) === "top-right",
        `right of top-center: ${step("top-center", 1, 0)}`);
  check(step("top-right", -1, 0) === "top-center",
        `left of top-right: ${step("top-right", -1, 0)}`);
  check(step("top-left", -1, 0) === null, "there was something left of top-left");
  check(step("top-left", 0, 1) === null, "there was something above the top row");
  check(step("bottom-left", 0, 1) === "above-title",
        `above bottom-left: ${step("bottom-left", 0, 1)}`);
  check(step("above-title", 0, 1) === "top-center",
        `above above-title: ${step("above-title", 0, 1)}`);
  check(step("above-title", 0, -1) === "bottom-left",
        `below above-title: ${step("above-title", 0, -1)}`);
  // Rows are spaced further apart than columns precisely so that this is
  // bottom-right and not the diagonal hop up to above-title.
  check(step("bottom-left", 1, 0) === "bottom-right",
        `right of bottom-left: ${step("bottom-left", 1, 0)}`);
  check(step("bottom-right", -1, 0) === "bottom-left",
        `left of bottom-right: ${step("bottom-right", -1, 0)}`);
  check(anchorInDirection(grid, "nowhere", 1, 0) === null,
        "a move from an anchor that is not in the list found something");
  // With the title block moved, above-title is not in the list at all: the
  // arrows have to keep working across the five that are left.
  const five = grid.filter((cell) => cell.position !== "above-title");
  check(anchorInDirection(five, "bottom-left", 0, 1)?.position === "top-left",
        "above bottom-left with above-title gone was not top-left");

  /* --- pointerFraction: figure fractions grow upward ---------------------- */

  const rect = { left: 20, top: 10, width: 400, height: 600 };
  let point = pointerFraction({ clientX: 20, clientY: 610 }, rect);
  close(point.x, 0, "bottom-left corner x");
  close(point.y, 0, "bottom-left corner y");
  point = pointerFraction({ clientX: 420, clientY: 10 }, rect);
  close(point.x, 1, "top-right corner x");
  close(point.y, 1, "top-right corner y");
  point = pointerFraction({ clientX: 220, clientY: 310 }, rect);
  close(point.x, 0.5, "centre x");
  close(point.y, 0.5, "centre y");
  // Outside the poster is a real answer, not a clamped one: the drag has to be
  // able to leave the frame and come back.
  point = pointerFraction({ clientX: 0, clientY: 910 }, rect);
  close(point.x, -0.05, "off the left edge");
  close(point.y, -0.5, "off the bottom edge");
} catch (error) {
  failures.push(`threw: ${error?.stack ?? error}`);
} finally {
  await rm(work, { recursive: true, force: true });
}

if (failures.length) {
  console.log(`FAIL (${failures.length})`);
  failures.forEach((message) => console.log(`  - ${message}`));
  process.exit(1);
}
console.log("PASS");
