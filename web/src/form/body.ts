// What the form sends: the settings that are set and count, in their keys,
// each number box's and JSON box's text put in place as typed, and each
// required nested model gone into, as `{}` where nothing in it is set, so that
// the tool names what is missing inside it. The page checks nothing but that
// a number box holds a number, a JSON box JSON, a row or a slot that needs a
// value is not empty and a mapping gives no key twice; the tool decides what
// is valid.

import type { Control, Field, Form } from "./read.ts";
import { counts } from "./conditions.ts";
import { NUMBER, parsed, under, type Draft, type Entry } from "./state.ts";
import type { JsonValue } from "../types.ts";

// A value as the form writes it beside a setting: a text as it is, any other
// value, the empty text among them, as JSON.
export function shown(value: JsonValue): string {
  return typeof value === "string" && value !== "" ? value : JSON.stringify(value);
}

// A set value as it is sent: the JSON text of the value, how the Set: line
// writes it (a text a box or a select holds without quotes), and where it
// came from.
export type Sent = { field: Field; text: string; shown: string; origin: Entry["origin"] };

// What the page cannot send, at the box it names: the setting it lies in, the
// box's address, how the sentence names the box (`Sizes, line 2`), and what
// the sentence says of it (`: 0,5 is not a number`).
export type Unsendable = { field: Field; at: string; label: string; said: string };

export type Given = {
  // The set values sent, which the Set: line lists.
  sent: Sent[];
  unsendable: Unsendable[];
  // The JSON text of what is given, while nothing is unsendable; for a root
  // model whose value is not set, null.
  text: string | null;
};

const NOTHING_SET: Draft = { kind: "object", entries: [] };

// What a setting sends: its draft, or for a required nested model gone into
// in which nothing is set, its framed box empty; undefined for nothing.
export function held(field: Field, draft: Draft | undefined): Draft | undefined {
  return draft ?? (field.required && field.control?.kind === "object" && field.control.into ? NOTHING_SET : undefined);
}

// Where a part of a setting lies: its box's address, and how a sentence names
// it (`Sizes, line 2`).
type Place = { at: string; label: string };

// A box's text as a sentence quotes it: its first 40 characters on one line,
// each line break with the space around it one space, then `…` where there
// is more.
function quoted(text: string): string {
  const characters = [...text];
  const start = characters.slice(0, 40).join("").replace(/\s*\n\s*/g, " ");
  return characters.length > 40 ? `${start}…` : start;
}

// The text a draft sends in its control, or null where a part of it cannot be
// sent, each such part added to `out`.
export function written(control: Control, draft: Draft, place: Place, out: Omit<Unsendable, "field">[]): string | null {
  const miss = (said: string): null => {
    out.push({ at: place.at, label: place.label, said });
    return null;
  };
  switch (draft.kind) {
    case "text": {
      if (control.kind !== "number") {
        return JSON.stringify(draft.text);
      }
      const number = draft.text.trim();
      if (number === "") {
        return miss(" is empty");
      }
      return NUMBER.test(number) ? number : miss(`: ${draft.text} is not a number`);
    }
    case "json": {
      const text = draft.text.trim();
      if (text === "") {
        return miss(" is empty");
      }
      return parsed(text) === undefined ? miss(`: ${quoted(text)} is not JSON`) : text;
    }
    case "check":
    case "select":
      return JSON.stringify(draft.value);
    case "nothing":
      return "null";
    case "rows": {
      const tuple = control.kind === "tuple";
      const parts = draft.rows.map((row, at) => {
        const inner = control.kind === "tuple" ? control.slots[at]! : control.kind === "list" ? control.items : control;
        const step = tuple ? `s${at}` : `r${at}`;
        const label = `${place.label}, ${tuple ? "slot" : "line"} ${at + 1}`;
        return written(inner, row, { at: `${place.at}-${step}`, label }, out);
      });
      return parts.every((part) => part !== null) ? `[${parts.join(",")}]` : null;
    }
    case "pairs": {
      const values = control.kind === "map" ? control.values : control;
      const seen = new Set<string>();
      let twice = false;
      const parts = draft.pairs.map((pair, at) => {
        if (seen.has(pair.key) && !twice) {
          twice = true;
          miss(pair.key === "" ? ": the empty key is given twice" : `: the key ${pair.key} is given twice`);
        }
        seen.add(pair.key);
        const text = written(values, pair.value, { at: `${place.at}-p${at}`, label: `${place.label}, line ${at + 1}` }, out);
        return text === null ? null : `${JSON.stringify(pair.key)}:${text}`;
      });
      return !twice && parts.every((part) => part !== null) ? `{${parts.join(",")}}` : null;
    }
    case "object": {
      const fields = control.kind === "object" ? control.fields : [];
      const parts = fields.flatMap((field, at) => {
        const inner = held(field, under(draft.entries, field.name));
        if (inner === undefined || field.control === null || !counts(field, fields, (name) => under(draft.entries, name))) {
          return [];
        }
        const text = written(field.control, inner, { at: `${place.at}-f${at}`, label: `${place.label}, ${field.title}` }, out);
        return [text === null ? null : `${JSON.stringify(field.key)}:${text}`];
      });
      return parts.every((part) => part !== null) ? `{${parts.join(",")}}` : null;
    }
    case "choice": {
      const kind = control.kind === "choice" ? control.kinds.find((each) => each.label === draft.chosen) : undefined;
      const inner = under(draft.drafts, draft.chosen);
      if (kind === undefined || inner === undefined) {
        return miss(" is empty");
      }
      return written(kind.control, inner, { at: `${place.at}-k`, label: place.label }, out);
    }
  }
}

// What a form sends: each set setting that counts, in its fields' order, and
// each required nested model gone into in which nothing is set, which `sent`
// leaves out, as nothing was set.
export function given(form: Form, entries: Map<string, Entry>): Given {
  const sent: Sent[] = [];
  const parts: string[] = [];
  const unsendable: Unsendable[] = [];
  form.fields.forEach((field, at) => {
    const entry = entries.get(field.name);
    const draft = held(field, entry?.draft);
    if (draft === undefined || field.control === null || !counts(field, form.fields, (name) => entries.get(name)?.draft)) {
      return;
    }
    const out: Omit<Unsendable, "field">[] = [];
    const text = written(field.control, draft, { at: String(at), label: field.title }, out);
    unsendable.push(...out.map((each) => ({ field, ...each })));
    if (text === null) {
      return;
    }
    parts.push(`${JSON.stringify(field.key)}:${text}`);
    if (entry !== undefined) {
      const plain =
        (draft.kind === "text" && field.control.kind !== "number" && draft.text !== "") ||
        (draft.kind === "select" && typeof draft.value === "string" && draft.value !== "");
      sent.push({ field, text, shown: plain ? (JSON.parse(text) as string) : text, origin: entry.origin });
    }
  });
  let text: string | null = null;
  if (unsendable.length === 0) {
    text = form.root ? (sent[0]?.text ?? null) : `{${parts.join(",")}}`;
  }
  return { sent, unsendable, text };
}

// The body of a check: the command and what is given.
export function checkBody(app: string, words: string[], text: string | null): string {
  const head = `{"app":${JSON.stringify(app)},"words":${JSON.stringify(words)}`;
  return text === null ? `${head}}` : `${head},"given":${text}}`;
}
