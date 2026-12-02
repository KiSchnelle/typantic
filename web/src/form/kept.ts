// The forms' drafts the tab keeps, one per command, so that a reload, Try
// again or the Open: line opened in the tab come back to them. A kept form
// that is not of the shape written here, as another page's, is left out.

import { EMPTY, type Draft, type Kept } from "./state.ts";

const KEPT = "drafts";

// The name a command's form is kept under: its tool and its words.
export function command(app: string, words: string[]): string {
  return JSON.stringify([app, ...words]);
}

// The name the form that runs a job again is kept under, apart from its
// command's: a JSON object, which no command's name is.
export function againName(id: string): string {
  return JSON.stringify({ again: id });
}

// The name a command's form filled from a job is kept under, apart from the
// command's own and from the job's run again.
export function cloneName(id: string, app: string, words: string[]): string {
  return JSON.stringify({ from: id, command: [app, ...words] });
}

export function isObject(value: unknown): value is { [key: string]: unknown } {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

// Each item a key and a draft, as a framed box's entries and a choice's
// drafts are kept.
export function isKeyed(value: unknown): boolean {
  return (
    Array.isArray(value) &&
    value.every((each) => Array.isArray(each) && each.length === 2 && typeof each[0] === "string" && isDraft(each[1]))
  );
}

export function isDraft(value: unknown): value is Draft {
  if (!isObject(value)) {
    return false;
  }
  switch (value["kind"]) {
    case "text":
    case "json":
      return typeof value["text"] === "string";
    case "check":
      return typeof value["value"] === "boolean";
    case "select":
      return "value" in value;
    case "nothing":
      return true;
    case "rows":
      return Array.isArray(value["rows"]) && value["rows"].every(isDraft);
    case "pairs":
      return (
        Array.isArray(value["pairs"]) &&
        value["pairs"].every((pair) => isObject(pair) && typeof pair["key"] === "string" && isDraft(pair["value"]))
      );
    case "object":
      return isKeyed(value["entries"]);
    case "choice":
      return typeof value["chosen"] === "string" && isKeyed(value["drafts"]);
    default:
      return false;
  }
}

function isKept(value: unknown): value is Kept {
  if (!isObject(value) || !isObject(value["typed"])) {
    return false;
  }
  const cleared = value["cleared"];
  return (
    Object.values(value["typed"]).every(isDraft) &&
    isObject(cleared) &&
    Object.values(cleared).every(
      (names) => Array.isArray(names) && names.every((name) => typeof name === "string"),
    )
  );
}

// What the tab keeps under `under`, by command; nothing where it keeps no
// object there, or its storage is refused.
export function stored(storage: Storage | null, under: string): { [command: string]: unknown } {
  try {
    const found: unknown = JSON.parse(storage?.getItem(under) ?? "{}");
    return isObject(found) ? found : {};
  } catch {
    return {};
  }
}

// Keep a command's value under `under`, beside the other commands'.
export function store(storage: Storage | null, under: string, name: string, value: unknown): void {
  try {
    storage?.setItem(under, JSON.stringify({ ...stored(storage, under), [name]: value }));
  } catch {
    // A tab whose storage is refused keeps nothing.
  }
}

export function readKept(storage: Storage | null, name: string): Kept {
  const found = stored(storage, KEPT)[name];
  return isKept(found) ? found : EMPTY;
}

export function keepForm(storage: Storage | null, name: string, kept: Kept): void {
  store(storage, KEPT, name, kept);
}
