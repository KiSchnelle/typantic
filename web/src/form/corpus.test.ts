// @vitest-environment node
// The form over the catalogue of field types, written by
// scripts/gen_catalogue.py: every description is read, and every setting gets a
// control or is named as a secret or a setting that cannot be set. Each valid
// sample the form can hold is set through the form twice and sent as the same
// JSON: typed in as a person types it, each number as its literal and a JSON
// box's text as written, and filled as a project's usual value fills it, read
// as the browser reads JSON. The samples the form cannot hold are counted, each
// with its reason, and so are those held whose usual values are not checked.

import { readFileSync } from "node:fs";
import { expect, test } from "vitest";
import { given } from "./body.ts";
import { read, type Control, type Form } from "./read.ts";
import { EMPTY, entries, fill, kindFor, typed, type Draft, type Kept } from "./state.ts";
import type { Description, JsonValue } from "../types.ts";

type Catalogued = {
  id: string;
  description: Description;
  // Each valid sample's keys with the JSON text of their values; a root
  // model's sample as the JSON text of its value; null for another sample that
  // is no mapping.
  samples: ([string, string][] | string | null)[];
};

const CATALOGUE: Catalogued[] = JSON.parse(
  readFileSync(new URL("../../test/catalogue.json", import.meta.url), "utf-8"),
).entries;

// A part of a sample as Python wrote it, with its text without spaces: a
// number keeps its literal, `NaN` and `Infinity` among them.
type Part =
  | { kind: "number"; text: string }
  | { kind: "plain"; value: string | boolean | null; text: string }
  | { kind: "array"; items: Part[]; text: string }
  | { kind: "object"; pairs: [string, Part][]; text: string };

const NUMBER = /-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|NaN|-?Infinity/y;
const STRING = /"(?:[^"\\]|\\.)*"/y;

function parse(source: string): Part {
  let at = 0;
  const space = () => {
    while (/\s/.test(source[at] ?? "")) {
      at += 1;
    }
  };
  const token = (pattern: RegExp): string => {
    pattern.lastIndex = at;
    const found = pattern.exec(source)![0];
    at += found.length;
    return found;
  };
  const part = (): Part => {
    space();
    const first = source[at];
    if (first === "[") {
      at += 1;
      const items: Part[] = [];
      space();
      while (source[at] !== "]") {
        items.push(part());
        space();
        at += source[at] === "," ? 1 : 0;
        space();
      }
      at += 1;
      return { kind: "array", items, text: `[${items.map((each) => each.text).join(",")}]` };
    }
    if (first === "{") {
      at += 1;
      const pairs: [string, Part][] = [];
      space();
      while (source[at] !== "}") {
        const key = JSON.parse(token(STRING)) as string;
        space();
        at += 1;
        pairs.push([key, part()]);
        space();
        at += source[at] === "," ? 1 : 0;
        space();
      }
      at += 1;
      const text = `{${pairs.map(([key, each]) => `${JSON.stringify(key)}:${each.text}`).join(",")}}`;
      return { kind: "object", pairs, text };
    }
    if (first === '"') {
      const text = token(STRING);
      return { kind: "plain", value: JSON.parse(text) as string, text };
    }
    for (const [word, value] of [["true", true], ["false", false], ["null", null]] as const) {
      if (source.startsWith(word, at)) {
        at += word.length;
        return { kind: "plain", value, text: word };
      }
    }
    return { kind: "number", text: token(NUMBER) };
  };
  return part();
}

// A part as the browser reads it; undefined for a number JSON does not have.
function value(part: Part): JsonValue | undefined {
  try {
    return JSON.parse(part.text) as JsonValue;
  } catch {
    return undefined;
  }
}

// Why a sample cannot be held.
class Unheld extends Error {}

// A part typed into a control as a person types it: a number box gets the
// number's literal, a JSON box the part's text, a text box its text; a part
// no box at its place shows goes into a JSON box there, as its text.
function typeIn(control: Control, part: Part, setting: boolean): Draft {
  const box: Draft = { kind: "json", text: part.text };
  switch (control.kind) {
    case "number":
      return part.kind === "number" ? { kind: "text", text: part.text } : box;
    case "json":
      return box;
    case "list":
      return part.kind === "array" ? { kind: "rows", rows: part.items.map((each) => typeIn(control.items, each, false)) } : box;
    case "tuple":
      return part.kind === "array" && part.items.length === control.slots.length
        ? { kind: "rows", rows: part.items.map((each, at) => typeIn(control.slots[at]!, each, false)) }
        : box;
    case "map":
      return part.kind === "object"
        ? { kind: "pairs", pairs: part.pairs.map(([key, each]) => ({ key, value: typeIn(control.values, each, false) })) }
        : box;
    case "object": {
      if (part.kind !== "object") {
        return box;
      }
      const set: [string, Draft][] = [];
      for (const [key, each] of part.pairs) {
        const field = control.fields.find((one) => one.keys.includes(key));
        if (field?.named?.kind === "secret") {
          throw new Unheld("a secret inside a setting");
        }
        if (field?.control == null || set.some(([name]) => name === field.name)) {
          return box;
        }
        set.push([field.name, typeIn(field.control, each, true)]);
      }
      return { kind: "object", entries: set };
    }
    case "choice": {
      const read = value(part);
      const kind = read === undefined ? undefined : kindFor(control.kinds, read);
      return kind === undefined
        ? box
        : { kind: "choice", chosen: kind.label, drafts: [[kind.label, typeIn(kind.control, part, setting)]] };
    }
    default: {
      // A text, a switch, a select or nothing sends what it holds as JSON
      // writes it: a part Python wrote otherwise, as 2.0 for a select's 2,
      // is typed into a JSON box.
      const read = value(part);
      const draft = read === undefined ? box : fill(control, read, setting);
      return draft.kind !== "json" && JSON.stringify(read) !== part.text ? box : draft;
    }
  }
}

// Whether a draft holds a JSON box at a place whose control is not one.
function boxedIn(control: Control, draft: Draft): boolean {
  if (draft.kind === "json") {
    return control.kind !== "json";
  }
  switch (control.kind) {
    case "list":
      return draft.kind === "rows" && draft.rows.some((row) => boxedIn(control.items, row));
    case "tuple":
      return draft.kind === "rows" && draft.rows.some((row, at) => boxedIn(control.slots[at]!, row));
    case "map":
      return draft.kind === "pairs" && draft.pairs.some((pair) => boxedIn(control.values, pair.value));
    case "object":
      return (
        draft.kind === "object" &&
        draft.entries.some(([name, each]) => boxedIn(control.fields.find((field) => field.name === name)!.control!, each))
      );
    case "choice":
      return (
        draft.kind === "choice" &&
        boxedIn(control.kinds.find((kind) => kind.label === draft.chosen)!.control, draft.drafts[0]![1])
      );
    default:
      return false;
  }
}

// A sample set through the form: what it sends typed in, and filled as usual
// values, or why that is not checked.
type Held = {
  typed: string;
  usual: { text: string } | { unchecked: string };
  expected: string;
  controls: string[];
  boxed: boolean;
};

// A sample set through the form, typed and as usual values; why it cannot be
// held where it cannot.
function through(form: Form, description: Description, sample: [string, string][] | string): Held {
  let kept: Kept = EMPTY;
  const usual: { [key: string]: JsonValue } = {};
  const settings = description.settings;
  const pairs: [string, string][] = typeof sample === "string" ? [["", sample]] : sample;
  const done: number[] = [];
  let numberless = false;
  let boxed = false;
  for (const [key, text] of pairs) {
    const at = form.root
      ? 0
      : form.fields.findIndex((field) =>
          settings[field.name]!.keys.some((each) => each === key || (Array.isArray(each) && each[0] === key)),
        );
    const field = form.fields[at];
    if (field === undefined) {
      throw new Unheld("a key no setting reads");
    }
    if (done.includes(at)) {
      throw new Unheld("a setting given twice");
    }
    if (field.named !== null) {
      throw new Unheld(field.named.kind === "secret" ? "a secret" : "a setting that cannot be set");
    }
    done.push(at);
    const part = parse(text);
    const draft = typeIn(field.control!, part, true);
    boxed ||= boxedIn(field.control!, draft);
    kept = typed(kept, "default", field, draft);
    const read = value(part);
    if (read === undefined) {
      numberless = true;
    } else if (field.key !== null) {
      usual[field.key] = read;
    }
  }
  const sent = given(form, entries(form, kept, "default", undefined));
  if (sent.text === null) {
    throw new Unheld(numberless ? "a number JSON does not have" : `cannot be sent: ${sent.unsendable.map((each) => each.label + each.said).join("; ")}`);
  }
  const ordered = done.map((at, index) => [at, index] as const).sort(([a], [b]) => a - b);
  const expected = form.root
    ? parse(pairs[0]![1]).text
    : `{${ordered.map(([at, index]) => `${JSON.stringify(form.fields[at]!.key)}:${parse(pairs[index]![1]).text}`).join(",")}}`;
  const filled = form.root ? null : given(form, entries(form, EMPTY, "default", usual));
  let checked: Held["usual"];
  if (filled === null) {
    checked = { unchecked: "a root model's value, which no usual value fills" };
  } else if (filled.text === null) {
    checked = { unchecked: `filled, cannot be sent: ${filled.unsendable.map((each) => each.label + each.said).join("; ")}` };
  } else {
    checked = { text: filled.text };
  }
  return {
    typed: sent.text,
    usual: checked,
    expected,
    controls: ordered.map(([at]) => form.fields[at]!.control!.kind),
    boxed,
  };
}

test("the catalogue holds its 403 entries", () => {
  expect(CATALOGUE).toHaveLength(403);
});

test("every description is read, and every setting gets a control or is named", () => {
  const kinds = new Map<string, number>();
  for (const entry of CATALOGUE) {
    for (const field of read(entry.description).fields) {
      const kind = field.control?.kind ?? field.named!.kind;
      kinds.set(kind, (kinds.get(kind) ?? 0) + 1);
    }
  }

  expect(Object.fromEntries([...kinds].sort())).toEqual(KINDS);
});

test("each valid sample the form can hold is sent as given, typed in or filled as a usual value", () => {
  const counted = {
    sent: {} as { [control: string]: number },
    boxed: 0,
    unheld: {} as { [why: string]: number },
    unchecked: {} as { [why: string]: number },
  };
  for (const entry of CATALOGUE) {
    const form = read(entry.description);
    for (const sample of entry.samples) {
      if (sample === null) {
        counted.unheld["no mapping"] = (counted.unheld["no mapping"] ?? 0) + 1;
        continue;
      }
      let held: Held;
      try {
        held = through(form, entry.description, sample);
      } catch (error) {
        const why = (error as Unheld).message;
        counted.unheld[why] = (counted.unheld[why] ?? 0) + 1;
        continue;
      }
      expect(held.typed, entry.id).toBe(held.expected);
      if ("text" in held.usual) {
        expect(JSON.stringify(JSON.parse(held.usual.text)), entry.id).toBe(JSON.stringify(JSON.parse(held.expected)));
      } else {
        counted.unchecked[held.usual.unchecked] = (counted.unchecked[held.usual.unchecked] ?? 0) + 1;
      }
      for (const control of held.controls) {
        counted.sent[control] = (counted.sent[control] ?? 0) + 1;
      }
      counted.boxed += held.boxed ? 1 : 0;
    }
  }

  expect(counted).toEqual(COUNTED);
});

// The settings of the catalogue's entries by their control, or by what the
// form names them.
const KINDS = {
  check: 4,
  choice: 49,
  json: 12,
  list: 81,
  map: 51,
  "not settable": 8,
  number: 49,
  object: 34,
  secret: 18,
  select: 21,
  text: 66,
  tuple: 22,
};

// The values of the samples sent, by the control of their setting, and how
// many samples hold a JSON box at a place whose control is another, as a text
// given for a number; and the samples the form cannot hold, by why: a secret,
// which the form never sets, at a setting or inside one; a setting read only
// through an alias path, or of a type pydantic cannot describe; a number JSON
// does not have, which no box sends; a key no setting reads, and two keys of
// one setting; and a text a model's own validator reads in place of a mapping.
// Last, the samples held whose usual values are not checked, by why: a root
// model's value, which no usual value fills, and a form filled as usual
// values that cannot be sent, with what cannot be.
const COUNTED = {
  sent: {
    check: 7,
    choice: 158,
    json: 26,
    list: 152,
    map: 88,
    number: 91,
    object: 73,
    select: 36,
    text: 118,
    tuple: 26,
  },
  boxed: 227,
  unheld: {
    "a key no setting reads": 4,
    "a number JSON does not have": 4,
    "a secret": 26,
    "a secret inside a setting": 2,
    "a setting given twice": 2,
    "a setting that cannot be set": 8,
    "no mapping": 1,
  },
  unchecked: {
    "a root model's value, which no usual value fills": 2,
  },
};
