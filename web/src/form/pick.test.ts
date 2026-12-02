import { expect, test } from "vitest";
import type { Entry } from "../types.ts";
import {
  browseAt,
  choosable,
  keepPlace,
  keptPlace,
  MAKE,
  making,
  placeKey,
  spread,
  starts,
  takesFolder,
  titled,
  toggled,
  unseen,
} from "./pick.ts";
import type { Draft } from "./state.ts";

function entry(name: string, kind: Entry["kind"]): Entry {
  return { name, kind, size: null, modified: null };
}

function text(value: string): Draft {
  return { kind: "text", text: value };
}

// A browser's storage that holds what it is given, or throws at each use.
function storage(held: Map<string, string>, throws = false): Storage {
  return {
    getItem: (key: string) => {
      if (throws) {
        throw new Error("refused");
      }
      return held.get(key) ?? null;
    },
    setItem: (key: string, value: string) => {
      if (throws) {
        throw new Error("refused");
      }
      held.set(key, value);
    },
  } as Storage;
}

test.each([
  [null, "/api/browse"],
  ["/", "/api/browse?path=%2F"],
  ["/home/ana/a b#?&=é", "/api/browse?path=%2Fhome%2Fana%2Fa%20b%23%3F%26%3D%C3%A9"],
])("the address that lists a machine's folder %j names its path encoded, and none for the home folder", (path, address) => {
  expect(browseAt(path)).toBe(address);
});

test("a folder is made at its own address, the body naming the folder it lies in and its name", () => {
  expect(MAKE).toBe("/api/folders");
  expect(JSON.parse(making("/home/ana", "a \"b\""))).toEqual({ path: "/home/ana", name: 'a "b"' });
});

test("a project's place is kept under a key that holds the project's name, and read back", () => {
  const held = new Map<string, string>();

  keepPlace(storage(held), "holiday", "/home/ana/photos");
  keepPlace(storage(held), "lab", "/data");

  expect(placeKey("holiday")).toBe("browsed:holiday");
  expect([...held]).toEqual([
    ["browsed:holiday", "/home/ana/photos"],
    ["browsed:lab", "/data"],
  ]);
  expect(keptPlace(storage(held), "holiday")).toBe("/home/ana/photos");
  expect(keptPlace(storage(held), "other")).toBeNull();
});

test("a kept place that is no absolute path is none", () => {
  const held = new Map([["browsed:holiday", "photos"]]);

  expect(keptPlace(storage(held), "holiday")).toBeNull();
});

test("storage that is refused, or throws, keeps no place and the page goes on", () => {
  const held = new Map([["browsed:holiday", "/data"]]);

  keepPlace(null, "holiday", "/x");
  keepPlace(storage(held, true), "holiday", "/x");

  expect(keptPlace(null, "holiday")).toBeNull();
  expect(keptPlace(storage(held, true), "holiday")).toBeNull();
  expect(held.get("browsed:holiday")).toBe("/data");
});

test.each([
  ["/data/x", "/kept", "/first", ["/data/x", "/kept", "/first", null]],
  ["photos", "/kept", "/first", ["/kept", "/first", null]],
  ["", null, "/first", ["/first", null]],
  ["~/x", "/kept", undefined, ["/kept", null]],
  ["", null, undefined, [null]],
  ["/first", "/first", "/first", ["/first", null]],
  ["/kept", "/kept", "/first", ["/kept", "/first", null]],
])("a box holding %j, the kept place %j and the first folder %j open the dialog at %j in turn", (box, kept, first, tried) => {
  expect(starts(box, kept, first)).toEqual(tried);
});

test("a folder setting and one that takes either use the folder shown; a file setting does not", () => {
  expect([takesFolder("directory-path"), takesFolder("path"), takesFolder("file-path")]).toEqual([true, true, false]);
});

test.each([
  ["directory-path", [true, false, false]],
  ["file-path", [false, true, false]],
  ["path", [true, true, false]],
] as const)("a %s setting chooses a folder, a file, another kind: %j", (takes, chosen) => {
  expect([choosable(takes, entry("a", "folder")), choosable(takes, entry("b", "file")), choosable(takes, entry("c", "other"))]).toEqual(chosen);
});

test("a path is ticked, then unticked; the others keep the order they were ticked in", () => {
  const ticked = toggled(toggled(toggled([], "/a"), "/b"), "/c");

  expect(ticked).toEqual(["/a", "/b", "/c"]);
  expect(toggled(ticked, "/b")).toEqual(["/a", "/c"]);
});

test("paths chosen from a row fill it and become rows after it, and no row is dropped", () => {
  const rows = [text("/one"), text("/two"), text("/three")];

  expect(spread(rows, 1, ["/a", "/b"])).toEqual([text("/one"), text("/a"), text("/b"), text("/three")]);
  expect(spread(rows, 2, ["/a"])).toEqual([text("/one"), text("/two"), text("/a")]);
  expect(spread(rows, 0, [])).toEqual(rows);
});

test("paths chosen for a list become rows at its end", () => {
  expect(spread([], null, ["/a", "/b"])).toEqual([text("/a"), text("/b")]);
  expect(spread([text("/one")], null, [])).toEqual([text("/one")]);
});

test.each([
  ["/data/x", false],
  ["/home/ana/photos/2026", false],
  ["/elsewhere", true],
  ["/home/ana/photos/../x", true],
  ["relative/path", false],
  ["", false],
])("a container sees %j outside the folders: %j", (path, unseenThere) => {
  expect(unseen(["/home/ana/photos", "/data"], path)).toBe(unseenThere);
});

test.each([
  ["directory-path", false, "Choose a folder"],
  ["directory-path", true, "Choose folders"],
  ["file-path", false, "Choose a file"],
  ["file-path", true, "Choose files"],
  ["path", false, "Choose a folder or a file"],
  ["path", true, "Choose folders or files"],
] as const)("a %s dialog, several %j, is headed %j", (takes, several, head) => {
  expect(titled(takes, several)).toBe(head);
});
