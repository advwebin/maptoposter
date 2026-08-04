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

// Never fight the user for the field they are typing in: the echo being applied
// may already be a keystroke behind what is on their screen. Every panel that
// renders an input from the server's settings echo needs exactly this rule, and
// three copies of it would be three chances to leave one of them out.
export function setValue(node, value) {
  const next = value === null || value === undefined ? "" : String(value);
  if (node === document.activeElement || node.value === next) return;
  node.value = next;
}

// A segmented control: a radiogroup of buttons where the arrows move the
// selection and Tab leaves the group (§7). Three of these exist -- roads, size
// units, title block -- and a second implementation of the roving tabindex is a
// second place for it to be subtly wrong.
//
// `options` is [[value, label], ...]; `render(value)` is called from the owning
// panel's render pass, because the selection is the server's echo, not a fact
// this widget is allowed to keep for itself.
export function segmented({ id, label, options, onSelect }) {
  const index = (value) => options.findIndex(([key]) => key === value);

  const pick = (value) => {
    onSelect(value);
    // Arrowing to an option has to take focus with it, or the next arrow key
    // starts from wherever focus was left behind.
    const button = buttons[index(value)];
    if (button && document.activeElement !== button) button.focus();
  };

  const keys = (event, value) => {
    const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    pick(options[(index(value) + step + options.length) % options.length][0]);
  };

  const buttons = options.map(([value, text]) => el("button", {
    type: "button", role: "radio", "aria-checked": "false", tabindex: "-1",
    dataset: { value }, textContent: text,
    onclick: () => onSelect(value),
    onkeydown: (event) => keys(event, value),
  }));

  return {
    node: el("div", { id, class: "segmented", role: "radiogroup",
                      "aria-label": label }, buttons),
    buttons,
    render(value) {
      buttons.forEach((button, position) => {
        const selected = options[position][0] === value;
        button.setAttribute("aria-checked", String(selected));
        // One tab stop for the whole group, and it is the selected option.
        button.setAttribute("tabindex", selected ? "0" : "-1");
      });
    },
  };
}

// A slider, a number input and a mono readout over one whole-number percentage.
// Four of these exist -- logo width and opacity (§2.5), edge-fade height and
// opacity (§2.4) -- and every one of them is a percentage the server stores as a
// fraction. One implementation, for the same reason segmented() is one: the
// half-typed-number rule below is subtle, and three more copies of it are three
// more chances to leave it out.
//
// `caption(value)` writes the readout; `onCommit(value)` receives the percentage
// and is what converts and posts it. Nothing here remembers the value -- render()
// is called from the owning panel's pass, off the server's echo.
export function sliderPair({ id, label, low, high, caption, ariaLabel, onCommit }) {
  const bound = (value) => Math.min(high, Math.max(low, value));

  const out = el("output", { id: `${id}-value`, class: "num" });
  const range = el("input", { id, type: "range",
                              min: String(low), max: String(high) });
  const number = el("input", { id: `${id}-number`, class: "num", type: "number",
                               min: String(low), max: String(high),
                               "aria-label": ariaLabel });
  const row = el("div", { class: "slider-row" }, [
    el("label", { class: "field-label", for: id, textContent: label }), out,
  ]);

  const sync = (raw) => {
    const value = bound(Math.round(Number(raw)));
    range.value = String(value);
    number.value = String(value);
    setText(out, caption(value));
    onCommit(value);
  };
  range.addEventListener("input", (event) => sync(event.target.value));
  // On change, not input: a number field is half-typed for as long as it takes
  // to type "40", and 4 is a size the poster would be re-rendered at.
  number.addEventListener("change", (event) => {
    if (event.target.value !== "") sync(event.target.value);
  });

  return {
    nodes: [row, range, number],
    range,
    number,
    render(value) {
      const shown = bound(value);
      setValue(range, shown);
      setValue(number, shown);
      setText(out, caption(shown));
    },
    // §4.7: a disabled control carries its reason, and it carries it on both
    // halves -- the number input is the one a keyboard reaches first.
    disable(off, reason = "") {
      [range, number].forEach((node) => {
        node.disabled = off;
        node.title = off ? reason : "";
      });
    },
  };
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
