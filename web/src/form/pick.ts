// The path dialog's logic: the addresses it reads a folder at and makes one
// at, where it opens, the place it keeps for each project in the browser's
// storage, what a setting lets it choose, the paths ticked, how ticked paths
// become a list's rows, and whether a path lies outside a container's view.

import { within } from "../browse.ts";
import type { Entry } from "../types.ts";
import type { Takes } from "./read.ts";
import type { Draft } from "./state.ts";

// The address that lists one folder of the server's machine, by its absolute
// path, or the folder of a file by the file's; without one, the home folder of
// the server's account.
export function browseAt(path: string | null): string {
  return path === null ? "/api/browse" : `/api/browse?path=${encodeURIComponent(path)}`;
}

// The address that makes a folder, whose body names where and its name.
export const MAKE = "/api/folders";

// The body that makes the folder `name` inside the folder `path`.
export function making(path: string, name: string): string {
  return JSON.stringify({ path, name });
}

// The key a project's place is kept under in the browser's storage.
export function placeKey(project: string): string {
  return `browsed:${project}`;
}

// The folder last opened in a project's dialog, as the browser keeps it; null
// where it keeps none, keeps no absolute path, or its storage is refused.
export function keptPlace(storage: Storage | null, project: string): string | null {
  try {
    const kept = storage?.getItem(placeKey(project)) ?? null;
    return kept?.startsWith("/") === true ? kept : null;
  } catch {
    return null;
  }
}

export function keepPlace(storage: Storage | null, project: string, path: string): void {
  try {
    storage?.setItem(placeKey(project), path);
  } catch {
    // A browser whose storage is refused keeps no place.
  }
}

// Where the dialog opens, each tried in turn while the server refuses the one
// before: the path the box holds, where it is absolute; the place kept for
// the project; the project's first folder; then null, the home folder. A
// place given twice is tried once.
export function starts(text: string, kept: string | null, first: string | undefined): (string | null)[] {
  const tried: (string | null)[] = [];
  for (const each of [text.startsWith("/") ? text : null, kept, first ?? null]) {
    if (each !== null && !tried.includes(each)) {
      tried.push(each);
    }
  }
  return [...tried, null];
}

// Whether a setting takes a folder, so that the folder shown can be used.
export function takesFolder(takes: Takes): boolean {
  return takes !== "file-path";
}

// Whether an entry can be chosen for a setting: a folder for one that takes a
// folder, a regular file for one that takes a file, and nothing else.
export function choosable(takes: Takes, entry: Entry): boolean {
  if (entry.kind === "folder") {
    return takes !== "file-path";
  }
  return entry.kind === "file" && takes !== "directory-path";
}

// The paths ticked, with `path` ticked where it was not and unticked where it
// was; the rest keep the order they were ticked in.
export function toggled(ticked: string[], path: string): string[] {
  return ticked.includes(path) ? ticked.filter((each) => each !== path) : [...ticked, path];
}

// A list's rows once the dialog chose paths: from the row at `at`, the first
// fills that row and the others become rows after it; with no row, `at` is
// null and each path becomes a row at the end. No row is dropped.
export function spread(rows: Draft[], at: number | null, paths: string[]): Draft[] {
  const made: Draft[] = paths.map((text) => ({ kind: "text", text }));
  if (at === null) {
    return [...rows, ...made];
  }
  if (made.length === 0) {
    return rows;
  }
  return [...rows.slice(0, at), ...made, ...rows.slice(at + 1)];
}

// Whether a container would not see a path a box holds: an absolute path
// outside every folder of the project.
export function unseen(roots: string[], text: string): boolean {
  return text.startsWith("/") && !within(roots, text);
}

// The dialog's head: what it chooses, one or several.
export function titled(takes: Takes, several: boolean): string {
  const [one, many] =
    takes === "file-path"
      ? ["a file", "files"]
      : takes === "directory-path"
        ? ["a folder", "folders"]
        : ["a folder or a file", "folders or files"];
  return `Choose ${several ? many : one}`;
}
