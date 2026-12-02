import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described, RESIZE } from "../../test/described.ts";
import { answer, FakeSource, hide, PAGE, projects, row, serve, streams, tool } from "../../test/server.ts";
import App from "../App.tsx";
import { AGAIN } from "../live.ts";
import type { Description, Entry, JsonValue, Location, MachineListing, Project, ProjectList } from "../types.ts";

const HOME = "/home/ana";
const TIME = "2026-11-19T14:08:00Z";
const LOCAL: Location = { kind: "local", setup: [] };
const BOXED: Location = { kind: "container", engine: "docker", image: "imgtool:1.2" };

function project(roots: string[], location: Location = LOCAL): Project {
  return { format: 1, roots, locations: { here: location }, defaults: {}, ai_destructive: false };
}

function served(): ProjectList {
  return projects({
    projects: {
      ...projects().projects,
      holiday: project(["/home/ana/photos", "/data"]),
      boxed: project(["/home/ana/photos"], BOXED),
      bare: project([]),
    },
  });
}

function file(name: string): Entry {
  return { name, kind: "file", size: 180, modified: TIME };
}

function folder(name: string): Entry {
  return { name, kind: "folder", size: null, modified: TIME };
}

// What the stand-in lists, by absolute path: a folder's entries, or another
// answer, or a promise of one.
type Listed = Entry[] | Response | Promise<Entry[] | Response>;

function machine(): Map<string, () => Listed> {
  return new Map<string, () => Listed>([
    ["/", () => [folder("data"), folder("home")]],
    ["/home", () => [folder("ana")]],
    [HOME, () => [folder("photos"), folder("work"), file("notes.txt")]],
    ["/home/ana/photos", () => [folder("2026"), file("cover.png"), { name: "pipe", kind: "other", size: null, modified: TIME }]],
    ["/home/ana/photos/2026", () => [folder("beach"), file("notes.txt")]],
    ["/home/ana/photos/2026/beach", () => []],
    ["/home/ana/work", () => []],
    ["/data", () => [folder("lab")]],
    ["/data/lab", () => [file("a.csv"), file("b.csv")]],
  ]);
}

// The kinds of path a setting takes, at the top, in a list's lines, in a
// framed box and in a mapping.
const PATHS: Description = described({
  picture: { type: "string", format: "file-path", title: "Picture" },
  album: { type: "string", format: "directory-path", title: "Album" },
  any: { type: "string", format: "path", title: "Any" },
  more: { type: "array", items: { type: "string", format: "path" }, title: "More", default: [] },
  pair: { type: "object", title: "Pair", properties: { source: { type: "string", format: "path", title: "Source" } } },
  named: { type: "object", additionalProperties: { type: "string", format: "path" }, title: "Named", default: {} },
  label: { type: "string", title: "Label" },
});

function parentOf(path: string): string | null {
  return path === "/" ? null : path.slice(0, path.lastIndexOf("/")) || "/";
}

// The stand-in answers as the server browses its machine: the home folder
// without a path, a path without its trailing slashes, a file's path by its
// folder with the file named; and makes a folder as the server does.
function start(hash: string, listed = machine()) {
  window.history.replaceState(null, "", hash);
  const bodies: { [key: string]: JsonValue }[] = [];
  let making: () => Response | Promise<Response> | null = () => null;
  const asked = serve(async (url, init) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({
        tools: [
          tool({
            commands: [
              row(["resize"], { help: "Resize every image in a folder.", description: RESIZE }),
              row(["paths"], { description: PATHS }),
            ],
          }),
        ],
      });
    }
    if (url.pathname === "/api/projects") {
      return answer(served());
    }
    if (url.pathname === "/api/projects/holiday" && init?.method === "PUT") {
      const body = JSON.parse(String(init.body)) as { [key: string]: JsonValue };
      bodies.push(body);
      return answer({ name: "holiday", project: project(body["roots"] as string[]) });
    }
    if (url.pathname === "/api/folders" && init?.method === "POST") {
      const body = JSON.parse(String(init.body)) as { path: string; name: string };
      bodies.push(body);
      const instead = making();
      if (instead !== null) {
        return instead;
      }
      if (body.name.includes("/")) {
        return answer({ error: "name: takes one folder's name" }, 400);
      }
      const made = `${body.path}/${body.name}`;
      const before = listed.get(body.path)!;
      listed.set(body.path, () => [...(before() as Entry[]), folder(body.name)]);
      listed.set(made, () => []);
      const listing: MachineListing = { path: made, parent: body.path, file: null, entries: [], total: 0, cut: false };
      return answer(listing);
    }
    if (url.pathname === "/api/browse") {
      const given = url.searchParams.get("path") ?? HOME;
      let path = given === "/" ? given : given.replace(/\/+$/, "");
      let named: string | null = null;
      if (!listed.has(path)) {
        const above = parentOf(path);
        const name = path.slice(path.lastIndexOf("/") + 1);
        const inside = above === null ? undefined : listed.get(above)?.();
        if (!Array.isArray(inside) || !inside.some((entry) => entry.kind === "file" && entry.name === name)) {
          return answer({ error: `${path} is not there` }, 404);
        }
        path = above!;
        named = name;
      }
      const found = await listed.get(path)!();
      if (found instanceof Response) {
        return found;
      }
      const listing: MachineListing = { path, parent: parentOf(path), file: named, entries: found, total: found.length, cut: false };
      return answer(listing);
    }
    return undefined;
  });
  render(<App page={PAGE} />);
  const stream = FakeSource.made.at(-1);
  if (stream !== undefined) {
    act(() => stream.emit("open"));
  }
  return {
    asked,
    bodies,
    making: (given: () => Response | Promise<Response> | null) => {
      making = given;
    },
  };
}

function reads(asked: URL[]): string[] {
  return asked.filter((url) => url.pathname === "/api/browse").map((url) => decodeURIComponent(url.search));
}

async function form(name = "Form of imgtool paths") {
  return within(await screen.findByRole("region", { name }));
}

// The setting whose title is `title`: its label's or title's block.
function setting(title: string): HTMLElement {
  return screen.getByText(title, { selector: "label, span" }).closest("div.flex-col")!;
}

function opener(title: string): HTMLButtonElement {
  return within(setting(title)).getAllByRole("button", { name: /^Browse / })[0] as HTMLButtonElement;
}

function browse(title: string) {
  fireEvent.click(opener(title));
}

function dialog() {
  return within(screen.getByRole("dialog"));
}

function pathBox(): HTMLInputElement {
  return dialog().getByRole("textbox", { name: "Path" }) as HTMLInputElement;
}

// The names the dialog lists in the folder it shows.
function listedNames(): string[] {
  return dialog()
    .getAllByRole("listitem")
    .map((each) => each.textContent!);
}

async function shows(path: string) {
  await dialog().findByRole("list", { name: `In ${path}` });
}

// The dialog shows an empty folder at a path.
async function empty(path: string) {
  await dialog().findByText("Empty folder");
  expect(pathBox().value).toBe(path);
}

function box(title: string): HTMLInputElement {
  return within(setting(title)).getAllByRole("textbox")[0] as HTMLInputElement;
}

beforeEach(() => {
  streams();
  hide(false);
  window.sessionStorage.clear();
  window.localStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

// -- the dialog in a command's form --------------------------------------------

test("Browse stands beside every path setting and opens the page's own dialog over the page, headed with what it chooses", async () => {
  start("#/run/holiday/imgtool/paths");
  const shown = await form();
  fireEvent.click(within(setting("More")).getByRole("button", { name: "Add a line" }));

  expect(shown.getAllByRole("button", { name: /^Browse / })).toHaveLength(5);
  expect(within(setting("Label")).queryByRole("button", { name: /^Browse / })).toBeNull();
  for (const [title, head] of [
    ["Picture", "Choose a file"],
    ["Album", "Choose a folder"],
    ["Any", "Choose a folder or a file"],
    ["Source", "Choose a folder or a file"],
    ["More", "Choose folders or files"],
  ]) {
    const button = opener(title!);
    fireEvent.click(button);
    const opened = screen.getByRole("dialog", { name: head });
    expect(opened.getAttribute("aria-modal")).toBe("true");
    expect(button.getAttribute("aria-haspopup")).toBe("dialog");
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(document.getElementById(button.getAttribute("aria-controls")!)).toBe(opened);
    await shows("/home/ana/photos");
    fireEvent.click(dialog().getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(button.getAttribute("aria-expanded")).toBe("false");
  }
});

test("a folder setting lists files in grey and uses the folder shown; the path is written into the box and the focus goes to it", async () => {
  const { asked } = start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  expect(listedNames()).toEqual(["2026/", "cover.png", "pipe"]);
  expect(dialog().queryByRole("button", { name: "cover.png" })).toBeNull();
  expect(dialog().getByText("cover.png").parentElement!.className).toContain("text-ink-muted");
  fireEvent.click(dialog().getByRole("button", { name: "2026/" }));
  await shows("/home/ana/photos/2026");
  expect(document.activeElement).toBe(pathBox());
  expect(pathBox().value).toBe("/home/ana/photos/2026");
  fireEvent.click(dialog().getByRole("button", { name: "Use this folder" }));

  expect(box("Album").value).toBe("/home/ana/photos/2026");
  expect(document.activeElement).toBe(box("Album"));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(reads(asked)).toEqual(["?path=/home/ana/photos", "?path=/home/ana/photos/2026"]);
});

test("a file setting chooses a file by its name and has no Use this folder; a setting that takes either has both", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  browse("Picture");
  await shows("/home/ana/photos");

  expect(dialog().queryByRole("button", { name: "Use this folder" })).toBeNull();
  expect(dialog().queryByRole("button", { name: "pipe" })).toBeNull();
  fireEvent.click(dialog().getByRole("button", { name: "cover.png" }));
  expect(box("Picture").value).toBe("/home/ana/photos/cover.png");
  expect(document.activeElement).toBe(box("Picture"));

  browse("Any");
  await shows("/home/ana/photos");
  expect(dialog().getByRole("button", { name: "cover.png" })).toBeDefined();
  fireEvent.click(dialog().getByRole("button", { name: "Use this folder" }));
  expect(box("Any").value).toBe("/home/ana/photos");
});

test("it opens at the box's path, a file's at its folder; else where the person last was in the project; else the first folder; else home", async () => {
  const listed = machine();
  const { asked } = start("#/run/holiday/imgtool/paths", listed);
  await form();

  fireEvent.change(box("Any"), { target: { value: "/home/ana/photos/2026/notes.txt" } });
  browse("Any");
  await shows("/home/ana/photos/2026");
  expect(pathBox().value).toBe("/home/ana/photos/2026");
  fireEvent.click(dialog().getByRole("button", { name: "Close" }));
  expect(window.localStorage.getItem("browsed:holiday")).toBe("/home/ana/photos/2026");

  browse("Album");
  await shows("/home/ana/photos/2026");
  fireEvent.click(dialog().getByRole("button", { name: "Close" }));

  fireEvent.change(box("Album"), { target: { value: "/gone" } });
  window.localStorage.setItem("browsed:holiday", "/gone/too");
  browse("Album");
  await shows("/home/ana/photos");
  fireEvent.click(dialog().getByRole("button", { name: "Close" }));

  listed.delete("/home/ana/photos");
  window.localStorage.clear();
  browse("Picture");
  await shows(HOME);
  expect(dialog().queryByRole("alert")).toBeNull();

  expect(reads(asked)).toEqual([
    "?path=/home/ana/photos/2026/notes.txt",
    "?path=/home/ana/photos/2026",
    "?path=/gone",
    "?path=/gone/too",
    "?path=/home/ana/photos",
    "?path=/home/ana/photos",
    "",
  ]);
});

test("a project with no folder opens at home, and the place is kept apart for each project", async () => {
  window.localStorage.setItem("browsed:holiday", "/data");
  const { asked } = start("#/run/bare/imgtool/paths");
  await form();

  browse("Album");
  await shows(HOME);
  fireEvent.click(dialog().getByRole("button", { name: "work/" }));
  await empty("/home/ana/work");

  expect(window.localStorage.getItem("browsed:bare")).toBe("/home/ana/work");
  expect(window.localStorage.getItem("browsed:holiday")).toBe("/data");
  expect(reads(asked)).toEqual(["", "?path=/home/ana/work"]);
});

test("a home folder the server refuses shows its sentence, and nothing is listed", async () => {
  const listed = machine();
  listed.set(HOME, () => answer({ error: "/home/ana cannot be read: Permission denied" }, 403));
  start("#/run/bare/imgtool/paths", listed);
  await form();

  browse("Album");

  expect((await dialog().findByRole("alert")).textContent).toBe("/home/ana cannot be read: Permission denied");
  expect(dialog().queryByRole("list")).toBeNull();
  expect((dialog().getByRole("button", { name: "Up" }) as HTMLButtonElement).disabled).toBe(true);
  expect((dialog().getByRole("button", { name: "New folder" }) as HTMLButtonElement).disabled).toBe(true);
  expect(dialog().queryByRole("button", { name: "Use this folder" })).toBeNull();
});

test("a path typed and Enter go there; one that is not there or cannot be read says so and the listing stays", async () => {
  const listed = machine();
  listed.set("/data/locked", () => answer({ error: "/data/locked cannot be read: Permission denied" }, 403));
  const { asked } = start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  fireEvent.change(pathBox(), { target: { value: "/data/lab/" } });
  fireEvent.keyDown(pathBox(), { key: "a" });
  expect(reads(asked)).toHaveLength(1);
  fireEvent.keyDown(pathBox(), { key: "Enter" });
  await shows("/data/lab");
  expect(pathBox().value).toBe("/data/lab");
  fireEvent.change(pathBox(), { target: { value: "/nowhere" } });
  fireEvent.keyDown(pathBox(), { key: "Enter" });

  expect((await dialog().findByRole("alert")).textContent).toBe("/nowhere is not there");
  expect(listedNames()).toEqual(["a.csv", "b.csv"]);
  expect(pathBox().value).toBe("/nowhere");
  fireEvent.change(pathBox(), { target: { value: "/data/locked" } });
  fireEvent.keyDown(pathBox(), { key: "Enter" });
  await dialog().findByText("/data/locked cannot be read: Permission denied");
  expect(listedNames()).toEqual(["a.csv", "b.csv"]);
  fireEvent.click(dialog().getByRole("button", { name: "Use this folder" }));
  expect(box("Album").value).toBe("/data/lab");
});

test("Up goes to the folder that holds the one shown, and at / it is off", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  fireEvent.change(box("Album"), { target: { value: "/home" } });
  browse("Album");
  await shows("/home");

  fireEvent.click(dialog().getByRole("button", { name: "Up" }));
  await shows("/");
  const up = dialog().getByRole("button", { name: "Up" }) as HTMLButtonElement;

  expect(up.disabled).toBe(true);
  expect(pathBox().value).toBe("/");
  expect(listedNames()).toEqual(["data/", "home/"]);
});

test("Up pressed at the folder below / is switched off, and the focus goes to the path box: Escape still closes", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  fireEvent.change(box("Album"), { target: { value: "/home" } });
  browse("Album");
  await shows("/home");
  const up = dialog().getByRole("button", { name: "Up" }) as HTMLButtonElement;

  up.focus();
  fireEvent.click(up);
  await shows("/");

  expect(up.disabled).toBe(true);
  expect(document.activeElement).toBe(pathBox());
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("Up that does not reach the top leaves the focus where it is", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");
  await shows("/home/ana/photos");
  const up = dialog().getByRole("button", { name: "Up" }) as HTMLButtonElement;

  up.focus();
  fireEvent.click(up);
  await shows(HOME);

  expect(up.disabled).toBe(false);
  expect(document.activeElement).toBe(up);
});

test("Refresh reads the folder shown again and shows what it holds now", async () => {
  const listed = machine();
  const { asked } = start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  listed.set("/home/ana/photos", () => [folder("2026"), folder("2027")]);
  fireEvent.click(dialog().getByRole("button", { name: "Refresh" }));

  expect(await dialog().findByRole("button", { name: "2027/" })).toBeDefined();
  expect(reads(asked)).toEqual(["?path=/home/ana/photos", "?path=/home/ana/photos"]);
});

test("after a typed path was refused, Refresh reads the folder shown, not the path refused", async () => {
  const listed = machine();
  const { asked } = start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");
  await shows("/home/ana/photos");
  fireEvent.change(pathBox(), { target: { value: "/nowhere" } });
  fireEvent.keyDown(pathBox(), { key: "Enter" });
  await dialog().findByText("/nowhere is not there");

  listed.set("/home/ana/photos", () => [folder("2026"), folder("2027")]);
  fireEvent.click(dialog().getByRole("button", { name: "Refresh" }));

  expect(await dialog().findByRole("button", { name: "2027/" })).toBeDefined();
  expect(dialog().queryByRole("alert")).toBeNull();
  expect(pathBox().value).toBe("/home/ana/photos");
  expect(reads(asked)).toEqual(["?path=/home/ana/photos", "?path=/nowhere", "?path=/home/ana/photos"]);
});

test("New folder opens a name box; Enter makes the folder there and opens it, and the parent lists it", async () => {
  const { asked, bodies } = start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  const button = dialog().getByRole("button", { name: "New folder" });
  fireEvent.click(button);
  const name = dialog().getByRole("textbox", { name: "New folder's name" });
  expect(document.activeElement).toBe(name);
  expect(button.getAttribute("aria-expanded")).toBe("true");
  fireEvent.change(name, { target: { value: "trips" } });
  fireEvent.keyDown(name, { key: "a" });
  expect(bodies).toEqual([]);
  await act(async () => {
    fireEvent.keyDown(name, { key: "Enter" });
  });

  await empty("/home/ana/photos/trips");
  expect(dialog().queryByRole("textbox", { name: "New folder's name" })).toBeNull();
  expect(document.activeElement).toBe(pathBox());
  expect(pathBox().value).toBe("/home/ana/photos/trips");
  expect(window.localStorage.getItem("browsed:holiday")).toBe("/home/ana/photos/trips");
  expect(bodies).toEqual([{ path: "/home/ana/photos", name: "trips" }]);
  fireEvent.click(dialog().getByRole("button", { name: "Up" }));
  expect(await dialog().findByRole("button", { name: "trips/" })).toBeDefined();
  expect(reads(asked)).toEqual(["?path=/home/ana/photos", "?path=/home/ana/photos"]);
});

test("Make makes the folder too; a name the server refuses says why and the box stays; New folder again closes the box", async () => {
  const { bodies } = start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");
  await shows("/home/ana/photos");
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  const name = dialog().getByRole("textbox", { name: "New folder's name" });

  fireEvent.change(name, { target: { value: "a/b" } });
  await act(async () => {
    fireEvent.click(dialog().getByRole("button", { name: "Make" }));
  });
  expect((await dialog().findByRole("alert")).textContent).toBe("name: takes one folder's name");
  expect(listedNames()).toEqual(["2026/", "cover.png", "pipe"]);
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  expect(dialog().queryByRole("textbox", { name: "New folder's name" })).toBeNull();
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  expect(dialog().queryByRole("alert")).toBeNull();
  fireEvent.change(dialog().getByRole("textbox", { name: "New folder's name" }), { target: { value: "may" } });
  await act(async () => {
    fireEvent.click(dialog().getByRole("button", { name: "Make" }));
  });

  await empty("/home/ana/photos/may");
  expect(bodies).toEqual([
    { path: "/home/ana/photos", name: "a/b" },
    { path: "/home/ana/photos", name: "may" },
  ]);
});

test("a new folder that gets no answer says so; one answered once the dialog closed changes nothing", async () => {
  const server = start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");
  await shows("/home/ana/photos");
  server.making(() => answer({ error: "the server is stopping" }, 503));
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  fireEvent.change(dialog().getByRole("textbox", { name: "New folder's name" }), { target: { value: "trips" } });
  await act(async () => {
    fireEvent.click(dialog().getByRole("button", { name: "Make" }));
  });

  expect((await dialog().findByRole("alert")).textContent).toBe(
    "The new folder got no answer: Refresh shows whether it was made.",
  );
  let late: (given: Response) => void = () => {};
  server.making(() => new Promise<Response>((resolve) => (late = resolve)));
  fireEvent.click(dialog().getByRole("button", { name: "Make" }));
  fireEvent.click(dialog().getByRole("button", { name: "Close" }));
  await act(async () => late(answer({ path: "/home/ana/photos/trips", parent: "/home/ana/photos", file: null, entries: [], total: 0, cut: false })));

  expect(screen.queryByRole("dialog")).toBeNull();
  expect(window.localStorage.getItem("browsed:holiday")).toBe("/home/ana/photos");
});

test("a new folder answered after the dialog went to another folder leaves it there and says the folder was made", async () => {
  const server = start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");
  await shows("/home/ana/photos");
  let late: (given: Response) => void = () => {};
  server.making(() => new Promise<Response>((resolve) => (late = resolve)));
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  fireEvent.change(dialog().getByRole("textbox", { name: "New folder's name" }), { target: { value: "trips" } });
  fireEvent.click(dialog().getByRole("button", { name: "Make" }));

  fireEvent.click(dialog().getByRole("button", { name: "2026/" }));
  await shows("/home/ana/photos/2026");
  await act(async () => late(answer({ path: "/home/ana/photos/trips", parent: "/home/ana/photos", file: null, entries: [], total: 0, cut: false })));

  expect(pathBox().value).toBe("/home/ana/photos/2026");
  expect(listedNames()).toEqual(["beach/", "notes.txt"]);
  expect(dialog().getByRole("status").textContent).toBe("The folder /home/ana/photos/trips was made.");
  expect(dialog().queryByRole("textbox", { name: "New folder's name" })).toBeNull();
  expect(document.activeElement).toBe(pathBox());
  expect(window.localStorage.getItem("browsed:holiday")).toBe("/home/ana/photos/2026");
  fireEvent.click(dialog().getByRole("button", { name: "Up" }));
  await shows("/home/ana/photos");
  expect(dialog().queryByRole("status")).toBeNull();
});

test("a new folder answered while the folder asked for since is on its way leaves that read to be shown", async () => {
  let slow: (given: Entry[]) => void = () => {};
  const listed = machine();
  listed.set("/home/ana/photos/2026", () => new Promise<Entry[]>((resolve) => (slow = resolve)));
  const server = start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");
  await shows("/home/ana/photos");
  let late: (given: Response) => void = () => {};
  server.making(() => new Promise<Response>((resolve) => (late = resolve)));
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  fireEvent.change(dialog().getByRole("textbox", { name: "New folder's name" }), { target: { value: "trips" } });
  fireEvent.click(dialog().getByRole("button", { name: "Make" }));
  fireEvent.click(dialog().getByRole("button", { name: "2026/" }));

  await act(async () => late(answer({ path: "/home/ana/photos/trips", parent: "/home/ana/photos", file: null, entries: [], total: 0, cut: false })));
  const meanwhile = dialog().getByRole("list", { name: "In /home/ana/photos" });
  await act(async () => slow([folder("beach")]));

  expect(meanwhile).toBeDefined();
  await shows("/home/ana/photos/2026");
  expect(listedNames()).toEqual(["beach/"]);
  expect(dialog().getByRole("status").textContent).toBe("The folder /home/ana/photos/trips was made.");
});

test("rapid double Make or Enter sends only one create request, and Make while navigation is in flight does not hijack the navigated folder", async () => {
  let slowNav: (given: Entry[]) => void = () => {};
  const listed = machine();
  listed.set("/home/ana/photos/2026", () => new Promise<Entry[]>((resolve) => (slowNav = resolve)));
  const server = start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  let makeCalls = 0;
  let releaseMake: (given: Response) => void = () => {};
  server.making(() => {
    makeCalls += 1;
    return new Promise<Response>((resolve) => {
      releaseMake = resolve;
    });
  });
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  const input = dialog().getByRole("textbox", { name: "New folder's name" });
  fireEvent.change(input, { target: { value: "trips" } });
  // Start navigating to 2026/ first so read() is in flight before Make is pressed.
  fireEvent.click(dialog().getByRole("button", { name: "2026/" }));
  const makeButton = dialog().getByRole("button", { name: "Make" }) as HTMLButtonElement;
  fireEvent.click(makeButton);
  fireEvent.click(makeButton);
  fireEvent.keyDown(input, { key: "Enter" });

  expect(makeCalls).toBe(1);
  expect(makeButton.disabled).toBe(true);

  await act(async () =>
    releaseMake(answer({ path: "/home/ana/photos/trips", parent: "/home/ana/photos", file: null, entries: [], total: 0, cut: false })),
  );
  expect(dialog().getByRole("status").textContent).toBe("The folder /home/ana/photos/trips was made.");

  await act(async () => slowNav([folder("beach")]));
  await shows("/home/ana/photos/2026");
  expect(listedNames()).toEqual(["beach/"]);
});

test("a stale create response after reopening or editing the New folder box neither closes it nor overwrites its error", async () => {
  const server = start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  let firstMake: (given: Response) => void = () => {};
  server.making(() => new Promise<Response>((resolve) => (firstMake = resolve)));
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  fireEvent.change(dialog().getByRole("textbox", { name: "New folder's name" }), { target: { value: "old" } });
  fireEvent.click(dialog().getByRole("button", { name: "Make" }));

  // User closes and reopens New folder and types a fresh name while the first request is in flight.
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  const freshInput = dialog().getByRole("textbox", { name: "New folder's name" }) as HTMLInputElement;
  fireEvent.change(freshInput, { target: { value: "fresh" } });

  await act(async () => firstMake(answer({ error: "already exists" }, 409)));

  expect(dialog().queryByRole("alert")).toBeNull();
  expect((dialog().getByRole("textbox", { name: "New folder's name" }) as HTMLInputElement).value).toBe("fresh");

  let secondMake: (given: Response) => void = () => {};
  server.making(() => new Promise<Response>((resolve) => (secondMake = resolve)));
  fireEvent.click(dialog().getByRole("button", { name: "Make" }));
  fireEvent.change(dialog().getByRole("textbox", { name: "New folder's name" }), { target: { value: "newer" } });

  await act(async () =>
    secondMake(answer({ path: "/home/ana/photos/fresh", parent: "/home/ana/photos", file: null, entries: [], total: 0, cut: false })),
  );

  expect((dialog().getByRole("textbox", { name: "New folder's name" }) as HTMLInputElement).value).toBe("newer");
});

test("a new folder the tab is not let in for makes nothing more", async () => {
  const server = start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");
  await shows("/home/ana/photos");
  server.making(() => answer({ error: "this address is no longer valid: the server printed a new one when it started" }, 401));
  fireEvent.click(dialog().getByRole("button", { name: "New folder" }));
  await act(async () => {
    fireEvent.click(dialog().getByRole("button", { name: "Make" }));
  });

  expect(await screen.findByText(/This tab is not let in/)).toBeDefined();
  expect(dialog().queryByRole("textbox", { name: "New folder's name" })).toBeNull();
});

// Drawing 1,200 entries takes seconds on a loaded machine, so this test is given
// longer than the others.
test("a folder cut by the server says how many it lists, and its entries show 500 at a time", { timeout: 20_000 }, async () => {
  const many = Array.from({ length: 1200 }, (_, at) => file(`f${String(at).padStart(4, "0")}`));
  const listed = machine();
  listed.set("/data", () => answer({ path: "/data", parent: "/", file: null, entries: many, total: 61_200, cut: true }));
  start("#/run/holiday/imgtool/paths", listed);
  await form();
  fireEvent.change(box("Picture"), { target: { value: "/data" } });
  browse("Picture");

  expect(await dialog().findByText("The first 1,200 of 61,200 are listed.")).toBeDefined();
  expect(listedNames()).toHaveLength(500);
  fireEvent.click(dialog().getByRole("button", { name: "Show 500 more" }));
  expect(listedNames()).toHaveLength(1000);
  fireEvent.click(dialog().getByRole("button", { name: "Show 500 more" }));

  expect(listedNames()).toHaveLength(1200);
  expect(dialog().queryByRole("button", { name: "Show 500 more" })).toBeNull();
});

test("a folder that gets no answer says so, shows the band, and is asked again", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let silent = true;
  const listed = machine();
  listed.set("/home/ana/photos/2026", () => (silent ? answer({ error: "the server is stopping" }, 503) : [folder("late")]));
  const { asked } = start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  fireEvent.click(dialog().getByRole("button", { name: "2026/" }));
  expect(await dialog().findByText("The folder got no answer.")).toBeDefined();
  expect(screen.getByText(/The server does not answer/)).toBeDefined();
  silent = false;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(AGAIN);
  });

  expect(await dialog().findByRole("button", { name: "late/" })).toBeDefined();
  expect(reads(asked)).toEqual(["?path=/home/ana/photos", "?path=/home/ana/photos/2026", "?path=/home/ana/photos/2026"]);
});

test("a listing answered after the dialog moved on changes nothing: it shows where it went", async () => {
  let late: (given: Entry[]) => void = () => {};
  const listed = machine();
  listed.set("/home/ana/photos/2026", () => new Promise<Entry[]>((resolve) => (late = resolve)));
  start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  fireEvent.click(dialog().getByRole("button", { name: "2026/" }));
  fireEvent.click(dialog().getByRole("button", { name: "Up" }));
  await shows(HOME);
  await act(async () => late([folder("slow")]));

  expect(pathBox().value).toBe(HOME);
  expect(listedNames()).toEqual(["photos/", "work/", "notes.txt"]);
});

test("a listing that replaces the rows while one of them holds the focus gives the focus to the path box: Escape still closes", async () => {
  let late: (given: Entry[]) => void = () => {};
  const listed = machine();
  listed.set("/data", () => new Promise<Entry[]>((resolve) => (late = resolve)));
  start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  fireEvent.change(pathBox(), { target: { value: "/data" } });
  fireEvent.keyDown(pathBox(), { key: "Enter" });
  (dialog().getByRole("button", { name: "2026/" }) as HTMLButtonElement).focus();
  await act(async () => late([folder("lab")]));
  await shows("/data");

  expect(document.activeElement).toBe(pathBox());
  fireEvent.keyDown(document.activeElement!, { key: "Escape" });
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("a listing answered after the dialog closed changes nothing: no band shows, and it is asked no more", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let late: (given: Response) => void = () => {};
  const listed = machine();
  listed.set("/home/ana/photos", () => new Promise<Response>((resolve) => (late = resolve)));
  const { asked } = start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");

  expect(dialog().getByText("Reading the folder from the server…")).toBeDefined();
  fireEvent.click(dialog().getByRole("button", { name: "Close" }));
  await act(async () => late(answer({ error: "the server is stopping" }, 503)));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(3 * AGAIN);
  });

  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(reads(asked)).toEqual(["?path=/home/ana/photos"]);
});

test("once the tab is found not let in, a folder opened asks nothing", async () => {
  const listed = machine();
  listed.set("/home/ana/photos/2026", () =>
    answer({ error: "this address is no longer valid: the server printed a new one when it started" }, 401),
  );
  const { asked } = start("#/run/holiday/imgtool/paths", listed);
  await form();
  browse("Album");
  fireEvent.click(await dialog().findByRole("button", { name: "2026/" }));
  await screen.findByText(/This tab is not let in/);

  fireEvent.click(dialog().getByRole("button", { name: "Refresh" }));
  await act(async () => {});

  expect(reads(asked)).toEqual(["?path=/home/ana/photos", "?path=/home/ana/photos/2026"]);
});

test("storage that throws keeps no place, and the dialog works", async () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("refused");
  });
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("refused");
  });
  start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");
  await shows("/home/ana/photos");

  fireEvent.click(dialog().getByRole("button", { name: "2026/" }));
  await shows("/home/ana/photos/2026");
  fireEvent.click(dialog().getByRole("button", { name: "Use this folder" }));

  expect(box("Album").value).toBe("/home/ana/photos/2026");
});

test("storage the browser refuses keeps no place, and the dialog works", async () => {
  vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
    throw new Error("refused");
  });
  start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");

  await shows("/home/ana/photos");
  fireEvent.click(dialog().getByRole("button", { name: "Use this folder" }));
  expect(box("Album").value).toBe("/home/ana/photos");
});

// The elements of the page that are inert, by their tag or label.
function inert(): string[] {
  return [...document.querySelectorAll("[inert]")].map((each) => each.getAttribute("aria-label") ?? each.tagName.toLowerCase());
}

test("while it stands the rest of the page is inert and the focus is in its path box; Escape closes it and the focus goes back to Browse", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  const button = opener("Album");
  fireEvent.click(button);

  expect(document.activeElement).toBe(pathBox());
  expect(button.closest("[inert]")).not.toBeNull();
  expect(document.querySelector("aside")!.closest("[inert]")).not.toBeNull();
  expect(screen.getByRole("dialog").closest("[inert]")).toBeNull();
  await shows("/home/ana/photos");
  fireEvent.keyDown(dialog().getByRole("button", { name: "2026/" }), { key: "Tab" });
  expect(screen.getByRole("dialog")).toBeDefined();
  fireEvent.keyDown(dialog().getByRole("button", { name: "2026/" }), { key: "Escape" });

  expect(screen.queryByRole("dialog")).toBeNull();
  expect(inert()).toEqual([]);
  expect(document.activeElement).toBe(button);
});

test("a press outside the dialog closes it; a press inside does not", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  const button = opener("Album");
  fireEvent.click(button);
  await shows("/home/ana/photos");

  fireEvent.mouseDown(pathBox());
  expect(screen.getByRole("dialog")).toBeDefined();
  fireEvent.mouseDown(screen.getByRole("dialog"));
  expect(screen.getByRole("dialog")).toBeDefined();
  fireEvent.mouseDown(screen.getByRole("dialog").parentElement!);

  expect(screen.queryByRole("dialog")).toBeNull();
  expect(inert()).toEqual([]);
  expect(document.activeElement).toBe(button);
});

test("under 640 px it fills the window", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  browse("Album");

  expect(screen.getByRole("dialog").className).toContain("max-sm:h-full");
  expect(screen.getByRole("dialog").parentElement!.className).toContain("max-sm:p-0");
});

// -- several paths ------------------------------------------------------------

test("from a list's row the dialog ticks several: the first fills the row, the others become rows after it, no row is dropped", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  const more = within(setting("More"));
  fireEvent.click(more.getByRole("button", { name: "Add a line" }));
  fireEvent.click(more.getByRole("button", { name: "Add a line" }));
  fireEvent.change(more.getByRole("textbox", { name: "More, line 1" }), { target: { value: "/one" } });
  fireEvent.change(more.getByRole("textbox", { name: "More, line 2" }), { target: { value: "/two" } });

  fireEvent.click(more.getByRole("button", { name: "Browse More, line 1" }));
  await shows("/home/ana/photos");
  const use = dialog().getByRole("button", { name: "Use ticked (0)" }) as HTMLButtonElement;
  expect(use.disabled).toBe(true);
  expect(dialog().getAllByRole("checkbox").map((each) => each.getAttribute("aria-label"))).toEqual(["Tick 2026", "Tick cover.png"]);
  expect(dialog().queryByRole("button", { name: "cover.png" })).toBeNull();
  fireEvent.click(dialog().getByRole("checkbox", { name: "Tick cover.png" }));
  fireEvent.click(dialog().getByRole("button", { name: "2026/" }));
  await shows("/home/ana/photos/2026");
  fireEvent.click(dialog().getByRole("checkbox", { name: "Tick notes.txt" }));
  fireEvent.click(dialog().getByRole("checkbox", { name: "Tick beach" }));
  fireEvent.click(dialog().getByRole("checkbox", { name: "Tick beach" }));
  fireEvent.click(dialog().getByRole("button", { name: "Up" }));
  await shows("/home/ana/photos");
  expect((dialog().getByRole("checkbox", { name: "Tick cover.png" }) as HTMLInputElement).checked).toBe(true);
  fireEvent.click(dialog().getByRole("button", { name: "Use ticked (2)" }));

  const lines = more.getAllByRole("textbox").map((each) => (each as HTMLInputElement).value);
  expect(lines).toEqual(["/home/ana/photos/cover.png", "/home/ana/photos/2026/notes.txt", "/two"]);
  expect(document.activeElement).toBe(more.getByRole("textbox", { name: "More, line 1" }));
  expect(screen.queryByRole("dialog")).toBeNull();
});

test("from a row, Use this folder still chooses the folder shown alone", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  const more = within(setting("More"));
  fireEvent.click(more.getByRole("button", { name: "Add a line" }));
  fireEvent.click(more.getByRole("button", { name: "Browse More, line 1" }));
  await shows("/home/ana/photos");

  fireEvent.click(dialog().getByRole("button", { name: "Use this folder" }));

  expect(more.getAllByRole("textbox").map((each) => (each as HTMLInputElement).value)).toEqual(["/home/ana/photos"]);
});

test("a list with no row has Browse beside Add a line, which adds a row for each path ticked; Close adds none", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  const more = within(setting("More"));
  expect(more.getByText("No lines.")).toBeDefined();
  const button = more.getByRole("button", { name: "Browse More" });
  expect(button.getAttribute("aria-haspopup")).toBe("dialog");

  fireEvent.click(button);
  expect(button.getAttribute("aria-expanded")).toBe("true");
  expect(document.getElementById(button.getAttribute("aria-controls")!)).toBe(screen.getByRole("dialog", { name: "Choose folders or files" }));
  await shows("/home/ana/photos");
  fireEvent.click(dialog().getByRole("button", { name: "Close" }));
  expect(more.getByText("No lines.")).toBeDefined();
  expect(document.activeElement).toBe(button);

  fireEvent.click(button);
  await shows("/home/ana/photos");
  fireEvent.click(dialog().getByRole("checkbox", { name: "Tick 2026" }));
  fireEvent.click(dialog().getByRole("checkbox", { name: "Tick cover.png" }));
  fireEvent.click(dialog().getByRole("button", { name: "Use ticked (2)" }));

  expect(more.getAllByRole("textbox").map((each) => (each as HTMLInputElement).value)).toEqual([
    "/home/ana/photos/2026",
    "/home/ana/photos/cover.png",
  ]);
  expect(document.activeElement).toBe(more.getByRole("textbox", { name: "More, line 1" }));
  expect(more.queryByRole("button", { name: "Browse More" })).toBeNull();
});

test("a mapping's box and a framed box's choose one path", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();
  const named = within(setting("Named"));
  expect(named.queryByRole("button", { name: "Browse Named" })).toBeNull();
  fireEvent.click(named.getByRole("button", { name: "Add a line" }));

  fireEvent.click(named.getByRole("button", { name: "Browse Named, line 1" }));
  await shows("/home/ana/photos");
  expect(screen.getByRole("dialog", { name: "Choose a folder or a file" })).toBeDefined();
  expect(dialog().queryByRole("checkbox")).toBeNull();
  fireEvent.click(dialog().getByRole("button", { name: "cover.png" }));
  expect((named.getByRole("textbox", { name: "Named, line 1" }) as HTMLInputElement).value).toBe("/home/ana/photos/cover.png");

  browse("Source");
  await shows("/home/ana/photos");
  expect(dialog().queryByRole("checkbox")).toBeNull();
});

// -- where the job runs --------------------------------------------------------

test("at a container location a box holding an absolute path outside the project's folders says so", async () => {
  start("#/run/boxed/imgtool/paths");
  await form();
  const line = "A container location sees only the job's folder and the project's folders.";

  fireEvent.change(box("Any"), { target: { value: "/elsewhere/x" } });
  expect(within(setting("Any")).getByText(line)).toBeDefined();
  fireEvent.change(box("Any"), { target: { value: "/home/ana/photos/2026" } });
  expect(within(setting("Any")).queryByText(line)).toBeNull();
  fireEvent.change(box("Any"), { target: { value: "relative/x" } });
  expect(within(setting("Any")).queryByText(line)).toBeNull();
  fireEvent.change(box("Label"), { target: { value: "/elsewhere" } });
  expect(screen.queryByText(line)).toBeNull();
});

test("at a location of this machine no box says so", async () => {
  start("#/run/holiday/imgtool/paths");
  await form();

  fireEvent.change(box("Any"), { target: { value: "/elsewhere/x" } });

  expect(screen.queryByText(/A container location sees only/)).toBeNull();
});

// -- the project's folders -------------------------------------------------------

async function line(number = 1) {
  return (await screen.findByRole("textbox", { name: `Folders, line ${number}` })) as HTMLInputElement;
}

function folderOpener(number = 1) {
  return screen.getByRole("button", { name: `Browse Folders, line ${number}` });
}

test("each line of a project's folders has Browse, which chooses one folder anywhere, opening at the line's folder", async () => {
  const { asked, bodies } = start("#/project/holiday");
  const first = await line();

  fireEvent.click(folderOpener());
  expect(screen.getByRole("dialog", { name: "Choose a folder" })).toBeDefined();
  await shows("/home/ana/photos");
  expect(dialog().queryByRole("checkbox")).toBeNull();
  expect(dialog().queryByRole("button", { name: "cover.png" })).toBeNull();
  fireEvent.click(dialog().getByRole("button", { name: "Up" }));
  await shows(HOME);
  fireEvent.click(dialog().getByRole("button", { name: "work/" }));
  await empty("/home/ana/work");
  fireEvent.click(dialog().getByRole("button", { name: "Use this folder" }));

  expect(first.value).toBe("/home/ana/work");
  expect(document.activeElement).toBe(first);
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
  });
  await screen.findByText("Saved.");
  expect(bodies.map((body) => body["roots"])).toEqual([["/home/ana/work", "/data"]]);
  expect(reads(asked)).toEqual(["?path=/home/ana/photos", "?path=/home/ana", "?path=/home/ana/work"]);
});

test("an empty line of a project's folders opens where the person last was in the project, else at the draft's first folder, else home", async () => {
  const { asked } = start("#/project/holiday");
  await line(2);
  fireEvent.click(screen.getByRole("button", { name: "Add a line" }));
  await line(3);

  fireEvent.click(folderOpener(3));
  await shows("/home/ana/photos");
  fireEvent.click(dialog().getByRole("button", { name: "Close" }));
  window.localStorage.setItem("browsed:holiday", "/data/lab");
  fireEvent.click(folderOpener(3));
  await shows("/data/lab");
  fireEvent.click(dialog().getByRole("button", { name: "Close" }));
  window.localStorage.clear();
  fireEvent.change(await line(1), { target: { value: "" } });
  fireEvent.click(folderOpener(3));
  await shows("/data");
  fireEvent.click(dialog().getByRole("button", { name: "Close" }));
  fireEvent.click(screen.getByRole("button", { name: "Remove Folders, line 2" }));
  window.localStorage.clear();
  fireEvent.click(folderOpener(2));
  await shows(HOME);

  expect(reads(asked)).toEqual(["?path=/home/ana/photos", "?path=/data/lab", "?path=/data", ""]);
  expect(screen.queryByText(/A container location sees only/)).toBeNull();
});

test("the project's folders say nothing of the form's path picker", async () => {
  start("#/project/holiday");
  await line();

  expect(screen.queryByText(/path picker/)).toBeNull();
});
