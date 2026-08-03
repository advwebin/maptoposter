// Every element in this UI is built here, never from a string of HTML.
//
// City names, country names, logo filenames and the server's error bodies are
// all text somebody else wrote, and one `${}` inside an innerHTML makes each of
// them executable. There is no sanitiser in this app and there is no need for
// one: textContent cannot be markup. The rule is absolute rather than
// case-by-case because "this particular string is safe" is exactly the judgement
// that goes wrong six months later, in the one place nobody re-reads.

// Set as properties, not attributes: these are the ones the browser keeps a
// live value for, where the attribute is only the initial state.
const PROPERTIES = new Set(["textContent", "className", "value", "disabled", "hidden",
                            "checked", "open", "id", "title"]);

export function el(tag, props = {}, children = []) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "dataset") Object.assign(node.dataset, value);
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else if (PROPERTIES.has(key)) node[key] = value;
    else node.setAttribute(key, value === true ? "" : value);
  }
  const list = Array.isArray(children) ? children : [children];
  node.append(...list.filter((child) => child !== null && child !== undefined
                                        && child !== false && child !== ""));
  return node;
}

// Half of what this file writes sits inside an aria-live region, and assigning
// identical text still counts as a mutation: a screen reader re-reads the whole
// stage list every time the elapsed clock ticks. Guarding the write is the
// difference between a progress list that announces itself four times and one
// that announces itself once per real change.
export function setText(node, value) {
  const next = value === null || value === undefined ? "" : String(value);
  if (node.textContent !== next) node.textContent = next;
}

// A bold lead sentence followed by a body, which is the shape of every §5
// message the server sends. Either half may be empty.
export function message(title, body, className = "") {
  return el("p", { class: className }, [
    title ? el("strong", { textContent: title }) : null,
    title && body ? " " : null,
    body || null,
  ]);
}
