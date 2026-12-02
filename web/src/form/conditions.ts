// Conditions: a setting marked `AppliesWhen` counts only while its model's
// other settings it names have given values, as one of its alternatives names
// them. A setting that does not count is not drawn and not sent; what was
// typed into it stays, and counts again once the conditions hold.
//
// Text given for a choice of numbers decides nothing: a `Literal` of numbers,
// which pydantic does not read from text, and an `IntEnum`, which it does,
// have one schema. For an `IntEnum` the form then sends a setting the server
// drops with its notice.

import type { Control, Fallback, Field } from "./read.ts";
import { NUMBER, parsed, under, type Draft } from "./state.ts";
import type { JsonValue } from "../types.ts";

const TRUES = new Set(["1", "true", "t", "y", "yes", "on"]);
const FALSES = new Set(["0", "false", "f", "n", "no", "off"]);

// Collect the finite choices a control takes: booleans, nulls, and explicit
// enum/const values. Null where any branch is non-finite.
function finite(control: Control): { allowed: JsonValue[]; hasBool: boolean; hasNull: boolean } | null {
  if (control.kind === "check") {
    return { allowed: [], hasBool: true, hasNull: false };
  }
  if (control.kind === "nothing") {
    return { allowed: [], hasBool: false, hasNull: true };
  }
  if (control.kind === "select") {
    return { allowed: [...control.values], hasBool: false, hasNull: false };
  }
  if (control.kind === "choice") {
    const allowed: JsonValue[] = [];
    let hasBool = false;
    let hasNull = false;
    for (const kind of control.kinds) {
      const each = finite(kind.control);
      if (each === null) {
        return null;
      }
      allowed.push(...each.allowed);
      if (each.hasBool) {
        hasBool = true;
      }
      if (each.hasNull) {
        hasNull = true;
      }
    }
    return { allowed, hasBool, hasNull };
  }
  return null;
}

// Leniently coerce a non-boolean JSON value to boolean as pydantic does, else undefined.
function asBool(value: JsonValue): boolean | undefined {
  if (typeof value === "number" && (value === 0 || value === 1)) {
    return value === 1;
  }
  if (typeof value === "string") {
    const lower = value.toLowerCase();
    if (TRUES.has(lower)) {
      return true;
    }
    if (FALSES.has(lower)) {
      return false;
    }
  }
  return undefined;
}

// A value as one of a control's choices, where pydantic reads it so: a boolean
// as 1 or 0 and 1 or 0 as a boolean, where the choice holds that value. Any
// other value, text included, is none of the choices.
function asChoice(value: JsonValue, allowed: JsonValue[]): JsonValue | undefined {
  if (typeof value === "boolean") {
    const number = value ? 1 : 0;
    return among(number, allowed) ? number : undefined;
  }
  if (typeof value === "number" && (value === 0 || value === 1)) {
    const flag = value === 1;
    return among(flag, allowed) ? flag : undefined;
  }
  return undefined;
}

// Coerce a control's value against its finite choices; invalid values return
// undefined so they decide nothing, matching pydantic's rule evaluation.
function controlValue(control: Control | null, value: JsonValue | undefined): JsonValue | undefined {
  if (value === undefined || control === null) {
    return value;
  }
  const shape = finite(control);
  if (shape === null) {
    return value;
  }
  if ((shape.hasNull && value === null) || (shape.hasBool && typeof value === "boolean") || among(value, shape.allowed)) {
    return value;
  }
  if (shape.hasBool) {
    const coerced = asBool(value);
    if (coerced !== undefined) {
      return coerced;
    }
  }
  if (shape.allowed.length > 0) {
    return asChoice(value, shape.allowed);
  }
  return undefined;
}

// A draft's value, where it has one a condition can read: what a select, a
// checkbox, a text box or nothing holds, a number box's text that is a
// number, a JSON box's text that is JSON, a choice's chosen kind's.
export function valueOf(control: Control | null, draft: Draft): JsonValue | undefined {
  switch (draft.kind) {
    case "select":
    case "check":
      return draft.value;
    case "nothing":
      return null;
    case "text":
      if (control?.kind !== "number") {
        return draft.text;
      }
      return NUMBER.test(draft.text.trim()) ? (JSON.parse(draft.text) as number) : undefined;
    case "json":
      return controlValue(control, parsed(draft.text));
    case "choice": {
      const kind = control?.kind === "choice" ? control.kinds.find((each) => each.label === draft.chosen) : undefined;
      const inner = under(draft.drafts, draft.chosen);
      return kind === undefined || inner === undefined ? undefined : valueOf(kind.control, inner);
    }
    default:
      return undefined;
  }
}

// Whether a value is among a condition's: a boolean is never equal to a number.
function among(value: JsonValue, values: JsonValue[]): boolean {
  return values.some((each) => each === value && typeof each === typeof value);
}

function fallen(control: Control | null, fallback: Fallback): JsonValue | undefined {
  return fallback.kind === "default" ? controlValue(control, fallback.value) : undefined;
}

// Whether a setting counts: it has no rule, or in one of its alternatives each
// setting of its model named has, as its entry when that setting itself counts
// or else its default, one of the values named. A setting with neither, or
// whose entry holds no value yet, decides nothing.
export function counts(field: Field, fields: Field[], drafts: (name: string) => Draft | undefined): boolean {
  const byName = new Map(fields.map((each) => [each.name, each]));
  const memo = new Map<string, boolean>();
  const seen = new Set<string>();

  function active(current: Field): boolean {
    const cached = memo.get(current.name);
    if (cached !== undefined) {
      return cached;
    }
    if (current.when === null) {
      memo.set(current.name, true);
      return true;
    }
    seen.add(current.name);
    const result = current.when.some((conditions) =>
      Object.entries(conditions).every(([name, values]) => {
        const other = byName.get(name);
        if (other === undefined) {
          return true;
        }
        const draft = !seen.has(name) && active(other) ? drafts(name) : undefined;
        const value = draft === undefined ? fallen(other.control, other.fallback) : valueOf(other.control, draft);
        return value === undefined || among(value, values);
      }),
    );
    seen.delete(current.name);
    memo.set(current.name, result);
    return result;
  }

  return active(field);
}
