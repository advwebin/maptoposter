// §7 -- exactly three shortcuts. A tool with three does not need a cheat sheet,
// so there is no shortcuts modal: they live in the export button's tooltip and
// in the ? popover this file fills.
//
// Only two of the three are bound here. ⌘L belongs to the field it names and is
// bound in panel-mapdata.js, next to the input it focuses; a second binding on
// document would preventDefault twice and focus a field that already has focus.

import { el } from "./dom.js";
import { dismissStageNotices } from "./stage.js";
import { closeDrawer } from "./app.js";

// The popover's three lines, and the only place the shortcuts are written down.
const HELP = [
  "⌘↵ / Ctrl+Enter — Export poster",
  "⌘L / Ctrl+L — Focus the city field",
  "Esc — Close the drawer or dismiss a notice",
];

export function mountShortcuts() {
  const id = (name) => document.getElementById(name);

  /* ------------------------------------------------------- the popover */

  // A <details> rather than a dialog: §7 rules out a modal, and this is three
  // lines of text that nothing depends on. index.html supplies the <summary>,
  // so the ? stays where the top bar's chrome puts it.
  const popover = id("help-popover");
  if (popover) {
    popover.replaceChildren(...HELP.map((line) =>
      el("p", { class: "help", textContent: line })));
  }

  const help = id("help");
  const closeHelp = () => {
    if (!help || !help.open) return false;
    help.open = false;
    // Focus goes back to the control that opened it, or it is left inside a
    // popover that is no longer on screen.
    id("help-button")?.focus();
    return true;
  };

  /* ------------------------------------------------------ the shortcuts */

  document.addEventListener("keydown", (event) => {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
      event.preventDefault();
      // The export bar owns the verdict on whether an export may start -- it
      // knows about the disabled reasons and about one already running.
      document.dispatchEvent(new CustomEvent("studio:export"));
      return;
    }
    if (event.key !== "Escape") return;

    // One Escape does one thing, and the innermost owner goes first.
    //
    // logo-drag.js binds Escape on the drag handle to put focus back in the
    // panel, and that keydown bubbles to this listener as well. Dismissing a
    // notice the user was not looking at, because they were leaving an overlay
    // at the other end of the screen, is the one outcome to rule out.
    if (event.target && event.target.id === "poster-logo") return;
    if (closeHelp()) return;
    // §1.3's drawer, closed by app.js because that is where it is opened and
    // where focus has to go back to. It answers whether it acted, so this
    // listener stays the one place that decides what an Escape means.
    if (closeDrawer()) return;
    dismissStageNotices();
  });

  // The ? is a <summary>, so the browser opens and closes it; nothing to bind.
}
