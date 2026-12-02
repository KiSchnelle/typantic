import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described, RESIZE, setting } from "../../test/described.ts";
import { answer, PAGE, projects, row, serve, streams, tool, hide, FakeSource } from "../../test/server.ts";
import { LONG, WAIT } from "../api.ts";
import App from "../App.tsx";
import type { Description, JsonValue, Project, ProjectList, Slurm } from "../types.ts";

const HOLIDAY: Project = {
  format: 1,
  roots: ["/home/ana/photos"],
  locations: { here: { kind: "local", setup: [] } },
  defaults: { "imgtool upload": { folder: "/data/up" } },
  ai_destructive: false,
};

const UPLOAD: Description = described(
  { folder: { type: "string" }, token: { type: "string", writeOnly: true } },
  { token: { secret: true, hint: { positional: false, short: null, flag: null, envvar: "IMGTOOL_TOKEN", group: null } } },
);

const COUNT: Description = {
  version: 1,
  root: true,
  schema: { type: "integer", title: "Count", default: 3 },
  settings: { root: { ...described({ root: {} }).settings["root"]!, keys: [] } },
};

// A command whose login is a nested model that holds a secret, beside a plain
// setting.
const CONNECT: Description = described(
  {
    width: { type: "integer", default: 800, title: "Width" },
    login: { $ref: "#/$defs/Login", writeOnly: true },
  },
  {
    login: {
      required: true,
      secret: true,
      settings: { user: setting({ keys: ["user"], required: true }), password: setting({ keys: ["password"], secret: true }) },
    },
  },
  {
    Login: {
      type: "object",
      title: "Login",
      properties: { user: { type: "string", title: "User" }, password: { type: "string", writeOnly: true, title: "Password" } },
      required: ["user"],
    },
  },
);

const TOOLS = [
  tool({
    commands: [
      row(["resize"], { help: "Resize every image in a folder.", description: RESIZE }),
      row(["upload"], { description: UPLOAD }),
      row(["count"], { description: COUNT }),
      row(["connect"], { description: CONNECT }),
      row(["ops"], { description: described({ pipeline: { type: "string", default: "TR", title: "Pipeline" } }) }),
    ],
  }),
];

type Answering = (url: URL, init?: RequestInit) => Response | Promise<Response> | undefined;

// What the faked server holds, read at each request; `put` answers a save
// where a test says so, else the project is written as given; `remove`
// answers a project's delete.
type Server = { list: ProjectList; put?: Answering; listing?: Answering; remove?: Answering };

function listOf(project: Project = HOLIDAY): ProjectList {
  return projects({ projects: { ...projects().projects, holiday: project } });
}

function start(hash = "#/run/holiday/imgtool/resize", server: Server = { list: listOf() }) {
  window.history.replaceState(null, "", hash);
  const bodies: string[] = [];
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
    if (url.pathname.startsWith("/api/projects/") && init?.method === "PUT") {
      bodies.push(String(init.body));
      const told = server.put?.(url, init);
      if (told !== undefined) {
        return told;
      }
      const named = decodeURIComponent(url.pathname.slice("/api/projects/".length));
      const project = JSON.parse(String(init.body)) as Project;
      server.list = { ...server.list, projects: { ...server.list.projects, [named]: project } };
      return answer({ name: named, project });
    }
    if (url.pathname.startsWith("/api/projects/") && init?.method === "DELETE") {
      return server.remove?.(url, init);
    }
    return undefined;
  });
  const view = render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
  return { asked, bodies, view, server };
}

async function form(name = "Form of imgtool resize") {
  return within(await screen.findByRole("region", { name }));
}

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
}

function button(name: string | RegExp): HTMLButtonElement {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

async function keep(name = "Keep as holiday's usual values") {
  await act(async () => {
    fireEvent.click(button(name));
  });
}

function set(): string {
  return screen.getByText("Set:").parentElement!.textContent!;
}

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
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
});

// A request the server never answers, given up when the page gives it up.
function unanswered(_url: URL, init?: RequestInit): Promise<Response> {
  return new Promise<Response>((_resolve, reject) => {
    init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted")));
  });
}

// Wait until just before a bound, and then past it: what the form says at each.
async function waited(bound: number): Promise<[boolean, string | null]> {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(bound - 1);
  });
  const before = screen.queryByText("Saving…") !== null;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(1);
  });
  return [before, screen.queryByText("The save got no answer.")?.textContent ?? null];
}

test("Keep writes what Set: lists as the project's usual values, the rest of the project as the server holds it", async () => {
  const { asked, bodies, server } = start();
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  type(opened.getByRole("textbox", { name: "Width" }), "1024.0");
  server.list = listOf({ ...HOLIDAY, roots: [...HOLIDAY.roots, "/srv/lab"], locations: { ...HOLIDAY.locations, far: { kind: "ssh", host: "gpu1", setup: [] } } });

  await keep();

  const paths = asked.map((url) => url.pathname).filter((path) => path.startsWith("/api/projects"));
  expect(paths.slice(-2)).toEqual(["/api/projects", "/api/projects/holiday"]);
  expect(bodies).toEqual([
    '{"format":1,"roots":["/home/ana/photos","/srv/lab"],' +
      '"locations":{"here":{"kind":"local","setup":[]},"far":{"kind":"ssh","host":"gpu1","setup":[]}},' +
      '"defaults":{"imgtool upload":{"folder":"/data/up"},"imgtool resize":{"folder":"/data/in","width":1024.0}},' +
      '"ai_destructive":false}',
  ]);
  expect(screen.getByText("Saved.")).toBeTruthy();
});

test("a keep leaves the project's switch for AI programs as the project has it: one switched on stays on", async () => {
  const { bodies, server } = start();
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "640");
  server.list = listOf({ ...HOLIDAY, ai_destructive: true });

  await keep();

  expect(bodies.map((body) => JSON.parse(body).ai_destructive)).toEqual([true]);
  expect(JSON.parse(bodies[0]!).defaults).toEqual({ "imgtool upload": { folder: "/data/up" }, "imgtool resize": { width: 640 } });
});

test("once kept, the form shows those values as the project's, and says its usual values are filled in", async () => {
  start();
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  const before = opened.queryByText("its usual values are filled in");

  await keep();

  expect(before).toBeNull();
  expect(set()).toBe("Set: width 1024 (usual value of holiday)");
  expect(opened.getByText("its usual values are filled in")).toBeTruthy();
  expect(opened.getByText(/^usual value of holiday/)).toBeTruthy();
  const projects = within(screen.getByRole("complementary", { name: "X" }));
  expect(projects.getByRole("combobox", { name: "Project" })).toBeTruthy();
});

test("its usual values are filled in shows only while a value on the form comes from the project", async () => {
  start("#/run/holiday/imgtool/resize", { list: listOf({ ...HOLIDAY, defaults: { "imgtool resize": { width: 1024 } } }) });
  const opened = await form();
  const shown = opened.queryByText("its usual values are filled in") !== null;

  type(opened.getByRole("textbox", { name: "Width" }), "640");

  expect(shown).toBe(true);
  expect(opened.queryByText("its usual values are filled in")).toBeNull();
});

test("a usual value reset is kept out: Keep writes only what Set: lists", async () => {
  const { bodies } = start("#/run/holiday/imgtool/resize", {
    list: listOf({ ...HOLIDAY, defaults: { "imgtool resize": { width: 1024, out: "small" } } }),
  });
  const opened = await form();
  const head = opened.getByText("Out", { selector: "label" }).parentElement!;
  fireEvent.click(within(head).getByRole("button", { name: /^reset / }));

  await keep();

  expect(JSON.parse(bodies[0]!).defaults["imgtool resize"]).toEqual({ width: 1024 });
});

test("a secret is never kept: a usual value a file written by hand holds there goes", async () => {
  const { bodies } = start("#/run/holiday/imgtool/upload", {
    list: listOf({ ...HOLIDAY, defaults: { "imgtool upload": { folder: "/data/up", token: "made-up-word" } } }),
  });
  const opened = await form("Form of imgtool upload");
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");

  await keep();

  expect(JSON.parse(bodies[0]!).defaults["imgtool upload"]).toEqual({ folder: "/data/in" });
  expect(bodies[0]).not.toContain("made-up-word");
});

test("a setting that holds a secret is left out of a keep, though Set: lists it", async () => {
  const { bodies } = start("#/run/holiday/imgtool/connect");
  const opened = await form("Form of imgtool connect");
  type(within(opened.getByRole("group", { name: "Login" })).getByRole("textbox", { name: "User" }), "ana");
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  const listed = set();

  await keep();

  expect(listed).toBe('Set: width 1024 (typed) · login {"user":"ana"} (typed)');
  expect(JSON.parse(bodies[0]!).defaults["imgtool connect"]).toEqual({ width: 1024 });
  expect(screen.getByText("Saved.")).toBeTruthy();
  expect(set()).toBe('Set: width 1024 (usual value of holiday) · login {"user":"ana"} (typed)');
});

test("Keep is not offered where only a setting that holds a secret is set and the project holds nothing for the command", async () => {
  start("#/run/holiday/imgtool/connect");
  const opened = await form("Form of imgtool connect");
  type(within(opened.getByRole("group", { name: "Login" })).getByRole("textbox", { name: "User" }), "ana");

  expect(set()).toBe('Set: login {"user":"ana"} (typed)');
  expect(screen.queryByRole("button", { name: /^Keep as / })).toBeNull();
});

test("Keep is not offered for a command whose settings are one value, nor where nothing is set or usual", async () => {
  start("#/run/holiday/imgtool/count");
  const one = await form("Form of imgtool count");
  type(one.getByRole("textbox", { name: "Count" }), "5");
  const root = screen.queryByRole("button", { name: /^Keep as / });
  act(() => {
    window.location.hash = "#/run/holiday/imgtool/resize";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  await screen.findByRole("region", { name: "Form of imgtool resize" });

  expect(root).toBeNull();
  expect(screen.queryByRole("button", { name: /^Keep as / })).toBeNull();
});

test("Keep reads Saving… beside it while its answer is on its way, Check and Launch are off, and itself keeps the focus, marked off and taking no second press", async () => {
  let release: (response: Response) => void = () => {};
  const { bodies } = start("#/run/holiday/imgtool/resize", { list: listOf(), put: () => new Promise<Response>((resolve) => (release = resolve)) });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  const pressed = button("Keep as holiday's usual values");
  pressed.focus();

  await keep();
  const during = [
    screen.getByText("Saving…") !== null,
    pressed.disabled,
    pressed.getAttribute("aria-disabled"),
    document.activeElement === pressed,
    button("Check").disabled,
    button(/^Launch at /).disabled,
  ];
  await keep();
  const puts = bodies.length;
  await act(async () => release(answer({ name: "holiday", project: HOLIDAY })));

  expect(during).toEqual([true, false, "true", true, true, true]);
  expect(puts).toBe(1);
  expect(screen.queryByText("Saving…")).toBeNull();
  expect([pressed.disabled, pressed.getAttribute("aria-disabled"), document.activeElement === pressed]).toEqual([false, null, true]);
});

test("a keep answered after an edit marks Saved. as from before the change, and the edit stays typed", async () => {
  let release: (response: Response) => void = () => {};
  start("#/run/holiday/imgtool/resize", { list: listOf(), put: () => new Promise<Response>((resolve) => (release = resolve)) });
  const opened = await form();
  const width = opened.getByRole("textbox", { name: "Width" });
  type(width, "1024");

  await keep();
  type(width, "640");
  const kept: Project = { ...HOLIDAY, defaults: { ...HOLIDAY.defaults, "imgtool resize": { width: 1024 } } };
  await act(async () => release(answer({ name: "holiday", project: kept })));

  expect(screen.getByText("Saved.").textContent).toBe("Saved. · from before your change");
  expect((width as HTMLInputElement).value).toBe("640");
  expect(set()).toBe("Set: width 640 (typed)");
});

test("a keep answered after its form was left is taken in: the editor lists it, and the form shows the values as the project's", async () => {
  let release: (response: Response) => void = () => {};
  start("#/run/holiday/imgtool/resize", { list: listOf(), put: () => new Promise<Response>((resolve) => (release = resolve)) });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();
  go("#/project/holiday/values");
  await screen.findByRole("region", { name: "Usual values" });
  const kept: Project = { ...HOLIDAY, defaults: { ...HOLIDAY.defaults, "imgtool resize": { width: 1024 } } };
  await act(async () => release(answer({ name: "holiday", project: kept })));
  const listed = within(screen.getByRole("group", { name: "imgtool resize" })).getByText("width 1024") !== null;
  go("#/run/holiday/imgtool/resize");
  await form();

  expect(listed).toBe(true);
  expect(set()).toBe("Set: width 1024 (usual value of holiday)");
  expect(screen.queryByText("Saved.")).toBeNull();
});

test("a keep answered after another project was deleted changes only its own project: the one deleted stays gone", async () => {
  let release: (response: Response) => void = () => {};
  const spare: Project = { format: 1, roots: ["/data/spare"], locations: { here: { kind: "local", setup: [] } }, defaults: {}, ai_destructive: false };
  const server: Server = {
    list: projects({ projects: { ...projects().projects, holiday: HOLIDAY, spare } }),
    put: () => new Promise<Response>((resolve) => (release = resolve)),
  };
  server.remove = () => {
    server.list = { ...server.list, projects: Object.fromEntries(Object.entries(server.list.projects).filter(([name]) => name !== "spare")) };
    return answer({ deleted: "spare" });
  };
  start("#/run/holiday/imgtool/resize", server);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();
  go("#/project/spare");
  await act(async () => {
    fireEvent.click(await screen.findByRole("button", { name: "Delete project" }));
  });
  await screen.findByRole("heading", { level: 1, name: "Projects" });
  const kept: Project = { ...HOLIDAY, defaults: { ...HOLIDAY.defaults, "imgtool resize": { width: 1024 } } };
  await act(async () => release(answer({ name: "holiday", project: kept })));
  const side = within(screen.getByRole("complementary", { name: "X" }));

  expect(screen.queryByRole("link", { name: "spare" })).toBeNull();
  expect([...(side.getByRole("combobox", { name: "Project" }) as HTMLSelectElement).options].map((each) => each.value)).toEqual([
    "default",
    "holiday",
  ]);
  go("#/run/holiday/imgtool/resize");
  await form();
  expect(set()).toBe("Set: width 1024 (usual value of holiday)");
});

test("a keep refused after its form was left changes nothing", async () => {
  let release: (response: Response) => void = () => {};
  start("#/run/holiday/imgtool/resize", { list: listOf(), put: () => new Promise<Response>((resolve) => (release = resolve)) });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();
  go("#/projects");
  await act(async () => release(answer({ error: "project holiday cannot be written: Permission denied" }, 500)));
  go("#/run/holiday/imgtool/resize");
  await form();

  expect(set()).toBe("Set: width 1024 (typed)");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("a refusal with problems shows them on their settings, counted as the project's", async () => {
  const refused = {
    error: "the project is refused",
    problems: [{ path: ["defaults", "imgtool resize", "width"], kind: "x", message: "a made-up refusal of the width" }],
  };
  start("#/run/holiday/imgtool/resize", { list: listOf(), put: () => answer(refused, 422) });
  const opened = await form();
  const width = opened.getByRole("textbox", { name: "Width" });
  type(width, "1024");

  await keep();

  const line = screen.getByRole("alert");
  expect(line.textContent).toBe("The project is refused: 1 problem, at width.");
  expect(width.getAttribute("aria-invalid")).toBe("true");
  expect(opened.getByText("a made-up refusal of the width")).toBeTruthy();
  expect(screen.queryByText("Saved.")).toBeNull();
});

test("a keep saved clears what a keep refused before it said, and leaves what a check said", async () => {
  const problems = {
    error: "the project is refused",
    problems: [{ path: ["defaults", "imgtool resize", "width"], kind: "x", message: "a made-up refusal of the width" }],
  };
  let told: Response | undefined = answer(problems, 422);
  start("#/run/holiday/imgtool/resize", { list: listOf(), put: () => told });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();
  const counted = screen.getByRole("alert").textContent;
  told = undefined;
  await keep();
  const cleared = [screen.queryByRole("alert"), screen.getByText("Saved.").textContent];
  told = answer({ error: "project holiday cannot be written: Permission denied" }, 500);
  await keep();
  const said = screen.getByRole("alert").textContent;
  told = undefined;
  await keep();
  const again = screen.queryByRole("alert");
  await act(async () => {
    fireEvent.click(button("Check"));
  });
  await keep();

  expect(counted).toBe("The project is refused: 1 problem, at width.");
  expect(cleared).toEqual([null, "Saved."]);
  expect(said).toBe("project holiday cannot be written: Permission denied");
  expect(again).toBeNull();
  expect(screen.getByRole("alert").textContent).toBe("Not Found");
});

test("another refusal is the server's sentence above the buttons", async () => {
  start("#/run/holiday/imgtool/resize", {
    list: listOf(),
    put: () => answer({ error: "project holiday cannot be written: Permission denied" }, 500),
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();

  expect(screen.getByRole("alert").textContent).toBe("project holiday cannot be written: Permission denied");
});

test("Keep waits 15 s for its read of the projects, and 75 s for its write", async () => {
  const server: Server = { list: listOf() };
  const { bodies } = start("#/run/holiday/imgtool/resize", server);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  server.listing = unanswered;
  vi.useFakeTimers();

  await keep();
  const read = await waited(WAIT);
  server.listing = undefined;
  server.put = unanswered;
  await keep();
  const write = await waited(LONG);

  expect([read, write]).toEqual([
    [true, "The save got no answer."],
    [true, "The save got no answer."],
  ]);
  expect(bodies).toHaveLength(1);
});

test("a keep made while a change is set for one job writes the locations as the server holds them", async () => {
  const gpu: Slurm = { kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] };
  const { bodies } = start("#/run/holiday/imgtool/resize", { list: listOf({ ...HOLIDAY, locations: { gpu, here: { kind: "local", setup: [] } } }) });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this job" }));
  type(within(screen.getByRole("group", { name: "Change gpu for this job" })).getByRole("textbox", { name: "Cpus" }), "16");

  await keep();

  expect(JSON.parse(bodies[0]!).locations).toEqual({ gpu, here: { kind: "local", setup: [] } });
  expect(JSON.parse(bodies[0]!).defaults["imgtool resize"]).toEqual({ width: 1024 });
});

test("a keep that gets no answer says so beside it and leaves the form as it was", async () => {
  const server: Server = { list: listOf(), put: () => answer({ error: "x" }, 503) };
  start("#/run/holiday/imgtool/resize", server);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();
  const first = screen.getByText("The save got no answer.") !== null;
  let reads = 0;
  server.put = undefined;
  server.listing = () => {
    reads += 1;
    return answer({ error: "x" }, 503);
  };
  await keep();

  expect([first, reads]).toEqual([true, 1]);
  expect(screen.getByText("The save got no answer.")).toBeTruthy();
  expect(set()).toBe("Set: width 1024 (typed)");
});

test("a keep of a project the server no longer serves writes nothing, and the form says the project is not there", async () => {
  const server: Server = { list: listOf() };
  const { bodies } = start("#/run/holiday/imgtool/resize", server);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  server.list = projects();

  await keep();

  expect(bodies).toEqual([]);
  expect(screen.getByText("There is no project holiday.")).toBeTruthy();
});

test("a keep of a project named as a part of every object, deleted meanwhile, writes nothing and says the project is not there", async () => {
  const server: Server = { list: projects({ projects: { ...projects().projects, constructor: HOLIDAY } }) };
  const { bodies } = start("#/run/constructor/imgtool/resize", server);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  server.list = projects();

  await keep("Keep as constructor's usual values");

  expect(bodies).toEqual([]);
  expect(screen.getByText("There is no project constructor.")).toBeTruthy();
});

test("a keep answered 401 shows that the tab is not let in", async () => {
  start("#/run/holiday/imgtool/resize", { list: listOf(), put: () => answer({ error: "no" }, 401) });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();

  expect(screen.getByText(/This tab is not let in/)).toBeTruthy();
  expect(button("Keep as holiday's usual values").disabled).toBe(true);
});

test("the values kept are written as the form sends them, as JSON values the server reads back", async () => {
  const { bodies } = start();
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");

  await keep();

  const written = JSON.parse(bodies[0]!) as { [key: string]: JsonValue };
  expect(written["defaults"]).toEqual({ "imgtool upload": { folder: "/data/up" }, "imgtool resize": { folder: "/data/in" } });
});

test("the empty text that set empty gives is kept as a usual value, and the form opened again holds it as the project's until reset gives the default back", async () => {
  const { bodies } = start("#/run/holiday/imgtool/ops");
  const opened = await form("Form of imgtool ops");
  const head = (shown: typeof opened) => shown.getByText("Pipeline").parentElement!.textContent;
  fireEvent.click(opened.getByRole("button", { name: "set empty Pipeline" }));

  await keep();
  go("#/new");
  go("#/run/holiday/imgtool/ops");
  const again = await form("Form of imgtool ops");
  const kept = [head(again), (again.getByRole("textbox", { name: "Pipeline" }) as HTMLTextAreaElement).value, set()];
  fireEvent.click(again.getByRole("button", { name: "reset Pipeline" }));

  expect((JSON.parse(bodies[0]!) as Project).defaults["imgtool ops"]).toEqual({ pipeline: "" });
  expect(kept).toEqual(["Pipelineusual value of holiday · reset", '""', 'Set: pipeline "" (usual value of holiday)']);
  expect(head(again)).toBe("Pipelinedefault TR · set empty");
});

test("a keep answered after another project was chosen shows no Saved. there, leaves what is typed, and the project kept shows its value as usual", async () => {
  let release: (response: Response) => void = () => {};
  const { server } = start("#/run/holiday/imgtool/resize", {
    list: listOf({ ...HOLIDAY, defaults: { ...HOLIDAY.defaults, "imgtool resize": { width: 800 } } }),
    put: (url) => (url.pathname.endsWith("/holiday") ? new Promise<Response>((resolve) => (release = resolve)) : undefined),
  });
  const opened = await form();
  fireEvent.click(opened.getByRole("button", { name: "reset Width" }));
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();
  go("#/run/default/imgtool/resize");
  const shown = await form();
  const kept: Project = { ...HOLIDAY, defaults: { ...HOLIDAY.defaults, "imgtool resize": { width: 1024 } } };
  server.list = listOf(kept);
  await act(async () => release(answer({ name: "holiday", project: kept })));

  expect(screen.queryByText("Saved.")).toBeNull();
  expect((shown.getByRole("textbox", { name: "Width" }) as HTMLInputElement).value).toBe("1024");
  expect(set()).toBe("Set: width 1024 (typed)");

  await keep("Keep as default's usual values");
  go("#/run/holiday/imgtool/resize");
  await form();

  expect(set()).toBe("Set: width 1024 (usual value of holiday)");
});

test("a keep answered after another project was chosen leaves the value typed there, as the form shows it on every project", async () => {
  let release: (response: Response) => void = () => {};
  start("#/run/holiday/imgtool/resize", { list: listOf(), put: () => new Promise<Response>((resolve) => (release = resolve)) });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();
  go("#/run/default/imgtool/resize");
  const shown = await form();
  const kept: Project = { ...HOLIDAY, defaults: { ...HOLIDAY.defaults, "imgtool resize": { width: 1024 } } };
  await act(async () => release(answer({ name: "holiday", project: kept })));

  expect((shown.getByRole("textbox", { name: "Width" }) as HTMLInputElement).value).toBe("1024");
  expect(set()).toBe("Set: width 1024 (typed)");
  go("#/run/holiday/imgtool/resize");
  await form();
  expect(set()).toBe("Set: width 1024 (typed)");
});

test("a keep answered after another project was chosen and the form was left leaves the value typed for the form opened again", async () => {
  let release: (response: Response) => void = () => {};
  start("#/run/holiday/imgtool/resize", { list: listOf(), put: () => new Promise<Response>((resolve) => (release = resolve)) });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await keep();
  go("#/run/default/imgtool/resize");
  await form();
  go("#/projects");
  const kept: Project = { ...HOLIDAY, defaults: { ...HOLIDAY.defaults, "imgtool resize": { width: 1024 } } };
  await act(async () => release(answer({ name: "holiday", project: kept })));
  go("#/run/default/imgtool/resize");
  await form();

  expect(set()).toBe("Set: width 1024 (typed)");
});
