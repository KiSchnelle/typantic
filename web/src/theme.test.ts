import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { afterEach, expect, test } from "vitest";
import { applyTheme, browserStorage, keepTheme, keptTheme, THEMES } from "./theme.ts";

afterEach(() => {
  window.localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});

const css = readFileSync(fileURLToPath(import.meta.resolve("./index.css")), "utf-8");

const refusing = {
  getItem: () => {
    throw new Error("refused");
  },
  setItem: () => {
    throw new Error("refused");
  },
} as unknown as Storage;

// The declarations of the first rule of the style sheet that opens with
// `opening`, one per line, trimmed.
function rule(opening: string): string[] {
  const start = css.indexOf(opening);
  expect(start).toBeGreaterThanOrEqual(0);
  const body = css.slice(start + opening.length, css.indexOf("}", start));
  return body
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line !== "");
}

test("the three themes are System, Light and Dark, in that order", () => {
  expect(THEMES).toEqual([
    ["system", "System"],
    ["light", "Light"],
    ["dark", "Dark"],
  ]);
});

test("the browser keeps each of the three themes, and keeps none at first: System", () => {
  const storage = browserStorage();
  const fresh = keptTheme(storage);

  const read = (["light", "dark", "system"] as const).map((theme) => {
    keepTheme(storage, theme);
    return keptTheme(storage);
  });

  expect(fresh).toBe("system");
  expect(read).toEqual(["light", "dark", "system"]);
  expect(window.sessionStorage.getItem("theme")).toBeNull();
});

test("another word kept reads as System", () => {
  window.localStorage.setItem("theme", "sepia");

  expect(keptTheme(browserStorage())).toBe("system");
});

test("storage that throws, or none, keeps no theme and reads System", () => {
  keepTheme(refusing, "dark");
  keepTheme(null, "dark");

  expect(keptTheme(refusing)).toBe("system");
  expect(keptTheme(null)).toBe("system");
});

test("a browser that refuses its storage gives none", () => {
  const own = Object.getOwnPropertyDescriptor(window, "localStorage")!;
  Object.defineProperty(window, "localStorage", {
    configurable: true,
    get: () => {
      throw new Error("refused");
    },
  });
  try {
    expect(browserStorage()).toBeNull();
  } finally {
    Object.defineProperty(window, "localStorage", own);
  }
});

test("Light and Dark are set on the root, and System takes them off", () => {
  const root = document.documentElement;

  applyTheme(root, "dark");
  const dark = root.getAttribute("data-theme");
  applyTheme(root, "light");
  const light = root.getAttribute("data-theme");
  applyTheme(root, "system");

  expect(dark).toBe("dark");
  expect(light).toBe("light");
  expect(root.hasAttribute("data-theme")).toBe(false);
});

test("under System the style sheet follows the system's setting, and its changes, with the dark colours a chosen Dark has", () => {
  const root = rule(":root {\n");
  const system = rule('@media (prefers-color-scheme: dark) {\n  :root:not([data-theme="light"]) {\n');
  const dark = rule(':root[data-theme="dark"] {\n');
  const light = rule(':root[data-theme="light"] {\n');

  expect(root[0]).toBe("color-scheme: light dark;");
  expect(system.length).toBe(root.length - 1);
  expect(dark).toEqual(["color-scheme: dark;", ...system]);
  expect(light).toEqual(["color-scheme: light;"]);
  expect(css.match(/prefers-color-scheme/g)).toHaveLength(1);
});
