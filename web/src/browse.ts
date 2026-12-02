// The folder browser's logic: the addresses it asks and links, each part
// encoded; how many rows and pictures it shows; the places it shows and the one
// a job's Files tab opens on; a folder's crumbs; where each entry of a listing
// lies; the line above a listing the server cut; what kind a file is by its
// name, which files preview, whether a preview is in view, and the pictures
// among a listing's entries and the rest; and, for the path dialog, the
// absolute path of a name inside a folder and whether a path lies inside a
// project's folders.

import { utc } from "./words.ts";
import type { Entry, Listing, Place } from "./types.ts";

// The rows a listing shows at first, and how many more each press shows.
export const ROWS = 500;

// The pictures a grid shows at first, and how many more each press shows.
export const TILES = 60;

// What a list of `length` things shows at `count`, the most it shows now:
// how many it shows, and whether a press shows more.
export function paged(length: number, count: number): { shown: number; more: boolean } {
  return { shown: Math.min(length, count), more: length > count };
}

// The most bytes of a picture that is shown, and of a text that is read and
// shown.
export const PICTURE = 2 * 1024 * 1024;
export const TEXT = 1024 * 1024;

// The ends of a picture's name, and of a text's the page reads and shows as
// text, whatever case they are written in.
const PICTURES: ReadonlySet<string> = new Set(["png", "jpg", "jpeg", "gif", "webp", "svg", "avif", "bmp"]);
const TEXTS: ReadonlySet<string> = new Set([
  "txt",
  "text",
  "log",
  "md",
  "csv",
  "tsv",
  "json",
  "jsonl",
  "yaml",
  "yml",
  "toml",
  "ini",
  "cfg",
  "conf",
  "xml",
  "html",
  "htm",
  "css",
  "js",
  "py",
  "sh",
]);

export type Kind = "picture" | "text" | "other";

// Where a browser reads: a job's places.
export type Source = { job: string };

// What a browser shows: a place, by the server's name for it, and a path
// inside it.
export type Spot = { place: string; path: string };

// A place as a browser lists it: the server's name for it, the page's, and its
// path.
export type Shown = { place: string; label: string; path: string };

function encoded(pairs: [string, string][]): string {
  return pairs.map(([key, value]) => `${key}=${encodeURIComponent(value)}`).join("&");
}

// The address that lists what a spot holds: a job's place.
export function listingAt(source: Source, spot: Spot): string {
  const named: [string, string][] = [
    ["job", source.job],
    ["place", spot.place],
  ];
  return `/api/files?${encoded(spot.path === "" ? named : [...named, ["path", spot.path]])}`;
}

// The address of a job's file, opened alone or shown; with `download`, saved.
export function fileAt(job: string, spot: Spot, download = false): string {
  const pairs: [string, string][] = [
    ["job", job],
    ["place", spot.place],
    ["path", spot.path],
  ];
  return `/api/file?${encoded(pairs)}${download ? "&download=1" : ""}`;
}

// The address a picture is drawn from: a file's address with a part the
// server does not read, made of the listed file's time and size and, for a
// preview, the press that opened it. A browser draws a picture it loaded
// before at the same address in the page, whatever the server's headers say,
// so a picture read anew is asked at an address of its own.
export function pictureAt(address: string, entry: Entry, press?: number): string {
  const read = [entry.modified ?? "", entry.size ?? "", ...(press === undefined ? [] : [press])].join(" ");
  return `${address}&read=${encodeURIComponent(read)}`;
}

// A job's places as its Files tab lists them: its folder, then each Output()
// place by its key.
export function jobPlaces(places: Place[]): Shown[] {
  return places.map(({ place, path }) => ({
    place,
    label: place === "job" ? "job folder" : place.slice("output:".length),
    path,
  }));
}

// The place a job's Files tab opens on: its first Output() place, else the
// first, its folder.
export function first(places: Shown[]): Shown | undefined {
  return places.find((each) => each.place.startsWith("output:")) ?? places[0];
}

// A path inside a folder.
export function inside(path: string, name: string): string {
  return path === "" ? name : `${path}/${name}`;
}

// The last part of a path, its trailing slashes left out.
export function last(path: string): string {
  const trimmed = path.replace(/\/+$/, "");
  return trimmed.slice(trimmed.lastIndexOf("/") + 1);
}

// The absolute path of a path inside a folder.
export function absolute(root: string, path: string): string {
  if (path === "") {
    return root;
  }
  return root.endsWith("/") ? `${root}${path}` : `${root}/${path}`;
}

// Whether an absolute path a box holds lies inside one of a project's roots,
// its empty and `.` parts left out, without a `..` part below the root.
export function within(roots: string[], text: string): boolean {
  return roots.some((root) => {
    const base = root.endsWith("/") ? root : `${root}/`;
    if (text !== root && !text.startsWith(base)) {
      return false;
    }
    const rest = text.slice(root.endsWith("/") ? root.length : root.length + 1);
    return !rest.split("/").includes("..");
  });
}

// A folder's crumbs: its place, then each folder down to the one shown, each
// with the path that opens it.
export function crumbs(label: string, path: string): { label: string; path: string }[] {
  const parts = path === "" ? [] : path.split("/");
  return [
    { label, path: "" },
    ...parts.map((part, at) => ({ label: part, path: parts.slice(0, at + 1).join("/") })),
  ];
}

// Whether a listing is of what its path names alone, not of a folder's
// entries: the server tells with `folder`.
export function alone(found: Listing): boolean {
  return !found.folder;
}

// Where an entry of a listing lies inside its place.
export function pathOf(found: Listing, entry: Entry): string {
  return alone(found) ? found.path : inside(found.path, entry.name);
}

function counted(count: number): string {
  return count.toLocaleString("en-US");
}

// The line above a listing the server cut, of a place's entries or of a
// machine's folder's: how many it answered of how many it read; null where it
// answered every one.
export function cut(found: { entries: Entry[]; total: number; cut: boolean }): string | null {
  return found.cut ? `The first ${counted(found.entries.length)} of ${counted(found.total)} are listed.` : null;
}

// When an entry changed, as Jobs writes a time; nothing where it is not known.
export function modified(entry: Entry): string {
  return entry.modified === null ? "" : utc(entry.modified);
}

// What kind a file is, by the end of its name after its last dot: a picture,
// a text, or another kind. A name that starts with its only dot has no end.
export function kindOf(name: string): Kind {
  const dot = name.lastIndexOf(".");
  const end = dot < 1 ? "" : name.slice(dot + 1).toLowerCase();
  return PICTURES.has(end) ? "picture" : TEXTS.has(end) ? "text" : "other";
}

// How an entry previews, decided by its name and the size the listing gives
// before anything is read: a picture up to 2 MB is shown, a text up to 1 MiB
// is read and shown as text, where it still holds no more when it is read,
// and nothing else is previewed.
export function preview(entry: Entry): Kind {
  const kind = kindOf(entry.name);
  if (entry.kind !== "file" || entry.size === null || kind === "other") {
    return "other";
  }
  return entry.size <= (kind === "picture" ? PICTURE : TEXT) ? kind : "other";
}

// Whether what stands at `top` in a window `height` high is out of view: above
// the window's top, or at its bottom or below.
export function beyond(top: number, height: number): boolean {
  return top < 0 || top >= height;
}

// Whether an entry is a picture: a file whose name tells one.
function pictured(entry: Entry): boolean {
  return entry.kind === "file" && kindOf(entry.name) === "picture";
}

// The pictures among a listing's entries, in its order: its files whose names
// tell a picture.
export function pictures(entries: Entry[]): Entry[] {
  return entries.filter(pictured);
}

// What among a listing's entries is no picture, in its order: its folders and
// its other files.
export function others(entries: Entry[]): Entry[] {
  return entries.filter((entry) => !pictured(entry));
}
