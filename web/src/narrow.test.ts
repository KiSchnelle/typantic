import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { FakeObserver, measured, widths } from "../test/server.ts";
import { barred, covers, fills, NARROW, narrow, unseen, useNarrow } from "./narrow.ts";

// Each test starts from an empty body, whatever a test before it drew there.
beforeEach(() => {
  document.body.replaceChildren();
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.documentElement.style.removeProperty("--bar");
});

test("the narrow width is the one the style sheet's max-sm reads, and the sheet's own narrow rule, which keeps the page clear of the bar, is written at it", () => {
  const window = widths(true);
  const read = (path: string) => readFileSync(fileURLToPath(import.meta.resolve(path)), "utf-8");
  const sheet = read("./index.css");
  const small = /--breakpoint-sm: ([^;]+);/.exec(read("tailwindcss/theme.css"))![1];

  expect(narrow()).toBe(true);
  expect(window.asked).toEqual([NARROW]);
  expect(sheet).not.toContain("--breakpoint");
  expect(NARROW).toBe(`(width < ${small})`);
  const rule = sheet.split(`@media ${NARROW} {`)[1] ?? "";
  expect(rule.trimStart()).toMatch(/^html \{\s*scroll-padding-bottom: var\(--bar, 0px\);/);
});

test("a window that cannot answer the query is not narrow", () => {
  expect(narrow()).toBe(false);
});

test("useNarrow follows the window across 640 px, and lets go of it when it ends", () => {
  const window = widths(false);
  const { result, unmount } = renderHook(() => useNarrow());
  expect(result.current).toBe(false);

  act(() => window.cross(true));
  expect(result.current).toBe(true);
  act(() => window.cross(false));
  expect(result.current).toBe(false);

  unmount();
  expect(window.listeners.size).toBe(0);
});

test("useNarrow is wide where the window cannot answer the query", () => {
  const { result, unmount } = renderHook(() => useNarrow());

  expect(result.current).toBe(false);
  unmount();
});

test("a bar's height is the root's --bar while it is drawn, measured each time it changes", () => {
  measured();
  const bar = document.createElement("div");
  let height = 96;
  Object.defineProperty(bar, "offsetHeight", { get: () => height });
  const root = document.documentElement;

  const done = barred(bar)!;
  const observer = FakeObserver.made[0]!;
  expect(FakeObserver.watched()).toBe(bar);
  observer.resize();
  expect(root.style.getPropertyValue("--bar")).toBe("96px");
  height = 152;
  observer.resize();
  expect(root.style.getPropertyValue("--bar")).toBe("152px");

  done();
  expect(observer.disconnected).toBe(true);
  expect(root.style.getPropertyValue("--bar")).toBe("");
});

test("where the browser cannot measure a bar, no room is kept for it, and the bar's going is told by null", () => {
  const bar = document.createElement("div");

  expect(barred(bar)).toBeUndefined();
  expect(barred(null)).toBeUndefined();
  expect(document.documentElement.style.getPropertyValue("--bar")).toBe("");
});

// An element laid out from `top` to `bottom` in the window, which jsdom does
// not lay out.
function at(element: HTMLElement, top: number, bottom: number): HTMLElement {
  element.getBoundingClientRect = () => ({ top, bottom }) as DOMRect;
  return element;
}

// A bar fixed over the page from `top` down, in the page, with a box above it.
function fixedBar(top: number): { bar: HTMLElement; box: HTMLInputElement; inside: HTMLButtonElement } {
  const bar = at(document.createElement("div"), top, 844);
  bar.style.position = "fixed";
  const inside = document.createElement("button");
  bar.append(inside);
  const box = document.createElement("input");
  document.body.append(box, bar);
  return { bar, box, inside };
}

test("a fixed bar covers an element outside it whose bottom is below its top, and no other", () => {
  const { bar, box, inside } = fixedBar(700);

  expect(covers(bar, at(box, 680, 710))).toBe(true);
  expect(covers(bar, at(box, 660, 700))).toBe(false);
  expect(covers(bar, at(inside, 720, 760))).toBe(false);
  bar.style.position = "static";
  expect(covers(bar, at(box, 680, 710))).toBe(false);
  document.body.replaceChildren();
});

test("a bar that grows over the box that has the focus scrolls the box into view above it; one that covers nothing focused scrolls nothing", () => {
  measured();
  const { bar, box } = fixedBar(700);
  const scrolled: unknown[] = [];
  box.scrollIntoView = (how?: boolean | ScrollIntoViewOptions) => void scrolled.push(how);
  barred(bar);
  const observer = FakeObserver.made[0]!;

  at(box, 600, 640);
  box.focus();
  observer.resize();
  expect(scrolled).toEqual([]);
  at(box, 680, 710);
  observer.resize();
  expect(scrolled).toEqual([{ block: "nearest" }]);
  box.blur();
  observer.resize();
  expect(scrolled).toHaveLength(1);
  document.body.replaceChildren();
});

test("what stands above the window, or at the top of the bar fixed to its bottom or below, is out of what the page shows; with no such bar, at the window's bottom or below", () => {
  const bottom = window.innerHeight;
  const plain = [unseen(-1), unseen(0), unseen(bottom - 1), unseen(bottom)];
  measured();
  const { bar } = fixedBar(700);
  const done = barred(bar)!;

  const over = [unseen(0), unseen(699), unseen(700)];
  bar.style.position = "static";
  const placed = unseen(700);
  bar.style.position = "fixed";
  bar.remove();
  const removed = unseen(700);
  document.body.append(bar);
  const later = fixedBar(600).bar;
  const laterDone = barred(later)!;
  done();
  const kept = unseen(650);
  laterDone();

  expect(plain).toEqual([true, false, false, true]);
  expect(over).toEqual([false, false, true]);
  expect([placed, removed, kept]).toEqual([false, false, true]);
  expect([unseen(700), unseen(bottom)]).toEqual([false, true]);
  document.body.replaceChildren();
});

test("a bar in the page watches the place it stands in, main's child, and not main, whose end follows --bar", () => {
  measured();
  const bar = document.createElement("div");
  const place = document.createElement("section");
  const main = document.createElement("main");
  place.append(bar);
  main.append(place);
  document.body.append(main);

  const done = barred(bar)!;
  expect(FakeObserver.made[0]!.seen).toEqual([bar, place]);
  done();
  document.body.replaceChildren();
});

test("the focus coming to a box the bar covers scrolls the box into view above it, while the bar is drawn", () => {
  measured();
  const { bar, box } = fixedBar(700);
  const scrolled: unknown[] = [];
  box.scrollIntoView = (how?: boolean | ScrollIntoViewOptions) => void scrolled.push(how);
  const done = barred(bar)!;

  at(box, 600, 640).focus();
  expect(scrolled).toEqual([]);
  box.blur();
  at(box, 680, 760).focus();
  expect(scrolled).toEqual([{ block: "nearest" }]);
  box.blur();
  done();
  box.focus();
  expect(scrolled).toHaveLength(1);
  document.body.replaceChildren();
});

test("a place that changes size under the bar scrolls the button that has the focus back into view above it", () => {
  measured();
  const { bar } = fixedBar(700);
  const place = document.createElement("section");
  const main = document.createElement("main");
  const button = at(document.createElement("button"), 600, 630);
  const scrolled: unknown[] = [];
  button.scrollIntoView = (how?: boolean | ScrollIntoViewOptions) => void scrolled.push(how);
  place.append(button, bar);
  main.append(place);
  document.body.append(main);
  barred(bar);
  button.focus();

  at(button, 690, 720);
  FakeObserver.made[0]!.resize();
  expect(scrolled).toEqual([{ block: "nearest" }]);
  document.body.replaceChildren();
});

test("a part that fills the window leaves the rest of the page inert while it stands, and gives back only what it made inert", () => {
  const made = (tag: string, id: string, ...inside: Element[]) => {
    const element = document.createElement(tag);
    element.id = id;
    element.append(...inside);
    return element;
  };
  const held = made("div", "held");
  held.setAttribute("inert", "");
  document.body.append(
    made("aside", "side"),
    made(
      "main",
      "",
      made("p", "before"),
      made("form", "", made("input", "box"), made("div", "part", made("button", "close")), made("p", "after")),
      held,
    ),
  );
  const inert = () => [...document.querySelectorAll("[inert]")].map((each) => each.id || each.tagName.toLowerCase());

  const done = fills(document.getElementById("part")!);
  expect(inert()).toEqual(["side", "before", "box", "after", "held"]);
  expect(document.getElementById("close")!.hasAttribute("inert")).toBe(false);

  done();
  expect(inert()).toEqual(["held"]);
  done();
  expect(inert()).toEqual(["held"]);
  document.body.replaceChildren();
});

// Two parts in a form, each beside its own box, and what is inert, by id.
function twoParts() {
  const part = (id: string) => {
    const element = document.createElement("div");
    element.id = id;
    element.tabIndex = -1;
    return element;
  };
  const first = part("first");
  const second = part("second");
  const field = (box: string, inside: HTMLElement) => {
    const element = document.createElement("div");
    const input = document.createElement("input");
    input.id = box;
    element.append(input, inside);
    return element;
  };
  document.body.append(field("one", first), field("two", second));
  const inert = () => [...document.querySelectorAll("[inert]")].map((each) => each.id || each.firstElementChild!.id);
  return { first, second, inert };
}

test("of two parts that fill the window the newest has it; when it goes the older takes it back with the focus, and when that goes nothing is inert", () => {
  const { first, second, inert } = twoParts();

  const firstDone = fills(first);
  const secondDone = fills(second);
  expect(inert()).toEqual(["one", "two"]);
  expect(first.closest("[inert]")).not.toBeNull();
  expect(second.closest("[inert]")).toBeNull();

  secondDone();
  expect(first.closest("[inert]")).toBeNull();
  expect(second.closest("[inert]")).not.toBeNull();
  expect(document.activeElement).toBe(first);

  firstDone();
  expect(inert()).toEqual([]);
  document.body.replaceChildren();
});

test("an older part that goes first leaves the newest the window; an older part no longer in the page takes nothing back", () => {
  const { first, second, inert } = twoParts();
  const firstDone = fills(first);
  const secondDone = fills(second);

  firstDone();
  expect(second.closest("[inert]")).toBeNull();
  expect(inert()).toEqual(["one", "two"]);
  secondDone();
  expect(inert()).toEqual([]);

  const again = fills(first);
  const last = fills(second);
  first.remove();
  last();
  expect(inert()).toEqual([]);
  again();
  document.body.replaceChildren();
});
