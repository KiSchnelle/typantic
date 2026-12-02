import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described, RESIZE } from "../test/described.ts";
import { answer, FakeObserver, FakeSource, hide, KINDS, measured, PAGE, projects, row, serve, streams, tool, widths } from "../test/server.ts";
import { LONG, WAIT } from "./api.ts";
import App from "./App.tsx";
import type { JsonValue, Problem, Project, ProjectList, Tooled } from "./types.ts";

// A project as the server writes it: every setting of each location, its
// defaults included.
const HOLIDAY: Project = {
  format: 1,
  roots: ["/home/ana/photos"],
  locations: {
    gpu: { kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] },
    here: { kind: "local", setup: [] },
  },
  defaults: { "imgtool resize": { width: 1024 } },
  ai_destructive: false,
};

const UPLOAD = row(["upload"], {
  help: "Upload the images.",
  description: described({ folder: { type: "string" }, token: { type: "string", writeOnly: true } }, { token: { secret: true } }),
});

const TOOLS: Tooled[] = [tool({ commands: [row(["resize"], { description: RESIZE }), UPLOAD] })];

// A folder as the server writes it, normalised as os.path.normpath does: no
// `.`, no step back, no slash doubled or at its end.
function normalised(root: string): string {
  const parts: string[] = [];
  for (const part of root.split("/")) {
    if (part === "..") {
      parts.pop();
    } else if (part !== "" && part !== ".") {
      parts.push(part);
    }
  }
  return `/${parts.join("/")}`;
}

// What the server refuses of a project's usual values, as its save does: a
// value under the first key of a setting the tools mark as secret.
function secrets(defaults: Project["defaults"]): Problem[] {
  return Object.entries(defaults).flatMap(([command, values]) => {
    const settings = TOOLS.flatMap((each) => each.commands.filter((one) => [each.name, ...one.words].join(" ") === command)).flatMap(
      (one) => Object.values(one.description?.settings ?? {}),
    );
    return Object.keys(values)
      .filter((key) => settings.some((setting) => setting.secret && setting.keys[0] === key))
      .map((key) => ({ path: ["defaults", command, key], kind: "secret", message: "a secret has no default here" }));
  });
}

// A project as the server writes what was sent: each location with every
// setting of its kind, those not given at their defaults, as pydantic dumps
// the model; each folder normalised.
function dumped(body: { [key: string]: JsonValue }): Project {
  const locations = Object.fromEntries(
    Object.entries(body["locations"] as { [name: string]: { [key: string]: JsonValue } }).map(([name, given]) => {
      const schema = KINDS[String(given["kind"])]!;
      const properties = schema["properties"] as { [key: string]: { [key: string]: JsonValue } };
      const settings = Object.fromEntries(
        Object.entries(properties).map(([key, node]) => [
          key,
          Object.hasOwn(given, key) ? given[key]! : Object.hasOwn(node, "default") ? node["default"]! : [],
        ]),
      );
      return [name, settings];
    }),
  );
  return {
    format: 1,
    roots: (body["roots"] as string[]).map((each) => (each.startsWith("/") ? normalised(each) : each)),
    locations: locations as Project["locations"],
    defaults: (body["defaults"] ?? {}) as Project["defaults"],
    ai_destructive: body["ai_destructive"] === true,
  };
}

type Answering = (url: URL, init?: RequestInit) => Response | Promise<Response> | undefined;

// The project's switch for AI programs, as the editor labels it.
const SWITCH = "AI programs may run commands marked destructive and replace what exists when they launch or run a job again in this project";

// What the faked server holds, read at each request, so a test can change
// it; `change` answers a save's or a delete's request and `listing` a read of
// the projects where a test says so. Else a save is written as the server
// writes it, and one that holds a usual value at a secret is refused as the
// server refuses it.
type Server = {
  list: ProjectList;
  change?: Answering;
  listing?: Answering;
};

function start(hash: string, server: Server = { list: projects({ projects: { ...projects().projects, holiday: HOLIDAY } }) }) {
  window.history.replaceState(null, "", hash);
  const bodies: { [key: string]: JsonValue }[] = [];
  const asked = serve((url, init) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: TOOLS });
    }
    if (url.pathname === "/api/projects") {
      return server.listing?.(url, init) ?? answer(server.list);
    }
    if (url.pathname === "/api/ai") {
      return answer({ programs: [] });
    }
    if (url.pathname.startsWith("/api/projects/") && init?.method === "PUT") {
      expect(new Headers(init.headers).get("content-type")).toBe("application/json");
      const body = JSON.parse(String(init.body)) as { [key: string]: JsonValue };
      bodies.push(body);
      const named = decodeURIComponent(url.pathname.slice("/api/projects/".length));
      const told = server.change?.(url, init);
      if (told !== undefined) {
        return told;
      }
      const refusals = secrets((body["defaults"] ?? {}) as Project["defaults"]);
      if (refusals.length > 0) {
        return answer({ error: "the project is refused", problems: refusals }, 422);
      }
      const project = dumped(body);
      const refused = Object.fromEntries(Object.entries(server.list.refused).filter(([each]) => each !== named));
      server.list = { ...server.list, projects: { ...server.list.projects, [named]: project }, refused };
      return answer({ name: named, project });
    }
    if (url.pathname.startsWith("/api/projects/") && init?.method === "DELETE") {
      return server.change?.(url, init);
    }
    return undefined;
  });
  const view = render(<App page={PAGE} />);
  const stream = FakeSource.made.at(-1);
  if (stream !== undefined) {
    act(() => stream.emit("open"));
  }
  return { asked, bodies, view, server };
}

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

function button(name: string | RegExp): HTMLButtonElement {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
}

async function save() {
  await act(async () => {
    fireEvent.click(button(/^Save$|^Saving…$/));
  });
}

function puts(asked: URL[]): string[] {
  return asked.filter((url) => url.pathname.startsWith("/api/projects/")).map((url) => url.pathname);
}

async function opened(tab = "Folders") {
  return within(await screen.findByRole("navigation", { name: "Project" })).getByRole("link", { name: tab });
}

function location(name: string) {
  return within(screen.getAllByRole("region", { name: `Location ${name}` })[0]!);
}

// What describes a box: the text of each element its aria-describedby names.
function describing(box: HTMLElement): string {
  return (box.getAttribute("aria-describedby") ?? "")
    .split(" ")
    .map((id) => document.getElementById(id)!.textContent)
    .join(" ");
}

// The projects' list answered by the server once the editor has read it,
// that is from the save's own read on: the first is the server's list.
function later(listed: () => Response): Answering {
  let count = 0;
  return () => {
    count += 1;
    return count > 1 ? listed() : undefined;
  };
}

// A request the server never answers, given up when the page gives it up.
function unanswered(_url: URL, init?: RequestInit): Promise<Response> {
  return new Promise<Response>((_resolve, reject) => {
    init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted")));
  });
}

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  streams();
  hide(false);
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  document.documentElement.style.removeProperty("--bar");
});

test("a project's row opens its editor: the crumbs, its title, its folders and locations, and its three tabs", async () => {
  start("#/projects");
  const link = await screen.findByRole("link", { name: "holiday" });

  expect(link.getAttribute("href")).toBe("#/project/holiday");
  go("#/project/holiday");
  const folders = await opened();

  const crumbs = screen.getByRole("navigation", { name: "Breadcrumb" });
  expect([...crumbs.children].map((each) => each.textContent)).toEqual(["Projects", "", "holiday"]);
  expect(within(crumbs).getByRole("link", { name: "Projects" }).getAttribute("href")).toBe("#/projects");
  const title = screen.getByRole("heading", { level: 1, name: "Project holiday" });
  expect(title.nextElementSibling!.textContent).toBe("roots /home/ana/photos · runs at gpu, here");
  const tabs = within(screen.getByRole("navigation", { name: "Project" })).getAllByRole("link");
  expect(tabs.map((each) => [each.textContent, each.getAttribute("href")])).toEqual([
    ["Folders", "#/project/holiday"],
    ["Where it runs", "#/project/holiday/where"],
    ["Usual values", "#/project/holiday/values"],
  ]);
  expect(folders.getAttribute("aria-current")).toBe("page");
  const places = within(screen.getByRole("navigation", { name: "Places" }));
  expect(places.getByRole("link", { name: "Projects" }).getAttribute("aria-current")).toBe("page");
});

test("Folders lists the project's folders, each a line", async () => {
  start("#/project/holiday");
  await opened();

  const lines = within(screen.getByRole("group", { name: "Folders" }));
  expect((lines.getByRole("textbox", { name: "Folders, line 1" }) as HTMLInputElement).value).toBe("/home/ana/photos");
  expect(button("Save").disabled).toBe(true);
  expect(screen.queryByRole("button", { name: "Discard changes" })).toBeNull();
});

test("an edit makes a draft: Save sends the whole project, its format as read, and the editor says Saved.", async () => {
  const { asked, bodies } = start("#/project/holiday");
  await opened();
  fireEvent.click(button("Add a line"));
  type(screen.getByRole("textbox", { name: "Folders, line 2" }), "/data/lab");

  expect(button("Discard changes")).toBeTruthy();
  await save();

  expect(bodies).toEqual([
    {
      format: 1,
      roots: ["/home/ana/photos", "/data/lab"],
      locations: { gpu: { kind: "slurm", partition: "gpu", cpus: 8 }, here: { kind: "local" } },
      defaults: { "imgtool resize": { width: 1024 } },
      ai_destructive: false,
    },
  ]);
  const order = asked.map((url) => url.pathname).filter((path) => path.startsWith("/api/projects"));
  expect(order.slice(-2)).toEqual(["/api/projects", "/api/projects/holiday"]);
  expect(screen.getByRole("status", { name: "" }).textContent).toContain("Saved.");
  expect(screen.getByText("Saved.")).toBeTruthy();
  expect(button("Save").disabled).toBe(true);
  expect(screen.queryByRole("button", { name: "Discard changes" })).toBeNull();
  expect(screen.getByRole("heading", { level: 1 }).nextElementSibling!.textContent).toBe(
    "roots /home/ana/photos, /data/lab · runs at gpu, here",
  );
});

test("Save reads Saving… and is off while its answer is on its way", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", { list, change: () => new Promise<Response>((resolve) => (release = resolve)) });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await save();
  const during = [button("Saving…").disabled, button("Discard changes").disabled];
  await act(async () => release(answer({ name: "holiday", project: { ...HOLIDAY, roots: ["/data/lab"] } })));

  expect(during).toEqual([true, true]);
  expect(screen.getByText("Saved.")).toBeTruthy();
});

test("a save that is taken gives the focus to Saved., where the press left it on the page or on Save; one that went elsewhere keeps it there", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const server: Server = { list, change: () => new Promise<Response>((resolve) => (release = resolve)) };
  start("#/project/holiday", server);
  await opened();
  const box = screen.getByRole("textbox", { name: "Folders, line 1" });
  type(box, "/data/lab");
  button("Save").focus();

  await save();
  const saved = { ...HOLIDAY, roots: ["/data/lab"] };
  await act(async () => release(answer({ name: "holiday", project: saved })));
  const focused = document.activeElement;
  const said = screen.getByText("Saved.").closest("[role=status]");
  server.list = { ...list, projects: { ...list.projects, holiday: saved } };
  type(box, "/data/later");
  await save();
  box.focus();
  await act(async () => release(answer({ name: "holiday", project: { ...saved, roots: ["/data/later"] } })));

  expect(focused).toBe(said);
  expect((focused as HTMLElement).tabIndex).toBe(-1);
  expect(document.activeElement).toBe(box);
});

test("a save refused for its problems gives the focus to the line that counts them, whose first link the next Tab reaches", async () => {
  const problems = [{ path: ["roots", 0], kind: "relative_root", message: "a root is an absolute path" }];
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const server: Server = { list, change: () => answer({ error: "the project is refused", problems }, 422) };
  start("#/project/holiday", server);
  await opened();
  const box = screen.getByRole("textbox", { name: "Folders, line 1" });
  type(box, "photos");
  button("Save").focus();

  await save();
  const focused = document.activeElement as HTMLElement;
  const said = focused.textContent;
  const links = [...focused.querySelectorAll("a")];
  type(box, "pictures");
  await save();
  box.focus();
  await save();

  expect(said).toBe("The project is refused: 1 problem, at roots.0.");
  expect(focused.tabIndex).toBe(-1);
  expect(links.map((each) => each.textContent)).toEqual(["roots.0"]);
  expect(focused.querySelector("a")).toBe(links[0]);
  expect(document.activeElement).toBe(box);
});

// The element the next Tab reaches from one: the first after it in the
// document's order, or inside it, that Tab stops at.
function nextTab(from: Element): HTMLElement | undefined {
  return [...document.querySelectorAll<HTMLElement>("a[href], button, input, select, textarea, [tabindex]")].find(
    (each) =>
      each.tabIndex >= 0 &&
      !(each instanceof HTMLButtonElement && each.disabled) &&
      (from.compareDocumentPosition(each) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0,
  );
}

// Two saves of a draft, each answered as `server` answers: the first pressed
// on Save, the second while the focus is in the box. What had the focus once
// the first was answered (its words, its tabIndex, and what the next Tab
// reaches), and whether the box kept it through the second.
async function answeredFocus(server: Server) {
  start("#/project/holiday", server);
  await opened();
  const box = screen.getByRole("textbox", { name: "Folders, line 1" });
  type(box, "/data/lab");
  button("Save").focus();
  await save();
  const focused = document.activeElement as HTMLElement;
  const first = { said: focused.textContent, tabIndex: focused.tabIndex, next: nextTab(focused)?.textContent };
  type(box, "/data/later");
  box.focus();
  await save();
  return { ...first, kept: document.activeElement === box };
}

test("a save refused without problems gives the focus to its sentence above Save, from which the next Tab reaches Save", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const change = () => answer({ error: "project holiday cannot be written: Permission denied" }, 500);

  expect(await answeredFocus({ list, change })).toEqual({
    said: "project holiday cannot be written: Permission denied",
    tabIndex: -1,
    next: "Save",
    kept: true,
  });
});

test("a save that got no answer gives the focus to its sentence above Save, from which the next Tab reaches Save", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const change = () => answer({ error: "the server is stopping" }, 503);

  expect(await answeredFocus({ list, change })).toEqual({
    said: "The save got no answer.",
    tabIndex: -1,
    next: "Save",
    kept: true,
  });
});

test("a project changed elsewhere gives the focus to its sentence, from which the next Tab reaches Read it again inside it", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const elsewhere = { ...HOLIDAY, roots: ["/srv/photos"] };
  const listing = later(() => answer({ ...list, projects: { ...list.projects, holiday: elsewhere } }));

  expect(await answeredFocus({ list, listing })).toEqual({
    said: "holiday was changed elsewhere:Read it again",
    tabIndex: -1,
    next: "Read it again",
    kept: true,
  });
});

test("the switch for AI programs stands under the tabs and above Save on every tab, off unless the project switched it on", async () => {
  const allowed: Project = { ...HOLIDAY, ai_destructive: true };
  start("#/project/holiday", { list: projects({ projects: { ...projects().projects, holiday: HOLIDAY, allowed } }) });
  const seen: [boolean, boolean][] = [];
  for (const [hash, tab] of [
    ["#/project/holiday", "Folders"],
    ["#/project/holiday/where", "Where it runs"],
    ["#/project/holiday/values", "Usual values"],
  ] as const) {
    go(hash);
    await opened(tab);
    const box = screen.getByRole("checkbox", { name: SWITCH }) as HTMLInputElement;
    const tabs = screen.getByRole("navigation", { name: "Project" });
    const after = (first: Node, second: Node) => (first.compareDocumentPosition(second) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
    seen.push([box.checked, after(tabs, box) && after(box, button("Save"))]);
  }
  go("#/project/allowed");
  await opened();
  const on = (screen.getByRole("checkbox", { name: SWITCH }) as HTMLInputElement).checked;
  go("#/project/fresh");
  await opened();
  const fresh = (screen.getByRole("checkbox", { name: SWITCH }) as HTMLInputElement).checked;

  expect(seen).toEqual([
    [false, true],
    [false, true],
    [false, true],
  ]);
  expect([on, fresh]).toEqual([true, false]);
});

test("the switch is part of the draft: switching it marks the draft, Discard changes gives it back, and Save writes it", async () => {
  const { bodies } = start("#/project/holiday/values");
  await opened("Usual values");
  const box = () => screen.getByRole("checkbox", { name: SWITCH }) as HTMLInputElement;

  fireEvent.click(box());
  const switched = [box().checked, button("Save").disabled, screen.queryByRole("button", { name: "Discard changes" }) !== null];
  fireEvent.click(button("Discard changes"));
  const discarded = [box().checked, button("Save").disabled];
  fireEvent.click(box());
  await save();

  expect(switched).toEqual([true, false, true]);
  expect(discarded).toEqual([false, true]);
  expect(bodies.map((body) => body["ai_destructive"])).toEqual([true]);
  expect([box().checked, button("Save").disabled]).toEqual([true, true]);
  expect(screen.getByText("Saved.")).toBeTruthy();
});

test("a location's Remove is named with its location for a screen reader, and reads Remove", async () => {
  start("#/project/holiday/where");
  await opened("Where it runs");
  fireEvent.click(button("Add a location"));

  const removes = screen.getAllByRole("button", { name: /^Remove (gpu|here|Location 3)$/ });

  expect(removes.map((each) => [each.getAttribute("aria-label"), each.textContent])).toEqual([
    ["Remove gpu", "Remove"],
    ["Remove here", "Remove"],
    ["Remove Location 3", "Remove"],
  ]);
});

test("Discard changes gives the project back, and the tab keeps a draft until then, after a reload too", async () => {
  const { view } = start("#/project/holiday");
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");
  view.unmount();
  cleanup();
  start("#/project/holiday");
  await opened();

  const kept = (screen.getByRole("textbox", { name: "Folders, line 1" }) as HTMLInputElement).value;
  fireEvent.click(button("Discard changes"));

  expect(kept).toBe("/data/lab");
  expect((screen.getByRole("textbox", { name: "Folders, line 1" }) as HTMLInputElement).value).toBe("/home/ana/photos");
  expect(window.sessionStorage.getItem("projects")).toBe("{}");
});

test("an edit undone is no draft: Save is off again and nothing is kept", async () => {
  start("#/project/holiday");
  await opened();
  const box = screen.getByRole("textbox", { name: "Folders, line 1" });

  type(box, "/data/lab");
  type(box, "/home/ana/photos");

  expect(button("Save").disabled).toBe(true);
  expect(window.sessionStorage.getItem("projects")).toBe("{}");
});

test("where the project changed since the editor read it, Save sends nothing and Read it again replaces the draft", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const elsewhere = { ...HOLIDAY, roots: ["/srv/photos"] };
  const { asked } = start("#/project/holiday", {
    list,
    listing: later(() => answer({ ...list, projects: { ...list.projects, holiday: elsewhere } })),
  });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await save();
  const first = screen.getByText(/was changed elsewhere/).textContent;
  await save();
  const said = screen.getByText(/was changed elsewhere/);
  const box = () => (screen.getByRole("textbox", { name: "Folders, line 1" }) as HTMLInputElement).value;
  const before = box();
  fireEvent.click(within(said).getByRole("button", { name: "Read it again" }));

  expect([first, said.textContent]).toEqual(["holiday was changed elsewhere:Read it again", "holiday was changed elsewhere:Read it again"]);
  expect(puts(asked)).toEqual([]);
  expect([before, box()]).toEqual(["/data/lab", "/srv/photos"]);
  expect(screen.queryByText(/was changed elsewhere/)).toBeNull();
});

test("a new project another tab saved first under its name is changed elsewhere, and nothing is sent", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const { asked } = start("#/project/holiday2", {
    list,
    listing: later(() => answer({ ...list, projects: { ...list.projects, holiday2: HOLIDAY } })),
  });
  await opened();

  await save();

  expect(screen.getByText(/was changed elsewhere/).textContent).toBe("holiday2 was changed elsewhere:Read it again");
  expect(puts(asked)).toEqual([]);
});

test("after a save the editor shows the project as the server wrote it, each folder normalised, and Save is off", async () => {
  const { bodies } = start("#/project/holiday");
  await opened();
  const box = screen.getByRole("textbox", { name: "Folders, line 1" }) as HTMLInputElement;
  type(box, "/data//lab/");

  await save();

  expect(bodies[0]!["roots"]).toEqual(["/data//lab/"]);
  expect(box.value).toBe("/data/lab");
  expect(button("Save").disabled).toBe(true);
  expect(screen.queryByRole("button", { name: "Discard changes" })).toBeNull();
  expect(window.sessionStorage.getItem("projects")).toBe("{}");
});

test("a save that gets no answer says so and leaves the draft as it was, a read of the projects as a put", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const server: Server = { list, listing: later(() => answer({ error: "x" }, 503)) };
  start("#/project/holiday", server);
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await save();
  const first = screen.getByRole("status", { name: "" }).textContent;
  server.listing = undefined;
  server.change = () => answer({ error: "x" }, 503);
  await save();

  expect(first).toBe("The save got no answer.");
  expect(screen.getByText("The save got no answer.")).toBeTruthy();
  expect((screen.getByRole("textbox", { name: "Folders, line 1" }) as HTMLInputElement).value).toBe("/data/lab");
  expect(button("Save").disabled).toBe(false);
});

test("a refused save counts its problems above the tabs, each a link to its tab and its box, and each stands under it", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", {
    list,
    change: () =>
      answer(
        {
          error: "the project is refused",
          problems: [
            { path: ["roots", 0], kind: "relative_root", message: "a root is an absolute path" },
            { path: ["locations"], kind: "too_short", message: "Dictionary should have at least 1 item after validation, not 0" },
            { path: ["format"], kind: "literal_error", message: "Input should be 1" },
          ],
        },
        422,
      ),
  });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "photos");

  await save();
  const line = screen.getByRole("alert", { name: "" });
  const box = screen.getByRole("textbox", { name: "Folders, line 1" });
  const described = describing(box);
  fireEvent.click(within(line).getByRole("link", { name: "locations" }));
  const address = window.location.hash;
  await act(async () => {});

  expect(address).toBe("#/project/holiday/where");
  expect(line.textContent).toBe(
    "The project is refused: 3 problems, at roots.0 and locations.format: Input should be 1",
  );
  expect(described).toBe("a root is an absolute path");
  expect(box.getAttribute("aria-invalid")).toBe("true");
  expect(window.location.hash).toBe("#/project/holiday/where");
  const locations = screen.getByRole("group", { name: "Locations" });
  expect(document.activeElement).toBe(locations);
  expect(within(locations).getByText("Dictionary should have at least 1 item after validation, not 0")).toBeTruthy();
});

test("an edit after a save was sent marks what it answered as from before the change", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", { list, change: () => new Promise<Response>((resolve) => (release = resolve)) });
  await opened();
  const box = screen.getByRole("textbox", { name: "Folders, line 1" });
  type(box, "photos");

  await save();
  type(box, "/data/photos");
  await act(async () =>
    release(
      answer(
        { error: "the project is refused", problems: [{ path: ["roots", 0], kind: "relative_root", message: "a root is an absolute path" }] },
        422,
      ),
    ),
  );

  expect(box.getAttribute("aria-invalid")).toBeNull();
  expect(screen.getByText("a root is an absolute path").parentElement!.textContent).toBe(
    "a root is an absolute path · from before your change",
  );
});

test("the line above the tabs turns grey and is marked once the draft is edited; changed elsewhere stays as it is", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const refused = { error: "the project is refused", problems: [{ path: ["roots", 0], kind: "relative_root", message: "a root is an absolute path" }] };
  const server: Server = { list, change: () => answer(refused, 422) };
  start("#/project/holiday", server);
  await opened();
  const box = screen.getByRole("textbox", { name: "Folders, line 1" });
  type(box, "photos");

  await save();
  const line = screen.getByRole("alert", { name: "" });
  const red = [line.textContent, line.className.includes("text-failed-ink")];
  type(box, "/data/photos");
  const grey = [line.textContent, line.className.includes("text-ink-muted"), line.className.includes("text-failed-ink")];
  server.listing = () => answer({ ...list, projects: { ...list.projects, holiday: { ...HOLIDAY, roots: ["/srv/photos"] } } });
  await save();
  const elsewhere = screen.getByText(/was changed elsewhere/);
  type(box, "/data/other");

  expect(red).toEqual(["The project is refused: 1 problem, at roots.0.", true]);
  expect(grey).toEqual(["The project is refused: 1 problem, at roots.0. · from before your change", true, false]);
  expect([elsewhere.textContent, elsewhere.className.includes("text-failed")]).toEqual(["holiday was changed elsewhere:Read it again", true]);
});

test("a saved project answered after an edit keeps the edit, and the saved one is the project read", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const { bodies } = start("#/project/holiday", { list, change: () => new Promise<Response>((resolve) => (release = resolve)) });
  await opened();
  const box = screen.getByRole("textbox", { name: "Folders, line 1" });
  type(box, "/data/a");

  await save();
  type(box, "/data/b");
  await act(async () => release(answer({ name: "holiday", project: { ...HOLIDAY, roots: ["/data/a"] } })));

  expect(bodies[0]!["roots"]).toEqual(["/data/a"]);
  expect((box as HTMLInputElement).value).toBe("/data/b");
  expect(screen.getByText("Saved.").textContent).toBe("Saved. · from before your change");
  type(box, "/data/a");
  expect(button("Save").disabled).toBe(true);
});

test("an edit made while a save is on its way stands after its answer, one back to the project read too", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const server: Server = { list, change: () => new Promise<Response>((resolve) => (release = resolve)) };
  const { bodies } = start("#/project/holiday", server);
  await opened();
  fireEvent.click(button("Add a line"));
  type(screen.getByRole("textbox", { name: "Folders, line 2" }), "/data/lab");

  await save();
  fireEvent.click(within(screen.getByRole("group", { name: "Folders" })).getByRole("button", { name: "Remove Folders, line 2" }));
  const saved = { ...HOLIDAY, roots: ["/home/ana/photos", "/data/lab"] };
  await act(async () => release(answer({ name: "holiday", project: saved })));
  const after = [
    screen.queryByRole("textbox", { name: "Folders, line 2" }),
    button("Save").disabled,
    screen.queryByRole("button", { name: "Discard changes" }) !== null,
    screen.getByText("Saved.").textContent,
  ];
  server.list = { ...list, projects: { ...list.projects, holiday: saved } };
  server.change = undefined;
  await save();

  expect(after).toEqual([null, false, true, "Saved. · from before your change"]);
  expect(bodies.map((each) => each["roots"])).toEqual([["/home/ana/photos", "/data/lab"], ["/home/ana/photos"]]);
  expect(button("Save").disabled).toBe(true);
});

test("a save that wrote nothing leaves an edit back to the project read as no draft, also once the editor was left", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", { list, change: () => new Promise<Response>((resolve) => (release = resolve)) });
  await opened();
  const box = () => screen.getByRole("textbox", { name: "Folders, line 1" });

  type(box(), "/data/lab");
  await save();
  type(box(), "/home/ana/photos");
  await act(async () => release(answer({ error: "project holiday cannot be written: Permission denied" }, 500)));
  const mounted = [button("Save").disabled, screen.queryByRole("button", { name: "Discard changes" }), window.sessionStorage.getItem("projects")];
  type(box(), "/data/lab");
  await save();
  type(box(), "/home/ana/photos");
  go("#/projects");
  await act(async () => release(answer({ error: "project holiday cannot be written: Permission denied" }, 500)));
  go("#/project/holiday");
  await opened();

  expect(mounted).toEqual([true, null, "{}"]);
  expect([button("Save").disabled, screen.queryByRole("button", { name: "Discard changes" })]).toEqual([true, null]);
  expect(window.sessionStorage.getItem("projects")).toBe("{}");
});

test("a save answered after the editor was left is taken in: Projects lists it, and the editor opened again holds no draft", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", { list, change: () => new Promise<Response>((resolve) => (release = resolve)) });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await save();
  go("#/projects");
  await act(async () => release(answer({ name: "holiday", project: { ...HOLIDAY, roots: ["/data/lab"] } })));
  const card = screen.getByRole("region", { name: "Project holiday" }).textContent;
  go("#/project/holiday");
  await opened();

  expect(card).toContain("/data/lab");
  expect((screen.getByRole("textbox", { name: "Folders, line 1" }) as HTMLInputElement).value).toBe("/data/lab");
  expect(button("Save").disabled).toBe(true);
  expect(screen.queryByRole("button", { name: "Discard changes" })).toBeNull();
  expect(screen.queryByText("Saved.")).toBeNull();
  expect(window.sessionStorage.getItem("projects")).toBe("{}");
});

test("a save answered after another project was deleted changes only its own project: the one deleted stays gone", async () => {
  let release: (response: Response) => void = () => {};
  const spare: Project = { format: 1, roots: ["/data/spare"], locations: { here: { kind: "local", setup: [] } }, defaults: {}, ai_destructive: false };
  const server: Server = { list: projects({ projects: { ...projects().projects, holiday: HOLIDAY, spare } }) };
  server.change = (_url, init) => {
    if (init?.method === "DELETE") {
      server.list = { ...server.list, projects: Object.fromEntries(Object.entries(server.list.projects).filter(([name]) => name !== "spare")) };
      return answer({ deleted: "spare" });
    }
    return new Promise<Response>((resolve) => (release = resolve));
  };
  start("#/project/holiday", server);
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");
  await save();
  go("#/project/spare");
  await opened();
  await act(async () => {
    fireEvent.click(button("Delete project"));
  });
  await screen.findByRole("heading", { level: 1, name: "Projects" });

  await act(async () => release(answer({ name: "holiday", project: { ...HOLIDAY, roots: ["/data/lab"] } })));
  const side = within(screen.getByRole("complementary", { name: "X" }));

  expect(screen.queryByRole("link", { name: "spare" })).toBeNull();
  expect(screen.getByRole("region", { name: "Project holiday" }).textContent).toContain("roots /data/lab");
  expect([...(side.getByRole("combobox", { name: "Project" }) as HTMLSelectElement).options].map((each) => each.value)).toEqual([
    "default",
    "holiday",
  ]);
});

test("a save answered after the editor was left keeps an edit made after it was sent, against the project saved", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const server: Server = { list, change: () => new Promise<Response>((resolve) => (release = resolve)) };
  const { bodies } = start("#/project/holiday", server);
  await opened();
  const box = () => screen.getByRole("textbox", { name: "Folders, line 1" }) as HTMLInputElement;
  type(box(), "/data/a");

  await save();
  type(box(), "/data/b");
  go("#/projects");
  const saved = { ...HOLIDAY, roots: ["/data/a"] };
  await act(async () => release(answer({ name: "holiday", project: saved })));
  go("#/project/holiday");
  await opened();
  const reopened = [box().value, button("Save").disabled, screen.queryByRole("button", { name: "Discard changes" }) !== null];
  server.list = { ...list, projects: { ...list.projects, holiday: saved } };
  server.change = undefined;
  await save();

  expect(reopened).toEqual(["/data/b", false, true]);
  expect(bodies.map((each) => each["roots"])).toEqual([["/data/a"], ["/data/b"]]);
  expect(screen.getByText("Saved.")).toBeTruthy();
});

test("a save refused after the editor was left changes nothing: the draft stays, and nothing is said", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", { list, change: () => new Promise<Response>((resolve) => (release = resolve)) });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await save();
  go("#/projects");
  await act(async () => release(answer({ error: "project holiday cannot be written: Permission denied" }, 500)));
  const card = screen.getByRole("region", { name: "Project holiday" }).textContent;
  go("#/project/holiday");
  await opened();

  expect(card).toContain("/home/ana/photos");
  expect((screen.getByRole("textbox", { name: "Folders, line 1" }) as HTMLInputElement).value).toBe("/data/lab");
  expect(button("Save").disabled).toBe(false);
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a refusal without problems is the server's sentence above Save", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", { list, change: () => answer({ error: "project holiday cannot be written: Permission denied" }, 500) });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await save();

  expect(screen.getByRole("alert").textContent).toBe("project holiday cannot be written: Permission denied");
});

test("a save answered 401 shows that the tab is not let in", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", { list, change: () => answer({ error: "this address is no longer valid" }, 401) });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await save();

  expect(screen.getByText(/This tab is not let in/)).toBeTruthy();
  expect(button("Save").disabled).toBe(true);
});

test("Where it runs draws each location: its name, its kind, Remove, its kind's sentence and settings, the first preselected", async () => {
  start("#/project/holiday/where");
  await opened("Where it runs");

  expect(screen.getByText("A command's form offers these locations, the first one preselected.")).toBeTruthy();
  const gpu = location("gpu");
  expect((gpu.getByRole("textbox", { name: "Name" }) as HTMLInputElement).value).toBe("gpu");
  const kind = gpu.getByRole("combobox", { name: "Kind" }) as HTMLSelectElement;
  expect([kind.value, [...kind.options].map((option) => option.value)]).toEqual([
    "slurm",
    ["local", "ssh", "container", "slurm", "pbs"],
  ]);
  expect(gpu.getByText("A Slurm cluster, from this machine.")).toBeTruthy();
  expect(gpu.getByText("first: preselected")).toBeTruthy();
  expect(location("here").queryByText("first: preselected")).toBeNull();
  expect(location("here").getByText("This machine.")).toBeTruthy();
  const cpus = gpu.getByRole("combobox", { name: "Cpus" }) as HTMLSelectElement;
  expect(cpus.value).toBe("a number");
  expect((gpu.getByRole("textbox", { name: "Cpus" }) as HTMLInputElement).value).toBe("8");
  expect(cpus.closest("div")!.parentElement!.textContent).toContain("set · reset");
  const gpus = gpu.getByRole("combobox", { name: "Gpus" }) as HTMLSelectElement;
  expect(gpus.value).toBe("nothing");
  expect(gpus.closest("div")!.parentElement!.textContent).toContain("default nothing");
  expect(gpu.getByRole("group", { name: "Extra" }).textContent).toContain("No lines.");
});

test("a location's kind changed keeps the settings the new kind has, and its settings are sent", async () => {
  const { bodies } = start("#/project/holiday/where");
  await opened("Where it runs");
  const gpu = location("gpu");

  fireEvent.change(gpu.getByRole("combobox", { name: "Kind" }), { target: { value: "pbs" } });
  type(gpu.getByRole("textbox", { name: "Partition" }), "workq");
  const kept = (gpu.getByRole("textbox", { name: "Cpus" }) as HTMLInputElement).value;
  await save();
  fireEvent.change(location("gpu").getByRole("combobox", { name: "Kind" }), { target: { value: "local" } });

  expect(kept).toBe("8");
  expect(bodies[0]!["locations"]).toEqual({ gpu: { kind: "pbs", partition: "workq", cpus: 8 }, here: { kind: "local" } });
  expect(location("gpu").queryByRole("textbox", { name: "Cpus" })).toBeNull();
  expect(location("gpu").getByText("This machine.")).toBeTruthy();
});

test("Before the tool takes a location's lines of shell, one per line, at every kind but a container, and sends them in their order", async () => {
  const { bodies } = start("#/project/holiday/where");
  await opened("Where it runs");
  const lines = within(location("gpu").getByRole("group", { name: "Before the tool" }));
  const help = location("gpu").getByText("Lines of shell the job runs before the tool starts, one per line, such as module load cuda.");
  const empty = lines.queryByText("No lines.") !== null;

  fireEvent.click(lines.getByRole("button", { name: "Add a line" }));
  type(lines.getByRole("textbox", { name: "Before the tool, line 1" }), ". /etc/profile.d/modules.sh");
  fireEvent.click(lines.getByRole("button", { name: "Add a line" }));
  type(lines.getByRole("textbox", { name: "Before the tool, line 2" }), "module load cuda");
  const kinds = ["local", "ssh", "pbs", "container"].map((kind) => {
    fireEvent.change(location("here").getByRole("combobox", { name: "Kind" }), { target: { value: kind } });
    return [kind, location("here").queryByRole("group", { name: "Before the tool" }) !== null];
  });
  fireEvent.change(location("here").getByRole("combobox", { name: "Kind" }), { target: { value: "local" } });
  await save();

  expect([help.isConnected, empty]).toEqual([true, true]);
  expect(kinds).toEqual([
    ["local", true],
    ["ssh", true],
    ["pbs", true],
    ["container", false],
  ]);
  expect(bodies[0]!["locations"]).toEqual({
    gpu: { kind: "slurm", partition: "gpu", cpus: 8, setup: [". /etc/profile.d/modules.sh", "module load cuda"] },
    here: { kind: "local" },
  });
});

test("Save sends no line before the tool that is left empty or holds only spaces", async () => {
  const { bodies } = start("#/project/holiday/where");
  await opened("Where it runs");
  const lines = within(location("gpu").getByRole("group", { name: "Before the tool" }));

  fireEvent.click(lines.getByRole("button", { name: "Add a line" }));
  fireEvent.click(lines.getByRole("button", { name: "Add a line" }));
  type(lines.getByRole("textbox", { name: "Before the tool, line 2" }), "module load cuda");
  fireEvent.click(lines.getByRole("button", { name: "Add a line" }));
  type(lines.getByRole("textbox", { name: "Before the tool, line 3" }), "   ");
  await save();

  expect(bodies[0]!["locations"]).toEqual({
    gpu: { kind: "slurm", partition: "gpu", cpus: 8, setup: ["module load cuda"] },
    here: { kind: "local" },
  });
});

test("a location's setting whose chosen kind's box is emptied is unset, and its box stays", async () => {
  const { bodies } = start("#/project/holiday/where");
  await opened("Where it runs");
  const partition = location("gpu").getByRole("textbox", { name: "Partition" }) as HTMLInputElement;

  type(partition, "");
  const emptied = [
    partition.isConnected,
    (location("gpu").getByRole("combobox", { name: "Partition" }) as HTMLSelectElement).value,
    location("gpu").getByText("Partition").parentElement!.textContent,
  ];
  await save();

  expect(emptied).toEqual([true, "text", "Partitiondefault nothing"]);
  expect(bodies[0]!["locations"]).toEqual({ gpu: { kind: "slurm", cpus: 8 }, here: { kind: "local" } });
});

test("a location is added without a name, of the first kind, and one is removed", async () => {
  const { bodies } = start("#/project/holiday/where");
  await opened("Where it runs");

  fireEvent.click(button("Add a location"));
  const added = location("3");
  type(added.getByRole("textbox", { name: "Name" }), "far");
  fireEvent.change(location("far").getByRole("combobox", { name: "Kind" }), { target: { value: "ssh" } });
  type(location("far").getByRole("textbox", { name: "Host" }), "gpu1");
  fireEvent.click(location("here").getByRole("button", { name: "Remove here" }));
  await save();

  expect(bodies[0]!["locations"]).toEqual({ gpu: { kind: "slurm", partition: "gpu", cpus: 8 }, far: { kind: "ssh", host: "gpu1" } });
  expect(Object.keys(bodies[0]!["locations"] as object)).toEqual(["gpu", "far"]);
});

test("what cannot be sent is named above Save, each a link to its tab and its box, and Save is off", async () => {
  start("#/project/holiday/where");
  await opened("Where it runs");
  type(location("gpu").getByRole("textbox", { name: "Cpus" }), "0,5");
  fireEvent.click(button("Add a location"));
  type(location("3").getByRole("textbox", { name: "Name" }), "gpu");

  const named = screen.getAllByRole("link", { name: /^Location \d/ }).map((link) => link.parentElement!.textContent);
  fireEvent.click(screen.getByRole("link", { name: "Location 1, Cpus" }));

  expect(named).toEqual(["Location 1, Cpus: 0,5 is not a number", "Location 3, Name: gpu is given twice"]);
  expect(button("Save").disabled).toBe(true);
  expect(document.activeElement).toBe(location("gpu").getByRole("textbox", { name: "Cpus" }));
});

test("what cannot be sent and Save stand in the block measured as the bar only when the window is under 640 px", async () => {
  measured();
  const win = widths(false);
  start("#/project/holiday/where");
  await opened("Where it runs");
  type(location("gpu").getByRole("textbox", { name: "Cpus" }), "0,5");

  expect(FakeObserver.made).toEqual([]);

  act(() => win.cross(true));
  const bar = within(FakeObserver.watched() as HTMLElement);
  expect(bar.getByRole("link", { name: "Location 1, Cpus" }).parentElement!.textContent).toBe("Location 1, Cpus: 0,5 is not a number");
  expect(bar.getAllByRole("button").map((each) => each.textContent)).toEqual(["Save", "Discard changes"]);
  expect(bar.queryByRole("textbox")).toBeNull();

  act(() => win.cross(false));
  expect(FakeObserver.made[0]!.disconnected).toBe(true);
});

test("a problem at a location's setting lands on its box, at its name on its name", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", {
    list,
    change: () =>
      answer(
        {
          error: "the project is refused",
          problems: [
            { path: ["locations", "gpu", "slurm", "cpus"], kind: "greater_than_equal", message: "Input should be greater than or equal to 1" },
            { path: ["locations", "here", "[key]"], kind: "string_pattern_mismatch", message: "String should match pattern" },
          ],
        },
        422,
      ),
  });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data");

  await save();
  fireEvent.click(within(screen.getByRole("alert")).getByRole("link", { name: "locations.gpu.slurm.cpus" }));
  const address = window.location.hash;
  await act(async () => {});

  expect(address).toBe("#/project/holiday/where");
  const cpus = location("gpu").getByRole("combobox", { name: "Cpus" });
  expect(document.activeElement).toBe(cpus);
  expect(describing(cpus)).toBe("CPUs. Input should be greater than or equal to 1");
  const name = location("here").getByRole("textbox", { name: "Name" });
  expect([name.getAttribute("aria-invalid"), describing(name)]).toEqual(["true", "String should match pattern"]);
});

test("Usual values lists each command's values with Open the form and Clear, a secret not shown, and counts them", async () => {
  const list = projects({
    projects: {
      ...projects().projects,
      holiday: { ...HOLIDAY, defaults: { ...HOLIDAY.defaults, "imgtool upload": { folder: "/data/up", token: "made-up-word" }, "imgtool wait": {} } },
    },
  });
  const { bodies } = start("#/project/holiday/values", { list });
  await opened("Usual values");
  const values = within(screen.getByRole("region", { name: "Usual values" }));
  await screen.findByText("folder /data/up · token (not shown)");

  const resize = within(values.getByRole("group", { name: "imgtool resize" }));
  expect(values.getByText("2 commands")).toBeTruthy();
  expect(resize.getByText("width 1024")).toBeTruthy();
  expect(resize.getByRole("link", { name: "Open the form" }).getAttribute("href")).toBe("#/run/holiday/imgtool/resize");
  expect(document.body.textContent).not.toContain("made-up-word");
  fireEvent.click(resize.getByRole("button", { name: "Clear" }));
  const counted = values.getByText("1 command") !== null;
  await save();
  const refused = screen.getByRole("alert", { name: "" }).textContent;
  fireEvent.click(within(screen.getByRole("alert", { name: "" })).getByRole("link", { name: "defaults.imgtool upload.token" }));
  const address = window.location.hash;
  await act(async () => {});
  const upload = screen.getByRole("group", { name: "imgtool upload" });
  const focused = document.activeElement === upload;
  const said = within(upload).getByText("token: a secret has no default here") !== null;
  fireEvent.click(within(upload).getByRole("button", { name: "Clear" }));
  await save();

  expect(counted).toBe(true);
  expect(refused).toBe("The project is refused: 1 problem, at defaults.imgtool upload.token.");
  expect([address, focused, said]).toEqual(["#/project/holiday/values", true, true]);
  expect(bodies.map((each) => each["defaults"])).toEqual([
    { "imgtool upload": { folder: "/data/up", token: "made-up-word" }, "imgtool wait": {} },
    { "imgtool wait": {} },
  ]);
  expect(screen.getByText("Saved.")).toBeTruthy();
  expect(screen.getByText("No command has usual values in this project.")).toBeTruthy();
});

test("a project without usual values says so", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: { ...HOLIDAY, defaults: {} } } });
  start("#/project/holiday/values", { list });
  await opened("Usual values");

  expect(screen.getByText("No command has usual values in this project.")).toBeTruthy();
});

test("a problem of a command's usual values stands at its line, its key named, and its link opens Usual values", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", {
    list,
    change: () =>
      answer(
        {
          error: "the project is refused",
          problems: [{ path: ["defaults", "imgtool resize", "width"], kind: "unknown_key", message: "no setting is read under this key" }],
        },
        422,
      ),
  });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data");

  await save();
  fireEvent.click(within(screen.getByRole("alert")).getByRole("link", { name: "defaults.imgtool resize.width" }));
  const address = window.location.hash;
  await act(async () => {});

  expect(address).toBe("#/project/holiday/values");
  const line = screen.getByRole("group", { name: "imgtool resize" });
  expect(document.activeElement).toBe(line);
  expect(within(line).getByText("width: no setting is read under this key")).toBeTruthy();
});

test("the address of a project the server does not serve opens a new one: here, of this machine, and no folder", async () => {
  const { bodies, asked } = start("#/project/holiday2/where");
  await opened("Where it runs");

  expect(screen.getByRole("heading", { level: 1 }).nextElementSibling!.textContent).toBe("runs at here");
  expect((location("here").getByRole("combobox", { name: "Kind" }) as HTMLSelectElement).value).toBe("local");
  expect(screen.queryByRole("button", { name: "Discard changes" })).toBeNull();
  await save();

  expect(puts(asked)).toEqual(["/api/projects/holiday2"]);
  expect(bodies).toEqual([{ format: 1, roots: [], locations: { here: { kind: "local" } }, defaults: {}, ai_destructive: false }]);
  expect(screen.getByText("Saved.")).toBeTruthy();
  const side = within(screen.getByRole("complementary", { name: "X" }));
  expect([...(side.getByRole("combobox", { name: "Project" }) as HTMLSelectElement).options].map((each) => each.value)).toEqual([
    "default",
    "holiday",
    "holiday2",
  ]);
});

test.each(["constructor", "toString", "valueOf", "hasOwnProperty", "__proto__"])(
  "a project named %s, as a part of every object, opens a new project's editor, is saved, opened again and deleted",
  async (name) => {
    const { asked, server } = start(`#/project/${name}`);
    await opened();
    const head = [screen.getByRole("heading", { level: 1 }).textContent, screen.queryByRole("button", { name: "Delete project" })];

    await save();
    go("#/projects");
    const link = await screen.findByRole("link", { name });
    go(link.getAttribute("href")!);
    await opened();
    const reopened = [screen.getByRole("heading", { level: 1 }).nextElementSibling!.textContent, button("Save").disabled];
    server.change = (_url, init) => (init?.method === "DELETE" ? answer({ deleted: name }) : undefined);
    await act(async () => {
      fireEvent.click(button("Delete project"));
    });

    expect(head).toEqual([`Project ${name}`, null]);
    expect(puts(asked)).toEqual([`/api/projects/${name}`, `/api/projects/${name}`]);
    expect(reopened).toEqual(["runs at here", true]);
    expect(window.location.hash).toBe("#/projects");
    expect(screen.queryByRole("link", { name })).toBeNull();
  },
);

test("a save waits 75 s for the project, which may have its usual values checked against the tools", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", { list, change: unanswered });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");
  vi.useFakeTimers();

  await save();
  await act(async () => {
    await vi.advanceTimersByTimeAsync(LONG - 1);
  });
  const waiting = button("Saving…").disabled;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1);
  });

  expect(waiting).toBe(true);
  expect(screen.getByText("The save got no answer.")).toBeTruthy();
});

test("a save waits 15 s for its read of the projects: one not answered by then got none", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  let reads = 0;
  const listing: Answering = (url, init) => {
    reads += 1;
    return reads > 1 ? unanswered(url, init) : undefined;
  };
  const { asked } = start("#/project/holiday", { list, listing });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");
  vi.useFakeTimers();

  await save();
  await act(async () => {
    await vi.advanceTimersByTimeAsync(WAIT - 1);
  });
  const waiting = button("Saving…").disabled;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1);
  });

  expect(waiting).toBe(true);
  expect(screen.getByText("The save got no answer.")).toBeTruthy();
  expect(puts(asked)).toEqual([]);
});

test("while the server does not answer, Save is off and Discard changes stays", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  start("#/project/holiday");
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  act(() => FakeSource.last().emit("error"));
  serve(() => answer({ error: "x" }, 503));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2_000);
  });

  expect(screen.getByText(/The server does not answer/)).toBeTruthy();
  expect([button("Save").disabled, button("Discard changes").disabled]).toEqual([true, false]);
});

test("the editor waits for the projects, saying so", async () => {
  window.history.replaceState(null, "", "#/project/holiday");
  serve((url) => (url.pathname === "/api/projects" ? new Promise<Response>(() => {}) : answer(url.pathname === "/api/jobs" ? { jobs: [] } : { tools: [] })));
  render(<App page={PAGE} />);

  expect(await screen.findByText("Reading the projects from the server…")).toBeTruthy();
  expect(screen.getByRole("navigation", { name: "Breadcrumb" }).textContent).toBe("Projectsholiday");
});

test("a new project is named under the list: a listed project's name is refused by the page, another opens its editor", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY }, refused: { broken: "no JSON document" } });
  const { asked } = start("#/projects", { list });
  const box = await screen.findByRole("textbox", { name: "Name of a new project" });
  const made = button("New project");

  const empty = made.disabled;
  for (const name of ["holiday", "broken"]) {
    type(box, name);
    fireEvent.click(made);
  }
  const said = screen.getByRole("alert").textContent;
  const described = describing(box);
  type(box, "holiday2");
  const cleared = screen.queryByRole("alert");
  fireEvent.submit(box.closest("form")!);
  await opened();

  expect([empty, (box as HTMLInputElement).placeholder]).toEqual([true, "name of a new project"]);
  expect([said, described, cleared]).toEqual(["There is already a project broken.", "There is already a project broken.", null]);
  expect(window.location.hash).toBe("#/project/holiday2");
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Project holiday2");
  expect(screen.queryByRole("button", { name: "Delete project" })).toBeNull();
  expect(puts(asked)).toEqual([]);
});

test("a name the server refuses for a project is its sentence above Save", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/my%20photos", {
    list,
    change: () => answer({ error: "a project's name is 1 to 64 letters, digits, '_' or '-', starting with a letter or digit" }, 400),
  });
  await opened();

  await save();

  expect(screen.getByRole("alert").textContent).toBe(
    "a project's name is 1 to 64 letters, digits, '_' or '-', starting with a letter or digit",
  );
});

test("a refused project file's row opens the editor of a new project under the file's reason, and Save replaces it", async () => {
  const list = projects({ refused: { broken: "locations: Dictionary should have at least 1 item after validation, not 0" } });
  const { bodies, server } = start("#/projects", { list });
  const link = await screen.findByRole("link", { name: "broken" });

  go(link.getAttribute("href")!);
  await opened();
  const reason = screen.getByText(/^refused: /).textContent;
  await save();

  expect(reason).toBe("refused: locations: Dictionary should have at least 1 item after validation, not 0");
  expect(bodies).toEqual([{ format: 1, roots: [], locations: { here: { kind: "local" } }, defaults: {}, ai_destructive: false }]);
  expect(screen.queryByText(/^refused: /)).toBeNull();
  expect(Object.keys(server.list.projects)).toEqual(["default", "broken"]);
});

// Answer each delete with `deleting`, recording its address.
function deletes(deleting: (url: URL) => Response | Promise<Response>): { answering: Answering; asked: string[] } {
  const asked: string[] = [];
  return {
    asked,
    answering: (url, init) => {
      if (init?.method !== "DELETE") {
        return undefined;
      }
      asked.push(url.pathname);
      return deleting(url);
    },
  };
}

test("Delete project sends at once; deleted, the person is on Projects, the project gone from the list and the side bar", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const removed = deletes(() => answer({ deleted: "holiday" }));
  start("#/project/holiday", { list, change: removed.answering });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await act(async () => {
    fireEvent.click(button("Delete project"));
  });

  expect(removed.asked).toEqual(["/api/projects/holiday"]);
  expect(window.location.hash).toBe("#/projects");
  expect(await screen.findByRole("heading", { level: 1, name: "Projects" })).toBeTruthy();
  expect(screen.queryByRole("link", { name: "holiday" })).toBeNull();
  const side = within(screen.getByRole("complementary", { name: "X" }));
  expect([...(side.getByRole("combobox", { name: "Project" }) as HTMLSelectElement).options].map((each) => each.value)).toEqual([
    "default",
  ]);
  expect(window.sessionStorage.getItem("projects")).toBe("{}");
});

test("a delete answered after the editor was left is taken in: the project leaves the list and the side bar, and the person stays", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const removed = deletes(() => new Promise<Response>((resolve) => (release = resolve)));
  start("#/project/holiday", { list, change: removed.answering });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await act(async () => {
    fireEvent.click(button("Delete project"));
  });
  go("#/tools");
  await act(async () => release(answer({ deleted: "holiday" })));
  const side = within(screen.getByRole("complementary", { name: "X" }));
  const options = [...(side.getByRole("combobox", { name: "Project" }) as HTMLSelectElement).options].map((each) => each.value);
  const hash = window.location.hash;
  go("#/projects");

  expect([hash, options]).toEqual(["#/tools", ["default"]]);
  expect(await screen.findByRole("heading", { level: 1, name: "Projects" })).toBeTruthy();
  expect(screen.queryByRole("link", { name: "holiday" })).toBeNull();
  expect(window.sessionStorage.getItem("projects")).toBe("{}");
});

test("a delete refused after the editor was left changes nothing", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const removed = deletes(() => new Promise<Response>((resolve) => (release = resolve)));
  start("#/project/holiday", { list, change: removed.answering });
  await opened();

  await act(async () => {
    fireEvent.click(button("Delete project"));
  });
  go("#/projects");
  await act(async () => release(answer({ error: "project holiday has 1 job; delete them first" }, 409)));
  const listed = screen.getByRole("link", { name: "holiday" }) !== null;
  go("#/project/holiday");
  await opened();

  expect([listed, window.location.hash]).toEqual([true, "#/project/holiday"]);
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a delete the server refuses is its sentence under the head; one that gets no answer says so", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  let told = answer({ error: "the default project is kept; change it instead" }, 409);
  const removed = deletes(() => told);
  start("#/project/default", { list, change: removed.answering });
  await opened();

  await act(async () => {
    fireEvent.click(button("Delete project"));
  });
  const refused = screen.getByRole("alert").textContent;
  told = answer({ error: "x" }, 503);
  await act(async () => {
    fireEvent.click(button("Delete project"));
  });

  expect(refused).toBe("the default project is kept; change it instead");
  expect(screen.getByText("The delete got no answer.")).toBeTruthy();
  expect(window.location.hash).toBe("#/project/default");
});

test("a delete waits 15 s for its answer: one not answered by then got none", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  start("#/project/holiday", { list, change: (url, init) => (init?.method === "DELETE" ? unanswered(url, init) : undefined) });
  await opened();
  vi.useFakeTimers();

  await act(async () => {
    fireEvent.click(button("Delete project"));
  });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(WAIT - 1);
  });
  const waiting = button("Deleting…").disabled;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1);
  });

  expect(waiting).toBe(true);
  expect(screen.getByText("The delete got no answer.")).toBeTruthy();
  expect(window.location.hash).toBe("#/project/holiday");
});

test("Delete project reads Deleting… while its answer is on its way, and Save and itself are off", async () => {
  let release: (response: Response) => void = () => {};
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const removed = deletes(() => new Promise<Response>((resolve) => (release = resolve)));
  start("#/project/holiday", { list, change: removed.answering });
  await opened();
  type(screen.getByRole("textbox", { name: "Folders, line 1" }), "/data/lab");

  await act(async () => {
    fireEvent.click(button("Delete project"));
  });
  const during = [button("Deleting…").disabled, button("Save").disabled, button("Discard changes").disabled];
  await act(async () => release(answer({ error: "project holiday has 1 job; delete them first" }, 409)));

  expect(during).toEqual([true, true, true]);
  expect(screen.getByRole("alert").textContent).toBe("project holiday has 1 job; delete them first");
  expect(button("Delete project").disabled).toBe(false);
});

test("a delete answered 401 shows that the tab is not let in", async () => {
  const list = projects({ projects: { ...projects().projects, holiday: HOLIDAY } });
  const removed = deletes(() => answer({ error: "this address is no longer valid" }, 401));
  start("#/project/holiday", { list, change: removed.answering });
  await opened();

  await act(async () => {
    fireEvent.click(button("Delete project"));
  });

  expect(screen.getByText(/This tab is not let in/)).toBeTruthy();
  expect(button("Delete project").disabled).toBe(true);
});

test("removing a preceding location does not leak an emptied setting box onto the next location", async () => {
  const twoSlurm: Project = {
    ...HOLIDAY,
    locations: {
      gpu1: { kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] },
      gpu2: { kind: "slurm", partition: null, cpus: 4, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] },
    },
  };
  start("#/project/holiday/where", { list: projects({ projects: { ...projects().projects, holiday: twoSlurm } }) });
  await opened("Where it runs");

  // Empty gpu1's Partition so its SettingView holds local emptied state, then remove gpu1.
  type(location("gpu1").getByRole("textbox", { name: "Partition" }), "");
  expect((location("gpu1").getByRole("combobox", { name: "Partition" }) as HTMLSelectElement).value).toBe("text");
  expect((location("gpu2").getByRole("combobox", { name: "Partition" }) as HTMLSelectElement).value).toBe("nothing");

  fireEvent.click(screen.getByRole("button", { name: "Remove gpu1" }));

  // gpu2 must retain its own unset ("nothing") Partition UI state rather than inheriting gpu1's emptied textbox.
  expect((location("gpu2").getByRole("combobox", { name: "Partition" }) as HTMLSelectElement).value).toBe("nothing");
  expect(location("gpu2").queryByRole("textbox", { name: "Partition" })).toBeNull();
});
