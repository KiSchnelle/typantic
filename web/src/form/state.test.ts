import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, test } from "vitest";
import { described, RESIZE, setting } from "../../test/described.ts";
import { given } from "./body.ts";
import { control, read, type Control, type Fallback, type Field } from "./read.ts";
import type { Description, JsonValue } from "../types.ts";
import {
  blank,
  boxed,
  current,
  emptiable,
  EMPTY,
  emptyText,
  entries,
  fill,
  fits,
  fresh,
  freshKind,
  kindFor,
  parsed,
  put,
  replaced,
  reset,
  setIn,
  start,
  typed,
  under,
  withoutEmptyLines,
  type Draft,
  type Kept,
} from "./state.ts";

const FORM = read(
  described(
    {
      name: { type: "string" },
      count: { type: "integer" },
      on: { type: "boolean" },
      cache: { enum: ["none", "disk"] },
      sizes: { type: "array", items: { type: "integer" } },
    },
    {},
  ),
);
const [NAME, COUNT, ON, CACHE, SIZES] = FORM.fields as [Field, Field, Field, Field, Field];

const TEXT: Control = { kind: "text", path: null, format: null };
const NUMBER: Control = { kind: "number" };
const DEFS = {
  Box: {
    type: "object",
    title: "Box",
    properties: { width: { type: "integer" }, label: { type: "string", default: "a" }, key: { type: "string", writeOnly: true } },
  },
  Circle: { type: "object", title: "Circle", properties: { kind: { const: "circle" }, radius: { type: "number" } } },
  Square: { type: "object", title: "Square", properties: { kind: { const: "square" }, side: { type: "number" } } },
};
const BOX = control({ $ref: "#/$defs/Box" }, DEFS);
const SHAPE = control(
  {
    oneOf: [{ $ref: "#/$defs/Circle" }, { $ref: "#/$defs/Square" }],
    discriminator: { propertyName: "kind", mapping: { circle: "#/$defs/Circle", square: "#/$defs/Square" } },
  },
  DEFS,
);
const LIMIT = control({ anyOf: [{ type: "integer" }, { type: "string" }, { type: "null" }] }, {});
const PAIR = control({ type: "array", prefixItems: [{ type: "integer" }, { type: "string" }] }, {});
const LABELS = control({ type: "object", additionalProperties: { type: "integer" } }, {});

test.each([
  [TEXT, "photos", { kind: "text", text: "photos" }],
  [TEXT, 5, { kind: "json", text: "5" }],
  [NUMBER, 1024, { kind: "text", text: "1024" }],
  [NUMBER, 1.5e300, { kind: "text", text: "1.5e+300" }],
  [NUMBER, "1024", { kind: "json", text: '"1024"' }],
  [{ kind: "check" }, true, { kind: "check", value: true }],
  [{ kind: "check" }, "yes", { kind: "json", text: '"yes"' }],
  [CACHE.control, "disk", { kind: "select", value: "disk" }],
  [CACHE.control, "tape", { kind: "json", text: '"tape"' }],
  [{ kind: "nothing" }, null, { kind: "nothing" }],
  [{ kind: "nothing" }, 0, { kind: "json", text: "0" }],
  [{ kind: "json" }, { a: [1] }, { kind: "json", text: '{"a":[1]}' }],
  [SIZES.control, [1, "2"], { kind: "rows", rows: [{ kind: "text", text: "1" }, { kind: "json", text: '"2"' }] }],
  [SIZES.control, 3, { kind: "json", text: "3" }],
  [PAIR, [1, ""], { kind: "rows", rows: [{ kind: "text", text: "1" }, { kind: "text", text: "" }] }],
  [PAIR, [1], { kind: "json", text: "[1]" }],
  [PAIR, "x", { kind: "json", text: '"x"' }],
  [LABELS, { a: 1 }, { kind: "pairs", pairs: [{ key: "a", value: { kind: "text", text: "1" } }] }],
  [LABELS, [1], { kind: "json", text: "[1]" }],
  [BOX, { label: "", width: 2 }, { kind: "object", entries: [["label", { kind: "json", text: '""' }], ["width", { kind: "text", text: "2" }]] }],
  [BOX, { width: 2, key: "k" }, { kind: "object", entries: [["width", { kind: "text", text: "2" }]] }],
  [BOX, { width: 2, depth: 1 }, { kind: "json", text: '{"width":2,"depth":1}' }],
  [BOX, null, { kind: "json", text: "null" }],
  [LIMIT, null, { kind: "choice", chosen: "nothing", drafts: [["nothing", { kind: "nothing" }]] }],
  [LIMIT, "all", { kind: "choice", chosen: "text", drafts: [["text", { kind: "text", text: "all" }]] }],
  [LIMIT, 5, { kind: "choice", chosen: "a number", drafts: [["a number", { kind: "text", text: "5" }]] }],
  [LIMIT, true, { kind: "json", text: "true" }],
  [
    SHAPE,
    { kind: "square", side: 2 },
    {
      kind: "choice",
      chosen: "square",
      drafts: [["square", { kind: "object", entries: [["kind", { kind: "select", value: "square" }], ["side", { kind: "text", text: "2" }]] }]],
    },
  ],
  [SHAPE, { kind: "oval" }, { kind: "json", text: '{"kind":"oval"}' }],
  [SHAPE, ["square"], { kind: "json", text: '["square"]' }],
])("a value fills %j where its box shows it, else a JSON box holds it", (where, value, draft) => {
  expect(fill(where as Control, value)).toEqual(draft);
});

test("at a setting an empty text is no box's value, and a framed box's settings are set there", () => {
  expect(fill(TEXT, "", true)).toEqual({ kind: "json", text: '""' });
  expect(fill(TEXT, "")).toEqual({ kind: "text", text: "" });
  const choice = control({ anyOf: [{ type: "boolean" }, { type: "array" }, { $ref: "#/$defs/Box" }] }, DEFS);
  expect(fill(choice, [true])).toMatchObject({ chosen: "a list" });
  expect(fill(choice, { width: 1 })).toMatchObject({ chosen: "Box" });
  expect(fill(choice, false)).toMatchObject({ chosen: "on or off" });
});

test("a new draft is empty: boxes, rows, a framed box; a select at its first value, a choice at its first kind with its tags", () => {
  expect([TEXT, NUMBER, { kind: "check" }, CACHE.control, { kind: "nothing" }, { kind: "json" }].map((each) => fresh(each as Control))).toEqual([
    { kind: "text", text: "" },
    { kind: "text", text: "" },
    { kind: "check", value: false },
    { kind: "select", value: "none" },
    { kind: "nothing" },
    { kind: "json", text: "" },
  ]);
  expect([SIZES.control!, PAIR, LABELS, BOX].map(fresh)).toEqual([
    { kind: "rows", rows: [] },
    { kind: "rows", rows: [{ kind: "text", text: "" }, { kind: "text", text: "" }] },
    { kind: "pairs", pairs: [] },
    { kind: "object", entries: [] },
  ]);
  expect(fresh(SHAPE)).toEqual({
    kind: "choice",
    chosen: "circle",
    drafts: [["circle", { kind: "object", entries: [["kind", { kind: "select", value: "circle" }]] }]],
  });
  expect(fresh(LIMIT)).toEqual({ kind: "choice", chosen: "nothing", drafts: [["nothing", { kind: "nothing" }]] });
  expect(freshKind({ label: "a number", control: NUMBER, tags: [] })).toEqual({ kind: "text", text: "" });
});

test("a choice's kind for a value: by its tags, else by the kind of value its box gives", () => {
  const kinds = SHAPE.kind === "choice" ? SHAPE.kinds : [];
  const any = control({ anyOf: [{ type: "boolean" }, { type: "object", additionalProperties: {} }, { enum: ["a"] }] }, {});
  const others = any.kind === "choice" ? any.kinds : [];

  expect(kindFor(kinds, { kind: "square" })?.label).toBe("square");
  expect(kindFor(kinds, { side: 1 })).toBeUndefined();
  expect(kindFor(kinds, "square")).toBeUndefined();
  expect(kindFor(others, true)?.label).toBe("on or off");
  expect(kindFor(others, {})?.label).toBe("a mapping");
  expect(kindFor(others, "a")?.label).toBe("text");
  expect(kindFor(others, "b")).toBeUndefined();
});

test("a draft fits a control that shows it; a JSON box fits any, and no draft fits no control", () => {
  const fitting: [Control | null, Draft, boolean][] = [
    [TEXT, { kind: "text", text: "a" }, true],
    [NUMBER, { kind: "text", text: "a" }, true],
    [{ kind: "check" }, { kind: "text", text: "a" }, false],
    [{ kind: "check" }, { kind: "check", value: true }, true],
    [TEXT, { kind: "check", value: true }, false],
    [CACHE.control, { kind: "select", value: "disk" }, true],
    [CACHE.control, { kind: "select", value: "tape" }, false],
    [TEXT, { kind: "select", value: "disk" }, false],
    [SIZES.control, { kind: "json", text: "[" }, true],
    [null, { kind: "json", text: "1" }, false],
    [{ kind: "nothing" }, { kind: "nothing" }, true],
    [TEXT, { kind: "nothing" }, false],
    [SIZES.control, { kind: "rows", rows: [{ kind: "text", text: "1" }] }, true],
    [SIZES.control, { kind: "rows", rows: [{ kind: "check", value: true }] }, false],
    [PAIR, { kind: "rows", rows: [{ kind: "text", text: "1" }, { kind: "text", text: "a" }] }, true],
    [PAIR, { kind: "rows", rows: [{ kind: "text", text: "1" }] }, false],
    [PAIR, { kind: "rows", rows: [{ kind: "check", value: true }, { kind: "text", text: "a" }] }, false],
    [TEXT, { kind: "rows", rows: [] }, false],
    [LABELS, { kind: "pairs", pairs: [{ key: "a", value: { kind: "text", text: "1" } }] }, true],
    [LABELS, { kind: "pairs", pairs: [{ key: "a", value: { kind: "nothing" } }] }, false],
    [TEXT, { kind: "pairs", pairs: [] }, false],
    [BOX, { kind: "object", entries: [["width", { kind: "text", text: "1" }]] }, true],
    [BOX, { kind: "object", entries: [["depth", { kind: "text", text: "1" }]] }, false],
    [BOX, { kind: "object", entries: [["key", { kind: "text", text: "1" }]] }, false],
    [TEXT, { kind: "object", entries: [] }, false],
    [LIMIT, { kind: "choice", chosen: "text", drafts: [["text", { kind: "text", text: "a" }], ["nothing", { kind: "nothing" }]] }, true],
    [LIMIT, { kind: "choice", chosen: "a list", drafts: [] }, false],
    [LIMIT, { kind: "choice", chosen: "text", drafts: [["a list", { kind: "rows", rows: [] }]] }, false],
    [LIMIT, { kind: "choice", chosen: "text", drafts: [["nothing", { kind: "check", value: true }]] }, false],
    [TEXT, { kind: "choice", chosen: "text", drafts: [] }, false],
  ];

  expect(fitting.map(([where, draft]) => fits(where, draft))).toEqual(fitting.map(([, , fit]) => fit));
});

test("an unset setting shows an empty box, a framed box's settings at their defaults, else its default where its control shows it", () => {
  const none: Fallback = { kind: "factory" };
  const of = (value: JsonValue): Fallback => ({ kind: "default", value });

  expect(start(TEXT, of("a"))).toEqual({ kind: "text", text: "" });
  expect(start({ kind: "json" }, of(1))).toEqual({ kind: "json", text: "" });
  expect(start(BOX, of({ width: 1 }))).toEqual({ kind: "object", entries: [] });
  expect(start({ kind: "check" }, of(true))).toEqual({ kind: "check", value: true });
  expect(start({ kind: "check" }, none)).toEqual({ kind: "check", value: false });
  expect(start(CACHE.control!, of("disk"))).toEqual({ kind: "select", value: "disk" });
  expect(start(CACHE.control!, of("tape"))).toBeNull();
  expect(start(CACHE.control!, none)).toBeNull();
  expect(start(SIZES.control!, of([1]))).toEqual({ kind: "rows", rows: [{ kind: "text", text: "1" }] });
  expect(start(SIZES.control!, of("x"))).toEqual({ kind: "rows", rows: [] });
  expect(start(LIMIT, of(null))).toMatchObject({ chosen: "nothing" });
  expect(start(LIMIT, of(5))).toEqual({ kind: "choice", chosen: "a number", drafts: [["a number", { kind: "text", text: "5" }]] });
  expect(start(LIMIT, of(true))).toMatchObject({ chosen: "nothing" });
  expect(start(LIMIT, none)).toBeNull();
  expect(start(LIMIT, { kind: "required" })).toBeNull();
  expect(start(SHAPE, { kind: "required" })).toBeNull();
  expect(start(SHAPE, of({ kind: "square", side: 2 }))).toEqual(fill(SHAPE, { kind: "square", side: 2 }));
});

test("Replace gives a model's framed box empty, also where it may be nothing", () => {
  const maybe = control({ anyOf: [{ $ref: "#/$defs/Box" }, { type: "null" }] }, DEFS);

  expect(replaced(BOX)).toEqual({ kind: "object", entries: [] });
  expect(replaced(maybe)).toEqual({ kind: "choice", chosen: "Box", drafts: [["Box", { kind: "object", entries: [] }]] });
});

test("a nested model gone into holds nothing of its default, also as a choice's kind", () => {
  const form = read(
    described(
      { maybe: { anyOf: [{ $ref: "#/$defs/Box" }, { type: "null" }], default: { width: 1, label: "run-0" } } },
      { maybe: { settings: { width: setting({ keys: ["width"] }), label: setting({ keys: ["label"] }) } } },
      DEFS,
    ),
  );
  const maybe = form.fields[0]!;

  expect(start(maybe.control!, maybe.fallback)).toEqual({
    kind: "choice",
    chosen: "Box",
    drafts: [["Box", { kind: "object", entries: [] }]],
  });
  expect(given(form, new Map([["maybe", { draft: start(maybe.control!, maybe.fallback)!, origin: "typed" }]])).text).toBe(
    '{"maybe":{}}',
  );
});

test("a setting is unset by an empty box, or by the framed box of a model gone into that holds nothing", () => {
  const server = read(
    described(
      { server: { $ref: "#/$defs/Box" }, window: { $ref: "#/$defs/Box" } },
      { server: { settings: { width: setting({ keys: ["width"] }) } } },
      DEFS,
    ),
  ).fields;
  const nothing: Draft = { kind: "object", entries: [] };

  expect(blank(NAME, { kind: "text", text: "" })).toBe(true);
  expect(blank(NAME, { kind: "json", text: "" })).toBe(true);
  expect(blank(NAME, { kind: "text", text: " " })).toBe(false);
  expect(blank(server[0]!, nothing)).toBe(true);
  expect(blank(server[1]!, nothing)).toBe(false);
  expect(blank(SIZES, nothing)).toBe(false);
  expect(blank(server[0]!, { kind: "object", entries: [["width", { kind: "text", text: "1" }]] })).toBe(false);
  expect(blank(ON, { kind: "check", value: false })).toBe(false);
});

test("a choice is unset where its chosen kind's box is empty, and a usual empty text there is no value of that box", () => {
  const form = read(described({ limit: { anyOf: [{ type: "integer" }, { type: "string" }, { type: "null" }], default: null } }));
  const limit = form.fields[0]!;
  const chosen = (label: string, draft?: Draft): Draft => ({ kind: "choice", chosen: label, drafts: draft === undefined ? [] : [[label, draft]] });

  expect(blank(limit, chosen("text", { kind: "text", text: "" }))).toBe(true);
  expect(blank(limit, chosen("a number", { kind: "json", text: "" }))).toBe(true);
  expect(blank(limit, chosen("text", { kind: "text", text: "a" }))).toBe(false);
  expect(blank(limit, chosen("nothing", { kind: "nothing" }))).toBe(false);
  expect(blank(limit, chosen("text"))).toBe(false);
  expect(fill(limit.control!, "", true)).toEqual(chosen("text", { kind: "json", text: '""' }));
  expect(fill(limit.control!, "")).toEqual(chosen("text", { kind: "text", text: "" }));
  expect(setIn([], limit, chosen("text", { kind: "text", text: "" }))).toEqual([]);
});

test("a framed box's entries take a setting's draft, at their end, and lose it when it unsets the setting", () => {
  const set = setIn([["count", { kind: "text", text: "1" }]], NAME, { kind: "text", text: "a" });

  expect(set).toEqual([
    ["count", { kind: "text", text: "1" }],
    ["name", { kind: "text", text: "a" }],
  ]);
  expect(setIn(set, NAME, { kind: "text", text: "" })).toEqual([["count", { kind: "text", text: "1" }]]);
  expect(setIn(set, COUNT, null)).toEqual([["name", { kind: "text", text: "a" }]]);
  expect(under(set, "name")).toEqual({ kind: "text", text: "a" });
  expect(under(set, "toString")).toBeUndefined();
  expect(put(set, "__proto__", { kind: "nothing" })).toEqual([...set, ["__proto__", { kind: "nothing" }]]);
});

test("a JSON box's text is read as JSON, or as none", () => {
  expect(parsed('{"a": [1]}')).toEqual({ a: [1] });
  expect(parsed("{a")).toBeUndefined();
  expect(boxed("a")).toEqual({ kind: "json", text: '"a"' });
});

test("what was typed comes first, then the project's usual values, in the form's order", () => {
  const kept: Kept = { typed: { on: { kind: "check", value: true } }, cleared: {} };
  const usual = { cache: "disk", name: "photos", on: false, gone: 1 };

  expect([...entries(FORM, kept, "holiday", usual)]).toEqual([
    ["name", { draft: { kind: "text", text: "photos" }, origin: "project" }],
    ["on", { draft: { kind: "check", value: true }, origin: "typed" }],
    ["cache", { draft: { kind: "select", value: "disk" }, origin: "project" }],
  ]);
  expect([...entries(FORM, kept, "default", undefined)]).toEqual([
    ["on", { draft: { kind: "check", value: true }, origin: "typed" }],
  ]);
});

test("a usual value fills its setting's control, a part its box cannot show in a JSON box there", () => {
  expect(entries(FORM, EMPTY, "holiday", { sizes: [1, "2"], count: "8" })).toEqual(
    new Map([
      ["count", { draft: { kind: "json", text: '"8"' }, origin: "project" }],
      ["sizes", { draft: { kind: "rows", rows: [{ kind: "text", text: "1" }, { kind: "json", text: '"2"' }] }, origin: "project" }],
    ]),
  );
});

test("a usual value at a secret setting is not filled, and so not sent", () => {
  const form = read(
    described(
      { folder: { type: "string" }, token: { type: "string", writeOnly: true } },
      { token: { secret: true } },
    ),
  );
  const set = entries(form, EMPTY, "holiday", { folder: "/data", token: "a-secret" });

  expect([...set.keys()]).toEqual(["folder"]);
  expect(given(form, set).text).toBe('{"folder":"/data"}');
});

test("a usual value at a setting that holds a secret is not filled, whatever it holds", () => {
  const form = read(
    described(
      { login: { $ref: "#/$defs/Login" } },
      {
        login: {
          secret: true,
          settings: { user: setting({ keys: ["user"] }), password: setting({ keys: ["password"], secret: true }) },
        },
      },
      { Login: { type: "object", properties: { user: { type: "string" }, password: { type: "string", writeOnly: true } } } },
    ),
  );
  const filled = (usual: { [key: string]: JsonValue }) => [...entries(form, EMPTY, "holiday", usual).keys()];

  expect(form.fields[0]!.secret).toBe(true);
  expect(filled({ login: { user: "ana", password: "a-secret", port: 1 } })).toEqual([]);
  expect(filled({ login: { user: "ana" } })).toEqual([]);
});

test("typing sets a setting, and a draft that unsets it resets it", () => {
  const once = typed(EMPTY, "default", COUNT, { kind: "text", text: "5" });
  const twice = typed(once, "default", NAME, { kind: "text", text: "a" });

  expect(twice.typed).toEqual({ count: { kind: "text", text: "5" }, name: { kind: "text", text: "a" } });
  expect(typed(twice, "default", COUNT, { kind: "text", text: "" }).typed).toEqual({
    name: { kind: "text", text: "a" },
  });
});

test("a setting named like an object's own property is kept and read as any other", () => {
  const form = read(described(JSON.parse('{"__proto__": {"type": "string"}, "constructor": {"type": "integer"}}')));
  const [proto, made] = form.fields as [Field, Field];
  const kept = typed(typed(EMPTY, "toString", proto, { kind: "text", text: "a" }), "toString", made, { kind: "text", text: "1" });
  const usual = JSON.parse('{"__proto__": "b"}');

  expect(form.fields.map((field) => field.name)).toEqual(["__proto__", "constructor"]);
  expect([...entries(form, kept, "toString", undefined).keys()]).toEqual(["__proto__", "constructor"]);
  expect(entries(form, EMPTY, "valueOf", usual).get("__proto__")).toEqual({
    draft: { kind: "text", text: "b" },
    origin: "project",
  });
  expect(entries(form, EMPTY, "valueOf", {}).size).toBe(0);
  expect(reset(kept, "toString", "__proto__")).toEqual({
    typed: { constructor: { kind: "text", text: "1" } },
    cleared: { toString: ["__proto__"] },
  });
});

test("a reset setting loses what was typed, and its usual value stays away in that project", () => {
  const usual = { name: "photos", count: 8 };
  const kept = reset(typed(EMPTY, "holiday", NAME, { kind: "text", text: "x" }), "holiday", "name");
  const again = reset(reset(kept, "holiday", "count"), "holiday", "count");

  expect(kept).toEqual({ typed: {}, cleared: { holiday: ["name"] } });
  expect(again.cleared).toEqual({ holiday: ["name", "count"] });
  expect(entries(FORM, again, "holiday", usual).size).toBe(0);
  expect([...entries(FORM, again, "lab", usual).keys()]).toEqual(["name", "count"]);
});

test("the resets of each project are kept apart, a box emptied in another project too", () => {
  const usual = { name: "photos", count: 8 };
  const held = reset(EMPTY, "holiday", "name");
  const elsewhere = typed(reset(held, "lab", "count"), "lab", NAME, { kind: "text", text: "" });

  expect(elsewhere.cleared).toEqual({ holiday: ["name"], lab: ["count", "name"] });
  expect([...entries(FORM, elsewhere, "holiday", usual).keys()]).toEqual(["count"]);
  expect([...entries(FORM, elsewhere, "constructor", usual).keys()]).toEqual(["name", "count"]);
});

test("a kept draft whose setting is gone, or that no longer fits it, is left out", () => {
  const kept: Kept = {
    typed: {
      folder: { kind: "text", text: "/data" },
      width: { kind: "check", value: true },
      height: { kind: "text", text: "5" },
    },
    cleared: { default: ["out"] },
  };

  expect(current(read(RESIZE), kept)).toEqual({
    typed: { folder: { kind: "text", text: "/data" } },
    cleared: { default: ["out"] },
  });
  expect([...entries(read(RESIZE), kept, "default", undefined).keys()]).toEqual(["folder"]);
});

test("a setting whose default is a text that is not empty, in a plain text box or a choice's, offers set empty, which sets a JSON box of the empty text", () => {
  const form = read(
    described({
      pipeline: { type: "string", default: "TR" },
      maybe: { anyOf: [{ type: "string" }, { type: "null" }], default: "TR" },
      none: { type: "string", default: "" },
      unset: { type: "string" },
      count: { type: "integer", default: 5 },
      out: { type: "string", format: "path", default: "resized" },
      day: { type: "string", format: "date", default: "2026-11-22" },
      layer: { anyOf: [{ type: "integer" }, { type: "null" }], default: 2 },
      later: { anyOf: [{ type: "string", format: "path" }, { type: "null" }], default: "resized" },
    }),
  );
  const [pipeline, maybe] = form.fields as [Field, Field];
  const empty = emptyText(pipeline.control!);

  expect(form.fields.map(emptiable)).toEqual([true, true, false, false, false, false, false, false, false]);
  expect(emptiable({ ...pipeline, control: null })).toBe(false);
  expect(empty).toEqual({ kind: "json", text: '""' });
  expect(emptyText(maybe.control!)).toEqual({ kind: "choice", chosen: "text", drafts: [["text", { kind: "json", text: '""' }]] });
  expect([blank(pipeline, empty), blank(maybe, emptyText(maybe.control!))]).toEqual([false, false]);
  expect(given(form, new Map([["pipeline", { draft: empty, origin: "typed" }]])).text).toBe('{"pipeline":""}');
});

test("a nested tagged choice tells a value's kind by every tag of it, the outer one and its own", () => {
  const catalogue: { id: string; description: Description }[] = JSON.parse(
    readFileSync(fileURLToPath(import.meta.resolve("../../test/catalogue.json")), "utf-8"),
  ).entries;
  const nested = catalogue.find((entry) => entry.id === "union-tagged-nested")!;
  const choice = read(nested.description).fields[0]!.control as Extract<Control, { kind: "choice" }>;
  const white = { species: "cat", color: "white" };

  const outer = kindFor(choice.kinds, white)!;
  const inner = kindFor((outer.control as Extract<Control, { kind: "choice" }>).kinds, white);

  expect(outer.label).toBe("cat");
  expect(inner?.label).toBe("white");
  expect(inner?.tags).toEqual([
    ["species", "cat"],
    ["color", "white"],
  ]);
  expect(fill(choice, white)).toMatchObject({ chosen: "cat", drafts: [["cat", { kind: "choice", chosen: "white" }]] });
});

test("a location's setup is sent without its empty lines; a box that is no line of text, and a setup no setting holds, stay", () => {
  const empty: Draft = { kind: "text", text: " " };
  const boxedLine: Draft = { kind: "json", text: "" };
  const lines: Draft = { kind: "rows", rows: [empty, boxedLine] };
  const whole: Draft = { kind: "json", text: "[]" };

  expect(withoutEmptyLines([], [["setup", lines]])).toEqual([["setup", { kind: "rows", rows: [boxedLine] }]]);
  expect(withoutEmptyLines([], [["setup", whole], ["extra", lines]])).toEqual([
    ["setup", whole],
    ["extra", lines],
  ]);
});
