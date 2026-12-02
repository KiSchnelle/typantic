import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { CONNECT, RESIZE } from "../test/described.ts";
import { answer, FakeObserver, FakeSource, hide, job, measured, PAGE, projects, row, serve, streams, tool, widths } from "../test/server.ts";
import App from "./App.tsx";
import { LOST } from "./form/launch.ts";
import { AGAIN } from "./live.ts";
import type { JobPage, Project, ProjectList, Summary, Tooled } from "./types.ts";

const ID = "20261119-140212-8c97";
const NEW = "20261120-090000-1a2b";
const FROM = `#/run/holiday/imgtool/resize?from=${ID}`;

const DONE = job({
  name: "holiday d16",
  project: "holiday",
  location: "gpu",
  kind: "slurm",
  scheduler_id: "98765",
  state: "done",
  message: "exit status 0",
  ended: "2026-11-19T14:09:40Z",
});

const RESIZING = row(["resize"], { help: "Resize every image in a folder.", description: RESIZE });

const GPU = { kind: "slurm" as const, partition: "gpu", cpus: 4, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] };

function holiday(patch: Partial<Project> = {}): ProjectList {
  return projects({
    projects: {
      ...projects().projects,
      holiday: {
        format: 1,
        roots: ["/data"],
        locations: { gpu: GPU, here: { kind: "local", setup: [] } },
        defaults: { "imgtool resize": { width: 320, out: "big" } },
        ai_destructive: false,
        ...patch,
      },
    },
  });
}

function paged(summary: Summary): JobPage {
  return {
    job: summary,
    record: {
      format: 1,
      id: summary.id,
      run: summary.run,
      key: "k1",
      by: summary.by,
      name: summary.name,
      project: summary.project,
      app: summary.app,
      words: summary.words,
      version: "1.2",
      marks: summary.marks,
      location: { name: "gpu", kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: 120, extra: [] },
      outputs: {},
      launched: summary.launched,
      scheduler_id: summary.scheduler_id,
      state: null,
    },
    settings: { folder: "/data/in", width: 640 },
    status: [],
    result: null,
    places: [{ place: "job", path: `/home/ana/.X/jobs/${summary.id}` }],
  };
}

// What the faked server answers, read at each request, so a test can change it.
type Server = {
  jobs: Summary[];
  page: JobPage | null;
  tools: Tooled[];
  projects: ProjectList;
  read?: () => Response | Promise<Response>;
  launch?: () => Response | Promise<Response>;
};

function server(patch: Partial<Server> = {}): Server {
  return { jobs: [DONE], page: paged(DONE), tools: [tool({ commands: [RESIZING] })], projects: holiday(), ...patch };
}

function launched(): Response {
  return answer({ job: job({ id: NEW, project: "holiday", state: "queued", message: "starting" }), existing: false, notices: [] }, 201);
}

function start(held: Server, hash = FROM) {
  window.history.replaceState(null, "", hash);
  const bodies: string[] = [];
  const saves: string[] = [];
  const asked = serve((url, init) => {
    const method = init?.method ?? "GET";
    if (url.pathname === "/api/jobs" && method === "POST") {
      bodies.push(String(init?.body));
      return held.launch?.() ?? launched();
    }
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: held.jobs });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: held.tools });
    }
    if (url.pathname === "/api/projects") {
      return answer(held.projects);
    }
    if (url.pathname === "/api/ai") {
      return answer({ programs: [] });
    }
    if (url.pathname === "/api/projects/holiday" && method === "PUT") {
      saves.push(String(init?.body));
      const project = JSON.parse(String(init?.body)) as Project;
      held.projects = { ...held.projects, projects: { ...held.projects.projects, holiday: project } };
      return answer({ name: "holiday", project });
    }
    if (url.pathname === `/api/jobs/${ID}/log` || url.pathname === `/api/jobs/${NEW}/log`) {
      return answer({ run: 1, from: 0, offset: 0, size: 0, text: "" });
    }
    if (url.pathname === `/api/jobs/${ID}`) {
      if (held.read !== undefined) {
        return held.read();
      }
      return held.page === null ? answer({ error: `no job is named '${ID}'` }, 404) : answer(held.page);
    }
    return undefined;
  });
  const view = render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
  return { asked, bodies, saves, view };
}

async function form(name = "Form of imgtool resize") {
  return within(await screen.findByRole("region", { name }));
}

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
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

async function press(name: string | RegExp) {
  await act(async () => {
    fireEvent.click(button(name));
  });
}

function setLine(opened: ReturnType<typeof within>) {
  return opened.getByText("Set:").parentElement!.textContent;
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

test("under 640 px a clone's Check and Launch stand in the bar fixed to the bottom of the window, Job name above it", async () => {
  widths(true);
  measured();
  start(server());
  const opened = await form();

  const bar = FakeObserver.watched() as HTMLElement;
  const buttons = within(bar).getAllByRole("button").map((each) => each.textContent);
  expect(buttons.slice(0, 2)).toEqual(["Check", "Launch at gpu"]);
  expect(bar.contains(opened.getByLabelText("Job name"))).toBe(false);
});

test("every job's head has Clone, which opens its command's form in New job for the job's project, filled from the job", async () => {
  const running = job({ project: "holiday", state: "running" });
  start(server(), `#/job/${ID}`);
  const ended = within((await screen.findByRole("heading", { level: 1 })).closest("header")!);
  const href = ended.getByRole("link", { name: "Clone" }).getAttribute("href");
  cleanup();
  start(server({ jobs: [running], page: paged(running) }), `#/job/${ID}`);
  const other = within((await screen.findByRole("heading", { level: 1 })).closest("header")!);

  expect(href).toBe(FROM);
  expect(other.getByRole("link", { name: "Clone" }).getAttribute("href")).toBe(FROM);
  go(FROM);
  await form();
  expect(screen.getByRole("link", { name: "New job", current: "page" })).toBeDefined();
  expect(screen.getByRole("region", { name: "Commands" })).toBeDefined();
});

test("a clone's form is filled from the job's settings, project and location: its name empty, no usual value filled, the job's values marked so", async () => {
  start(server());
  const opened = await form();
  const fold = within(opened.getByRole("group", { name: "Change gpu for this job" }));

  expect(opened.getByText(`Filled from job ${ID}: launching makes a new job, and that one stays as it is.`)).toBeDefined();
  expect((opened.getByRole("combobox", { name: "Project of this job" }) as HTMLSelectElement).value).toBe("holiday");
  expect((opened.getByRole("textbox", { name: "Folder" }) as HTMLInputElement).value).toBe("/data/in");
  expect((opened.getByRole("textbox", { name: "Width" }) as HTMLInputElement).value).toBe("640");
  expect(opened.queryByText("its usual values are filled in")).toBeNull();
  expect(opened.queryByText(/^usual value of/)).toBeNull();
  expect(setLine(opened)).toBe("Set: folder /data/in (job) · width 640 (job)");
  expect((opened.getByRole("textbox", { name: "Job name" }) as HTMLInputElement).value).toBe("");
  expect((opened.getByRole("combobox", { name: "Runs at" }) as HTMLSelectElement).value).toBe("gpu");
  expect((fold.getByRole("textbox", { name: "Cpus" }) as HTMLInputElement).value).toBe("8");
  expect((fold.getByRole("textbox", { name: "Time Minutes" }) as HTMLInputElement).value).toBe("120");
  expect(opened.getByRole("button", { name: "Launch at gpu" })).toBeDefined();
});

test("Launch at gpu makes a new job with a key of its own, the job's settings, its location and the values it ran with there", async () => {
  const { bodies } = start(server());
  await form();

  await press("Launch at gpu");

  const sent = JSON.parse(bodies[0]!);
  expect(sent.key).toMatch(/^[0-9a-f]{32}$/);
  expect(sent.key).not.toBe("k1");
  expect(sent).toEqual({
    key: sent.key,
    project: "holiday",
    location: "gpu",
    location_changes: { cpus: 8, time_minutes: 120 },
    app: "imgtool",
    words: ["resize"],
    version: "1.2",
    given: { folder: "/data/in", width: 640 },
  });
  expect(window.location.hash).toBe(`#/job/${NEW}`);
});

test("a clone fills a setting that holds a secret with what the job was given there, and launches with it", async () => {
  const connected = { ...DONE, app: "formtool", words: ["connect"] };
  const page = { ...paged(connected), settings: { login: { user: "ana" } } };
  const tools = [tool({ name: "formtool", commands: [row(["connect"], { description: CONNECT })] })];
  const { bodies } = start(server({ jobs: [connected], page, tools }), `#/run/holiday/formtool/connect?from=${ID}`);
  const opened = await form("Form of formtool connect");
  const user = (opened.getByRole("textbox", { name: "User" }) as HTMLInputElement).value;
  const needed = opened.queryByText("Needed:");
  const set = setLine(opened);

  await press("Launch at gpu");

  expect(user).toBe("ana");
  expect(needed).toBeNull();
  expect(set).toBe('Set: login {"user":"ana"} (job)');
  expect(JSON.parse(bodies[0]!).given).toEqual({ login: { user: "ana" } });
});

test("a clone's launch that gets no answer keeps its key: the form left and opened again says so, and the launch sent again is the first", async () => {
  const answers = [answer({ error: "the server is stopping" }, 503), launched()];
  const { bodies } = start(server({ launch: () => answers.shift()! }));
  await form();
  await press("Launch at gpu");
  go("#/tools");
  go(FROM);
  await form();
  const said = screen.getByText(LOST).className;

  await press("Launch at gpu");

  expect(said).toContain("text-waiting");
  expect(bodies).toHaveLength(2);
  expect(bodies[1]).toBe(bodies[0]);
  expect(window.location.hash).toBe(`#/job/${NEW}`);
});

test("a clone keeps its drafts apart: what New job holds typed for the command is still there after it", async () => {
  start(server(), "#/run/holiday/imgtool/resize");
  const own = await form();
  type(own.getByRole("textbox", { name: "Folder" }), "/data/mine");
  type(own.getByRole("textbox", { name: "Job name" }), "mine");
  go(FROM);
  const clone = await form();
  type(clone.getByRole("textbox", { name: "Folder" }), "/data/other");
  type(clone.getByRole("textbox", { name: "Job name" }), "clone");
  go("#/run/holiday/imgtool/resize");
  const back = await form();
  const kept = [
    (back.getByRole("textbox", { name: "Folder" }) as HTMLInputElement).value,
    (back.getByRole("textbox", { name: "Job name" }) as HTMLInputElement).value,
  ];
  go(FROM);
  const again = await form();

  expect(kept).toEqual(["/data/mine", "mine"]);
  expect((again.getByRole("textbox", { name: "Folder" }) as HTMLInputElement).value).toBe("/data/other");
  expect((again.getByRole("textbox", { name: "Job name" }) as HTMLInputElement).value).toBe("clone");
});

test("a clone whose project no longer has the job's location chooses the project's first and says so, until another is chosen", async () => {
  start(server({ projects: holiday({ locations: { here: { kind: "local", setup: [] }, cpu: GPU } }) }));
  const opened = await form();
  const said = opened.getByText("holiday no longer has the location gpu: here is chosen.");
  const chosen = (opened.getByRole("combobox", { name: "Runs at" }) as HTMLSelectElement).value;

  fireEvent.change(opened.getByRole("combobox", { name: "Runs at" }), { target: { value: "cpu" } });

  expect(said).toBeDefined();
  expect(chosen).toBe("here");
  expect(opened.queryByText(/no longer has the location/)).toBeNull();
});

test("a clone changed to another project keeps the job's values and the clone's address; one without the job's location says nothing of it", async () => {
  const list = holiday();
  list.projects["lab"] = { format: 1, roots: [], locations: { here: { kind: "local", setup: [] } }, defaults: { "imgtool resize": { width: 100 } }, ai_destructive: false };
  start(server({ projects: list }));
  const opened = await form();

  fireEvent.change(opened.getByRole("combobox", { name: "Project of this job" }), { target: { value: "lab" } });
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const moved = await form();

  expect(window.location.hash).toBe(`#/run/lab/imgtool/resize?from=${ID}`);
  expect(setLine(moved)).toBe("Set: folder /data/in (job) · width 640 (job)");
  expect(moved.queryByText(/no longer has the location/)).toBeNull();
  expect((moved.getByRole("combobox", { name: "Runs at" }) as HTMLSelectElement).value).toBe("here");
});

test("a clone of a job whose project the server no longer serves says so with Project beside it", async () => {
  start(server({ projects: projects() }));

  const opened = await form();

  expect(opened.getByText("There is no project holiday.")).toBeDefined();
  expect((opened.getByRole("combobox", { name: "Project of this job" }) as HTMLSelectElement).value).toBe("");
});

test("a clone of a job the server has not says so in place of the form, and while the job is read it says so in grey", async () => {
  let reply: (response: Response) => void = () => {};
  const held = server({ read: () => new Promise<Response>((done) => (reply = done)) });
  start(held);
  const reading = await screen.findByText("Reading the job from the server…");

  await act(async () => reply(answer({ error: `no job is named '${ID}'` }, 404)));

  expect(reading).toBeDefined();
  expect((await form()).getByText(`No job ${ID} here: it was deleted, or never was.`)).toBeDefined();
});

test("a clone whose job is not answered shows the band, and the job is asked again until it is answered", async () => {
  vi.useFakeTimers();
  let failing = true;
  const held = server();
  held.read = () => (failing ? answer({ error: "the server is stopping" }, 503) : answer(held.page));
  const { asked } = start(held);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const band = screen.getByRole("status").textContent;
  const reading = screen.queryByText("Reading the job from the server…");

  failing = false;
  await act(() => vi.advanceTimersByTimeAsync(AGAIN - 1));
  const waited = asked.filter((url) => url.pathname === `/api/jobs/${ID}`).length;
  await act(() => vi.advanceTimersByTimeAsync(1));

  expect(band).toContain("The server does not answer");
  expect(reading).toBeNull();
  expect(waited).toBe(1);
  expect(asked.filter((url) => url.pathname === `/api/jobs/${ID}`)).toHaveLength(2);
  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(screen.getByRole("region", { name: "Form of imgtool resize" })).toBeDefined();
});

test("a clone of a job whose tool was installed again at another version says so above the form, which is the tool's now", async () => {
  const { bodies } = start(server({ tools: [tool({ version: "1.3", commands: [RESIZING] })] }));
  const opened = await form();
  const line = screen.getByText("imgtool is 1.3 now; the job ran with 1.2.");
  const above = line.compareDocumentPosition(opened.getByRole("heading", { level: 2 })) & Node.DOCUMENT_POSITION_FOLLOWING;

  await press("Launch at gpu");

  expect(above).toBeTruthy();
  expect(JSON.parse(bodies[0]!).version).toBe("1.3");
});

test("Keep in a clone writes what Set: lists as the project's usual values, and the form stays as it is", async () => {
  const { saves } = start(server());
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await press("Keep as holiday's usual values");

  expect(JSON.parse(saves[0]!).defaults).toEqual({ "imgtool resize": { folder: "/data/in", width: 1024 } });
  expect(opened.getByText("Saved.")).toBeDefined();
  expect(setLine(opened)).toBe("Set: folder /data/in (job) · width 1024 (typed)");
});

test("a clone of a job given settings the tool no longer has names them above the form and launches without them", async () => {
  const page = { ...paged(DONE), settings: { folder: "/data/in", width: 640, sharpen: 2 } };
  const { bodies } = start(server({ page }));
  await form();
  const line = screen.getByText(/^The job was given/).textContent;

  await press("Launch at gpu");

  expect(line).toBe("The job was given sharpen. imgtool 1.2 no longer has it: it is left out.");
  expect(JSON.parse(bodies[0]!).given).toEqual({ folder: "/data/in", width: 640 });
});

test("a clone of a job given only settings the tool has shows no such line", async () => {
  start(server());
  await form();

  expect(screen.queryByText(/no longer has/)).toBeNull();
});
