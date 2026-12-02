// The form's state: a tree of drafts, what the person typed, setting by
// setting, and where each top-level value came from. What the person typed is
// kept for the command, whichever project the form is for; the project's usual
// values fill what was not typed, marked as theirs. An unset setting has no
// entry: it shows its default and is not sent. A list or a mapping is one
// draft, a choice keeps a draft for each kind, and a framed box only its set
// entries. A value no control can show at a place becomes a JSON box there,
// holding the value as it is.

import { kindOf, same, type Control, type Fallback, type Field, type Form, type Kind } from "./read.ts";
import type { JsonValue } from "../types.ts";

export type Pair = { key: string; value: Draft };

export type Draft =
  // A text, path or number box: its text as typed.
  | { kind: "text"; text: string }
  | { kind: "check"; value: boolean }
  | { kind: "select"; value: JsonValue }
  | { kind: "nothing" }
  // A JSON box: its text as typed.
  | { kind: "json"; text: string }
  // A list's rows, or a tuple's slots.
  | { kind: "rows"; rows: Draft[] }
  // A mapping's rows, each a key and a value.
  | { kind: "pairs"; pairs: Pair[] }
  // A framed box's set entries, each under its field's name.
  | { kind: "object"; entries: [string, Draft][] }
  // A choice: the kind chosen, and a draft for each kind worked in.
  | { kind: "choice"; chosen: string; drafts: [string, Draft][] };

// Where a top-level value came from: typed, a project's usual value, or the
// job a form was filled from.
export type Entry = { draft: Draft; origin: "typed" | "project" | "job" };

// What the tab keeps of one command's form: what was typed, and for each
// project the names of its usual values that were reset.
export type Kept = {
  typed: { [name: string]: Draft };
  cleared: { [project: string]: string[] };
};

export const EMPTY: Kept = { typed: {}, cleared: {} };

function own<T>(found: { [key: string]: T }, key: string): T | undefined {
  return Object.hasOwn(found, key) ? found[key] : undefined;
}

// The names of a project's usual values that were reset.
function clearedIn(kept: Kept, project: string): string[] {
  return own(kept.cleared, project) ?? [];
}

function isObject(value: JsonValue): value is { [key: string]: JsonValue } {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// A value as a JSON box holds it.
export function boxed(value: JsonValue): Draft {
  return { kind: "json", text: JSON.stringify(value) };
}

// The draft found under a key, among a framed box's entries or a choice's
// drafts.
export function under(found: [string, Draft][], key: string): Draft | undefined {
  return found.find(([each]) => each === key)?.[1];
}

// The entries or drafts with one key's draft put in, or taken out for none.
export function put(found: [string, Draft][], key: string, draft: Draft | null): [string, Draft][] {
  const rest = found.filter(([each]) => each !== key);
  return draft === null ? rest : [...rest, [key, draft]];
}

// The kind of a choice a value takes: by its tags, else by its kind of JSON
// value.
export function kindFor(kinds: Kind[], value: JsonValue): Kind | undefined {
  return kinds.find((kind) =>
    kind.tags.length > 0
      ? isObject(value) && kind.tags.every(([tag, wanted]) => Object.hasOwn(value, tag) && same(value[tag]!, wanted))
      : takes(kind.control, value),
  );
}

// Whether a control's box gives a value of this kind of JSON value.
function takes(control: Control, value: JsonValue): boolean {
  switch (control.kind) {
    case "text":
      return typeof value === "string";
    case "number":
      return typeof value === "number";
    case "check":
      return typeof value === "boolean";
    case "select":
      return control.values.some((each) => same(each, value));
    case "nothing":
      return value === null;
    case "list":
    case "tuple":
      return Array.isArray(value);
    default:
      return kindOf(value) === "object";
  }
}

// A new draft of a control, as a new row starts: empty boxes, a select at its
// first value, a choice at its first kind with the tags that kind carries.
export function fresh(control: Control): Draft {
  switch (control.kind) {
    case "text":
    case "number":
      return { kind: "text", text: "" };
    case "check":
      return { kind: "check", value: false };
    case "select":
      return { kind: "select", value: control.values[0]! };
    case "nothing":
      return { kind: "nothing" };
    case "json":
      return { kind: "json", text: "" };
    case "list":
      return { kind: "rows", rows: [] };
    case "tuple":
      return { kind: "rows", rows: control.slots.map(fresh) };
    case "map":
      return { kind: "pairs", pairs: [] };
    case "object":
      return { kind: "object", entries: [] };
    case "choice": {
      const first = control.kinds[0]!;
      return { kind: "choice", chosen: first.label, drafts: [[first.label, freshKind(first)]] };
    }
  }
}

// What Replace gives a model taken as one value: its framed box empty, also
// where it may be nothing, as the kind of its choice that is not nothing.
export function replaced(control: Control): Draft {
  if (control.kind !== "choice") {
    return fresh(control);
  }
  const kind = control.kinds.find((each) => each.control.kind !== "nothing")!;
  return { kind: "choice", chosen: kind.label, drafts: [[kind.label, freshKind(kind)]] };
}

// A new draft of a choice's kind: a variant's box holds its tags.
export function freshKind(kind: Kind): Draft {
  if (kind.control.kind !== "object") {
    return fresh(kind.control);
  }
  return {
    kind: "object",
    entries: kind.tags.map(([tag, value]): [string, Draft] => [tag, { kind: "select", value }]),
  };
}

// The draft a value takes in a control: each part in its box where the box
// shows it exactly, else a JSON box holding that part. At a setting, an empty
// text is no value of a box, also of a choice's kind's box, since an empty box
// is unset there.
export function fill(control: Control, value: JsonValue, setting = false): Draft {
  switch (control.kind) {
    case "text":
      return typeof value === "string" && !(setting && value === "") ? { kind: "text", text: value } : boxed(value);
    case "number":
      return typeof value === "number" ? { kind: "text", text: JSON.stringify(value) } : boxed(value);
    case "check":
      return typeof value === "boolean" ? { kind: "check", value } : boxed(value);
    case "select":
      return takes(control, value) ? { kind: "select", value } : boxed(value);
    case "nothing":
      return value === null ? { kind: "nothing" } : boxed(value);
    case "list":
      return Array.isArray(value) ? { kind: "rows", rows: value.map((each) => fill(control.items, each)) } : boxed(value);
    case "tuple":
      return Array.isArray(value) && value.length === control.slots.length
        ? { kind: "rows", rows: value.map((each, at) => fill(control.slots[at]!, each)) }
        : boxed(value);
    case "map":
      return isObject(value)
        ? { kind: "pairs", pairs: Object.entries(value).map(([key, each]) => ({ key, value: fill(control.values, each) })) }
        : boxed(value);
    case "object":
      return (isObject(value) ? filled(control.fields, value) : null) ?? boxed(value);
    case "choice": {
      const kind = kindFor(control.kinds, value);
      return kind === undefined
        ? boxed(value)
        : { kind: "choice", chosen: kind.label, drafts: [[kind.label, fill(kind.control, value, setting)]] };
    }
    case "json":
      return boxed(value);
  }
}

// A framed box's entries for a value, each key in the field that reads it; a
// secret is left out, since the form never sets one. Null where a key is read
// by no field with a box, or a field is given twice.
function filled(fields: Field[], value: { [key: string]: JsonValue }): Draft | null {
  const entries: [string, Draft][] = [];
  for (const [key, each] of Object.entries(value)) {
    const field = fields.find((one) => one.keys.includes(key));
    if (field?.named?.kind === "secret") {
      continue;
    }
    if (field?.control == null || under(entries, field.name) !== undefined) {
      return null;
    }
    entries.push([field.name, fill(field.control, each, true)]);
  }
  return { kind: "object", entries };
}

// Whether a draft the person made fits a control: a JSON box fits any.
export function fits(control: Control | null, draft: Draft): boolean {
  if (control === null) {
    return false;
  }
  switch (draft.kind) {
    case "json":
      return true;
    case "text":
      return control.kind === "text" || control.kind === "number";
    case "check":
      return control.kind === "check";
    case "select":
      return control.kind === "select" && takes(control, draft.value);
    case "nothing":
      return control.kind === "nothing";
    case "rows":
      return (
        (control.kind === "list" && draft.rows.every((row) => fits(control.items, row))) ||
        (control.kind === "tuple" &&
          draft.rows.length === control.slots.length &&
          draft.rows.every((row, at) => fits(control.slots[at]!, row)))
      );
    case "pairs":
      return control.kind === "map" && draft.pairs.every((pair) => fits(control.values, pair.value));
    case "object":
      return (
        control.kind === "object" &&
        draft.entries.every(([name, each]) => fits(control.fields.find((field) => field.name === name)?.control ?? null, each))
      );
    case "choice":
      return (
        control.kind === "choice" &&
        control.kinds.some((kind) => kind.label === draft.chosen) &&
        draft.drafts.every(([label, each]) => fits(control.kinds.find((kind) => kind.label === label)?.control ?? null, each))
      );
  }
}

// What an unset setting shows in its control: an empty box (its default in
// grey beside it), a framed box's settings each at its default, else its
// default where the control shows it exactly. A nested model gone into holds
// nothing of its default, also as a choice's kind: its settings show their
// own. Null for a select with nothing to show, and for a choice whose default
// is not stated, required or made by a factory, which then has no kind chosen.
export function start(control: Control, fallback: Fallback): Draft | null {
  switch (control.kind) {
    case "text":
    case "number":
      return { kind: "text", text: "" };
    case "json":
      return { kind: "json", text: "" };
    case "object":
      return { kind: "object", entries: [] };
    case "check":
      return { kind: "check", value: fallback.kind === "default" && fallback.value === true };
    case "choice": {
      const found = fallback.kind === "default" ? fill(control, fallback.value, true) : null;
      if (found?.kind !== "choice") {
        return fallback.kind === "default" ? fresh(control) : null;
      }
      const kind = control.kinds.find((each) => each.label === found.chosen)!;
      return kind.control.kind === "object" && kind.control.into
        ? { ...found, drafts: [[kind.label, freshKind(kind)]] }
        : found;
    }
    default: {
      const found = fallback.kind === "default" ? fill(control, fallback.value, true) : null;
      if (found !== null && found.kind !== "json") {
        return found;
      }
      return control.kind === "select" ? null : fresh(control);
    }
  }
}

// Whether a box is a plain text box: not a path's, nor one of another format.
function plain(control: Control): boolean {
  return control.kind === "text" && control.path === null && control.format === null;
}

// Whether a setting offers `set empty` while it is unset: its default is a
// text that is not empty, and its box, or a kind of its choice, is a plain
// text box. An emptied box unsets a setting, so the empty text is given so.
export function emptiable(field: Field): boolean {
  const control = field.control;
  return (
    field.fallback.kind === "default" &&
    typeof field.fallback.value === "string" &&
    field.fallback.value !== "" &&
    control !== null &&
    (plain(control) || (control.kind === "choice" && control.kinds.some((kind) => plain(kind.control))))
  );
}

// The draft of the empty text at a setting, as a job's or a usual value's
// empty text is drawn: a JSON box holding `""`, in its choice's text kind
// where it is a choice.
export function emptyText(control: Control): Draft {
  return fill(control, "", true);
}

// Whether a draft at a setting unsets it: an empty box, a choice whose chosen
// kind's box is empty, or the framed box of a nested model gone into that
// holds nothing set.
export function blank(field: Field, draft: Draft): boolean {
  if (draft.kind === "text" || draft.kind === "json") {
    return draft.text === "";
  }
  if (draft.kind === "choice") {
    const inner = under(draft.drafts, draft.chosen);
    return (inner?.kind === "text" || inner?.kind === "json") && inner.text === "";
  }
  return draft.kind === "object" && draft.entries.length === 0 && field.control?.kind === "object" && field.control.into;
}

// A framed box's entries with one setting put in, or taken out where its draft
// unsets it.
export function setIn(entries: [string, Draft][], field: Field, draft: Draft | null): [string, Draft][] {
  return put(entries, field.name, draft === null || blank(field, draft) ? null : draft);
}

// The setting of a run location that holds the lines of shell its jobs run
// before the tool.
export const SETUP = "setup";

// A location's settings as set, as they are sent: its setup without a line
// that is empty or only spaces, which runs nothing, and no setup at all where
// what is left is what the setting holds unset, its default among `fields`.
export function withoutEmptyLines(fields: Field[], entries: [string, Draft][]): [string, Draft][] {
  return entries.flatMap(([name, draft]): [string, Draft][] => {
    if (name !== SETUP || draft.kind !== "rows") {
      return [[name, draft]];
    }
    const lines: Draft = { kind: "rows", rows: draft.rows.filter((row) => row.kind !== "text" || row.text.trim() !== "") };
    const field = fields.find((each) => each.name === SETUP);
    const saved = field?.fallback.kind === "default" ? field.fallback.value : [];
    const unset = field?.control == null ? null : fill(field.control, saved, true);
    return unset !== null && same(lines as unknown as JsonValue, unset as unknown as JsonValue) ? [] : [[name, lines]];
  });
}

// A number as JSON writes it.
export const NUMBER = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/;

// A JSON box's text read as JSON; undefined where it is none.
export function parsed(text: string): JsonValue | undefined {
  try {
    return JSON.parse(text) as JsonValue;
  } catch {
    return undefined;
  }
}

// Every entry of a form, in its fields' order: what was typed, else the value
// `from` gives its setting, marked as `origin`, unless it was reset under
// `under` or its setting has no box, as a secret has none.
export function filledIn(
  form: Form,
  kept: Kept,
  under: string,
  origin: Exclude<Entry["origin"], "typed">,
  from: (field: Field) => JsonValue | undefined,
): Map<string, Entry> {
  const cleared = clearedIn(kept, under);
  const found = new Map<string, Entry>();
  for (const field of form.fields) {
    const typed = own(kept.typed, field.name);
    const value = field.control === null || cleared.includes(field.name) ? undefined : from(field);
    if (typed !== undefined && fits(field.control, typed)) {
      found.set(field.name, { draft: typed, origin: "typed" });
    } else if (value !== undefined) {
      found.set(field.name, { draft: fill(field.control!, value, true), origin });
    }
  }
  return found;
}

// Every entry of a form for a project: what was typed, else the project's
// usual value, as `filledIn` takes it, under its setting's key; none at a
// setting the description marks as secret, whether the setting is the secret
// or holds one, since the server keeps no usual value there.
export function entries(
  form: Form,
  kept: Kept,
  project: string,
  usual: { [key: string]: JsonValue } | undefined,
): Map<string, Entry> {
  return filledIn(form, kept, project, "project", (field) =>
    !field.secret && field.key !== null && usual !== undefined && Object.hasOwn(usual, field.key) ? usual[field.key] : undefined,
  );
}

// The kept form with a draft typed at a setting; a draft that unsets it, as an
// empty box, resets it.
export function typed(kept: Kept, project: string, field: Field, draft: Draft): Kept {
  if (blank(field, draft)) {
    return reset(kept, project, field.name);
  }
  return { ...kept, typed: { ...kept.typed, [field.name]: draft } };
}

// The kept form with a setting unset: what was typed goes, and the project's
// usual value stays away for that project.
export function reset(kept: Kept, project: string, name: string): Kept {
  const rest = Object.fromEntries(Object.entries(kept.typed).filter(([key]) => key !== name));
  const before = clearedIn(kept, project);
  const names = before.includes(name) ? before : [...before, name];
  return { typed: rest, cleared: { ...kept.cleared, [project]: names } };
}

// The kept form without the drafts that no longer fit their settings, and
// without those of settings the description no longer has.
export function current(form: Form, kept: Kept): Kept {
  const typed = Object.fromEntries(
    form.fields.flatMap((field) => {
      const draft = own(kept.typed, field.name);
      return draft !== undefined && fits(field.control, draft) ? [[field.name, draft]] : [];
    }),
  );
  return { ...kept, typed };
}
