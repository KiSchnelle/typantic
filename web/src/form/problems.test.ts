import { expect, test } from "vitest";
import { described, RESIZE, setting } from "../../test/described.ts";
import { before, counting, place, placed, spelled } from "./problems.ts";
import { read } from "./read.ts";
import type { Draft, Entry } from "./state.ts";

const FORM = read(RESIZE);
const NONE = new Map<string, Entry>();

test.each([
  [["width"], { name: "width", at: "1" }],
  [["folder", 0], { name: "folder", at: "0" }],
  [[], null],
  [["height"], null],
  [[0], null],
])("the path %j lands on %j", (path, spot) => {
  expect(place(FORM, NONE, path)).toEqual(spot);
});

test("a path names a setting by any of its keys or its name, and only one that is drawn", () => {
  const form = read(
    described(
      { "image-size": { type: "integer" }, k: { const: "k", default: "k" } },
      { "image-size": { keys: ["image-size", "size"] } },
    ),
  );
  form.fields[0]!.keys.push("image_size");

  expect(["image-size", "size", "image_size", "k"].map((key) => place(form, NONE, [key])?.name ?? null)).toEqual([
    "image-size",
    "image-size",
    "image-size",
    null,
  ]);
});

test("any path below a root model's value lands on it, deep where its drafts reach", () => {
  const form = read({
    version: 1,
    root: true,
    schema: { type: "array", items: { type: "integer" } },
    settings: { root: setting() },
  });
  const rows = new Map<string, Entry>([
    ["root", { draft: { kind: "rows", rows: [{ kind: "text", text: "1" }] }, origin: "typed" }],
  ]);

  expect(place(form, NONE, [3])).toEqual({ name: "root", at: "0" });
  expect(place(form, rows, [0])).toEqual({ name: "root", at: "0-r0" });
  expect(place(form, NONE, [])).toBeNull();
});

const DEEP = read(
  described(
    {
      boxes: { type: "array", items: { $ref: "#/$defs/Box" } },
      size: { type: "array", prefixItems: [{ type: "integer" }, { type: "integer" }] },
      labels: { type: "object", additionalProperties: { type: "integer" } },
      window: { $ref: "#/$defs/Box" },
      limit: { anyOf: [{ type: "integer" }, { type: "array", items: { type: "integer" } }, { type: "null" }] },
      shape: {
        oneOf: [{ $ref: "#/$defs/Circle" }],
        discriminator: { propertyName: "kind", mapping: { circle: "#/$defs/Circle" } },
      },
      cache: { enum: ["a", "b"] },
    },
    {
      window: {
        settings: {
          width: setting({ keys: ["width", "w"] }),
          height: setting({ keys: ["height"] }),
          key: setting({ keys: ["key"], secret: true }),
        },
      },
    },
    {
      Box: { type: "object", title: "Box", properties: { width: { type: "integer" }, height: { type: "integer" } } },
      Circle: { type: "object", title: "Circle", properties: { kind: { const: "circle" }, radius: { type: "number" } } },
    },
  ),
);

const text = (value: string): Draft => ({ kind: "text", text: value });

const SET = new Map<string, Entry>(
  (
    [
      ["boxes", { kind: "rows", rows: [{ kind: "object", entries: [] }, { kind: "object", entries: [["width", text("1")]] }] }],
      ["labels", { kind: "pairs", pairs: [{ key: "a", value: text("1") }, { key: "b", value: text("x") }] }],
      ["window", { kind: "object", entries: [["height", text("1")]] }],
      ["limit", { kind: "choice", chosen: "a list", drafts: [["a list", { kind: "rows", rows: [text("1"), text("2")] }]] }],
      ["shape", { kind: "choice", chosen: "circle", drafts: [["circle", { kind: "object", entries: [] }]] }],
    ] as [string, Draft][]
  ).map(([name, draft]) => [name, { draft, origin: "typed" }]),
);

test.each([
  [["boxes", 1, "width"], "0-r1-f0"],
  [["boxes", 1], "0-r1"],
  [["boxes", 5, "width"], "0"],
  [["boxes", -1, "width"], "0"],
  [["boxes", 0.5, "width"], "0"],
  [["boxes", "x"], "0"],
  [["size", 1], "1-s1"],
  [["size", -1], "1"],
  [["size", 0.5], "1"],
  [["size", 2], "1"],
  [["labels", "b"], "2-p1"],
  [["labels", "c"], "2"],
  [["window", "w"], "3-f0"],
  [["window", "height"], "3-f1"],
  [["window", "depth"], "3"],
  [["window", "key", "x"], "3-f2"],
  [["limit", "list[int]", 1], "4-k-r1"],
  [["limit", 0], "4-k-r0"],
  [["limit", "int"], "4-k"],
  [["shape", "circle", "radius"], "5-k-f1"],
  [["shape", "radius"], "5-k-f1"],
  [["shape", "tagged-union[Circle,Square]", "circle", "radius"], "5-k-f1"],
  [["shape", "tagged-union[Circle,Square]", "circle", "side"], "5-k"],
  [["cache", "x"], "6"],
])("the path %j walks the drafts down to %s", (path, at) => {
  expect(place(DEEP, SET, path)?.at).toBe(at);
});

test("a path walks the drafts an unset setting shows, and stops at a choice with nothing chosen", () => {
  const unset = read(
    described({
      sizes: { type: "array", items: { type: "integer" }, default: [1, 2] },
      cache: { enum: ["a"] },
      limit: { anyOf: [{ type: "integer" }, { type: "null" }] },
    }),
  );
  const odd = new Map<string, Entry>([
    ["limit", { draft: { kind: "choice", chosen: "text", drafts: [] }, origin: "typed" }],
  ]);

  expect(place(unset, NONE, ["sizes", 1])?.at).toBe("0-r1");
  expect(place(unset, NONE, ["cache", "a"])?.at).toBe("1");
  expect(place(unset, odd, ["limit", 1])?.at).toBe("2");
  expect(place(DEEP, NONE, ["window", "height"])?.at).toBe("3-f1");
  expect(place(DEEP, NONE, ["labels", "a"])?.at).toBe("2");
});

test("a draft that is not its control's stops the walk at its box", () => {
  const odd = new Map<string, Entry>(
    (
      [
        ["boxes", { kind: "json", text: "[]" }],
        ["labels", { kind: "json", text: "{}" }],
        ["window", { kind: "json", text: "{}" }],
        ["limit", { kind: "json", text: "[]" }],
      ] as [string, Draft][]
    ).map(([name, draft]) => [name, { draft, origin: "typed" }]),
  );

  expect(["boxes", "labels", "window", "limit"].map((name) => place(DEEP, odd, [name, 0])?.at)).toEqual([
    "0",
    "2",
    "3",
    "4",
  ]);
  const named = read(described({ token: { type: "string" } }, { token: { secret: true } }));
  expect(place(named, NONE, ["token", "x"])).toEqual({ name: "token", at: "0" });
});

test("problems and notices are placed by their paths", () => {
  const problem = { path: ["width"], kind: "greater_than_equal", message: "too small" };
  const lost = { path: [], kind: "value_error", message: "Value error, no" };
  const notice = { path: ["out"], control: ["folder"], message: "dropped: it does not count" };

  expect(placed(FORM, NONE, [problem, lost])).toEqual([
    { found: problem, at: { name: "width", at: "1" } },
    { found: lost, at: null },
  ]);
  expect(placed(FORM, NONE, [notice])).toEqual([{ found: notice, at: { name: "out", at: "2" } }]);
});

test("a path is spelled with dots, and a sentence lists with commas and and", () => {
  expect(spelled(["files", 1, "name"])).toBe("files.1.name");
  expect([0, 1, 2].map((at) => before(at, 3))).toEqual(["", ", ", " and "]);
  expect([0, 1].map((at) => before(at, 2))).toEqual(["", " and "]);
});

test("the line counts the problems and links each path on a setting once", () => {
  const at = (path: (string | number)[], where: string | null) => ({
    found: { path, kind: "k", message: "m" },
    at: where === null ? null : { name: where, at: where },
  });

  expect(counting([at(["width"], "width")])).toEqual({
    count: "1 problem",
    paths: [{ label: "width", at: { name: "width", at: "width" } }],
  });
  expect(
    counting([at(["files", 1], "files"), at(["size"], "size"), at(["size"], "size"), at([], null)]),
  ).toEqual({
    count: "4 problems",
    paths: [
      { label: "files.1", at: { name: "files", at: "files" } },
      { label: "size", at: { name: "size", at: "size" } },
    ],
  });
});

test("a path lands only on a setting that counts, at the top and in a framed box", () => {
  const form = read(
    described(
      { mode: { enum: ["all", "older"], default: "all" }, days: { type: "integer" }, inner: { $ref: "#/$defs/Inner" } },
      {
        days: { applies_when: [{ mode: ["older"] }] },
        inner: { settings: { mode: setting({ keys: ["mode"] }), days: setting({ keys: ["days"], applies_when: [{ mode: ["older"] }] }) } },
      },
      { Inner: { type: "object", properties: { mode: { enum: ["all", "older"], default: "all" }, days: { type: "integer" } } } },
    ),
  );
  const older = new Map<string, Entry>([
    ["mode", { draft: { kind: "select", value: "older" }, origin: "typed" }],
    ["inner", { draft: { kind: "object", entries: [["mode", { kind: "select", value: "older" }]] }, origin: "typed" }],
  ]);

  expect(place(form, NONE, ["days"])).toBeNull();
  expect(place(form, NONE, ["inner", "days"])?.at).toBe("2");
  expect(place(form, older, ["days"])?.at).toBe("1");
  expect(place(form, older, ["inner", "days"])?.at).toBe("2-f1");
});
