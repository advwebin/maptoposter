// Every number in this UI is mono with tabular figures (§6.2). These helpers
// keep the formatting identical everywhere it appears.
//
// Everything coerces with Number() first. These are fed straight from JSON the
// server sent -- `null` for a field the user has not filled in, a string from an
// input's .value -- and a TypeError thrown while formatting a dimension takes
// out the whole render of whatever was showing it.

export function thousands(n) {
  return Number(n).toLocaleString("en-US");
}

export function px(n) {
  return `${thousands(Math.round(Number(n)))} px`;
}

export function inches(n) {
  return `${Number(Number(n).toFixed(2))} in`;
}

export function bytes(n) {
  const size = Math.max(0, Math.round(Number(n) || 0));
  if (size < 1024) return `${size} B`;
  const units = ["KB", "MB", "GB"];
  let value = size / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value.toFixed(1)} ${units[unit]}`;
}

export function km(metres) {
  const value = Number(metres) / 1000;
  return `${Number.isInteger(value) ? value : value.toFixed(1)} km`;
}

// A stored fraction as the whole-number percentage its control is calibrated in.
// Both slider pairs that exist -- the logo's and the edge fade's -- are
// percentages on screen and fractions on the wire, and they must round the same
// way or the same value reads differently in two groups.
export function percent(fraction) {
  return Math.round((Number(fraction) || 0) * 100);
}

export function elapsed(ms) {
  const total = Math.max(0, Math.floor(Number(ms) / 1000));
  const minutes = String(Math.floor(total / 60)).padStart(2, "0");
  const seconds = String(total % 60).padStart(2, "0");
  return `${minutes}:${seconds}`;
}
