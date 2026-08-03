// §3.5 -- the logo on the preview, and the six places it can go.
//
// Anchor geometry, mirrored from layout.compute_logo_box. There is no free
// positioning because the pipeline has exactly six anchors; showing all six
// during the drag makes the constraint read as a design decision rather than a
// limitation, and nothing is ever dropped where the app cannot represent it.

import { store, pushSettings } from "./app.js";

export const LOGO_MARGIN = 0.03;
export const ABOVE_TITLE_GAP = 0.035;
export const SNAP_RADIUS_FRAC = 0.15;      // of poster width
export const DRAG_OPACITY = 0.7;

// ui.session.FALLBACK_ANCHOR. above-title anchors to the text layout's title_y,
// which only exists while the title block is at the bottom; the server
// substitutes rather than shipping compute_logo_box's silent y = 0.07, so the
// handle has to be drawn where the poster really put it. Duplicated here
// because nothing on the wire carries it -- the substitution happens inside
// logo_spec at render time and never reaches the settings echo.
export const FALLBACK_ANCHOR = "bottom-left";

const SVG_NS = "http://www.w3.org/2000/svg";
// The targets are drawn in a 0-100 viewBox stretched over the poster, so the
// radius is in the same units as the anchor centres.
const TARGET_RADIUS = 3;
// Long enough for --motion-snap (120ms) to finish. The transition is only on
// the element while the snap is playing: leaving it there would ease every
// later reposition, including the one that follows a window resize.
const SNAP_CLEAR_MS = 200;

const ARROWS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0],
                 ArrowUp: [0, 1], ArrowDown: [0, -1] };

export function logoBox(position, wFrac, hFrac, titleY) {
  const m = LOGO_MARGIN;
  switch (position) {
    case "top-left": return [m, 1 - m - hFrac];
    case "top-center": return [(1 - wFrac) / 2, 1 - m - hFrac];
    case "top-right": return [1 - m - wFrac, 1 - m - hFrac];
    case "bottom-left": return [m, m];
    case "bottom-right": return [1 - m - wFrac, m];
    case "above-title":
      return [(1 - wFrac) / 2, (titleY == null ? 0.07 : titleY) + ABOVE_TITLE_GAP];
    default: throw new Error(`Unknown logo position '${position}'`);
  }
}

// place_logo: h_frac = w_frac * (img_h / img_w) * (fig_w / fig_h)
export function logoHeightFraction(sizeFrac, image, aspect) {
  return sizeFrac * (image.height / image.width) * aspect;
}

export function anchorCentres({ positions, wFrac, hFrac, titleY }) {
  return positions.map((position) => {
    const [x0, y0] = logoBox(position, wFrac, hFrac, titleY);
    return { position, cx: x0 + wFrac / 2, cy: y0 + hFrac / 2 };
  });
}

// Distances are measured in poster-width units, so the 15% capture radius means
// the same thing on a square poster and on a 16:9 one. aspect is width / height.
export function nearestAnchor(anchors, x, y, aspect) {
  let best = null;
  anchors.forEach((anchor) => {
    const distance = Math.hypot(anchor.cx - x, (anchor.cy - y) / aspect);
    if (distance <= SNAP_RADIUS_FRAC && (best === null || distance < best.distance)) {
      best = { ...anchor, distance };
    }
  });
  return best;
}

// Keyboard equivalent of the drag: move to the nearest anchor in a direction.
export function anchorInDirection(anchors, from, dx, dy) {
  const origin = anchors.find((a) => a.position === from);
  if (!origin) return null;
  let best = null;
  anchors.forEach((anchor) => {
    if (anchor.position === from) return;
    const vx = anchor.cx - origin.cx;
    const vy = anchor.cy - origin.cy;
    if (dx && Math.sign(vx) !== Math.sign(dx)) return;
    if (dy && Math.sign(vy) !== Math.sign(dy)) return;
    const distance = Math.hypot(vx, vy);
    if (best === null || distance < best.distance) best = { ...anchor, distance };
  });
  return best;
}

export function pointerFraction(event, rect) {
  return {
    x: (event.clientX - rect.left) / rect.width,
    y: 1 - (event.clientY - rect.top) / rect.height,   // figure fractions grow upward
  };
}

/* --------------------------------------------------------------- the drag */

export function mountLogoDrag(frame) {
  const handle = frame.querySelector("#poster-logo");
  const targets = frame.querySelector("#anchor-targets");
  // One circle per anchor, kept and updated. paintTargets runs on every
  // pointermove, and six new SVG nodes a frame is six nodes the browser has to
  // lay out a frame.
  const circles = new Map();
  let anchors = [];
  let dragging = false;
  let highlighted = null;
  let snapTimer = null;

  const geometry = () => {
    const { server, view, settings, bootstrap } = store.get();
    if (!server || !view.logo) return null;
    const aspect = server.aspect;
    const wFrac = settings.logo_size;
    const hFrac = logoHeightFraction(wFrac, view.logo, aspect);
    const titleY = server.layout ? server.layout.title_y : null;
    // §4.7: an anchor the poster cannot express is not offered as a target.
    const positions = (bootstrap?.logo_positions ?? []).filter(
      (position) => position !== "above-title" || server.above_title_enabled);
    return { aspect, wFrac, hFrac, titleY, positions };
  };

  // The overlay is aligned to the poster *image*, never to width_px/height_px
  // and never to the frame: the render rounds down, so an A4 at 96 DPI is
  // 793x1122 rather than 794x1123, and a frame that ever letterboxes would put
  // every anchor a few pixels off the place the drop actually lands.
  function imageBox() {
    const images = frame.querySelectorAll("img");
    const front = [...images].find(
      (image) => !image.classList.contains("poster-back")) ?? images[0];
    if (!front) return null;
    const rect = front.getBoundingClientRect();
    if (!rect.width || !rect.height) return null;
    const outer = frame.getBoundingClientRect();
    return { rect, width: rect.width, height: rect.height,
             left: rect.left - outer.left, top: rect.top - outer.top };
  }

  // (x0, y0) is the logo's lower-left corner in figure fractions, which grow
  // upward; CSS grows downward, hence the flip.
  function setHandleBox(x0, y0, g, box) {
    handle.style.left = `${box.left + x0 * box.width}px`;
    handle.style.top = `${box.top + (1 - y0 - g.hFrac) * box.height}px`;
    handle.style.width = `${g.wFrac * box.width}px`;
    handle.style.height = `${g.hFrac * box.height}px`;
  }

  function paintTargets() {
    const wanted = new Set(anchors.map((anchor) => anchor.position));
    circles.forEach((circle, position) => {
      if (wanted.has(position)) return;
      circle.remove();
      circles.delete(position);
    });
    anchors.forEach((anchor) => {
      let circle = circles.get(anchor.position);
      if (!circle) {
        circle = document.createElementNS(SVG_NS, "circle");
        circle.setAttribute("r", String(TARGET_RADIUS));
        circles.set(anchor.position, circle);
        targets.appendChild(circle);
      }
      circle.setAttribute("cx", String(anchor.cx * 100));
      circle.setAttribute("cy", String((1 - anchor.cy) * 100));
      // An SVG element's className is read-only, so the class is an attribute
      // here rather than a property.
      circle.setAttribute("class", highlighted?.position === anchor.position
        ? "anchor-target anchor-target--on" : "anchor-target");
    });
  }

  function place() {
    const g = geometry();
    const box = g && imageBox();
    if (!box) {
      handle.hidden = true;
      targets.hidden = true;
      return;
    }
    anchors = anchorCentres(g);
    const chosen = store.get().settings.logo_position;
    const drawn = g.positions.includes(chosen) ? chosen : FALLBACK_ANCHOR;
    const [x0, y0] = logoBox(drawn, g.wFrac, g.hFrac, g.titleY);
    handle.hidden = false;
    setHandleBox(x0, y0, g, box);
    handle.setAttribute("aria-label", `Logo position: ${drawn.replace("-", " ")}`);
    targets.style.left = `${box.left}px`;
    targets.style.top = `${box.top}px`;
    targets.style.width = `${box.width}px`;
    targets.style.height = `${box.height}px`;
    paintTargets();
  }

  const commit = (position) => {
    store.patchSettings({ logo_position: position });
    // pushSettings announces its own rejection on the bus; an uncaught one here
    // would be an unhandled rejection per drop.
    pushSettings().catch(() => {});
  };

  handle.addEventListener("pointerdown", (event) => {
    if (!geometry()) return;
    event.preventDefault();
    dragging = true;
    handle.setPointerCapture(event.pointerId);
    handle.style.opacity = String(DRAG_OPACITY);
    handle.style.transition = "";
    targets.hidden = false;
    paintTargets();
  });

  handle.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    const g = geometry();
    const box = g && imageBox();
    if (!box) return;
    const { x, y } = pointerFraction(event, box.rect);
    setHandleBox(x - g.wFrac / 2, y - g.hFrac / 2, g, box);
    highlighted = nearestAnchor(anchors, x, y, g.aspect);
    paintTargets();
  });

  function endDrag(event, landed) {
    dragging = false;
    handle.releasePointerCapture(event.pointerId);
    handle.style.opacity = "";
    // Set before the commit: patching the store notifies place() synchronously,
    // and the snap has to be the transition it plays.
    handle.style.transition = "left var(--motion-snap), top var(--motion-snap)";
    highlighted = null;
    targets.hidden = true;
    if (landed) commit(landed.position);
    // No anchor in range: back to where it started. Nothing is ever dropped
    // into a position the app cannot represent.
    place();
    clearTimeout(snapTimer);
    snapTimer = setTimeout(() => { handle.style.transition = ""; }, SNAP_CLEAR_MS);
  }

  handle.addEventListener("pointerup", (event) => {
    if (dragging) endDrag(event, highlighted);
  });

  // A capture lost to a system gesture is not a drop: the logo goes back rather
  // than landing wherever the pointer happened to be.
  handle.addEventListener("pointercancel", (event) => {
    if (dragging) endDrag(event, null);
  });

  // §7: drag is an accelerator, never the only way.
  handle.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      // The group's roving tab stop, not the checked anchor: with the title
      // block away from the bottom the checked anchor is above-title, which the
      // panel has disabled, and focusing a disabled button does nothing at all.
      // Escape would leave the user standing in an overlay with no way out.
      document.getElementById("logo-anchors")
        ?.querySelector('[tabindex="0"]')?.focus();
      return;
    }
    const move = ARROWS[event.key];
    if (!move) return;
    event.preventDefault();
    const chosen = store.get().settings.logo_position;
    const from = anchors.some((anchor) => anchor.position === chosen)
      ? chosen : FALLBACK_ANCHOR;
    const next = anchorInDirection(anchors, from, move[0], move[1]);
    if (next) commit(next.position);
  });

  // Pure DOM, like every other subscriber: this reads the store and writes
  // nothing back (store.js's notify contract). A subscription rather than the
  // settings event, because the overlay also has to follow the preview -- the
  // frame only takes its size when a decoded poster lands, and that arrives as
  // a view patch rather than as a settings echo.
  const reposition = () => { if (!dragging) place(); };
  store.subscribe(reposition);
  window.addEventListener("resize", reposition);
  place();
}
