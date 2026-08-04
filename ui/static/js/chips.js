// Each swatch is a miniature poster drawn from the theme JSON -- no render
// required. It uses 7 of the 11 colour keys and makes the road-hierarchy
// contrast, the thing that actually differentiates themes, visible at 52 px.
// Rendering 26 real thumbnails would be 30-60 s of work per city for a decision
// that takes 3 s, and would not work at all before a city is loaded.
//
// Built node by node, like everything else in this app: the colours are values
// out of a file on disk, and a hex string interpolated into markup is a hex
// string somebody can end.

const SVG_NS = "http://www.w3.org/2000/svg";

// [colour key, real linewidth in points, horizontal offset as a fraction]
const STROKES = [
  ["road_motorway", 1.2, 0.14],
  ["road_primary", 1.0, 0.38],
  ["road_secondary", 0.8, 0.62],
  ["road_residential", 0.4, 0.86],
];

// The pipeline's linewidths are quoted for a 24 in poster, so the chip scales
// them by its own long edge -- that ratio, not the absolute width, is what makes
// Brutalist's single orange motorway read differently from Riso Print's.
const REFERENCE_INCHES = 24;

function node(name, attrs) {
  const element = document.createElementNS(SVG_NS, name);
  Object.entries(attrs).forEach(([key, value]) =>
    element.setAttribute(key, String(value)));
  return element;
}

export function paintChip(theme, size = 52) {
  const svg = node("svg", {
    viewBox: `0 0 ${size} ${size}`, width: size, height: size, "aria-hidden": "true",
  });
  const c = theme.colors ?? {};

  svg.appendChild(node("rect", { width: size, height: size, fill: c.bg }));

  // water: bottom-left blob, roughly 30% of the chip
  svg.appendChild(node("path", {
    d: `M0 ${size} L0 ${size * 0.52} Q ${size * 0.22} ${size * 0.62} `
       + `${size * 0.34} ${size * 0.78} Q ${size * 0.40} ${size * 0.92} `
       + `${size * 0.52} ${size} Z`,
    fill: c.water,
  }));

  // parks: a small notch, top-right
  svg.appendChild(node("path", {
    d: `M${size} 0 L${size} ${size * 0.30} L${size * 0.66} ${size * 0.12} Z`,
    fill: c.parks,
  }));

  // four diagonals at the pipeline's real relative widths
  const scale = size / REFERENCE_INCHES;
  STROKES.forEach(([key, width, offset]) => {
    svg.appendChild(node("line", {
      x1: size * (offset - 0.28), y1: size,
      x2: size * (offset + 0.34), y2: 0,
      stroke: c[key], "stroke-width": width * scale,
    }));
  });

  return svg;
}
