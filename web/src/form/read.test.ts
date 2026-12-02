import { expect, test } from "vitest";
import { described, RESIZE, setting } from "../../test/described.ts";
import { KINDS } from "../../test/server.ts";
import { control, kindFields, read, resolve, same, savedAsDefaults, titled, type Field } from "./read.ts";

function only(properties: { [key: string]: unknown }, defs = {}): Field {
  return read(described({ value: properties }, {}, defs)).fields[0]!;
}

test("a command's settings are its form's fields, in order, each with its control", () => {
  const form = read(RESIZE);

  expect(form.root).toBe(false);
  expect(form.fields.map((field) => [field.name, field.title, field.control])).toEqual([
    ["folder", "Folder", { kind: "text", path: "path", format: null }],
    ["width", "Width", { kind: "number" }],
    ["out", "Out", { kind: "text", path: "path", format: null }],
  ]);
  expect(form.fields[0]).toMatchObject({
    key: "folder",
    keys: ["folder"],
    description: "Folder with the images.",
    required: true,
    fallback: { kind: "required" },
    named: null,
    whole: false,
    drawn: true,
    when: null,
  });
  expect(form.fields[1]!.fallback).toEqual({ kind: "default", value: 800 });
  expect(form.fields[1]!.description).toBeNull();
});

test.each([
  [{ type: "string" }, { kind: "text", path: null, format: null }],
  [{ type: "string", format: "date-time" }, { kind: "text", path: null, format: "date-time" }],
  [{ type: "string", format: "path" }, { kind: "text", path: "path", format: null }],
  [{ type: "string", format: "file-path" }, { kind: "text", path: "file-path", format: null }],
  [{ type: "string", format: "directory-path" }, { kind: "text", path: "directory-path", format: null }],
  [{ type: "integer" }, { kind: "number" }],
  [{ type: "number" }, { kind: "number" }],
  [{ type: "boolean" }, { kind: "check" }],
  [{ enum: ["a", 1, null] }, { kind: "select", values: ["a", 1, null] }],
  [{ const: "k" }, { kind: "select", values: ["k"] }],
  [{ anyOf: [{ type: "integer" }, { type: "number" }] }, { kind: "number" }],
  [
    { anyOf: [{ type: "string" }, { type: "string", format: "path" }] },
    { kind: "text", path: "path", format: null },
  ],
  [
    { anyOf: [{ type: "string", format: "file-path" }, { type: "null" }, { type: "string", format: "file-path" }] },
    { kind: "choice", kinds: [{ label: "nothing", control: { kind: "nothing" }, tags: [] }, { label: "text", control: { kind: "text", path: "file-path", format: null }, tags: [] }] },
  ],
  [
    { anyOf: [{ type: "string", format: "file-path" }, { type: "string", format: "directory-path" }] },
    { kind: "text", path: "path", format: null },
  ],
  [
    { anyOf: [{ type: "string", format: "date" }, { anyOf: [{ format: "date", type: "string" }] }] },
    { kind: "text", path: null, format: "date" },
  ],
  [{ anyOf: [{ const: "auto" }, { type: "string" }] }, { kind: "text", path: null, format: null }],
  [{ anyOf: [{ enum: [1, 2] }, { const: 3 }] }, { kind: "select", values: [1, 2, 3] }],
  [{ anyOf: [{ const: true }, { type: "boolean" }] }, { kind: "check" }],
  [{ oneOf: [{ type: "integer" }] }, { kind: "number" }],
  [{ anyOf: [{ const: null }] }, { kind: "nothing" }],
  [{ anyOf: [{ const: 1 }, { type: "integer" }] }, { kind: "number" }],
  [
    { anyOf: [{ type: "string", format: "date" }, { type: "string", format: "uuid" }] },
    { kind: "text", path: null, format: null },
  ],
])("the scalar node %j gets the control %j", (node, expected) => {
  expect(control(node, {})).toEqual(expected);
});

const NOTHING = { label: "nothing", control: { kind: "nothing" }, tags: [] };
const A_NUMBER = { label: "a number", control: { kind: "number" }, tags: [] };
const TEXT = { label: "text", control: { kind: "text", path: null, format: null }, tags: [] };

test.each([
  [{ type: "array", items: { type: "integer" } }, { kind: "list", items: { kind: "number" } }],
  [{ type: "array" }, { kind: "list", items: { kind: "json" } }],
  [
    { type: "array", prefixItems: [{ type: "integer" }, { type: "string" }], maxItems: 2 },
    { kind: "tuple", slots: [{ kind: "number" }, { kind: "text", path: null, format: null }] },
  ],
  [{ type: "array", prefixItems: [{}, "no node"], items: false }, { kind: "tuple", slots: [{ kind: "json" }, { kind: "json" }] }],
  [{ type: "array", prefixItems: [{ type: "integer" }], items: { type: "string" } }, { kind: "json" }],
  [{ type: "object", additionalProperties: { type: "integer" } }, { kind: "map", values: { kind: "number" } }],
  [{ type: "object", additionalProperties: true }, { kind: "map", values: { kind: "json" } }],
  [{ type: "object", patternProperties: { "^a": { type: "boolean" } } }, { kind: "map", values: { kind: "check" } }],
  [{ type: "object", patternProperties: { "^a": {}, "^b": {} } }, { kind: "json" }],
  [{ type: "object", patternProperties: { "^a": {} }, additionalProperties: false }, { kind: "json" }],
  [{}, { kind: "json" }],
  [{ type: "null" }, { kind: "json" }],
  [{ type: ["string", "null"] }, { kind: "json" }],
  [{ allOf: [{ type: "integer" }] }, { kind: "json" }],
  [{ "x-not-settable": "no" }, { kind: "json" }],
  [{ $ref: "#/$defs/Missing" }, { kind: "json" }],
  [{ $ref: "elsewhere.json#/Thing" }, { kind: "json" }],
  [{ anyOf: [{ type: "integer" }, { type: "null" }] }, { kind: "choice", kinds: [NOTHING, A_NUMBER] }],
  [{ anyOf: [{ type: "integer" }, { type: "string" }] }, { kind: "choice", kinds: [A_NUMBER, TEXT] }],
  [
    { anyOf: [{ enum: ["a", 1, true] }] },
    {
      kind: "choice",
      kinds: [
        { label: "text", control: { kind: "select", values: ["a"] }, tags: [] },
        { label: "a number", control: { kind: "select", values: [1] }, tags: [] },
        { label: "on or off", control: { kind: "select", values: [true] }, tags: [] },
      ],
    },
  ],
  [
    { anyOf: [{ const: null }, { enum: [[1]] }] },
    { kind: "choice", kinds: [NOTHING, { label: "a list", control: { kind: "select", values: [[1]] }, tags: [] }] },
  ],
  [
    { anyOf: [{ type: "array", items: { type: "integer" } }, { type: "object", additionalProperties: {} }] },
    {
      kind: "choice",
      kinds: [
        { label: "a list", control: { kind: "list", items: { kind: "number" } }, tags: [] },
        { label: "a mapping", control: { kind: "map", values: { kind: "json" } }, tags: [] },
      ],
    },
  ],
  [{ anyOf: [{ type: "array" }, { type: "array", items: {} }] }, { kind: "json" }],
  [{ anyOf: [{ type: "object" }, { type: "object", properties: {} }] }, { kind: "json" }],
  [{ anyOf: [{ type: "array" }] }, { kind: "list", items: { kind: "json" } }],
  [{ anyOf: [{ type: "integer" }, {}] }, { kind: "json" }],
  [{ anyOf: [{ type: "integer" }, "no node"] }, { kind: "json" }],
  [{ anyOf: [{ type: "null" }] }, { kind: "nothing" }],
])("the node %j gets the control %j", (node, expected) => {
  expect(control(node, {})).toEqual(expected);
});

test("an object's properties are a framed box of its fields, its title above them", () => {
  const box = control(
    {
      type: "object",
      title: "Window",
      properties: {
        low: { type: "integer", title: "Lowest", default: 1, description: "The low end." },
        high_end: { type: "integer" },
        key: { type: "string", writeOnly: true },
        odd: "no node",
      },
      required: ["high_end"],
    },
    {},
  );
  const untitled = control({ type: "object", properties: {}, required: "none" }, {});

  expect(box).toMatchObject({ kind: "object", title: "Window", into: false });
  expect(box.kind === "object" && box.fields.map((field) => [field.name, field.key, field.title, field.required, field.fallback, field.control, field.named])).toEqual([
    ["low", "low", "Lowest", false, { kind: "default", value: 1 }, { kind: "number" }, null],
    ["high_end", "high_end", "High End", true, { kind: "required" }, { kind: "number" }, null],
    ["key", "key", "Key", false, { kind: "factory" }, null, { kind: "secret", variable: null }],
    ["odd", "odd", "Odd", false, { kind: "factory" }, { kind: "json" }, null],
  ]);
  expect(box.kind === "object" && box.fields[0]!.description).toBe("The low end.");
  expect(untitled).toEqual({ kind: "object", title: "a mapping", fields: [], into: false });
});

test("a model that holds itself is a framed box that holds itself, and a choice that holds itself a JSON box inside", () => {
  const defs = {
    Tree: {
      type: "object",
      title: "Tree",
      properties: { name: { type: "string" }, children: { type: "array", items: { $ref: "#/$defs/Tree" } } },
    },
    Nested: { anyOf: [{ type: "integer" }, { type: "array", items: { $ref: "#/$defs/Nested" } }] },
  };

  const tree = control({ $ref: "#/$defs/Tree" }, defs);
  const nested = control({ $ref: "#/$defs/Nested" }, defs);

  expect(tree.kind === "object" && tree.fields[1]!.control).toEqual({ kind: "list", items: tree });
  expect(nested).toEqual({
    kind: "choice",
    kinds: [A_NUMBER, { label: "a list", control: { kind: "list", items: { kind: "json" } }, tags: [] }],
  });
});

const SHAPES = {
  Circle: {
    type: "object",
    title: "Circle",
    properties: { kind: { const: "circle", default: "circle" }, radius: { type: "number" } },
  },
  Square: { type: "object", title: "Square", properties: { kind: { const: "square" }, side: { type: "number" } } },
  Dot: { type: "object", title: "Dot", properties: { kind: { const: 7 } } },
  Lizard: { type: "object", title: "Lizard", properties: { kind: { enum: ["lizard", "reptile"] } } },
};

test("a choice with a tag offers its tags, each a framed box that carries its tag and does not draw it", () => {
  const found = control(
    {
      oneOf: [{ $ref: "#/$defs/Circle" }, { $ref: "#/$defs/Square" }, { $ref: "#/$defs/Dot" }],
      discriminator: {
        propertyName: "kind",
        mapping: {
          circle: "#/$defs/Circle",
          square: "#/$defs/Square",
          dot: "#/$defs/Dot",
          reptile: "#/$defs/Lizard",
        },
      },
    },
    SHAPES,
  );

  expect(found.kind).toBe("choice");
  const kinds = found.kind === "choice" ? found.kinds : [];
  expect(kinds.map((kind) => [kind.label, kind.tags, kind.control.kind])).toEqual([
    ["circle", [["kind", "circle"]], "object"],
    ["square", [["kind", "square"]], "object"],
    ["dot", [["kind", 7]], "object"],
    ["reptile", [["kind", "reptile"]], "object"],
  ]);
  const square = kinds[1]!.control;
  expect(square.kind === "object" && square.fields.map((field) => [field.name, field.drawn])).toEqual([
    ["kind", false],
    ["side", true],
  ]);
});

test("a tag read from each member's own, and a choice with a tag inside one, its tags carried down", () => {
  const unmapped = control(
    { oneOf: [{ $ref: "#/$defs/Circle" }, { $ref: "#/$defs/Square" }], discriminator: { propertyName: "kind" } },
    SHAPES,
  );
  const inner = {
    oneOf: [{ $ref: "#/$defs/Circle" }],
    discriminator: { propertyName: "kind", mapping: { circle: "#/$defs/Circle" } },
  };
  const nested = control(
    { oneOf: [inner], discriminator: { propertyName: "family", mapping: { round: inner } } },
    SHAPES,
  );

  expect(unmapped.kind === "choice" && unmapped.kinds.map((kind) => kind.label)).toEqual(["circle", "square"]);
  expect(nested).toMatchObject({
    kind: "choice",
    kinds: [
      {
        label: "round",
        tags: [["family", "round"]],
        control: { kind: "choice", kinds: [{ label: "circle", tags: [["family", "round"], ["kind", "circle"]] }] },
      },
    ],
  });
});

test.each([
  [{ oneOf: [{ $ref: "#/$defs/Circle" }], discriminator: { mapping: {} } }],
  [{ oneOf: [], discriminator: { propertyName: "kind", mapping: { a: "#/$defs/Gone" } } }],
  [{ oneOf: [], discriminator: { propertyName: "kind", mapping: { a: 5 } } }],
  [{ oneOf: [], discriminator: { propertyName: "kind", mapping: { a: { type: "integer" } } } }],
  [{ oneOf: [{ $ref: "#/$defs/Circle" }, "no node"], discriminator: { propertyName: "kind" } }],
  [{ oneOf: [{ type: "object", properties: {} }], discriminator: { propertyName: "kind" } }],
])("a tag the form cannot follow makes %j a JSON box", (node) => {
  expect(control(node, SHAPES)).toEqual({ kind: "json" });
});

test("a choice with a tag beside other kinds offers its tags beside them; beside another object it is a JSON box", () => {
  const tagged = {
    oneOf: [{ $ref: "#/$defs/Circle" }],
    discriminator: { propertyName: "kind", mapping: { circle: "#/$defs/Circle" } },
  };

  const beside = control({ anyOf: [tagged, { type: "null" }, { type: "integer" }] }, SHAPES);
  const objects = control({ anyOf: [tagged, { $ref: "#/$defs/Square" }] }, SHAPES);

  expect(beside.kind === "choice" && beside.kinds.map((kind) => kind.label)).toEqual(["nothing", "a number", "circle"]);
  expect(objects).toEqual({ kind: "json" });
});

test("nested discriminated unions hide outer tags recursively, and cyclic, empty, untagged or duplicate tagged unions become a JSON box, and two tagged unions in one union are one choice", () => {
  const leaf = {
    type: "object",
    properties: {
      top: { const: "a" },
      mid: { const: "b" },
      kind: { const: "c" },
      x: { type: "integer" },
    },
  };
  const inner = {
    oneOf: [{ $ref: "#/$defs/Leaf" }],
    discriminator: { propertyName: "kind", mapping: { c: "#/$defs/Leaf" } },
  };
  const middle = {
    oneOf: [inner],
    discriminator: { propertyName: "mid", mapping: { b: inner } },
  };
  const deep = control(
    { oneOf: [middle], discriminator: { propertyName: "top", mapping: { a: middle } } },
    { Leaf: leaf },
  );
  expect(deep.kind).toBe("choice");
  if (deep.kind === "choice") {
    const midChoice = deep.kinds[0]!.control;
    expect(midChoice.kind).toBe("choice");
    if (midChoice.kind === "choice") {
      const innerChoice = midChoice.kinds[0]!.control;
      expect(innerChoice.kind).toBe("choice");
      if (innerChoice.kind === "choice") {
        expect(innerChoice.kinds[0]!.tags).toEqual([
          ["top", "a"],
          ["mid", "b"],
          ["kind", "c"],
        ]);
        expect(
          innerChoice.kinds[0]!.control.kind === "object" &&
            innerChoice.kinds[0]!.control.fields.map((field) => [field.name, field.drawn]),
        ).toEqual([
          ["top", false],
          ["mid", false],
          ["kind", false],
          ["x", true],
        ]);
      }
    }
  }

  const cyclicUntagged = {
    Loop: { anyOf: [{ $ref: "#/$defs/Loop" }, { type: "string" }] },
  };
  expect(control({ $ref: "#/$defs/Loop" }, cyclicUntagged)).toEqual({ kind: "json" });

  const cyclicTagged = {
    Loop: { oneOf: [{ $ref: "#/$defs/Loop" }], discriminator: { propertyName: "kind", mapping: { a: "#/$defs/Loop" } } },
  };
  expect(control({ $ref: "#/$defs/Loop" }, cyclicTagged)).toEqual({ kind: "json" });

  const untaggedChild = { anyOf: [{ $ref: "#/$defs/Circle" }, { type: "null" }] };
  expect(
    control({ oneOf: [untaggedChild], discriminator: { propertyName: "family", mapping: { round: untaggedChild } } }, SHAPES),
  ).toEqual({ kind: "json" });
  expect(control({ oneOf: [], discriminator: { propertyName: "kind", mapping: {} } }, SHAPES)).toEqual({ kind: "json" });
  expect(control({ oneOf: [], discriminator: { propertyName: "kind" } }, SHAPES)).toEqual({ kind: "json" });
  expect(control({ anyOf: [] }, SHAPES)).toEqual({ kind: "json" });
  expect(
    control({ oneOf: [{ $ref: "#/$defs/Circle" }, { $ref: "#/$defs/Circle" }], discriminator: { propertyName: "kind" } }, SHAPES),
  ).toEqual({ kind: "json" });

  const first = { oneOf: [{ $ref: "#/$defs/Circle" }], discriminator: { propertyName: "kind", mapping: { circle: "#/$defs/Circle" } } };
  const second = { oneOf: [{ $ref: "#/$defs/Square" }], discriminator: { propertyName: "kind", mapping: { square: "#/$defs/Square" } } };
  const joined = control({ anyOf: [first, second] }, SHAPES);
  expect(joined.kind === "choice" && joined.kinds.map((kind) => [kind.label, kind.tags, kind.control.kind])).toEqual([
    ["circle", [["kind", "circle"]], "object"],
    ["square", [["kind", "square"]], "object"],
  ]);

  const again = { oneOf: [{ $ref: "#/$defs/Square" }], discriminator: { propertyName: "kind", mapping: { circle: "#/$defs/Square" } } };
  expect(control({ anyOf: [first, again] }, SHAPES)).toEqual({ kind: "json" });

  const collide = { oneOf: [{ $ref: "#/$defs/Circle" }], discriminator: { propertyName: "kind", mapping: { nothing: "#/$defs/Circle" } } };
  expect(control({ anyOf: [collide, { type: "null" }] }, SHAPES)).toEqual({ kind: "json" });
});

test("two tagged unions with their own tag names, joined in a union, are one choice of all their kinds", () => {
  const tag = (name: string, value: string, more: Record<string, unknown> = {}) => ({
    type: "object",
    properties: { [name]: { const: value, default: value, type: "string" }, ...more },
  });
  const defs = {
    D: tag("t", "d"),
    E: tag("t", "e", { n: { type: "integer", default: 1 } }),
    F: tag("u", "f"),
    G: tag("u", "g", { m: { type: "integer", default: 2 } }),
  };
  const union = (name: string, members: Record<string, string>) => ({
    oneOf: Object.values(members).map((ref) => ({ $ref: ref })),
    discriminator: { propertyName: name, mapping: members },
  });

  const found = control(
    { anyOf: [union("t", { d: "#/$defs/D", e: "#/$defs/E" }), union("u", { f: "#/$defs/F", g: "#/$defs/G" })] },
    defs,
  );

  expect(found.kind === "choice" && found.kinds.map((kind) => [kind.label, kind.tags])).toEqual([
    ["d", [["t", "d"]]],
    ["e", [["t", "e"]]],
    ["f", [["u", "f"]]],
    ["g", [["u", "g"]]],
  ]);
});

test("a choice of a model and text names the model by its title", () => {
  const found = control({ anyOf: [{ $ref: "#/$defs/Square" }, { type: "string", format: "date" }] }, SHAPES);

  expect(found.kind === "choice" && found.kinds.map((kind) => kind.label)).toEqual(["Square", "text"]);
});

test("a setting the form names says what it is, and has no control", () => {
  const form = read(
    described(
      {
        token: { type: "string", writeOnly: true },
        key: { type: "string", writeOnly: true },
        odd: { "x-not-settable": "a callable" },
        deep: { type: "string" },
      },
      {
        token: { secret: true, required: true, hint: { positional: false, short: null, flag: null, envvar: "TOOL_TOKEN", group: null } },
        key: { secret: true },
        odd: { settable: false, why: "pydantic cannot describe its type" },
        deep: { settable: false, why: null },
      },
    ),
  );

  expect(form.fields.map((field) => [field.name, field.named, field.control])).toEqual([
    ["token", { kind: "secret", variable: "TOOL_TOKEN" }, null],
    ["key", { kind: "secret", variable: null }, null],
    ["odd", { kind: "not settable", why: "pydantic cannot describe its type" }, null],
    ["deep", { kind: "not settable", why: "" }, null],
  ]);
});

test("a nested model gone into is a framed box of its settings; one that may be nothing a choice of nothing and that box", () => {
  const inner = { host: setting({ keys: ["host"], required: true }), port: setting({ keys: ["port"], applies_when: [{ host: ["a"] }] }) };
  const form = read(
    described(
      {
        server: { $ref: "#/$defs/Server" },
        proxy: { anyOf: [{ $ref: "#/$defs/Server" }, { type: "null" }], default: null },
        held: { $ref: "#/$defs/Server", writeOnly: true },
        gone: {},
        lost: { $ref: "#/$defs/Gone" },
      },
      {
        server: { settings: inner },
        proxy: { settings: inner },
        held: { settings: inner, secret: true },
        gone: { settings: {} },
        lost: { settings: { a: setting({ keys: ["a"] }) } },
      },
      { Server: { type: "object", title: "Server", properties: { host: { type: "string" }, port: { type: "integer", default: 80 } } } },
    ),
  );

  const [server, proxy, held, gone, lost] = form.fields;
  expect(server!.control).toMatchObject({ kind: "object", title: "Server", into: true });
  const fields = server!.control?.kind === "object" ? server!.control.fields : [];
  expect(fields.map((field) => [field.name, field.required, field.control, field.fallback, field.when])).toEqual([
    ["host", true, { kind: "text", path: null, format: null }, { kind: "required" }, null],
    ["port", false, { kind: "number" }, { kind: "default", value: 80 }, [{ host: ["a"] }]],
  ]);
  expect(proxy!.control).toMatchObject({
    kind: "choice",
    kinds: [NOTHING, { label: "Server", control: { kind: "object", into: true }, tags: [] }],
  });
  expect(held!.control).toMatchObject({ kind: "object", into: true });
  expect(held!.named).toBeNull();
  expect(gone!.control).toEqual({ kind: "object", title: "a mapping", fields: [], into: true });
  expect(lost!.control).toMatchObject({ kind: "object", fields: [{ name: "a", control: { kind: "json" } }] });
});

test("a nested model taken as one value is a framed box of its schema, shown as its default until it is set", () => {
  const form = read(
    described(
      { window: { $ref: "#/$defs/Window", default: { low: 2 } }, odd: { "x-not-settable": "no" } },
      { window: { whole: "its default holds values its author set" }, odd: { whole: "x", settable: false } },
      { Window: { type: "object", title: "Window", properties: { low: { type: "integer", default: 1 } } } },
    ),
  );

  expect(form.fields[0]).toMatchObject({
    whole: true,
    control: { kind: "object", title: "Window", into: false },
    fallback: { kind: "default", value: { low: 2 } },
  });
  expect(form.fields[1]).toMatchObject({ whole: false, control: null });
});

test("a framed box read from the schema with a default of its own is one value, also inside another", () => {
  const defs = {
    Size: { type: "object", title: "Size", properties: { w: { type: "integer", default: 1 }, h: { type: "integer", default: 1 } } },
    Pallet: {
      type: "object",
      title: "Pallet",
      properties: { size: { $ref: "#/$defs/Size", default: { w: 5, h: 1 } }, plain: { $ref: "#/$defs/Size" }, key: { type: "string", writeOnly: true } },
    },
  };
  const form = read(
    described(
      { size: { $ref: "#/$defs/Size", default: { w: 5, h: 1 } }, plain: { $ref: "#/$defs/Size" }, pallet: { $ref: "#/$defs/Pallet" } },
      {},
      defs,
    ),
  );
  const pallet = form.fields[2]!.control;

  expect(form.fields.map((field) => [field.name, field.whole])).toEqual([
    ["size", true],
    ["plain", false],
    ["pallet", false],
  ]);
  expect(pallet?.kind === "object" && pallet.fields.map((field) => [field.name, field.whole])).toEqual([
    ["size", true],
    ["plain", false],
    ["key", false],
  ]);
});

test("a settings model that holds itself is read through the reference at its schema's top", () => {
  const form = read({
    version: 1,
    root: false,
    schema: {
      $ref: "#/$defs/Node",
      $defs: { Node: { type: "object", title: "Node", properties: { name: { type: "string" }, next: { $ref: "#/$defs/Node" } } } },
    },
    settings: { name: setting({ keys: ["name"] }), next: setting({ keys: ["next"], whole: "its model holds itself" }) },
  });

  expect(form.fields.map((field) => [field.name, field.control?.kind, field.whole])).toEqual([
    ["name", "text", false],
    ["next", "object", true],
  ]);
  expect(read({ ...RESIZE, schema: { $ref: "#/$defs/Gone" } }).fields[0]!.control).toEqual({ kind: "json" });
});

test("a definition named like an object's own property is read as any other", () => {
  const defs = JSON.parse('{"__proto__": {"type": "integer"}, "constructor": {"type": "boolean"}}');

  expect(control({ $ref: "#/$defs/__proto__" }, defs)).toEqual({ kind: "number" });
  expect(control({ $ref: "#/$defs/constructor" }, defs)).toEqual({ kind: "check" });
  expect(control({ $ref: "#/$defs/toString" }, defs)).toEqual({ kind: "json" });
});

test("a $ref is followed to its definition, and refs that go round are a JSON box", () => {
  const defs = {
    Cache: { enum: ["none", "disk"], title: "Cache", type: "string" },
    Alias: { $ref: "#/$defs/Cache" },
    Round: { $ref: "#/$defs/Again" },
    Again: { $ref: "#/$defs/Round" },
  };

  expect(resolve({ $ref: "#/$defs/Alias" }, defs)).toBe(defs.Cache);
  expect(resolve({ $ref: "#/$defs/Round" }, defs)).toBeNull();
  expect(only({ $ref: "#/$defs/Alias", default: "none" }, defs)).toMatchObject({
    title: "Value",
    control: { kind: "select", values: ["none", "disk"] },
    fallback: { kind: "default", value: "none" },
  });
  expect(only({ $ref: "#/$defs/Round" }, defs).control).toEqual({ kind: "json" });
});

test("a const equal to its default offers nothing and is not drawn", () => {
  expect(only({ const: "k", default: "k" }).drawn).toBe(false);
  expect(only({ enum: [{ a: [1] }], default: { a: [1] } }).drawn).toBe(false);
  expect(only({ const: "k" }).drawn).toBe(true);
  expect(only({ const: "k", default: "j" }).drawn).toBe(true);
  expect(only({ enum: ["k", "l"], default: "k" }).drawn).toBe(true);
  expect(only({ type: "string", default: "k" }).drawn).toBe(true);
});

test("an unset setting takes its default, a value made when it runs, or is required", () => {
  const form = read(
    described(
      { a: { type: "integer", default: 0 }, b: { type: "integer" }, c: { type: "integer" } },
      { c: { required: true } },
    ),
  );

  expect(form.fields.map((field) => field.fallback)).toEqual([
    { kind: "default", value: 0 },
    { kind: "factory" },
    { kind: "required" },
  ]);
});

test("a setting is read only under its described keys, and sent under the first", () => {
  const description = described(
    { "image-size": { type: "integer", title: "Image Size" }, deep: { type: "integer" } },
    {
      "image-size": {
        keys: ["image-size", "size", ["nested", 0]],
        group: "Data",
        hint: { positional: false, short: "-s", flag: "--side", envvar: null, group: "Data" },
      },
      deep: { keys: [["a", "b"]], settable: false, why: "it is read only through an alias path" },
    },
  );
  description.settings = {
    image_size: description.settings["image-size"]!,
    deep: description.settings["deep"]!,
  };

  const [size, deep] = read(description).fields;
  expect(size).toMatchObject({
    name: "image_size",
    key: "image-size",
    keys: ["image-size", "size"],
    reads: ["image-size", "size", "nested"],
    title: "Image Size",
    group: "Data",
    flag: "--side",
    short: "-s",
  });
  expect(deep).toMatchObject({
    key: "deep",
    keys: [],
    reads: ["a"],
    named: { kind: "not settable", why: "it is read only through an alias path" },
  });
});

test("a setting pydantic's schema leaves out gets a plain node", () => {
  const description = described({});
  description.settings["gone"] = {
    ...described({ gone: {} }).settings["gone"]!,
    settable: false,
  };
  description.schema = { type: "object" };

  expect(read(description).fields[0]).toMatchObject({
    title: "Gone",
    named: { kind: "not settable" },
    fallback: { kind: "factory" },
  });
});

test("a root model's one setting is its value, read from the whole schema", () => {
  const form = read({
    version: 1,
    root: true,
    schema: { type: "integer", title: "Count", default: 3 },
    settings: { root: { ...described({ root: {} }).settings["root"]!, keys: [] } },
  });

  expect(form.root).toBe(true);
  expect(form.fields[0]).toMatchObject({
    name: "root",
    key: null,
    keys: [],
    title: "Count",
    control: { kind: "number" },
    fallback: { kind: "default", value: 3 },
  });
});

test("a key is titled as pydantic titles a field", () => {
  expect(titled("image_size")).toBe("Image Size");
  expect(titled("rate2x")).toBe("Rate2X");
  expect(titled("ÉTÉ_long")).toBe("Été Long");
});

test.each([
  [1, 1, true],
  ["a", "b", false],
  [[1, [2]], [1, [2]], true],
  [[1], [1, 2], false],
  [[1], { 0: 1 }, false],
  [{ a: 1, b: [2] }, { b: [2], a: 1 }, true],
  [{ a: 1 }, { a: 1, b: 2 }, false],
  [{ a: 1 }, { b: 1 }, false],
  [{ a: 1 }, null, false],
  [null, { a: 1 }, false],
])("%j and %j are the same: %s", (a, b, expected) => {
  expect(same(a, b)).toBe(expected);
});

test("a kind's settings are read from its schema as a framed box's, the kind left out", () => {
  const fields = kindFields(KINDS["slurm"]!);

  expect(fields.map((field) => [field.name, field.title, field.control, field.fallback, field.required])).toEqual([
    ["partition", "Partition", { kind: "choice", kinds: [NOTHING, TEXT] }, { kind: "default", value: null }, false],
    ["cpus", "Cpus", { kind: "choice", kinds: [NOTHING, A_NUMBER] }, { kind: "default", value: null }, false],
    ["gpus", "Gpus", { kind: "choice", kinds: [NOTHING, A_NUMBER] }, { kind: "default", value: null }, false],
    ["mem", "Mem", { kind: "choice", kinds: [NOTHING, TEXT] }, { kind: "default", value: null }, false],
    ["time_minutes", "Time Minutes", { kind: "choice", kinds: [NOTHING, A_NUMBER] }, { kind: "default", value: null }, false],
    ["extra", "Extra", { kind: "list", items: { kind: "text", path: null, format: null } }, { kind: "factory" }, false],
    ["setup", "Before the tool", { kind: "list", items: { kind: "text", path: null, format: null } }, { kind: "factory" }, false],
  ]);
  expect(fields.map((field) => field.description)).toEqual([
    "Slurm's partition; PBS's queue.",
    "CPUs.",
    "GPUs.",
    "Memory in the scheduler's syntax: Slurm 32G, PBS 32gb.",
    "The time limit in minutes.",
    "Directive lines as written after #SBATCH or #PBS.",
    "Lines of shell the job runs before the tool starts, one per line, such as module load cuda.",
  ]);
  expect(fields[0]).toMatchObject({ key: "partition", keys: ["partition"], drawn: true, whole: false, secret: false });
});

test("each kind's settings are its own: this machine its lines before the tool, ssh a host too, a container its engine and image", () => {
  const lines = { kind: "list", items: { kind: "text", path: null, format: null } };
  expect(kindFields(KINDS["local"]!).map((field) => [field.name, field.control, field.required])).toEqual([
    ["setup", lines, false],
  ]);
  expect(kindFields(KINDS["ssh"]!).map((field) => [field.name, field.control, field.required])).toEqual([
    ["host", { kind: "text", path: null, format: null }, true],
    ["setup", lines, false],
  ]);
  expect(kindFields(KINDS["container"]!).map((field) => [field.name, field.control, field.required])).toEqual([
    ["engine", { kind: "select", values: ["docker", "podman", "apptainer"] }, true],
    ["image", { kind: "text", path: null, format: null }, true],
  ]);
});

test("a kind's schema is read through its $defs, and one that is no model's has no settings", () => {
  const fields = kindFields({
    $ref: "#/$defs/Far",
    $defs: { Far: { type: "object", properties: { kind: { const: "far" }, port: { type: "integer", default: 22 } } } },
  });

  expect(fields.map((field) => [field.name, field.control, field.fallback])).toEqual([
    ["port", { kind: "number" }, { kind: "default", value: 22 }],
  ]);
  expect(kindFields({ type: "string" })).toEqual([]);
});

test("a location's saved values are the defaults of a copy of its kind's schema, and a saved setting is not required", () => {
  const schema = KINDS["slurm"]!;
  const saved = { kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] };

  const fields = kindFields(savedAsDefaults(schema, saved));
  const host = kindFields(savedAsDefaults(KINDS["ssh"]!, { kind: "ssh", host: "gpu1" }))[0]!;

  expect(fields.map((field) => [field.name, field.fallback])).toEqual([
    ["partition", { kind: "default", value: "gpu" }],
    ["cpus", { kind: "default", value: 8 }],
    ["gpus", { kind: "default", value: null }],
    ["mem", { kind: "default", value: null }],
    ["time_minutes", { kind: "default", value: null }],
    ["extra", { kind: "default", value: [] }],
    ["setup", { kind: "default", value: [] }],
  ]);
  expect([host.required, host.fallback]).toEqual([false, { kind: "default", value: "gpu1" }]);
  expect(schema["properties"]).toMatchObject({ cpus: { default: null } });
});

test("a setting a location does not save keeps its own default, or stays required", () => {
  const host = kindFields(savedAsDefaults(KINDS["ssh"]!, { kind: "ssh" }))[0]!;

  expect([host.required, host.fallback]).toEqual([true, { kind: "required" }]);
  expect(savedAsDefaults({ type: "object" }, { port: 22 })).toEqual({ type: "object", properties: {}, required: [] });
});
