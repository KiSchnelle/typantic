// The page under 640 px of width: whether the window is that narrow, followed
// as it changes; the bar fixed to the bottom of the window there, whose
// height the page keeps clear of, and whether what stands at a height is out
// of the part of the window the page shows above it; and what fills the
// window there, while which the rest of the page is inert.

import { useSyncExternalStore } from "react";

// The width under which the page is one column, as the style sheet's `max-sm:`
// reads it: 40rem, 640 px.
export const NARROW = "(width < 40rem)";

function asked(view: Window): MediaQueryList | null {
  return typeof view.matchMedia === "function" ? view.matchMedia(NARROW) : null;
}

// Whether the window is under 640 px; not where the browser cannot tell.
export function narrow(view: Window = window): boolean {
  return asked(view)?.matches ?? false;
}

function follow(changed: () => void): () => void {
  const list = asked(window);
  list?.addEventListener("change", changed);
  return () => list?.removeEventListener("change", changed);
}

// Whether the window is under 640 px, drawn again each time that changes.
export function useNarrow(): boolean {
  return useSyncExternalStore(follow, () => narrow());
}

// Whether a bar fixed over the page covers some of an element outside it.
export function covers(bar: HTMLElement, element: Element): boolean {
  return (
    getComputedStyle(bar).position === "fixed" &&
    !bar.contains(element) &&
    element.getBoundingClientRect().bottom > bar.getBoundingClientRect().top
  );
}

// The bar `barred` holds, while one is drawn.
let held: HTMLElement | null = null;

// Whether what stands at `top` is out of the part of the window the page
// shows: above the window's top, or at the top of a bar fixed to its bottom or
// below, else at the window's bottom or below.
export function unseen(top: number, view: Window = window): boolean {
  const bar = held?.isConnected === true && getComputedStyle(held).position === "fixed" ? held : null;
  const end = bar === null ? view.innerHeight : bar.getBoundingClientRect().top;
  return top < 0 || top >= end;
}

// The bar fixed to the bottom of the window, as a ref: while it is drawn, its
// height is the root's `--bar`, by which the page ends above it and a field
// the focus goes to is scrolled into view above it. The element that has the
// focus is scrolled back into view above the bar each time it is covered: as
// the focus comes to it, which brings a box taller than a line in whole, as
// the bar grows over it, when a line of what cannot be sent joins the bar
// while the person types, and as the place the bar stands in changes size,
// when a line added or a box grown above it or in it moves it down. Where the
// browser cannot measure the bar, the page keeps no room for it, and is
// handed null when the bar goes.
export function barred(bar: HTMLElement | null): (() => void) | undefined {
  if (bar === null || typeof ResizeObserver !== "function") {
    return undefined;
  }
  const page = bar.ownerDocument;
  const root = page.documentElement;
  held = bar;
  const clear = () => {
    const focused = page.activeElement;
    if (focused !== null && focused !== page.body && covers(bar, focused)) {
      focused.scrollIntoView({ block: "nearest" });
    }
  };
  const measured = new ResizeObserver(() => {
    root.style.setProperty("--bar", `${bar.offsetHeight}px`);
    clear();
  });
  measured.observe(bar);
  // The place is main's child that holds the bar. main is not watched: it
  // ends above the bar by `--bar`, so it changes size as `--bar` is set.
  const place = bar.closest("main > *");
  if (place !== null) {
    measured.observe(place);
  }
  page.addEventListener("focusin", clear);
  return () => {
    measured.disconnect();
    page.removeEventListener("focusin", clear);
    root.style.removeProperty("--bar");
    if (held === bar) {
      held = null;
    }
  };
}

// Every element of the page outside `part` made inert; the function returned
// gives back only what this made inert.
function around(part: HTMLElement): () => void {
  const made: Element[] = [];
  const body = part.ownerDocument.body;
  for (let at: Element = part; at !== body; at = at.parentElement!) {
    for (const other of at.parentElement!.children) {
      if (other !== at && !other.hasAttribute("inert")) {
        other.setAttribute("inert", "");
        made.push(other);
      }
    }
  }
  return () => {
    for (const each of made.splice(0)) {
      each.removeAttribute("inert");
    }
  };
}

// The parts that stand filling the window, the newest last.
const standing: { part: HTMLElement; give: () => void }[] = [];

// A part that stands over the page, as the path dialog does and a file's
// preview does under 640 px: while it stands, every element of the page
// outside it is inert, so that Tab and a screen reader stay in it and nothing
// hidden under it takes the focus. One part has the window at a time, the
// newest: of two that stand, the one filled last, drawn over the other, takes
// it from the other. The function returned gives the
// rest back, and gives back only what this made inert; where the part had
// the window and an older one still stands in the page, the older takes it
// back, and the focus with it.
export function fills(part: HTMLElement): () => void {
  standing.at(-1)?.give();
  const filling = { part, give: around(part) };
  standing.push(filling);
  return () => {
    const at = standing.indexOf(filling);
    if (at === -1) {
      return;
    }
    standing.splice(at, 1);
    filling.give();
    const older = standing.at(-1);
    if (at === standing.length && older?.part.isConnected === true) {
      older.give = around(older.part);
      older.part.focus();
    }
  };
}
