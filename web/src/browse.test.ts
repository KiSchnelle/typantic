import { expect, test } from "vitest";
import {
  absolute,
  alone,
  beyond,
  crumbs,
  cut,
  fileAt,
  first,
  inside,
  jobPlaces,
  kindOf,
  last,
  listingAt,
  modified,
  others,
  paged,
  pathOf,
  PICTURE,
  pictureAt,
  pictures,
  preview,
  ROWS,
  TEXT,
  TILES,
  within,
} from "./browse.ts";
import type { Entry, Listing, MachineListing } from "./types.ts";

function entry(name: string, patch: Partial<Entry> = {}): Entry {
  return { name, kind: "file", size: 5, modified: "2026-11-19T14:08:02Z", ...patch };
}

function listed(path: string, entries: Entry[], patch: Partial<Listing> = {}): Listing {
  return { place: "output:out", path, folder: true, entries, total: entries.length, cut: false, ...patch };
}

test.each([
  [{ job: "20261119-140212-8c97" }, { place: "output:out", path: "" }, "/api/files?job=20261119-140212-8c97&place=output%3Aout"],
  [{ job: "a b&c" }, { place: "job", path: "sub/a b#?&=é" }, "/api/files?job=a%20b%26c&place=job&path=sub%2Fa%20b%23%3F%26%3D%C3%A9"],
])("a listing's address names its job and place, every part encoded: %j %j", (source, spot, address) => {
  expect(listingAt(source, spot)).toBe(address);
});

test("a file's address names the job, the place and the path, every part encoded; a download adds download=1", () => {
  const spot = { place: "output:out", path: "sub/<b>a b</b>&download=1.png" };

  expect(fileAt("20261119-140212-8c97", spot)).toBe(
    "/api/file?job=20261119-140212-8c97&place=output%3Aout&path=sub%2F%3Cb%3Ea%20b%3C%2Fb%3E%26download%3D1.png",
  );
  expect(fileAt("j", { place: "output:report", path: "" }, true)).toBe("/api/file?job=j&place=output%3Areport&path=&download=1");
});

test("a picture's address adds a part the server does not read: the file's time and size as listed, and the press that previews it", () => {
  const address = "/api/file?job=j&place=job&path=a.png";
  const entry: Entry = { name: "a.png", kind: "file", size: 180, modified: "2026-11-19T14:08:00Z" };

  expect(pictureAt(address, entry)).toBe(`${address}&read=2026-11-19T14%3A08%3A00Z%20180`);
  expect(pictureAt(address, entry, 3)).toBe(`${address}&read=2026-11-19T14%3A08%3A00Z%20180%203`);
  expect(pictureAt(address, { ...entry, size: 181 })).not.toBe(pictureAt(address, entry));
  expect(pictureAt(address, { ...entry, size: null, modified: null }, 1)).toBe(`${address}&read=%20%201`);
});

test("a job's places are its folder, then each Output() place by its key; the first Output() place opens first", () => {
  const places = jobPlaces([
    { place: "job", path: "/home/ana/.X/jobs/j" },
    { place: "output:out", path: "/home/ana/.X/jobs/j/resized" },
    { place: "output:copy.to", path: "/data/copy" },
  ]);

  expect(places).toEqual([
    { place: "job", label: "job folder", path: "/home/ana/.X/jobs/j" },
    { place: "output:out", label: "out", path: "/home/ana/.X/jobs/j/resized" },
    { place: "output:copy.to", label: "copy.to", path: "/data/copy" },
  ]);
  expect(first(places)?.place).toBe("output:out");
});

test("a job without an Output() place opens on its folder, and one without places on none", () => {
  expect(first(jobPlaces([{ place: "job", path: "/j" }]))?.place).toBe("job");
  expect(first([])).toBeUndefined();
});

test("a folder's crumbs are its place, then each folder down to it, each with the path that opens it", () => {
  expect(crumbs("out", "")).toEqual([{ label: "out", path: "" }]);
  expect(crumbs("out", "sub/deeper")).toEqual([
    { label: "out", path: "" },
    { label: "sub", path: "sub" },
    { label: "deeper", path: "sub/deeper" },
  ]);
});

test("a path inside a folder, and the last part of a path", () => {
  expect([inside("", "a"), inside("sub", "a"), inside("sub/deeper", "a b")]).toEqual(["a", "sub/a", "sub/deeper/a b"]);
  expect([last("/data/report.html"), last("/data/out/"), last("report.html"), last("")]).toEqual(["report.html", "out", "report.html", ""]);
});

test("a file place is listed alone, under its own name: its entry lies at the place itself", () => {
  const report = listed("", [entry("report.html")], { place: "output:report", folder: false });

  expect(alone(report)).toBe(true);
  expect(pathOf(report, report.entries[0]!)).toBe("");
});

test("a file asked by its path is listed alone: its entry lies at that path", () => {
  const found = listed("sub/a.png", [entry("a.png")], { folder: false });

  expect(alone(found)).toBe(true);
  expect(pathOf(found, found.entries[0]!)).toBe("sub/a.png");
});

test.each([
  ["a folder holding one file of the same name", listed("", [entry("out")])],
  ["a folder's one entry of another name", listed("", [entry("a.png")])],
  ["a folder's one folder", listed("sub", [entry("sub", { kind: "folder", size: null })])],
  ["a folder of more entries", listed("", [entry("out"), entry("z")])],
  ["an empty folder", listed("", [])],
  [
    "a listing the server cut, its first entry named as the place",
    listed("", [entry("out"), ...Array.from({ length: 49_999 }, (_, at) => entry(`f${at}`))], { total: 61_200, cut: true }),
  ],
])("%s is a folder's entries, each inside it", (_, found) => {
  expect(alone(found)).toBe(false);
  for (const each of found.entries) {
    expect(pathOf(found, each)).toBe(inside(found.path, each.name));
  }
});

test.each([
  [499, ROWS, { shown: 499, more: false }],
  [500, ROWS, { shown: 500, more: false }],
  [501, ROWS, { shown: 500, more: true }],
  [1_000, 2 * ROWS, { shown: 1_000, more: false }],
  [1_001, 2 * ROWS, { shown: 1_000, more: true }],
  [59, TILES, { shown: 59, more: false }],
  [60, TILES, { shown: 60, more: false }],
  [61, TILES, { shown: 60, more: true }],
  [120, 2 * TILES, { shown: 120, more: false }],
  [0, ROWS, { shown: 0, more: false }],
])("%i things at %i show %j", (length, count, page) => {
  expect(paged(length, count)).toEqual(page);
});

test("a listing shows 500 rows and a grid 60 pictures at a time", () => {
  expect([ROWS, TILES]).toEqual([500, 60]);
});

test("a listing the server cut says how many it answered of how many it read; one it did not cut says nothing", () => {
  const entries = Array.from({ length: 50_000 }, (_, at) => entry(`f${at}`));

  expect(cut(listed("", entries, { total: 61_200, cut: true }))).toBe("The first 50,000 of 61,200 are listed.");
  expect(cut(listed("", entries.slice(0, 3)))).toBeNull();
});

test("a machine's folder the server cut says how many entries it answered of how many it read, as a listing does", () => {
  const entries = Array.from({ length: 50_000 }, (_, at) => entry(`f${at}`));
  const found: MachineListing = { path: "/data", parent: "/", file: null, entries, total: 61_200, cut: true };

  expect(cut(found)).toBe("The first 50,000 of 61,200 are listed.");
  expect(cut({ ...found, entries: entries.slice(0, 3), total: 3, cut: false })).toBeNull();
});

test("an entry's time is written as Jobs writes one, and an unknown one is nothing", () => {
  expect(modified(entry("a"))).toBe("2026-11-19 14:08 UTC");
  expect(modified(entry("a", { modified: null }))).toBe("");
});

test.each([
  ["beach.png", "picture"],
  ["BEACH.PNG", "picture"],
  ["scan.Jpeg", "picture"],
  ["a.jpg", "picture"],
  ["a.gif", "picture"],
  ["a.webp", "picture"],
  ["drawing.svg", "picture"],
  ["a.avif", "picture"],
  ["a.bmp", "picture"],
  ["notes.txt", "text"],
  ["notes.text", "text"],
  ["job.log", "text"],
  ["README.md", "text"],
  ["table.csv", "text"],
  ["table.tsv", "text"],
  ["job.settings.json", "text"],
  ["events.jsonl", "text"],
  ["config.yaml", "text"],
  ["config.yml", "text"],
  ["pyproject.toml", "text"],
  ["setup.ini", "text"],
  ["setup.cfg", "text"],
  ["server.conf", "text"],
  ["report.xml", "text"],
  ["page.html", "text"],
  ["page.htm", "text"],
  ["style.css", "text"],
  ["script.js", "text"],
  ["run.py", "text"],
  ["job.sh", "text"],
  ["scan.tif", "other"],
  ["data.bin", "other"],
  ["job.status", "other"],
  ["README", "other"],
  [".png", "other"],
  ["archive.png.gz", "other"],
  ["notes.", "other"],
])("%s is told by its name as %s", (name, kind) => {
  expect(kindOf(name)).toBe(kind);
});

test("a picture up to 2 MB previews as a picture and a text up to 1 MiB as text; anything larger, of another kind, or no file, not at all", () => {
  expect(PICTURE).toBe(2 * 1024 * 1024);
  expect(TEXT).toBe(1024 * 1024);
  expect(preview(entry("a.png", { size: PICTURE }))).toBe("picture");
  expect(preview(entry("a.png", { size: PICTURE + 1 }))).toBe("other");
  expect(preview(entry("a.txt", { size: TEXT }))).toBe("text");
  expect(preview(entry("a.txt", { size: TEXT + 1 }))).toBe("other");
  expect(preview(entry("a.txt", { size: PICTURE }))).toBe("other");
  expect(preview(entry("a.bin", { size: 1 }))).toBe("other");
  expect(preview(entry("a.png", { kind: "folder", size: null }))).toBe("other");
  expect(preview(entry("a.png", { kind: "other", size: null }))).toBe("other");
  expect(preview(entry("a.png", { size: null }))).toBe("other");
});

test("what stands above a window's top, or at its bottom or below, is out of view", () => {
  expect([beyond(-1, 800), beyond(0, 800), beyond(799, 800), beyond(800, 800), beyond(2_465, 800)]).toEqual([
    true,
    false,
    false,
    true,
    true,
  ]);
});

test("a listing's pictures are its files told pictures by their names, in its order, the large ones among them; the rest are its others", () => {
  const entries = [
    entry("b.png"),
    entry("photos.png", { kind: "folder", size: null }),
    entry("notes.txt"),
    entry("a.svg", { size: 3 * 1024 * 1024 }),
    entry("link.png", { kind: "other", size: null }),
  ];

  expect(pictures(entries).map((each) => each.name)).toEqual(["b.png", "a.svg"]);
  expect(others(entries).map((each) => each.name)).toEqual(["photos.png", "notes.txt", "link.png"]);
});

test("a folder's path joined to a path inside it", () => {
  expect([absolute("/home/ana/photos", ""), absolute("/home/ana/photos", "2026/a b.png"), absolute("/", "data")]).toEqual([
    "/home/ana/photos",
    "/home/ana/photos/2026/a b.png",
    "/data",
  ]);
});

test.each([
  ["/home/ana/photos", true],
  ["/home/ana/photos/", true],
  ["/home/ana/photos/2026/beach", true],
  ["/home/ana/photos//2026/./beach/", true],
  ["/home/ana/photos/raw/2026", true],
  ["/data/x", true],
  ["/home/ana/photos2/a", false],
  ["/home/ana/photos/../ana", false],
  ["photos/2026", false],
  ["", false],
])("%s lies inside a root: %s", (text, inside) => {
  expect(within(["/home/ana/photos", "/data/", "/home/ana/photos/raw"], text)).toBe(inside);
});

test("the root / holds every absolute path, and no root none", () => {
  expect(within(["/"], "/data/x")).toBe(true);
  expect(within(["/"], "/")).toBe(true);
  expect(within([], "/home/ana")).toBe(false);
});
