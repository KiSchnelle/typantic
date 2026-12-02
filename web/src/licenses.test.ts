// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { expect, test } from "vitest";
import config from "../vite.config.ts";

// The licence of every package the page's dependencies bring into it, and
// Tailwind's, whose base styles the build writes into the style sheet, ships
// with the package from web/licenses/, named by the package's last part; each
// is the one its npm package carries. Vite writes no helper of its own into
// the script.

const WEB = new URL("../", import.meta.url);

function read(path: string): string {
  return readFileSync(new URL(path, WEB), "utf-8");
}

function needs(manifest: string): string[] {
  const { dependencies = {} } = JSON.parse(read(manifest)) as { dependencies?: Record<string, string> };
  return Object.keys(dependencies);
}

// The packages the page's dependencies bring into it.
function brought(): string[] {
  const found = new Set<string>();
  const left = needs("package.json");
  for (let name = left.pop(); name !== undefined; name = left.pop()) {
    if (!found.has(name)) {
      found.add(name);
      left.push(...needs(`node_modules/${name}/package.json`));
    }
  }
  return [...found].sort();
}

// The packages whose licences ship: those the dependencies bring, and Tailwind.
function licensed(): string[] {
  return [...brought(), "tailwindcss"].sort();
}

function shipped(name: string): string {
  return `${name.split("/").at(-1)}.txt`;
}

test("the page's dependencies bring React, React DOM and scheduler, and the three typefaces", () => {
  expect(brought()).toEqual([
    "@fontsource/ibm-plex-mono",
    "@fontsource/inter",
    "@fontsource/space-grotesk",
    "react",
    "react-dom",
    "scheduler",
  ]);
});

test.each(licensed())("the licence of %s is its package's", (name) => {
  const text = read(`licenses/${shipped(name)}`);

  expect(text).toBe(read(`node_modules/${name}/LICENSE`));
  expect(text).toContain(
    name.startsWith("@fontsource/") ? "SIL Open Font License, Version 1.1" : "MIT License",
  );
});

test("web/licenses holds the licences of the packages the dependencies bring and Tailwind's, and no other", () => {
  const files = readdirSync(new URL("licenses/", WEB)).sort();

  expect(files).toEqual(licensed().map(shipped).sort());
});

test("the build writes no helper of Vite's for preloading modules", () => {
  expect(config.build?.modulePreload).toEqual({ polyfill: false });
});
