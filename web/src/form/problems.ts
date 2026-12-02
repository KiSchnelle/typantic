// The tool's answer to a check, placed on the form: each problem and notice on
// the deepest drawn box its path reaches, and those whose path reaches none
// above the form.

import type { Control, Form } from "./read.ts";
import { counts } from "./conditions.ts";
import { start, under, type Draft, type Entry } from "./state.ts";
import type { Notice, Problem } from "../types.ts";

export type Path = (string | number)[];

// Where a path lands: the top-level setting it lies in, and the address of
// the box it reaches.
export type Spot = { name: string; at: string };

// The address a path reaches below a box, walking the drafts: a text step is
// an input key of a framed box's setting, a number a row or a slot, a mapping's
// key its row; a step that is none of those under a choice, as pydantic names
// a choice's member (`int`, `tuple[int, int]`, a tag), is passed over, and so
// are two of them, the name of a tagged union inside a union and then its tag.
function walk(control: Control | null, draft: Draft | null, at: string, path: Path): string {
  if (path.length === 0 || control === null || draft === null) {
    return at;
  }
  const [step, ...rest] = path as [string | number, ...Path];
  switch (control.kind) {
    case "list":
    case "tuple": {
      if (draft.kind !== "rows" || typeof step !== "number" || !Number.isInteger(step) || step < 0 || step >= draft.rows.length) {
        return at;
      }
      const inner = control.kind === "list" ? control.items : control.slots[step]!;
      return walk(inner, draft.rows[step]!, `${at}-${control.kind === "list" ? "r" : "s"}${step}`, rest);
    }
    case "map": {
      const row = draft.kind === "pairs" ? draft.pairs.findIndex((pair) => pair.key === String(step)) : -1;
      return row < 0 || draft.kind !== "pairs"
        ? at
        : walk(control.values, draft.pairs[row]!.value, `${at}-p${row}`, rest);
    }
    case "object": {
      const entries = draft.kind === "object" ? draft.entries : [];
      const drafts = (name: string) => under(entries, name);
      const index = control.fields.findIndex(
        (field) => field.drawn && field.keys.includes(String(step)) && counts(field, control.fields, drafts),
      );
      const field = control.fields[index];
      if (draft.kind !== "object" || field === undefined) {
        return at;
      }
      const inner = under(entries, field.name) ?? (field.control === null ? null : start(field.control, field.fallback));
      return walk(field.control, inner, `${at}-f${index}`, rest);
    }
    case "choice": {
      const kind = draft.kind === "choice" ? control.kinds.find((each) => each.label === draft.chosen) : undefined;
      const inner = draft.kind === "choice" ? under(draft.drafts, draft.chosen) : undefined;
      if (kind === undefined || inner === undefined) {
        return at;
      }
      const below = `${at}-k`;
      for (const tried of [path, rest, rest.slice(1)]) {
        const went = walk(kind.control, inner, below, tried);
        if (went !== below) {
          return went;
        }
      }
      return below;
    }
    default:
      return at;
  }
}

// The drawn setting a path names by its first step, any of the setting's keys,
// and the box the rest reaches; for a root model, its value, whatever the path
// below it. Null where the path is empty or names no drawn setting that counts.
export function place(form: Form, entries: Map<string, Entry>, path: Path): Spot | null {
  if (path.length === 0) {
    return null;
  }
  const drafts = (name: string) => entries.get(name)?.draft;
  const index = form.fields.findIndex(
    (field) =>
      field.drawn &&
      (form.root || field.keys.includes(String(path[0]))) &&
      counts(field, form.fields, drafts),
  );
  const field = form.fields[index];
  if (field === undefined) {
    return null;
  }
  const draft = entries.get(field.name)?.draft ?? (field.control === null ? null : start(field.control, field.fallback));
  return { name: field.name, at: walk(field.control, draft, String(index), form.root ? path : path.slice(1)) };
}

export type Placed<T> = { found: T; at: Spot | null };

export function placed<T extends Problem | Notice>(
  form: Form,
  entries: Map<string, Entry>,
  found: T[],
): Placed<T>[] {
  return found.map((each) => ({ found: each, at: place(form, entries, each.path) }));
}

// A path as the counting line names it: its steps joined by dots.
export function spelled(path: Path): string {
  return path.join(".");
}

// What goes before the item at `index` of `length` listed in a sentence:
// "a", "a and b", "a, b and c".
export function before(index: number, length: number): string {
  if (index === 0) {
    return "";
  }
  return index === length - 1 ? " and " : ", ";
}

// The count the line above the form gives, and the paths it links, once each.
export function counting(problems: Placed<Problem>[]): {
  count: string;
  paths: { label: string; at: Spot }[];
} {
  const count = problems.length === 1 ? "1 problem" : `${problems.length} problems`;
  const paths = new Map<string, Spot>();
  for (const each of problems) {
    const label = spelled(each.found.path);
    if (each.at !== null && !paths.has(label)) {
      paths.set(label, each.at);
    }
  }
  return { count, paths: [...paths].map(([label, at]) => ({ label, at })) };
}
