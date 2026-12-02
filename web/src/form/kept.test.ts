import { afterEach, expect, test } from "vitest";
import { againName, cloneName, command, keepForm, readKept } from "./kept.ts";
import { EMPTY, type Kept } from "./state.ts";

const RESIZE = command("imgtool", ["resize"]);
const KEPT: Kept = {
  typed: {
    width: { kind: "text", text: "640" },
    on: { kind: "check", value: true },
    cache: { kind: "select", value: null },
    extra: { kind: "json", text: "[1" },
    none: { kind: "nothing" },
    sizes: { kind: "rows", rows: [{ kind: "text", text: "1" }] },
    labels: { kind: "pairs", pairs: [{ key: "__proto__", value: { kind: "text", text: "2" } }] },
    window: { kind: "object", entries: [["low", { kind: "text", text: "1" }]] },
    limit: { kind: "choice", chosen: "text", drafts: [["text", { kind: "text", text: "a" }]] },
  },
  cleared: { holiday: ["out"], lab: [] },
};

afterEach(() => {
  window.sessionStorage.clear();
});

test("a command's form is kept under its tool and words", () => {
  expect(command("imgtool", ["resize"])).toBe('["imgtool","resize"]');
  expect(command("imgtool", [])).toBe('["imgtool"]');
});

test("the form that runs a job again is kept under the job, apart from every command's", () => {
  keepForm(window.sessionStorage, againName("20261119-140212-8c97"), KEPT);

  expect(againName("20261119-140212-8c97")).toBe('{"again":"20261119-140212-8c97"}');
  expect(againName("resize")).not.toBe(command("again", ["resize"]));
  expect(readKept(window.sessionStorage, againName("20261119-140212-8c97"))).toEqual(KEPT);
  expect(readKept(window.sessionStorage, RESIZE)).toEqual(EMPTY);
});

test("a command's form filled from a job is kept under the job and the command, apart from the command's own and the job's run again", () => {
  const clone = cloneName("20261119-140212-8c97", "imgtool", ["resize"]);
  keepForm(window.sessionStorage, clone, KEPT);

  expect(clone).toBe('{"from":"20261119-140212-8c97","command":["imgtool","resize"]}');
  expect(new Set([clone, againName("20261119-140212-8c97"), RESIZE]).size).toBe(3);
  expect(readKept(window.sessionStorage, clone)).toEqual(KEPT);
  expect(readKept(window.sessionStorage, RESIZE)).toEqual(EMPTY);
});

test("the tab keeps each command's form and gives it back", () => {
  keepForm(window.sessionStorage, RESIZE, KEPT);
  keepForm(window.sessionStorage, command("imgtool", ["wait"]), EMPTY);

  expect(readKept(window.sessionStorage, RESIZE)).toEqual(KEPT);
  expect(readKept(window.sessionStorage, command("imgtool", ["wait"]))).toEqual(EMPTY);
  expect(readKept(window.sessionStorage, command("imgtool", ["fail"]))).toEqual(EMPTY);
  expect(Object.keys(JSON.parse(window.sessionStorage.getItem("drafts")!))).toEqual([
    RESIZE,
    '["imgtool","wait"]',
  ]);
});

test.each([
  ["no JSON", "{"],
  ["no mapping", "[1]"],
  ["a form that is no mapping", JSON.stringify({ [RESIZE]: 1 })],
  ["typed drafts that are no mapping", JSON.stringify({ [RESIZE]: { typed: [], cleared: {} } })],
  ["a draft of no kind", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "x" } }, cleared: {} } })],
  ["a draft that is no mapping", JSON.stringify({ [RESIZE]: { typed: { a: 1 }, cleared: {} } })],
  ["a text that is none", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "text" } }, cleared: {} } })],
  ["a check of no boolean", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "check", value: 1 } }, cleared: {} } })],
  ["a select of no value", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "select" } }, cleared: {} } })],
  ["a JSON box of no text", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "json", text: 1 } }, cleared: {} } })],
  ["rows that are no list", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "rows", rows: {} } }, cleared: {} } })],
  ["a row that is no draft", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "rows", rows: [1] } }, cleared: {} } })],
  ["pairs that are no list", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "pairs", pairs: 1 } }, cleared: {} } })],
  ["a pair that is no mapping", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "pairs", pairs: [1] } }, cleared: {} } })],
  ["a pair of no key", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "pairs", pairs: [{ key: 1, value: { kind: "nothing" } }] } }, cleared: {} } })],
  ["a pair of no draft", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "pairs", pairs: [{ key: "k", value: 1 }] } }, cleared: {} } })],
  ["entries that are no list", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "object", entries: {} } }, cleared: {} } })],
  ["an entry that is no pair", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "object", entries: [["k"]] } }, cleared: {} } })],
  ["an entry that is no list", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "object", entries: [1] } }, cleared: {} } })],
  ["an entry of no name", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "object", entries: [[1, { kind: "nothing" }]] } }, cleared: {} } })],
  ["an entry of no draft", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "object", entries: [["k", 1]] } }, cleared: {} } })],
  ["a choice of no kind chosen", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "choice", chosen: 1, drafts: [] } }, cleared: {} } })],
  ["a choice's drafts that are no list", JSON.stringify({ [RESIZE]: { typed: { a: { kind: "choice", chosen: "a", drafts: {} } }, cleared: {} } })],
  ["cleared that is no mapping", JSON.stringify({ [RESIZE]: { typed: {}, cleared: 1 } })],
  ["cleared that is none", JSON.stringify({ [RESIZE]: { typed: {}, cleared: null } })],
  ["cleared as one project and its names", JSON.stringify({ [RESIZE]: { typed: {}, cleared: { project: "a", names: [] } } })],
  ["cleared names that are no list", JSON.stringify({ [RESIZE]: { typed: {}, cleared: { a: "out" } } })],
  ["cleared names of no text", JSON.stringify({ [RESIZE]: { typed: {}, cleared: { a: [1] } } })],
])("a kept form of another shape is left out: %s", (_, text) => {
  window.sessionStorage.setItem("drafts", text);

  expect(readKept(window.sessionStorage, RESIZE)).toEqual(EMPTY);
});

test("a tab without storage, or whose storage is refused, keeps no drafts", () => {
  const refusing = {
    getItem: () => {
      throw new Error("refused");
    },
    setItem: () => {
      throw new Error("refused");
    },
  } as unknown as Storage;

  keepForm(refusing, RESIZE, KEPT);
  keepForm(null, RESIZE, KEPT);

  expect(readKept(refusing, RESIZE)).toEqual(EMPTY);
  expect(readKept(null, RESIZE)).toEqual(EMPTY);
});
