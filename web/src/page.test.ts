import { afterEach, expect, test } from "vitest";
import { readPage } from "./page.ts";
import type { PageData } from "./types.ts";

const PAGE: PageData = {
  name: "X",
  version: "0.4.0",
  group: "X.apps",
  machine: "login1.cluster.example",
  brand: { name: "Acme", accent: "#0F766E" },
  mark: "data:image/svg+xml;base64,PHN2Zy8+",
  port: 8800,
  ai_able: ["An AI program does this.", "It does not do that."],
};

function block(text: string, id = "page"): HTMLScriptElement {
  const made = document.createElement("script");
  made.type = "application/json";
  made.id = id;
  made.textContent = text;
  return made;
}

function holding(...children: Node[]): ParentNode {
  const made = document.createElement("div");
  made.append(...children);
  return made;
}

afterEach(() => {
  document.head.querySelector("#page")?.remove();
});

test("the data block the server wrote is read", () => {
  expect(readPage(holding(block(JSON.stringify(PAGE))))).toEqual(PAGE);
});

test("the document's own block is read by default", () => {
  document.head.append(block(JSON.stringify(PAGE)));

  expect(readPage()).toEqual(PAGE);
});

test.each([
  ["no block", holding()],
  ["an empty block", holding(block(""))],
  ["a block of another id", holding(block("{}", "other"))],
])("a page without its block says so: %s", (_, root) => {
  expect(() => readPage(root)).toThrow("the page holds no data block");
});

test("the dev stand-in data block supplies every PageData field, including ai_able", async () => {
  const { readFileSync } = await import("node:fs");
  const { resolve } = await import("node:path");
  const source = readFileSync(resolve(process.cwd(), "vite.config.ts"), "utf8");
  const matched = source.match(/<script type="application\/json" id="page">'\s*\+\s*'([^']+)'/);
  expect(matched?.[1]).toBeDefined();
  const data = readPage(holding(block(matched![1]!)));

  expect(Array.isArray(data.ai_able)).toBe(true);
});
