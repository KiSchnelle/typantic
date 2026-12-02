import { expect, test } from "vitest";
import { described, RESIZE, setting } from "../../test/described.ts";
import { checkBody, given, shown } from "./body.ts";
import { read } from "./read.ts";
import { entries, type Draft, type Entry, type Kept } from "./state.ts";

const FORM = read(RESIZE);

function of(kept: Kept["typed"], usual?: { [key: string]: unknown }) {
  return given(FORM, entries(FORM, { typed: kept, cleared: {} }, "holiday", usual as never));
}

test("nothing set gives an empty mapping", () => {
  expect(of({})).toEqual({ sent: [], unsendable: [], text: "{}" });
});

test("what is set is given in the form's order, a number box's text as typed", () => {
  const found = of(
    { width: { kind: "text", text: " 1024.0 " }, folder: { kind: "text", text: "/data/in" } },
    { out: "/data/out" },
  );

  expect(found.text).toBe('{"folder":"/data/in","width":1024.0,"out":"/data/out"}');
  expect(found.sent.map((each) => [each.field.name, each.text, each.shown, each.origin])).toEqual([
    ["folder", '"/data/in"', "/data/in", "typed"],
    ["width", "1024.0", "1024.0", "typed"],
    ["out", '"/data/out"', "/data/out", "project"],
  ]);
});

test.each(["12345678901234567890", "-0", "1e-7", "2E+30", "0.5"])(
  "the number %s is sent as it was typed",
  (text) => {
    expect(of({ width: { kind: "text", text } }).text).toBe(`{"width":${text}}`);
  },
);

test.each(["0,5", "1.", ".5", "01", "+1", "NaN", "Infinity", "0x10", "1 000", "--1"])(
  "%j is no number: the page cannot send it",
  (text) => {
    const found = of({ width: { kind: "text", text }, folder: { kind: "text", text: "/a" } });

    expect(found.text).toBeNull();
    expect(found.unsendable.map((each) => [each.field.name, each.at, each.label, each.said])).toEqual([
      ["width", "1", "Width", `: ${text} is not a number`],
    ]);
    expect(found.sent.map((each) => each.field.name)).toEqual(["folder"]);
  },
);

test("a checkbox, a select, nothing and a JSON box are sent as their values, a JSON box's text as typed", () => {
  const form = read(
    described({
      on: { type: "boolean" },
      cache: { enum: ["none", "disk"] },
      blank: { enum: ["", "x"] },
      none: { anyOf: [{ type: "null" }] },
      extra: {},
      count: { type: "integer" },
    }),
  );
  const set = new Map<string, Entry>([
    ["on", { draft: { kind: "check", value: false }, origin: "typed" }],
    ["cache", { draft: { kind: "select", value: "disk" }, origin: "typed" }],
    ["blank", { draft: { kind: "select", value: "" }, origin: "typed" }],
    ["none", { draft: { kind: "nothing" }, origin: "typed" }],
    ["extra", { draft: { kind: "json", text: ' [1, {"a": 1.0}] ' }, origin: "typed" }],
    ["count", { draft: { kind: "json", text: '"8"' }, origin: "project" }],
  ]);
  const found = given(form, set);

  expect(found.text).toBe('{"on":false,"cache":"disk","blank":"","none":null,"extra":[1, {"a": 1.0}],"count":"8"}');
  expect(found.sent.map((each) => each.shown)).toEqual(["false", "disk", '""', "null", '[1, {"a": 1.0}]', '"8"']);
});

const PACKED = read(
  described(
    {
      sizes: { type: "array", items: { type: "integer" } },
      names: { type: "array", items: { type: "string" } },
      size: { type: "array", prefixItems: [{ type: "integer" }, { type: "string" }] },
      labels: { type: "object", additionalProperties: { type: "integer" } },
      extra: { type: "array", items: {} },
      window: { $ref: "#/$defs/Window" },
      limit: { anyOf: [{ type: "integer" }, { type: "null" }] },
    },
    {},
    { Window: { type: "object", title: "Window", properties: { low: { type: "integer" }, high: { type: "integer" } } } },
  ),
);

function packed(typed: { [name: string]: Draft }) {
  return given(PACKED, entries(PACKED, { typed, cleared: {} }, "default", undefined));
}

const text = (value: string): Draft => ({ kind: "text", text: value });

test("lists, a tuple, a mapping, a framed box and a choice are sent as JSON, each box's text as typed", () => {
  const found = packed({
    sizes: { kind: "rows", rows: [text("1"), text(" 2.0 ")] },
    names: { kind: "rows", rows: [text(""), text("a")] },
    size: { kind: "rows", rows: [text("3"), text("b")] },
    labels: { kind: "pairs", pairs: [{ key: "a", value: text("1") }, { key: "__proto__", value: text("2") }] },
    extra: { kind: "rows", rows: [{ kind: "json", text: "null" }] },
    window: { kind: "object", entries: [["high", text("5")]] },
    limit: { kind: "choice", chosen: "a number", drafts: [["nothing", { kind: "nothing" }], ["a number", text("7")]] },
  });

  expect(found.unsendable).toEqual([]);
  expect(found.text).toBe(
    '{"sizes":[1,2.0],"names":["","a"],"size":[3,"b"],"labels":{"a":1,"__proto__":2},"extra":[null],"window":{"high":5},"limit":7}',
  );
  expect(found.sent.map((each) => each.shown)).toEqual([
    "[1,2.0]",
    '["","a"]',
    '[3,"b"]',
    '{"a":1,"__proto__":2}',
    "[null]",
    '{"high":5}',
    "7",
  ]);
});

test("what cannot be sent names its box, deep in a list, a tuple, a mapping, a framed box or a choice", () => {
  const found = packed({
    sizes: { kind: "rows", rows: [text("1"), text("0,5"), text("")] },
    size: { kind: "rows", rows: [text(""), text("b")] },
    labels: { kind: "pairs", pairs: [{ key: "a", value: text("x") }, { key: "a", value: text("2") }, { key: "a", value: text("3") }] },
    extra: { kind: "rows", rows: [{ kind: "json", text: "{a" }, { kind: "json", text: "" }] },
    window: { kind: "object", entries: [["low", text("1,5")]] },
    limit: { kind: "choice", chosen: "a number", drafts: [["a number", text("")]] },
  });

  expect(found.text).toBeNull();
  expect(found.sent).toEqual([]);
  expect(found.unsendable.map((each) => [each.field.name, each.at, each.label + each.said])).toEqual([
    ["sizes", "0-r1", "Sizes, line 2: 0,5 is not a number"],
    ["sizes", "0-r2", "Sizes, line 3 is empty"],
    ["size", "2-s0", "Size, slot 1 is empty"],
    ["labels", "3-p0", "Labels, line 1: x is not a number"],
    ["labels", "3", "Labels: the key a is given twice"],
    ["extra", "4-r0", "Extra, line 1: {a is not JSON"],
    ["extra", "4-r1", "Extra, line 2 is empty"],
    ["window", "5-f0", "Window, Low: 1,5 is not a number"],
    ["limit", "6-k", "Limit is empty"],
  ]);
});

test("a required nested model gone into is sent, as {} where nothing in it is set, and is listed only once set", () => {
  const inner = {
    host: setting({ keys: ["host"], required: true }),
    vault: setting({ keys: ["vault"], required: true, settings: { key: setting({ keys: ["key"], required: true, secret: true }) } }),
  };
  const form = read(
    described(
      { login: { $ref: "#/$defs/Login" }, proxy: { $ref: "#/$defs/Login" } },
      { login: { required: true, settings: inner }, proxy: { settings: inner } },
      {
        Login: { type: "object", title: "Login", properties: { host: { type: "string" }, vault: { $ref: "#/$defs/Vault" } } },
        Vault: { type: "object", title: "Vault", properties: { key: { type: "string", writeOnly: true } } },
      },
    ),
  );
  const proxy = entries(form, { typed: { proxy: { kind: "object", entries: [["host", text("h")]] } }, cleared: {} }, "default", undefined);

  expect(given(form, new Map())).toEqual({ sent: [], unsendable: [], text: '{"login":{"vault":{}}}' });
  expect(given(form, proxy).text).toBe('{"login":{"vault":{}},"proxy":{"host":"h","vault":{}}}');
  expect(given(form, proxy).sent.map((each) => [each.field.name, each.text])).toEqual([["proxy", '{"host":"h","vault":{}}']]);
});

test("text that is no JSON is quoted by its first 40 characters on one line, and an empty key given twice is named so", () => {
  const found = packed({
    extra: { kind: "rows", rows: [{ kind: "json", text: ' {"a": [1, 2, 3],\n  "b": {"c": "a long text"}\n' }] },
    labels: { kind: "pairs", pairs: [{ key: "", value: text("1") }, { key: "", value: text("2") }] },
  });

  expect(found.unsendable.map((each) => each.label + each.said)).toEqual([
    "Labels: the empty key is given twice",
    'Extra, line 1: {"a": [1, 2, 3], "b": {"c": "a long te… is not JSON',
  ]);
});

test("a choice whose kind is gone, or holds no draft, cannot be sent", () => {
  const found = packed({ limit: { kind: "choice", chosen: "a number", drafts: [["nothing", { kind: "nothing" }]] } });
  const form = read(described({ limit: { anyOf: [{ type: "integer" }, { type: "null" }] } }));
  const gone = given(form, new Map([["limit", { draft: { kind: "choice", chosen: "text", drafts: [["text", text("a")]] }, origin: "typed" }]]));

  expect(found.unsendable.map((each) => each.label + each.said)).toEqual(["Limit is empty"]);
  expect(gone.unsendable.map((each) => each.label + each.said)).toEqual(["Limit is empty"]);
});

test("a draft that is no draft of its control sends what it holds as its own control would", () => {
  const form = read(described({ name: { type: "string" } }));
  const odd = (draft: Draft) => given(form, new Map([["name", { draft, origin: "typed" }]])).text;

  expect(odd({ kind: "rows", rows: [text("a")] })).toBe('{"name":["a"]}');
  expect(odd({ kind: "pairs", pairs: [{ key: "k", value: text("a") }] })).toBe('{"name":{"k":"a"}}');
  expect(odd({ kind: "object", entries: [["a", text("a")]] })).toBe('{"name":{}}');
  expect(odd({ kind: "choice", chosen: "a", drafts: [["a", text("a")]] })).toBeNull();
});

test("a root model's value is given as itself, and nothing where it is not set", () => {
  const form = read({
    version: 1,
    root: true,
    schema: { type: "integer" },
    settings: { root: setting() },
  });
  const set = new Map<string, Entry>([["root", { draft: { kind: "text", text: "7" }, origin: "typed" }]]);

  expect(given(form, set).text).toBe("7");
  expect(given(form, new Map()).text).toBeNull();
});

test("a check's body names the command and holds what is given as written", () => {
  expect(checkBody("imgtool", ["resize"], '{"width":1.0}')).toBe(
    '{"app":"imgtool","words":["resize"],"given":{"width":1.0}}',
  );
  expect(checkBody("imgtool", [], null)).toBe('{"app":"imgtool","words":[]}');
});

test("a setting that does not count is not sent, at the top and in a framed box, and what was typed stays", () => {
  const box = { type: "object", properties: { mode: { enum: ["all", "older"], default: "all" }, days: { type: "integer" } } };
  const form = read(
    described(
      { mode: { enum: ["all", "older"], default: "all" }, days: { type: "integer" }, inner: { $ref: "#/$defs/Inner" } },
      {
        days: { applies_when: [{ mode: ["older"] }] },
        inner: { settings: { mode: setting({ keys: ["mode"] }), days: setting({ keys: ["days"], applies_when: [{ mode: ["older"] }] }) } },
      },
      { Inner: box },
    ),
  );
  const typed: Kept["typed"] = {
    days: { kind: "text", text: "0,5" },
    inner: { kind: "object", entries: [["days", { kind: "text", text: "3" }]] },
  };
  const older: Kept["typed"] = {
    ...typed,
    mode: { kind: "select", value: "older" },
    inner: { kind: "object", entries: [["mode", { kind: "select", value: "older" }], ["days", { kind: "text", text: "3" }]] },
  };

  expect(given(form, entries(form, { typed, cleared: {} }, "default", undefined))).toMatchObject({
    text: '{"inner":{}}',
    unsendable: [],
  });
  expect(given(form, entries(form, { typed: older, cleared: {} }, "default", undefined)).unsendable[0]!.label).toBe("Days");
});

test.each([
  ["/data/in", "/data/in"],
  ["", '""'],
  [1024, "1024"],
  [null, "null"],
  [[1, "a"], '[1,"a"]'],
  [{ low: 1 }, '{"low":1}'],
])("the value %j is written beside a setting as %s", (value, expected) => {
  expect(shown(value)).toBe(expected);
});
