import { afterEach, expect, test, vi } from "vitest";
import { address, keep, opening, parse, tabStorage, type Route } from "./route.ts";

afterEach(() => {
  vi.unstubAllGlobals();
  window.sessionStorage.clear();
});

test.each([
  ["", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/?state=failed", { place: "jobs", state: "failed", of: null, form: null, job: null, project: null }],
  ["#/?state=lost", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/new", { place: "new", state: null, of: null, form: null, job: null, project: null }],
  ["#/?project=holiday", { place: "jobs", state: null, of: "holiday", form: null, job: null, project: null }],
  ["#/?project=", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/?project=%ZZ", { place: "jobs", state: null, of: "%ZZ", form: null, job: null, project: null }],
  ["#/?project=a+b&state=done", { place: "jobs", state: "done", of: "a b", form: null, job: null, project: null }],
  ["#/new?project=holiday", { place: "new", state: null, of: null, form: null, job: null, project: null }],
  ["#/new?state=failed", { place: "new", state: null, of: null, form: null, job: null, project: null }],
  ["#/projects", { place: "projects", state: null, of: null, form: null, job: null, project: null }],
  ["#/tools", { place: "tools", state: null, of: null, form: null, job: null, project: null }],
  ["#/job/", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/job", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  [
    "#/job/20261119-140212-8c97",
    { place: "jobs", state: null, of: null, form: null, job: { id: "20261119-140212-8c97", tab: "overview" }, project: null },
  ],
  [
    "#/job/20261119-140212-8c97/files?state=failed",
    { place: "jobs", state: null, of: null, form: null, job: { id: "20261119-140212-8c97", tab: "files" }, project: null },
  ],
  [
    "#/job/20261119-140212-8c97/pictures",
    { place: "jobs", state: null, of: null, form: null, job: { id: "20261119-140212-8c97", tab: "overview" }, project: null },
  ],
  ["#/job/%ZZ/log", { place: "jobs", state: null, of: null, form: null, job: { id: "%ZZ", tab: "log" }, project: null }],
  [
    "#/job/20261119-140212-8c97/again",
    { place: "jobs", state: null, of: null, form: null, job: { id: "20261119-140212-8c97", tab: "again" }, project: null },
  ],
  [
    "#/run/holiday/imgtool/resize?from=",
    { place: "new", state: null, of: null, form: { project: "holiday", app: "imgtool", words: ["resize"] }, job: null, project: null },
  ],
  ["#/run/default", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/project/", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/project", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/project/holiday", { place: "projects", state: null, of: null, form: null, job: null, project: { name: "holiday", tab: "folders" } }],
  [
    "#/project/holiday/where?state=failed",
    { place: "projects", state: null, of: null, form: null, job: null, project: { name: "holiday", tab: "where" } },
  ],
  ["#/project/holiday/values", { place: "projects", state: null, of: null, form: null, job: null, project: { name: "holiday", tab: "values" } }],
  ["#/project/holiday/roots", { place: "projects", state: null, of: null, form: null, job: null, project: { name: "holiday", tab: "folders" } }],
  ["#/project/%ZZ", { place: "projects", state: null, of: null, form: null, job: null, project: { name: "%ZZ", tab: "folders" } }],
  [
    "#/run/holiday/imgtool/resize?state=failed",
    { place: "new", state: null, of: null, form: { project: "holiday", app: "imgtool", words: ["resize"] }, job: null, project: null },
  ],
  [
    "#/run/%E0%A4%A/imgtool/%ZZ",
    { place: "new", state: null, of: null, form: { project: "%E0%A4%A", app: "imgtool", words: ["%ZZ"] }, job: null, project: null },
  ],
  ["#/?project=a?b", { place: "jobs", state: null, of: "a?b", form: null, job: null, project: null }],
  [
    "#/run/holiday/imgtool/resize?from=id?2",
    { place: "new", state: null, of: null, form: { project: "holiday", app: "imgtool", words: ["resize"], from: "id?2" }, job: null, project: null },
  ],
  ["#/run//imgtool/resize", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/run/holiday/", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/run/holiday/imgtool/", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
  ["#/run/holiday/imgtool//resize", { place: "jobs", state: null, of: null, form: null, job: null, project: null }],
])("the address %j names its place", (hash, route) => {
  expect(parse(hash)).toEqual(route);
});

const ADDRESSES: [Route, string][] = [
  [{ place: "jobs", state: null, of: null, form: null, job: null, project: null }, "#/"],
  [{ place: "jobs", state: "done", of: null, form: null, job: null, project: null }, "#/?state=done"],
  [{ place: "jobs", state: null, of: "holiday", form: null, job: null, project: null }, "#/?project=holiday"],
  [{ place: "jobs", state: "failed", of: "my photos/2&b+c", form: null, job: null, project: null }, "#/?state=failed&project=my%20photos%2F2%26b%2Bc"],
  [{ place: "new", state: null, of: null, form: null, job: null, project: null }, "#/new"],
  [{ place: "projects", state: null, of: null, form: null, job: null, project: null }, "#/projects"],
  [{ place: "tools", state: null, of: null, form: null, job: null, project: null }, "#/tools"],
  [
    { place: "new", state: null, of: null, form: { project: "default", app: "imgtool", words: ["resize"] }, job: null, project: null },
    "#/run/default/imgtool/resize",
  ],
  [
    { place: "new", state: null, of: null, form: { project: "my photos", app: "img/tool", words: ["clean", "up"] }, job: null, project: null },
    "#/run/my%20photos/img%2Ftool/clean/up",
  ],
  [{ place: "new", state: null, of: null, form: { project: "default", app: "imgtool", words: [] }, job: null, project: null }, "#/run/default/imgtool"],
  [{ place: "jobs", state: null, of: null, form: null, job: { id: "20261119-140212-8c97", tab: "overview" }, project: null }, "#/job/20261119-140212-8c97"],
  [{ place: "jobs", state: null, of: null, form: null, job: { id: "20261119-140212-8c97", tab: "log" }, project: null }, "#/job/20261119-140212-8c97/log"],
  [{ place: "jobs", state: null, of: null, form: null, job: { id: "x", tab: "files" }, project: null }, "#/job/x/files"],
  [{ place: "jobs", state: null, of: null, form: null, job: { id: "a b/c", tab: "settings" }, project: null }, "#/job/a%20b%2Fc/settings"],
  [{ place: "jobs", state: null, of: null, form: null, job: { id: "x", tab: "result" }, project: null }, "#/job/x/result"],
  [{ place: "jobs", state: null, of: null, form: null, job: { id: "a b", tab: "again" }, project: null }, "#/job/a%20b/again"],
  [
    {
      place: "new",
      state: null,
      of: null,
      form: { project: "holiday", app: "imgtool", words: ["resize"], from: "20261119-140212-8c97" },
      job: null,
      project: null,
    },
    "#/run/holiday/imgtool/resize?from=20261119-140212-8c97",
  ],
  [
    { place: "new", state: null, of: null, form: { project: "default", app: "imgtool", words: [], from: "a&b c" }, job: null, project: null },
    "#/run/default/imgtool?from=a%26b%20c",
  ],
  [{ place: "projects", state: null, of: null, form: null, job: null, project: { name: "holiday", tab: "folders" } }, "#/project/holiday"],
  [{ place: "projects", state: null, of: null, form: null, job: null, project: { name: "holiday", tab: "where" } }, "#/project/holiday/where"],
  [
    { place: "projects", state: null, of: null, form: null, job: null, project: { name: "my photos/2", tab: "values" } },
    "#/project/my%20photos%2F2/values",
  ],
];

test.each(ADDRESSES)("a place's address is written back: %j", (route, hash) => {
  expect(address(route)).toBe(hash);
  expect(parse(hash)).toEqual(route);
});

test("the tab keeps its last address, and a page loaded at / goes to it", () => {
  const storage = tabStorage();

  keep("#/tools", storage);

  expect(opening("", storage)).toBe("#/tools");
  expect(opening("#", storage)).toBe("#/tools");
  expect(opening("#/projects", storage)).toBeNull();
});

test("a tab that kept no address opens on Jobs", () => {
  expect(opening("", tabStorage())).toBe("#/");
  expect(opening("", null)).toBe("#/");
});

test("a tab whose storage is refused keeps nothing and opens on Jobs", () => {
  const refusing = {
    getItem: () => {
      throw new Error("refused");
    },
    setItem: () => {
      throw new Error("refused");
    },
  } as unknown as Storage;

  keep("#/tools", refusing);
  keep("#/tools", null);

  expect(opening("", refusing)).toBe("#/");
});

test("a browser that refuses the tab's storage gives none", () => {
  vi.spyOn(window, "sessionStorage", "get").mockImplementation(() => {
    throw new Error("SecurityError");
  });

  expect(tabStorage()).toBeNull();
  vi.restoreAllMocks();
});
