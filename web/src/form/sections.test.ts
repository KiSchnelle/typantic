import { expect, test } from "vitest";
import { described, setting } from "../../test/described.ts";
import { read, type Field } from "./read.ts";
import { counted, finds, found, frames, needed, opens, sections, type Section } from "./sections.ts";
import type { Draft, Entry } from "./state.ts";

const SET: Entry = { draft: { kind: "text", text: "1" }, origin: "typed" };

function grouped(groups: (string | null)[]) {
  const properties = Object.fromEntries(groups.map((_, at) => [`s${at}`, { type: "integer" }]));
  const settings = Object.fromEntries(groups.map((group, at) => [`s${at}`, { group }]));
  return read(described(properties, settings));
}

test("the settings without a group come first, then each group in its first setting's order", () => {
  const found = sections(grouped(["Run", null, "Data", "Run", null]));

  expect(found.map((each) => [each.group, each.fields.map((field) => field.name)])).toEqual([
    [null, ["s1", "s4"]],
    ["Run", ["s0", "s3"]],
    ["Data", ["s2"]],
  ]);
});

test("a form whose settings all have a group has no section without one", () => {
  expect(sections(grouped(["Run", "Data"])).map((each) => each.group)).toEqual(["Run", "Data"]);
});

test("a setting that is not drawn is in no section", () => {
  const form = read(described({ k: { const: "k", default: "k" }, n: { type: "integer" } }));

  expect(sections(form)[0]!.fields.map((field) => field.name)).toEqual(["n"]);
});

test("a section counts its settings and those set", () => {
  const two = grouped(["Run", "Run"]);
  const [section] = sections(two);
  const single = grouped(["Run"]);
  const one = sections(single)[0]!;

  expect(counted(section!, new Map(), two)).toBe("2 settings, 0 set");
  expect(counted(section!, new Map([["s1", SET]]), two)).toBe("2 settings, 1 set");
  expect(counted(one, new Map(), single)).toBe("1 setting, 0 set");
});

test("a section counts only the settings that count, and Needed names only those", () => {
  const form = read(
    described(
      { mode: { enum: ["all", "older"], default: "all" }, days: { type: "integer" }, keep: { type: "integer" } },
      {
        mode: { group: "Run" },
        days: { group: "Run", required: true, applies_when: [{ mode: ["older"] }] },
        keep: { group: "Run", applies_when: [{ mode: ["all"] }] },
      },
    ),
  );
  const older = new Map<string, Entry>([["mode", { draft: { kind: "select", value: "older" }, origin: "typed" }]]);
  const [section] = sections(form);

  expect(counted(section!, new Map(), form)).toBe("2 settings, 0 set");
  expect(counted(section!, older, form)).toBe("2 settings, 1 set");
  expect(needed(form, new Map())).toEqual([]);
  expect(needed(form, older).map((field) => field.name)).toEqual(["days"]);
});

test("a section of more than 12 settings folds, unless it holds one required or set", () => {
  const many = sections(grouped(Array<string>(13).fill("Big")))[0]!;
  const few = sections(grouped(Array<string>(12).fill("Small")))[0]!;
  const required: Section = {
    ...many,
    fields: many.fields.map((field, at) => (at === 5 ? { ...field, required: true } : field)),
  };

  expect(opens(few, new Map())).toBe(true);
  expect(opens(many, new Map())).toBe(false);
  expect(opens(many, new Map([["s3", SET]]))).toBe(true);
  expect(opens(required, new Map())).toBe(true);
});

test("a search finds a setting by its key, name, title, description or flags", () => {
  const form = read(
    described(
      { "image-size": { type: "integer", title: "Side", description: "In pixels." } },
      {
        "image-size": {
          keys: ["image-size"],
          hint: { positional: false, short: "-s", flag: "--edge", envvar: null, group: null },
        },
      },
    ),
  );
  const field = form.fields[0]!;

  expect(["IMAGE", "image-size", "side", "pixels", "--edge", "-s", "  side "].map((text) => finds(field, text))).toEqual(
    [true, true, true, true, true, true, true],
  );
  expect(finds(field, "width")).toBe(false);
  expect(finds(read(described({ n: { type: "integer" } })).fields[0]!, "n")).toBe(true);
});

test("Needed names the required settings drawn with a control that are not set", () => {
  const form = read(
    described(
      {
        folder: { type: "string" },
        count: { type: "integer" },
        sizes: { type: "array" },
        k: { const: "k", default: "k" },
        width: { type: "integer" },
      },
      { folder: { required: true }, count: { required: true }, sizes: { required: true }, k: { required: true } },
    ),
  );

  expect(needed(form, new Map()).map((field) => field.name)).toEqual(["folder", "count", "sizes"]);
  expect(needed(form, new Map([["folder", SET]])).map((field) => field.name)).toEqual(["count", "sizes"]);
});

test("Needed names a required nested model while a required setting with a box inside it, at any depth, is not set", () => {
  const login = {
    user: setting({ keys: ["user"], required: true }),
    mode: setting({ keys: ["mode"] }),
    days: setting({ keys: ["days"], required: true, applies_when: [{ mode: ["older"] }] }),
    kind: setting({ keys: ["kind"] }),
  };
  const named = { name: setting({ keys: ["name"], required: true }), note: setting({ keys: ["note"] }) };
  const form = read(
    described(
      {
        login: { $ref: "#/$defs/Login" },
        vault: { $ref: "#/$defs/Vault" },
        outer: { $ref: "#/$defs/Outer" },
        extra: { $ref: "#/$defs/Login" },
      },
      {
        login: { required: true, settings: login },
        vault: { required: true, settings: { key: setting({ keys: ["key"], required: true, secret: true }), realm: setting({ keys: ["realm"] }) } },
        outer: {
          required: true,
          settings: { inner: setting({ keys: ["inner"], required: true, settings: named }), spare: setting({ keys: ["spare"], settings: named }) },
        },
        extra: { settings: login },
      },
      {
        Login: {
          type: "object",
          properties: { user: { type: "string" }, mode: { enum: ["all", "older"], default: "all" }, days: { type: "integer" }, kind: { const: "k", default: "k" } },
        },
        Vault: { type: "object", properties: { key: { type: "string", writeOnly: true }, realm: { type: "string" } } },
        Outer: { type: "object", properties: { inner: { $ref: "#/$defs/Named" }, spare: { $ref: "#/$defs/Named" } } },
        Named: { type: "object", properties: { name: { type: "string" }, note: { type: "string" } } },
      },
    ),
  );
  const box = (...entries: [string, Draft][]): Entry => ({ draft: { kind: "object", entries }, origin: "typed" });
  const text = (value: string): Draft => ({ kind: "text", text: value });
  const of = (set: [string, Entry][]) => needed(form, new Map(set)).map((field) => field.name);
  const user: [string, Entry] = ["login", box(["user", text("ana")])];
  const inner: [string, Entry] = ["outer", box(["inner", { kind: "object", entries: [["name", text("a")]] }])];

  expect(of([])).toEqual(["login", "outer"]);
  expect(of([user, inner])).toEqual([]);
  expect(of([["login", box(["user", text("ana")], ["mode", { kind: "select", value: "older" }])], inner])).toEqual(["login"]);
  expect(of([user, ["outer", box(["inner", { kind: "object", entries: [["name", text("a")]] }], ["spare", { kind: "object", entries: [["note", text("n")]] }])]])).toEqual(["outer"]);
  expect(of([user, inner, ["extra", box(["mode", { kind: "select", value: "older" }])]])).toEqual(["extra"]);
  expect(
    of([user, inner, ["extra", box(["user", text("ana")], ["mode", { kind: "select", value: "older" }], ["days", text("5")])]]),
  ).toEqual([]);
  expect(of([["login", { draft: { kind: "json", text: "{}" }, origin: "project" }], inner])).toEqual([]);
});

test("Needed names a nullable nested model when its model kind is chosen and a required setting inside lacks a value", () => {
  const login = {
    user: setting({ keys: ["user"], required: true }),
    mode: setting({ keys: ["mode"] }),
    days: setting({ keys: ["days"], required: true, applies_when: [{ mode: ["older"] }] }),
  };
  const form = read(
    described(
      {
        proxy: { anyOf: [{ $ref: "#/$defs/Login" }, { type: "null" }], default: null },
        either: { anyOf: [{ $ref: "#/$defs/Login" }, { type: "null" }] },
        outer: { $ref: "#/$defs/Outer" },
      },
      {
        proxy: { settings: login },
        either: { required: true, settings: login },
        outer: { settings: { sub: setting({ keys: ["sub"], settings: login }) } },
      },
      {
        Login: {
          type: "object",
          title: "Login",
          properties: { user: { type: "string" }, mode: { enum: ["all", "older"], default: "all" }, days: { type: "integer" } },
        },
        Outer: {
          type: "object",
          title: "Outer",
          properties: { sub: { anyOf: [{ $ref: "#/$defs/Login" }, { type: "null" }], default: null } },
        },
      },
    ),
  );
  const text = (value: string): Draft => ({ kind: "text", text: value });
  const nothing: Entry = { draft: { kind: "choice", chosen: "nothing", drafts: [["nothing", { kind: "nothing" }]] }, origin: "typed" };
  const chosen = (...entries: [string, Draft][]): Entry => ({
    draft: { kind: "choice", chosen: "Login", drafts: [["Login", { kind: "object", entries }]] },
    origin: "typed",
  });
  const of = (set: [string, Entry][]) => needed(form, new Map(set)).map((field) => field.name);

  expect(of([])).toEqual(["either"]);
  expect(of([["either", nothing]])).toEqual([]);
  expect(of([["either", chosen()]])).toEqual(["either"]);
  expect(of([["either", chosen(["user", text("ana")])]])).toEqual([]);
  expect(of([["either", nothing], ["proxy", nothing]])).toEqual([]);
  expect(of([["either", nothing], ["proxy", chosen()]])).toEqual(["proxy"]);
  expect(of([["either", nothing], ["proxy", chosen(["user", text("ana")])]])).toEqual([]);
  expect(of([["either", nothing], ["proxy", chosen(["user", text("ana")], ["mode", { kind: "select", value: "older" }])]])).toEqual([
    "proxy",
  ]);
  expect(
    of([
      ["either", nothing],
      ["outer", { draft: { kind: "object", entries: [["sub", chosen().draft]] }, origin: "typed" }],
    ]),
  ).toEqual(["outer"]);
});

test("a search enters each framed box once, so a model that holds itself twice is searched to its end", () => {
  const form = read(
    described(
      { tree: { anyOf: [{ $ref: "#/$defs/Node" }, { type: "null" }], default: null } },
      {},
      {
        Node: {
          type: "object",
          title: "Node",
          properties: {
            left: { anyOf: [{ $ref: "#/$defs/Node" }, { type: "null" }], default: null },
            right: { anyOf: [{ $ref: "#/$defs/Node" }, { type: "null" }], default: null },
          },
        },
      },
    ),
  );
  const tree = form.fields[0]!;

  expect(["zzz", "right", "tree"].map((text) => found(tree, text))).toEqual(["none", "some", "all"]);
});

test("Needed names a root model's value while it is not set, also where it has a default", () => {
  const form = read({
    version: 1,
    root: true,
    schema: { type: "array", items: { type: "integer" }, default: [] },
    settings: { root: setting() },
  });

  expect(needed(form, new Map()).map((field) => field.name)).toEqual(["root"]);
  expect(needed(form, new Map([["root", SET]]))).toEqual([]);
});

test("a search finds a setting inside its framed box, also in a choice's kind, and shows the box with its matches", () => {
  const form = read(
    described(
      {
        server: { $ref: "#/$defs/Server" },
        proxy: { anyOf: [{ $ref: "#/$defs/Server" }, { type: "null" }] },
        sizes: { type: "array", items: { $ref: "#/$defs/Server" } },
      },
      {
        server: { settings: { host: setting({ keys: ["host"] }), port: setting({ keys: ["port"] }) } },
        proxy: { settings: { host: setting({ keys: ["host"] }) } },
      },
      { Server: { type: "object", properties: { host: { type: "string" }, port: { type: "integer" } } } },
    ),
  );
  const [server, proxy, sizes] = form.fields as [Field, Field, Field];

  expect(["server", "port", "host", "nothing"].map((text) => found(server, text))).toEqual(["all", "some", "some", "none"]);
  expect([found(proxy, "host"), found(sizes, "host")]).toEqual(["some", "none"]);
  expect(frames(server.control)).toHaveLength(1);
  expect(frames(proxy.control)).toHaveLength(1);
  expect(frames(null)).toEqual([]);
});
