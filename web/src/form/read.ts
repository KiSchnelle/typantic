// The form's reader: a command's description as the fields of its form. Each
// setting at the top, and each setting of a nested model the description goes
// into, is a field that gets a control by its schema node, or is named as a
// secret or a setting that cannot be set. Inside a value that is one unit (a
// list's item, a choice's kind, a model taken as one value), the schema's own
// properties are the fields of a framed box.

import type { Description, JsonValue, Setting, Value } from "../types.ts";

// A choice's kind: how the select names it, its control, and the tags a value
// of it carries, each a property and the value that selects it.
export type Kind = { label: string; control: Control; tags: [string, JsonValue][] };

// What a path's box takes, by its format: any path, a file's or a folder's.
export type Takes = "path" | "file-path" | "directory-path";

export type Control =
  // A text box; `path` where it takes a path, which it may pick with Browse.
  | { kind: "text"; path: Takes | null; format: string | null }
  | { kind: "number" }
  | { kind: "check" }
  | { kind: "select"; values: JsonValue[] }
  | { kind: "nothing" }
  | { kind: "list"; items: Control }
  | { kind: "tuple"; slots: Control[] }
  | { kind: "map"; values: Control }
  // A framed box: a model's fields, of which only those set are sent; `into`
  // where it is a nested model the description goes into, which is not sent
  // while nothing in it is set, unless it is required: then it is sent as `{}`.
  | { kind: "object"; title: string; fields: Field[]; into: boolean }
  | { kind: "choice"; kinds: Kind[] }
  | { kind: "json" };

// A setting the form names without a box: a secret, with the variable the job
// reads it from, or a setting that cannot be set, with the reason.
export type Named =
  | { kind: "secret"; variable: string | null }
  | { kind: "not settable"; why: string };

// What an unset setting takes: its default, a value made when it runs, or
// none, which makes it required.
export type Fallback =
  | { kind: "default"; value: JsonValue }
  | { kind: "factory" }
  | { kind: "required" };

export type Field = {
  // The setting's name in its model, or a property's name.
  name: string;
  // The key it is sent under; null for a root model's value, sent as itself.
  key: string | null;
  // Every text key it is read under, as its description names them.
  keys: string[];
  // Every top-level key of the settings it reads: its keys, and the first
  // step of each alias path it is read through.
  reads: string[];
  title: string;
  description: string | null;
  required: boolean;
  group: string | null;
  flag: string | null;
  short: string | null;
  // Its control, or null where the form only names it, as `named` says.
  control: Control | null;
  named: Named | null;
  // The description marks it as secret: it is a secret, or holds one.
  secret: boolean;
  // A value taken as one: a nested model the description takes so, or a framed
  // box read from the schema with a default of its own; its default and
  // Replace stand until it is set.
  whole: boolean;
  fallback: Fallback;
  // A const equal to its default offers nothing and is not drawn.
  drawn: boolean;
  // The alternatives under which it counts: in each, the values its model's
  // other settings must all have. Null where it always counts.
  when: { [name: string]: Value[] }[] | null;
};

export type Form = { root: boolean; fields: Field[] };

export const PATHS: readonly Takes[] = ["path", "file-path", "directory-path"];

type Node = { [key: string]: unknown };

function isNode(value: unknown): value is Node {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// The node a `$ref` points to, followed to the end; null where one points
// nowhere or the refs go round.
export function resolve(start: Node, defs: Node): Node | null {
  let node = start;
  const seen = new Set<string>();
  while (typeof node["$ref"] === "string") {
    const ref = node["$ref"];
    const name = ref.slice(ref.lastIndexOf("/") + 1);
    const next = Object.hasOwn(defs, name) ? defs[name] : undefined;
    if (seen.has(ref) || !ref.startsWith("#/$defs/") || !isNode(next)) {
      return null;
    }
    seen.add(ref);
    node = next;
  }
  return node;
}

// Two JSON values are the same: an object's keys in any order.
export function same(a: JsonValue, b: JsonValue): boolean {
  if (Array.isArray(a) || Array.isArray(b)) {
    return (
      Array.isArray(a) &&
      Array.isArray(b) &&
      a.length === b.length &&
      a.every((each, at) => same(each, b[at]!))
    );
  }
  if (isNode(a) || isNode(b)) {
    if (!isNode(a) || !isNode(b)) {
      return false;
    }
    const keys = Object.keys(a);
    return (
      keys.length === Object.keys(b).length &&
      keys.every((key) => Object.hasOwn(b, key) && same(a[key]!, b[key]!))
    );
  }
  return a === b;
}

// A key as pydantic titles it: each word capitalised, underscores as spaces.
export function titled(key: string): string {
  return key
    .replace(/\p{L}+/gu, (word) => word[0]!.toUpperCase() + word.slice(1).toLowerCase())
    .replaceAll("_", " ");
}

export const JSON_BOX: Control = { kind: "json" };

const NOTHING: Control = { kind: "nothing" };

const OPAQUE = ["allOf", "not", "if", "then", "else", "x-not-settable"];

type JsonKind = "string" | "number" | "boolean" | "null" | "array" | "object";

export function kindOf(value: JsonValue): JsonKind {
  if (value === null) {
    return "null";
  }
  if (Array.isArray(value)) {
    return "array";
  }
  return typeof value as "string" | "number" | "boolean" | "object";
}

// The kind of JSON value the box of a choice's member gives: a framed box's
// or a mapping's an object.
function given(control: Control): JsonKind {
  switch (control.kind) {
    case "text":
      return "string";
    case "number":
      return "number";
    case "check":
      return "boolean";
    case "nothing":
      return "null";
    case "list":
    case "tuple":
      return "array";
    default:
      return "object";
  }
}

// How a choice's select names a kind of JSON value; an object by its model's
// title.
function labelled(kind: JsonKind, control: Control): string {
  switch (kind) {
    case "number":
      return "a number";
    case "string":
      return "text";
    case "boolean":
      return "on or off";
    case "array":
      return "a list";
    default:
      return control.kind === "object" ? control.title : "a mapping";
  }
}

// One control for members of one scalar kind: a box where any member is one,
// else a select of every value.
function merged(controls: Control[]): Control {
  if (controls.length === 1) {
    return controls[0]!;
  }
  const values = controls.flatMap((each) => (each.kind === "select" ? each.values : []));
  const boxed = controls.filter((each) => each.kind !== "select");
  if (boxed.length === 0) {
    return { kind: "select", values };
  }
  const texts = boxed.filter((each) => each.kind === "text");
  if (texts.length === 0) {
    return boxed[0]!;
  }
  const formats = new Set(texts.map((each) => each.format));
  // Members that take paths of two kinds take any path.
  const paths = new Set(texts.flatMap((each) => (each.path === null ? [] : [each.path])));
  return {
    kind: "text",
    path: paths.size === 0 ? null : paths.size === 1 ? [...paths][0]! : "path",
    format: formats.size === 1 ? texts[0]!.format : null,
  };
}

// The properties of an object node, each its name and its node; an empty node
// where a property is no node.
function properties(node: Node): [string, Node][] {
  const found = node["properties"];
  return isNode(found)
    ? Object.entries(found).map(([name, each]): [string, Node] => [name, isNode(each) ? each : {}])
    : [];
}

function fallbackOf(node: Node, required: boolean): Fallback {
  if (Object.hasOwn(node, "default")) {
    return { kind: "default", value: node["default"] as JsonValue };
  }
  return required ? { kind: "required" } : { kind: "factory" };
}

// Whether a framed box read from the schema has a default of its own: an edit
// to one of its settings would have the rest built anew from its class's
// defaults, so it is taken as one value.
function ownDefault(control: Control | null, fallback: Fallback): boolean {
  return control?.kind === "object" && !control.into && fallback.kind === "default";
}

// Whether a select of one value equal to its default offers nothing.
function lone(control: Control | null, fallback: Fallback): boolean {
  return (
    control?.kind === "select" &&
    control.values.length === 1 &&
    fallback.kind === "default" &&
    same(control.values[0]!, fallback.value)
  );
}

// Hide `tag` in a variant's object fields, recursing into nested tagged choices
// so outer discriminator tags are carried down and hidden at every level.
function stripTag(control: Control, tag: string, label: string): { control: Control; written: JsonValue } {
  if (control.kind === "object") {
    const prop = control.fields.find((field) => field.name === tag);
    const written = prop?.control?.kind === "select" && prop.control.values.length === 1 ? prop.control.values[0]! : label;
    const fields = control.fields.map((field) => (field.name === tag ? { ...field, drawn: false } : field));
    return { control: { ...control, fields }, written };
  }
  const kinds = (control as Extract<Control, { kind: "choice" }>).kinds.map((each) => {
    const inner = stripTag(each.control, tag, label);
    return { ...each, control: inner.control, tags: [[tag, inner.written], ...each.tags] as [string, JsonValue][] };
  });
  return { control: { kind: "choice", kinds }, written: kinds[0]!.tags[0]![1] };
}

// A reader of one description's schema: each node's control, read once, so
// that a model that holds itself is a box that holds itself.
class Reader {
  private readonly read = new Map<Node, Control>();
  private readonly reading = new Set<Node>();

  constructor(private readonly defs: Node) {}

  resolve(node: Node): Node | null {
    return resolve(node, this.defs);
  }

  control(start: Node): Control {
    const node = this.resolve(start);
    if (node === null || OPAQUE.some((key) => key in node)) {
      return JSON_BOX;
    }
    const known = this.read.get(node);
    if (known !== undefined) {
      return known;
    }
    if (this.reading.has(node)) {
      return JSON_BOX;
    }
    this.reading.add(node);
    const made = this.made(node);
    this.reading.delete(node);
    return made;
  }

  private made(node: Node): Control {
    const members = node["anyOf"] ?? node["oneOf"];
    if (Array.isArray(members)) {
      return isNode(node["discriminator"]) ? this.tagged(node, node["discriminator"]) : this.choice(members);
    }
    if (Array.isArray(node["enum"])) {
      return { kind: "select", values: node["enum"] as JsonValue[] };
    }
    if ("const" in node) {
      return { kind: "select", values: [node["const"] as JsonValue] };
    }
    switch (node["type"]) {
      case "string": {
        const format = typeof node["format"] === "string" ? node["format"] : null;
        const path = PATHS.find((each) => each === format) ?? null;
        return path !== null ? { kind: "text", path, format: null } : { kind: "text", path: null, format };
      }
      case "integer":
      case "number":
        return { kind: "number" };
      case "boolean":
        return { kind: "check" };
      case "array":
        return this.array(node);
      case "object":
        return "properties" in node ? this.object(node) : this.map(node);
      default:
        return JSON_BOX;
    }
  }

  private array(node: Node): Control {
    const slots = node["prefixItems"];
    const items = node["items"];
    if (Array.isArray(slots)) {
      if (items !== undefined && items !== false) {
        return JSON_BOX;
      }
      const made: Control = { kind: "tuple", slots: [] };
      this.read.set(node, made);
      made.slots.push(...slots.map((slot) => this.control(isNode(slot) ? slot : {})));
      return made;
    }
    const made = { kind: "list", items: JSON_BOX } as { kind: "list"; items: Control };
    this.read.set(node, made);
    made.items = this.control(isNode(items) ? items : {});
    return made;
  }

  private map(node: Node): Control {
    const patterns = node["patternProperties"];
    let values: unknown = node["additionalProperties"];
    if (isNode(patterns)) {
      const found = Object.values(patterns);
      if (found.length !== 1 || values !== undefined) {
        return JSON_BOX;
      }
      values = found[0];
    }
    const made = { kind: "map", values: JSON_BOX } as { kind: "map"; values: Control };
    this.read.set(node, made);
    made.values = this.control(isNode(values) ? values : {});
    return made;
  }

  // A framed box of an object's properties, as its schema has them.
  private object(node: Node): Control {
    const title = typeof node["title"] === "string" ? node["title"] : "a mapping";
    const made: Control = { kind: "object", title, fields: [], into: false };
    this.read.set(node, made);
    const required = Array.isArray(node["required"]) ? node["required"] : [];
    for (const [name, prop] of properties(node)) {
      const needed = required.includes(name);
      const secret = prop["writeOnly"] === true;
      const control = secret ? null : this.control(prop);
      const fallback = fallbackOf(prop, needed);
      made.fields.push({
        name,
        key: name,
        keys: [name],
        reads: [name],
        title: typeof prop["title"] === "string" ? prop["title"] : titled(name),
        description: typeof prop["description"] === "string" ? prop["description"] : null,
        required: needed,
        group: null,
        flag: null,
        short: null,
        control,
        named: secret ? { kind: "secret", variable: null } : null,
        secret,
        whole: ownDefault(control, fallback),
        fallback,
        drawn: !lone(control, fallback),
        when: null,
      });
    }
    return made;
  }

  // A choice by its tag: each kind a variant, the tag's property not drawn in
  // it, since the select chooses it.
  private tagged(node: Node, discriminator: Node): Control {
    const tag = discriminator["propertyName"];
    const mapping = discriminator["mapping"];
    if (typeof tag !== "string") {
      return JSON_BOX;
    }
    const targets: [string, Node | null][] = isNode(mapping)
      ? Object.entries(mapping).map(([label, target]) => [
          label,
          typeof target === "string" ? this.resolve({ $ref: target }) : isNode(target) ? target : null,
        ])
      : ((node["anyOf"] ?? node["oneOf"]) as unknown[]).map((member): [string, Node | null] => {
          const found = isNode(member) ? this.resolve(member) : null;
          const prop = found === null ? undefined : properties(found).find(([name]) => name === tag);
          const value = prop?.[1]["const"];
          return [typeof value === "string" ? value : "", found];
        });
    if (targets.length === 0) {
      return JSON_BOX;
    }
    const kinds: Kind[] = [];
    const seen = new Set<string>();
    for (const [label, target] of targets) {
      if (target === null || label === "" || seen.has(label)) {
        return JSON_BOX;
      }
      seen.add(label);
      const control = this.control(target);
      if (control.kind !== "object" && !(control.kind === "choice" && control.kinds.every((each) => each.tags.length > 0))) {
        return JSON_BOX;
      }
      const stripped = stripTag(control, tag, label);
      kinds.push({ label, control: stripped.control, tags: [[tag, stripped.written]] });
    }
    return { kind: "choice", kinds };
  }

  // The members of a choice, nested choices without a tag flattened.
  private flattened(members: unknown[], seen = new Set(this.reading)): (Node | null)[] {
    return members.flatMap((member) => {
      const node = isNode(member) ? this.resolve(member) : null;
      const inner = node?.["anyOf"] ?? node?.["oneOf"];
      if (node !== null && Array.isArray(inner) && !isNode(node["discriminator"])) {
        if (seen.has(node)) {
          return [null];
        }
        const next = new Set(seen);
        next.add(node);
        return this.flattened(inner, next);
      }
      return [node];
    });
  }

  // A choice without a tag, by the kind of JSON value each member takes:
  // null is nothing; scalars of one kind are one control, as pydantic picks
  // the member; two lists or two objects, or a member that is no plain node,
  // make a JSON box. A choice of one kind is that kind's control. The kinds of
  // its tagged members join as one choice, each by its tags, and two kinds of
  // one label make a JSON box.
  private choice(members: unknown[]): Control {
    const groups = new Map<JsonKind, Control[]>();
    const tagged: Kind[] = [];
    for (const node of this.flattened(members)) {
      const control = node === null ? JSON_BOX : node["type"] === "null" ? NOTHING : this.control(node);
      if (control.kind === "json") {
        return JSON_BOX;
      }
      const parts: Control[] =
        control.kind === "select"
          ? [...new Set(control.values.map(kindOf))].map((kind) => ({
              kind: "select",
              values: control.values.filter((value) => kindOf(value) === kind),
            }))
          : [control];
      for (const part of parts) {
        if (part.kind === "choice") {
          tagged.push(...part.kinds);
          continue;
        }
        const kind = part.kind === "select" ? kindOf(part.values[0]!) : given(part);
        groups.set(kind, [...(groups.get(kind) ?? []), part]);
      }
    }
    const objects = (groups.get("object") ?? []).length + (tagged.length > 0 ? 1 : 0);
    if ((groups.get("array") ?? []).length > 1 || objects > 1) {
      return JSON_BOX;
    }
    const kinds: Kind[] = [];
    if (groups.has("null")) {
      kinds.push({ label: "nothing", control: NOTHING, tags: [] });
      groups.delete("null");
    }
    for (const [kind, controls] of groups) {
      const control = merged(controls);
      kinds.push({ label: labelled(kind, control), control, tags: [] });
    }
    kinds.push(...tagged);
    if (kinds.length === 0 || new Set(kinds.map((each) => each.label)).size !== kinds.length) {
      return JSON_BOX;
    }
    return kinds.length === 1 ? kinds[0]!.control : { kind: "choice", kinds };
  }

  // A setting of a model, at the top or inside a nested model gone into.
  setting(name: string, setting: Setting, node: Node, root: boolean): Field {
    const keys = [...new Set(setting.keys.filter((key): key is string => typeof key === "string"))];
    const reads = [...new Set(setting.keys.map((key) => (typeof key === "string" ? key : String(key[0]))))];
    const first = setting.keys[0];
    const written = typeof first === "string" ? first : name;
    let control: Control | null = null;
    let named: Named | null = null;
    if (setting.settings !== null && setting.settable) {
      control = this.nested(setting.settings, node);
    } else if (setting.secret) {
      named = { kind: "secret", variable: setting.hint?.envvar ?? null };
    } else if (!setting.settable) {
      named = { kind: "not settable", why: setting.why ?? "" };
    } else {
      control = this.control(node);
    }
    const fallback = fallbackOf(node, setting.required);
    return {
      name,
      key: root ? null : written,
      keys,
      reads,
      title: typeof node["title"] === "string" ? node["title"] : titled(written),
      description: typeof node["description"] === "string" ? node["description"] : null,
      required: setting.required,
      group: setting.group,
      flag: setting.hint?.flag ?? null,
      short: setting.hint?.short ?? null,
      control,
      named,
      secret: setting.secret,
      whole: control !== null && (setting.whole !== null || ownDefault(control, fallback)),
      fallback,
      drawn: !lone(control, fallback),
      when: setting.applies_when,
    };
  }

  // A nested model gone into: a framed box of its settings, or where it may be
  // nothing, a choice of nothing and that box.
  private nested(settings: { [name: string]: Setting }, node: Node): Control {
    const members = this.flattened([node]);
    const model = members.find((each) => each !== null && each["type"] !== "null") ?? {};
    const fields = Object.entries(settings).map(([name, setting]) =>
      this.setting(name, setting, propertyNode(model, name, setting), false),
    );
    const title = typeof model["title"] === "string" ? model["title"] : "a mapping";
    const box: Control = { kind: "object", title, fields, into: true };
    if (!members.some((each) => each !== null && each["type"] === "null")) {
      return box;
    }
    return {
      kind: "choice",
      kinds: [
        { label: "nothing", control: NOTHING, tags: [] },
        { label: title, control: box, tags: [] },
      ],
    };
  }
}

// The node of a setting among its model's properties, read under the key it
// is written with; an empty node where the schema leaves it out.
function propertyNode(model: Node, name: string, setting: Setting): Node {
  const first = setting.keys[0];
  const written = typeof first === "string" ? first : name;
  const found = properties(model).find(([key]) => key === written);
  return found === undefined ? {} : found[1];
}

// Read the top of the schema through `$defs`, so that a model that holds
// itself, whose schema's top is a reference, is read as its definition.
export function read(description: Description): Form {
  const schema: Node = description.schema;
  const defs = isNode(schema["$defs"]) ? schema["$defs"] : {};
  const reader = new Reader(defs);
  const top = reader.resolve(schema) ?? {};
  const fields = Object.entries(description.settings).map(([name, setting]) =>
    reader.setting(name, setting, description.root ? schema : propertyNode(top, name, setting), description.root),
  );
  return { root: description.root, fields };
}

// The control a schema node gets, read alone.
export function control(node: Node, defs: Node): Control {
  return new Reader(defs).control(node);
}

// The property of a run location's schema that names its kind, which a select
// of its own chooses.
export const KIND = "kind";

// The settings of a run location of one kind, read from the kind's schema as
// a framed box reads a model's properties: each with the schema's own title,
// description and default, and the control a tool's setting of that schema
// gets. The kind is not among them. None where the schema is no model's.
export function kindFields(schema: Node): Field[] {
  const defs = isNode(schema["$defs"]) ? schema["$defs"] : {};
  const made = new Reader(defs).control(schema);
  return made.kind === "object" ? made.fields.filter((field) => field.name !== KIND) : [];
}

// A copy of a kind's schema whose defaults are the values a location saves,
// so that its settings show them as their defaults; a setting it saves is no
// longer required.
export function savedAsDefaults(schema: Node, saved: { [key: string]: JsonValue }): Node {
  const shown = Object.fromEntries(
    properties(schema).map(([name, node]) => [
      name,
      Object.hasOwn(saved, name) ? { ...node, default: saved[name] } : node,
    ]),
  );
  const required = Array.isArray(schema["required"])
    ? schema["required"].filter((name) => !Object.hasOwn(saved, String(name)))
    : [];
  return { ...schema, properties: shown, required };
}
