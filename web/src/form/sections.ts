// How the form is laid out: the settings without a group first, then a
// section per group; which sections are open; the settings a search finds;
// and the required settings that still lack a value.

import { held } from "./body.ts";
import type { Control, Field, Form } from "./read.ts";
import { counts } from "./conditions.ts";
import { under, type Draft, type Entry } from "./state.ts";

// A section folds only when it holds more settings than this.
export const FOLDED = 12;

// The form offers a search over more settings than this.
export const SEARCHED = 20;

// The drawn settings without a group (`group` null), then those of each group
// in the order of its first setting.
export type Section = { group: string | null; fields: Field[] };

export function sections(form: Form): Section[] {
  const found = new Map<string | null, Field[]>([[null, []]]);
  for (const field of form.fields.filter((each) => each.drawn)) {
    found.set(field.group, [...(found.get(field.group) ?? []), field]);
  }
  return [...found]
    .filter(([group, fields]) => group !== null || fields.length > 0)
    .map(([group, fields]) => ({ group, fields }));
}

// Whether a top-level setting counts with what the form holds now.
export function countsIn(form: Form, entries: Map<string, Entry>): (field: Field) => boolean {
  return (field) => counts(field, form.fields, (name) => entries.get(name)?.draft);
}

// How many settings of a section count, and how many of them are set.
export function counted(section: Section, entries: Map<string, Entry>, form: Form): string {
  const shown = section.fields.filter(countsIn(form, entries));
  const set = shown.filter((field) => entries.has(field.name)).length;
  return `${shown.length} ${shown.length === 1 ? "setting" : "settings"}, ${set} set`;
}

// A section opens, when the form opens, where it has few settings or holds a
// required setting or a set value; else it is folded.
export function opens(section: Section, entries: Map<string, Entry>): boolean {
  return (
    section.fields.length <= FOLDED ||
    section.fields.some((field) => field.required || entries.has(field.name))
  );
}

// Whether a search finds a setting: in its key, title, description or flags.
export function finds(field: Field, text: string): boolean {
  const asked = text.trim().toLowerCase();
  return [field.name, ...field.keys, field.title, field.description, field.flag, field.short]
    .filter((each): each is string => each !== null)
    .some((each) => each.toLowerCase().includes(asked));
}

// The framed box a setting's control is, or one of its kinds is.
export function frames(control: Control | null): Field[][] {
  if (control?.kind === "object") {
    return [control.fields];
  }
  return control?.kind === "choice" ? control.kinds.flatMap((kind) => frames(kind.control)) : [];
}

// What a search shows of a setting: all of it where it finds the setting
// itself, its framed box with the matches where it finds a setting inside,
// else nothing. It enters each framed box once, so that a model that holds
// itself is searched to its end.
export function found(field: Field, text: string, entered = new Set<Field[]>()): "all" | "some" | "none" {
  if (finds(field, text)) {
    return "all";
  }
  const inside = (fields: Field[]) => {
    if (entered.has(fields)) {
      return false;
    }
    entered.add(fields);
    return fields.some((each) => found(each, text, entered) !== "none");
  };
  return frames(field.control).some(inside) ? "some" : "none";
}

// Whether a setting still lacks a value it needs: a required one not set, or a
// nested model gone into that is sent, required or set (directly or chosen in
// a nullable choice), in which a setting drawn with a control that counts
// lacks one.
function lacks(field: Field, draft: Draft | undefined): boolean {
  const chosen =
    field.control?.kind === "choice" && draft?.kind === "choice"
      ? {
          control: field.control.kinds.find((each) => each.label === draft.chosen)?.control,
          box: under(draft.drafts, draft.chosen),
        }
      : { control: field.control, box: held(field, draft) };
  if (chosen.control?.kind !== "object" || !chosen.control.into || chosen.box?.kind !== "object") {
    return field.required && draft === undefined;
  }
  const fields = chosen.control.fields;
  const entries = chosen.box.entries;
  const drafts = (name: string) => under(entries, name);
  return fields.some(
    (each) => each.drawn && each.control !== null && counts(each, fields, drafts) && lacks(each, drafts(each.name)),
  );
}

// The required settings drawn with a control, that count and lack a value: one
// not set, or a nested model gone into (required or set) in which a required
// setting with a box, at any depth, is not set; a root model's value whenever
// it is not set, since the server takes the value itself and cannot be told
// that none was given.
export function needed(form: Form, entries: Map<string, Entry>): Field[] {
  return form.fields.filter(
    (field) =>
      field.drawn &&
      field.control !== null &&
      (form.root ? !entries.has(field.name) : lacks(field, entries.get(field.name)?.draft)) &&
      countsIn(form, entries)(field),
  );
}
