import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { CONNECT, RESIZE } from "../test/described.ts";
import { answer, FakeObserver, FakeSource, hide, job, measured, PAGE, projects, row, serve, streams, tool, widths } from "../test/server.ts";
import App from "./App.tsx";
import { RUNS_AGAIN } from "./form/filled.ts";
import { againName } from "./form/kept.ts";
import { LOST_AGAIN } from "./form/launch.ts";
import type { JobPage, Launched, ProjectList, Summary, Tooled } from "./types.ts";

const ID = "20261119-140212-8c97";

const FAILED = job({
  name: "holiday d16",
  run: 2,
  project: "holiday",
  location: "gpu",
  kind: "slurm",
  scheduler_id: "98765",
  state: "failed",
  message: "exit status 1",
  ended: "2026-11-19T14:09:40Z",
});

const RESIZING = row(["resize"], { help: "Resize every image in a folder.", description: RESIZE });
const CLEAN = row(["clean"], { help: "Delete the resized images.", marks: ["destructive"], description: RESIZE });
const CONNECTING = row(["connect"], { help: "Connect to a server.", description: CONNECT });

const HOLIDAY: ProjectList = projects({
  projects: {
    ...projects().projects,
    holiday: {
      format: 1,
      roots: ["/data"],
      locations: {
        gpu: { kind: "slurm", partition: "gpu", cpus: 4, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] },
        here: { kind: "local", setup: [] },
      },
      defaults: { "imgtool resize": { width: 320, out: "big" } },
      ai_destructive: false,
    },
  },
});

function paged(summary: Summary, patch: Partial<JobPage> = {}): JobPage {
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
    ...patch,
  };
}

type Restarting = (body: string) => Response | Promise<Response>;

// What the faked server answers, read at each request, so a test can change it.
type Server = { jobs: Summary[]; page: JobPage; tools: Tooled[]; projects: ProjectList; restart: Restarting };

function server(patch: Partial<Server> = {}): Server {
  return {
    jobs: [FAILED],
    page: paged(FAILED),
    tools: [tool({ commands: [RESIZING, CLEAN] })],
    projects: HOLIDAY,
    restart: () => restarted(),
    ...patch,
  };
}

// The job at its next run, queued, as a run again that started it leaves it.
const THIRD: Summary = { ...FAILED, run: 3, state: "queued", message: "starting", ended: null };

// The answer of a run again that started the job's next run, as the server
// gives it: 200, the job queued at its next run.
function restarted(patch: Partial<Launched> = {}): Response {
  return answer({ job: THIRD, existing: false, notices: [], ...patch });
}

function start(held: Server, hash = `#/job/${ID}/again`) {
  window.history.replaceState(null, "", hash);
  const bodies: string[] = [];
  const checks: string[] = [];
  const asked = serve((url, init) => {
    const method = init?.method ?? "GET";
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: held.jobs });
    }
    if (url.pathname === "/api/check" && method === "POST") {
      checks.push(String(init?.body));
      return answer({ ok: true, notices: [] });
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
    if (url.pathname === `/api/jobs/${ID}/restart` && method === "POST") {
      expect(new Headers(init?.headers).get("content-type")).toBe("application/json");
      bodies.push(String(init?.body));
      return held.restart(String(init?.body));
    }
    if (url.pathname === `/api/jobs/${ID}/log`) {
      return answer({ run: held.page.job.run, from: 0, offset: 0, size: 0, text: "" });
    }
    if (url.pathname === `/api/jobs/${ID}`) {
      return answer(held.page);
    }
    return undefined;
  });
  const view = render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
  return { asked, bodies, checks, view };
}

// Run agains held on their way until the test answers them, the first first.
function held() {
  const waiting: ((response: Response) => void)[] = [];
  const restart: Restarting = () => new Promise<Response>((resolve) => waiting.push(resolve));
  const answered = (response: Response) => act(async () => waiting.shift()!(response));
  return { restart, answered };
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

async function runAgain() {
  await act(async () => {
    fireEvent.click(button(/^Run again$|^Running again…$/));
  });
}

// The line of the form's foot that lists what is set.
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

test("under 640 px Check and Run again stand in the bar fixed to the bottom of the window, the head's Run again above it", async () => {
  widths(true);
  measured();
  start(server());
  await form();

  const bar = FakeObserver.watched() as HTMLElement;
  expect(within(bar).getAllByRole("button").map((each) => each.textContent)).toEqual(["Check", "Run again"]);
  expect(bar.contains(screen.getByRole("link", { name: "Run again" }))).toBe(false);
});

test("under 640 px a change to the run's location that cannot be sent is named in the bar, a link to its box", async () => {
  widths(true);
  measured();
  start(server());
  const opened = await form();
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this run" }));
  type(within(opened.getByRole("group", { name: "Change gpu for this run" })).getByRole("textbox", { name: "Cpus" }), "0,5");

  const bar = within(FakeObserver.watched() as HTMLElement);
  expect(bar.getByRole("link", { name: "gpu, Cpus" }).parentElement!.textContent).toBe("gpu, Cpus: 0,5 is not a number");
  expect(bar.getByRole("button", { name: "Run again" })).toHaveProperty("disabled", true);
});

test("an ended job's head has Run again, which opens the screen that runs it again; a job that has not ended has none", async () => {
  const running = job();
  start(server(), `#/job/${ID}`);
  const header = (await screen.findByRole("heading", { level: 1 })).closest("header")!;
  const link = within(header).getByRole("link", { name: "Run again" });
  const href = link.getAttribute("href");
  cleanup();
  start(server({ jobs: [running], page: paged(running) }), `#/job/${ID}`);
  const other = (await screen.findByRole("heading", { level: 1 })).closest("header")!;

  expect(href).toBe(`#/job/${ID}/again`);
  expect(within(other).queryByRole("link", { name: "Run again" })).toBeNull();
  expect(within(other).getByRole("button", { name: "Stop" })).toBeDefined();
});

test("the screen is the job's head, its crumbs grown by Run again, and under it the form filled from the job's own settings", async () => {
  start(server());
  const opened = await form();
  const header = screen.getByRole("heading", { level: 1 }).closest("header")!;

  expect(within(header).getByRole("navigation", { name: "Breadcrumb" }).textContent).toBe(`Jobs${ID}Run again`);
  expect(within(header).getByRole("link", { name: ID }).getAttribute("href")).toBe(`#/job/${ID}`);
  expect(within(header).getByRole("heading", { level: 1 }).textContent).toBe("imgtool resize · holiday d16");
  expect(within(header).getByRole("link", { name: "Run again", current: "page" })).toBeDefined();
  expect(screen.queryByRole("navigation", { name: "Job" })).toBeNull();
  expect(opened.getByText(RUNS_AGAIN)).toBeDefined();
  expect((opened.getByRole("textbox", { name: "Folder" }) as HTMLInputElement).value).toBe("/data/in");
  expect((opened.getByRole("textbox", { name: "Width" }) as HTMLInputElement).value).toBe("640");
  expect(opened.getAllByText("set ·")).toHaveLength(2);
  expect(setLine(opened)).toBe("Set: folder /data/in (run 2) · width 640 (run 2)");
  expect(opened.queryByRole("combobox", { name: "Project of this job" })).toBeNull();
  expect(opened.queryByRole("textbox", { name: "Job name" })).toBeNull();
  expect(opened.getByText("Runs at gpu, as before")).toBeDefined();
  expect(opened.queryByRole("combobox", { name: "Runs at" })).toBeNull();
  expect(opened.getByRole("button", { name: "Check" })).toBeDefined();
  expect(opened.getByRole("button", { name: "Run again" })).toBeDefined();
  expect(opened.queryByRole("button", { name: /^Keep as / })).toBeNull();
  expect(opened.queryByText(/^Changed from run/)).toBeNull();
});

test("Run again unedited sends its key and the version alone, reads Running again… until it answers, then opens the job's Overview with the check's notices", async () => {
  const notice = { path: ["out"], control: ["folder"], message: "out is dropped" };
  const { restart, answered } = held();
  const { bodies } = start(server({ restart }));
  await form();

  await runAgain();
  const waiting = [button("Running again…").disabled, button("Check").disabled];
  // The server tells the stream of the new run before it answers.
  act(() => FakeSource.last().emit("job", THIRD));
  await answered(restarted({ notices: [notice] }));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const noticed = await screen.findByRole("region", { name: "Notices" });

  expect(waiting).toEqual([true, true]);
  expect(bodies).toHaveLength(1);
  expect(bodies[0]).toMatch(/^\{"key":"[0-9a-f]{32}","version":"1\.2"\}$/);
  expect(window.location.hash).toBe(`#/job/${ID}`);
  expect(within(noticed).getByText("out is dropped").className).toContain("text-waiting");
  expect(screen.getByRole("navigation", { name: "Job" })).toBeDefined();
});

// The job run again from its screen into run 3, answered there with a notice,
// whose Overview then shows it, and run 3 ended as the stream tells it.
async function noticedAtThird(held: Server, answered: (response: Response) => Promise<void>) {
  await form();
  await runAgain();
  act(() => FakeSource.last().emit("job", THIRD));
  await answered(restarted({ notices: [{ path: ["out"], control: ["folder"], message: "out is dropped" }] }));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const shown = (await screen.findByRole("region", { name: "Notices" })).textContent;
  const ended = { ...THIRD, state: "failed" as const, message: "exit status 1", ended: "2026-11-19T14:20:00Z" };
  held.jobs = [ended];
  held.page = paged(ended);
  act(() => FakeSource.last().emit("job", ended));
  return shown;
}

test("a run's notices show under that run only: a later run again answered after its screen was left shows none of them", async () => {
  const { restart, answered } = held();
  const data = server({ restart });
  start(data);
  const shown = await noticedAtThird(data, answered);
  go(`#/job/${ID}/again`);
  type((await form()).getByRole("textbox", { name: "Width" }), "1024");
  await runAgain();
  go(`#/job/${ID}`);
  const fourth = { ...THIRD, run: 4 };
  data.jobs = [fourth];
  data.page = paged(fourth);
  act(() => FakeSource.last().emit("job", fourth));
  await answered(restarted({ job: fourth }));

  expect(shown).toBe("out is dropped");
  expect(await screen.findByText(/^run 4 · /)).toBeDefined();
  expect(screen.queryByRole("region", { name: "Notices" })).toBeNull();
});

test("a run's notices show under that run only: a run again made elsewhere shows none of them", async () => {
  const { restart, answered } = held();
  const data = server({ restart });
  start(data);
  const shown = await noticedAtThird(data, answered);
  const fourth = { ...THIRD, run: 4 };
  data.jobs = [fourth];
  data.page = paged(fourth);
  act(() => FakeSource.last().emit("job", fourth));

  expect(shown).toBe("out is dropped");
  expect(await screen.findByText(/^run 4 · /)).toBeDefined();
  expect(screen.queryByRole("region", { name: "Notices" })).toBeNull();
});

test("a setting changed is named against the run the job is at, and Run again then sends the settings as the form gives them", async () => {
  const { bodies } = start(server());
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  const changed = opened.getByText(/^Changed from run/).textContent;
  const set = setLine(opened);
  fireEvent.click(opened.getAllByRole("button", { name: /^reset / })[0]!);
  const reset = opened.getByText(/^Changed from run/).textContent;

  await runAgain();

  expect(changed).toBe("Changed from run 2: width 640 → 1024");
  expect(set).toBe("Set: folder /data/in (run 2) · width 1024 (typed)");
  expect(reset).toBe("Changed from run 2: folder /data/in → (not given) · width 640 → 1024");
  expect(JSON.parse(bodies[0]!)).toMatchObject({ version: "1.2", given: { width: 1024 } });
  expect(bodies[0]).toContain('"given":{"width":1024}');
});

test("Run again with one setting edited sends every setting the form gives, those left as the job had them too", async () => {
  const { bodies } = start(server());
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  await runAgain();

  expect(JSON.parse(bodies[0]!).given).toEqual({ folder: "/data/in", width: 1024 });
});

test("a value typed back to the job's names nothing as changed, and Run again sends no settings", async () => {
  const { bodies } = start(server());
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  const named = opened.getByText(/^Changed from run/).textContent;
  type(opened.getByRole("textbox", { name: "Width" }), "640.0");
  const back = opened.queryByText(/^Changed from run/);

  await runAgain();

  expect(named).toBe("Changed from run 2: width 640 → 1024");
  expect(back).toBeNull();
  expect("given" in JSON.parse(bodies[0]!)).toBe(false);
});

test("a setting that holds a secret is filled with what the job was given there: Set: lists it as the run's, Check sends it, and an edit of another setting keeps it", async () => {
  const connected = { ...FAILED, app: "formtool", words: ["connect"] };
  const page = paged(connected, { settings: { server: { port: 9000 }, login: { user: "ana" } } });
  const { bodies, checks } = start(server({ jobs: [connected], page, tools: [tool({ name: "formtool", commands: [CONNECTING] })] }));
  const opened = await form("Form of formtool connect");
  const user = (opened.getByRole("textbox", { name: "User" }) as HTMLInputElement).value;
  const set = setLine(opened);
  const needed = opened.queryByText("Needed:");
  await act(async () => {
    fireEvent.click(button("Check"));
  });
  type(opened.getByRole("textbox", { name: "Port" }), "9001");
  const changed = opened.getByText(/^Changed from run/).textContent;

  await runAgain();

  expect(user).toBe("ana");
  expect(set).toBe('Set: server {"port":9000} (run 2) · login {"user":"ana"} (run 2)');
  expect(needed).toBeNull();
  expect(JSON.parse(checks[0]!).given).toEqual({ server: { port: 9000 }, login: { user: "ana" } });
  expect(changed).toBe('Changed from run 2: server {"port":9000} → {"port":9001}');
  expect(JSON.parse(bodies[0]!).given).toEqual({ server: { port: 9001 }, login: { user: "ana" } });
});

test("a destructive job's screen shows its arm box empty, and Run again stays off until its words are typed", async () => {
  const cleaning = { ...FAILED, words: ["clean"], marks: ["destructive"] };
  const { bodies } = start(server({ jobs: [cleaning], page: paged(cleaning) }));
  const opened = await form("Form of imgtool clean");
  const box = opened.getByRole("textbox", { name: /^Type clean to arm/ }) as HTMLInputElement;
  const before = [box.value, button("Run again").disabled];
  type(box, "clean");

  await runAgain();

  expect(opened.getByText("This command can delete or overwrite what it is given.")).toBeDefined();
  expect(before).toEqual(["", true]);
  expect(bodies).toHaveLength(1);
});

test("Change gpu for this run shows the location as the job used it; what is set there goes as the run's location changes, and no setting with it", async () => {
  const { bodies } = start(server());
  const opened = await form();
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this run" }));
  const fold = within(opened.getByRole("group", { name: "Change gpu for this run" }));
  const defaults = [fold.getByText("default 8"), fold.getByText("default 120")].length;
  type(fold.getByRole("textbox", { name: "Cpus" }), "16");

  await runAgain();

  expect(defaults).toBe(2);
  expect(JSON.parse(bodies[0]!)).toEqual({ key: JSON.parse(bodies[0]!).key, version: "1.2", location_changes: { cpus: 16 } });
});

test("a run again that started while its screen is open lets go of the screen's drafts and its location's changes", async () => {
  start(server());
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this run" }));
  type(within(opened.getByRole("group", { name: "Change gpu for this run" })).getByRole("textbox", { name: "Cpus" }), "16");
  const kept = () => [
    JSON.parse(window.sessionStorage.getItem("drafts")!)[againName(ID)],
    JSON.parse(window.sessionStorage.getItem("launches")!)[againName(ID)],
  ];
  const before = kept();

  await runAgain();
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));

  expect(before[0].typed).toEqual({ width: { kind: "text", text: "1024" } });
  expect(before[1].changes.holiday.gpu.map(([name]: [string]) => name)).toEqual(["cpus"]);
  expect(window.location.hash).toBe(`#/job/${ID}`);
  expect(kept()).toEqual([
    { typed: {}, cleared: {} },
    { name: "", location: null, key: null, given: false, changes: {} },
  ]);
});

test("a job that ran on this machine changes for its run only the lines it ran before the tool, as it ran them", async () => {
  const local = { ...FAILED, location: "here", kind: "local", scheduler_id: null };
  const page = paged(local);
  page.record.location = { name: "here", kind: "local", setup: ["module load cuda"] };
  start(server({ jobs: [local], page }));
  const opened = await form();

  fireEvent.click(opened.getByRole("button", { name: "Change here for this run" }));
  const fold = within(opened.getByRole("group", { name: "Change here for this run" }));

  expect(opened.getByText("Runs at here, as before")).toBeDefined();
  const lines = within(fold.getByRole("group", { name: "Before the tool" }));
  expect((lines.getByRole("textbox", { name: "Before the tool, line 1" }) as HTMLInputElement).value).toBe("module load cuda");
  expect(fold.getAllByRole("textbox")).toHaveLength(1);
});

test("a tool installed since at another version: a line above the form, which is the tool's now, and Run again sends that version", async () => {
  const { bodies } = start(server({ tools: [tool({ version: "1.3", commands: [RESIZING] })] }));
  const opened = await form();
  const line = screen.getByText("imgtool is 1.3 now; the job ran with 1.2.");
  const above = line.compareDocumentPosition(opened.getByRole("heading", { level: 2 })) & Node.DOCUMENT_POSITION_FOLLOWING;

  await runAgain();

  expect(above).toBeTruthy();
  expect(JSON.parse(bodies[0]!)).toMatchObject({ version: "1.3" });
});

test("a tool installed again while the screen is open: Run again sends the version the form was prepared for, and after Prepare the form for 1.3 the new one", async () => {
  const sentence = "imgtool is 1.3 now; the form was prepared for 1.2";
  const answers = [() => answer({ error: sentence }, 409), () => answer({ error: sentence }, 409), () => restarted()];
  const data = server();
  data.restart = () => {
    data.tools = [tool({ version: "1.3", commands: [RESIZING, CLEAN] })];
    return answers.shift()!();
  };
  const { bodies } = start(data);
  await form();

  await runAgain();
  const offered = await screen.findByRole("button", { name: "Prepare the form for 1.3" });
  await runAgain();
  fireEvent.click(button("Prepare the form for 1.3"));
  await runAgain();

  expect(offered).toBeDefined();
  expect(bodies.map((body) => JSON.parse(body).version)).toEqual(["1.2", "1.2", "1.3"]);
  expect(window.location.hash).toBe(`#/job/${ID}`);
});

test("a command the tools no longer serve, or a tool that cannot be described, shows New job's sentence and no form", async () => {
  const held = server({ tools: [tool({ commands: [CLEAN] })] });
  start(held);
  const gone = (await screen.findByRole("region", { name: "Form of imgtool resize" })).textContent;
  cleanup();
  held.tools = [tool({ error: "describe ended with status 1", commands: [] })];
  start(held);
  const broken = (await screen.findByRole("region", { name: "Form of imgtool resize" })).textContent;

  expect(gone).toBe("imgtool resize is not a command the server serves.");
  expect(broken).toBe("not described: describe ended with status 1");
  expect(screen.queryByRole("button", { name: "Run again" })).toBeNull();
});

test("a run again the tool refuses puts its problems on their settings; another refusal is its sentence above the buttons", async () => {
  const refusals = [
    answer({ error: "the tool refuses these settings", problems: [{ path: ["width"], kind: "greater_than_equal", message: "Input should be greater than or equal to 100" }] }, 422),
    answer({ error: `job ${ID} is running; only a job that has ended runs again` }, 409),
  ];
  start(server({ restart: () => refusals.shift()! }));
  const opened = await form();

  await runAgain();
  const counted = opened.getByText(/^The tool refuses these settings/).textContent;
  const under = opened.getByText("Input should be greater than or equal to 100");
  await runAgain();

  expect(counted).toBe("The tool refuses these settings: 1 problem, at width.");
  expect(under).toBeDefined();
  expect(opened.getByText(`job ${ID} is running; only a job that has ended runs again`)).toBeDefined();
});

test("a run again that gets no answer says so and keeps its key: sent again, the same key; once answered, the next has a new one", async () => {
  const refusal = `job ${ID} is running; only a job that has ended runs again`;
  const answers = [answer({ error: "the server is stopping" }, 503), answer({ error: refusal }, 409), restarted()];
  const { bodies } = start(server({ restart: () => answers.shift()! }));
  await form();

  await runAgain();
  const said = screen.getByText(LOST_AGAIN).className;
  await runAgain();
  const refused = screen.getByRole("alert").textContent;
  await runAgain();

  const keys = bodies.map((body) => JSON.parse(body).key);
  expect(said).toContain("text-waiting");
  expect(keys[0]).toBe(keys[1]);
  expect(refused).toBe(refusal);
  expect(keys[2]).not.toBe(keys[1]);
  expect(window.location.hash).toBe(`#/job/${ID}`);
});

test("after a run again that sent no settings got no answer, the next with nothing changed sends none again and lands on the run the first made", async () => {
  const answers = [answer({ error: "the server is stopping" }, 503), restarted({ existing: true })];
  const { bodies } = start(server({ restart: () => answers.shift()! }));
  await form();

  await runAgain();
  await runAgain();

  expect(bodies).toHaveLength(2);
  expect(bodies[0]).toMatch(/^\{"key":"[0-9a-f]{32}","version":"1\.2"\}$/);
  expect(bodies[1]).toBe(bodies[0]);
  expect(window.location.hash).toBe(`#/job/${ID}`);
});

test("after a run again that sent the settings got no answer, the next sends them whole under its key, a change typed back and a reload too: the server refuses it, and the next has a new key", async () => {
  const sent: string[] = [];
  const answers: Restarting[] = [
    () => Promise.reject(new TypeError("Failed to fetch")),
    (body) =>
      answer({ error: `the key ${JSON.parse(body).key} restarted job ${ID} with other settings; give the restart a key of its own` }, 409),
    () => restarted(),
  ];
  const held = server({
    restart: (body) => {
      sent.push(body);
      return answers.shift()!(body);
    },
  });
  const first = start(held);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  await runAgain();
  const lost = screen.queryByText(LOST_AGAIN) !== null;
  type(opened.getByRole("textbox", { name: "Width" }), "640");
  const named = opened.queryByText(/^Changed from run/);
  first.view.unmount();
  start(held);
  await form();
  await runAgain();
  const refused = screen.getByRole("alert").textContent;
  await runAgain();

  const [lostBody, again, next] = sent.map((body) => JSON.parse(body) as { key: string; given?: unknown });
  expect(lost).toBe(true);
  expect(named).toBeNull();
  expect(lostBody!.given).toEqual({ folder: "/data/in", width: 1024 });
  expect(again).toEqual({ key: lostBody!.key, version: "1.2", given: { folder: "/data/in", width: 640 } });
  expect(refused).toBe(`the key ${lostBody!.key} restarted job ${ID} with other settings; give the restart a key of its own`);
  expect(next!.key).not.toBe(lostBody!.key);
  expect("given" in next!).toBe(false);
  expect(window.location.hash).toBe(`#/job/${ID}`);
});

test("a run again answered after its screen was left is a band above the open place, and Back to the form shows its answer there", async () => {
  const { restart, answered } = held();
  start(server({ restart }));
  await form();
  await runAgain();
  go("#/tools");

  await answered(answer({ error: `job ${ID} is running; only a job that has ended runs again` }, 409));
  const band = screen.getByText(/was not run again/).textContent;
  fireEvent.click(button("Back to the form"));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const opened = await form();

  expect(band).toBe(`imgtool resize was not run again: job ${ID} is running; only a job that has ended runs again.`);
  expect(window.location.hash).toBe(`#/job/${ID}/again`);
  expect(opened.getByRole("alert").textContent).toBe(`job ${ID} is running; only a job that has ended runs again`);
});

test("a run again that started lets go of the screen's drafts, also where the screen was left before it was answered", async () => {
  const { restart, answered } = held();
  start(server({ restart }));
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  const kept = () => JSON.parse(window.sessionStorage.getItem("drafts")!)[againName(ID)];
  const typed = kept().typed;
  await runAgain();
  go("#/tools");

  await answered(restarted());

  expect(typed).toEqual({ width: { kind: "text", text: "1024" } });
  expect(kept()).toEqual({ typed: {}, cleared: {} });
  expect(JSON.parse(window.sessionStorage.getItem("launches")!)[againName(ID)]).toEqual({
    name: "",
    location: null,
    key: null,
    given: false,
    changes: {},
  });
});

test("the screen of a job whose project the server no longer serves shows the form, and the server's refusal when it is sent", async () => {
  start(server({ projects: projects(), restart: () => answer({ error: "no project is named 'holiday'" }, 404) }));
  const opened = await form();

  await runAgain();

  expect(opened.getByRole("alert").textContent).toBe("no project is named 'holiday'");
});

test("while the tools and the projects are on their way, the screen says so in grey", async () => {
  window.history.replaceState(null, "", `#/job/${ID}/again`);
  const page = paged(FAILED);
  serve((url) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [FAILED] });
    }
    if (url.pathname === `/api/jobs/${ID}`) {
      return answer(page);
    }
    if (url.pathname === `/api/jobs/${ID}/log`) {
      return answer({ run: 2, from: 0, offset: 0, size: 0, text: "" });
    }
    return new Promise<Response>(() => {});
  });
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));

  expect(await screen.findByText("Reading the tools from the server…")).toBeDefined();
  expect(screen.getByText("Reading the projects from the server…")).toBeDefined();
});

// -- what a run again would replace -----------------------------------------------

const REPLACED = [
  { kind: "run", setting: null, path: `/home/ana/.X/jobs/${ID}`, said: "run 2's log, status and result, made with imgtool 1.1" },
  { kind: "folder", setting: "out", path: "/data/big", said: "out: the folder /data/big and what it holds" },
];

function replaces(): Response {
  return answer(
    {
      error: "the run again would replace what is there: run 2's log, status and result, made with imgtool 1.1; out: the folder /data/big and what it holds",
      replaced: REPLACED,
    },
    409,
  );
}

test("a run again that would replace what exists lists it under the button, which reads Replace and run again and sends overwrite", async () => {
  const { restart, answered } = held();
  const { bodies } = start(server({ restart }));
  const opened = await form();
  const run = button("Run again");
  run.focus();

  await runAgain();
  // A browser takes the focus from a button that is switched off.
  run.blur();
  await answered(replaces());
  const listed = within(opened.getByRole("list", { name: "Replaced" }))
    .getAllByRole("listitem")
    .map((each) => each.textContent);
  const line = opened.getByText("Running again replaces what is there:");
  const focused = document.activeElement;
  await act(async () => {
    fireEvent.click(button("Replace and run again"));
  });
  await answered(restarted());

  expect(listed).toEqual(REPLACED.map((each) => each.said));
  expect(line.closest("[role=alert]")).not.toBeNull();
  expect(focused).toBe(run);
  expect(bodies).toHaveLength(2);
  expect(JSON.parse(bodies[0]!)).not.toHaveProperty("overwrite");
  expect(JSON.parse(bodies[1]!)).toMatchObject({ version: "1.2", overwrite: true });
  expect(JSON.parse(bodies[1]!).key).not.toBe(JSON.parse(bodies[0]!).key);
});

test("a setting changed after a run again was asked about takes the list away, and the next asks again without overwrite", async () => {
  const { bodies } = start(server({ restart: () => replaces() }));
  const opened = await form();
  await runAgain();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  const list = opened.queryByRole("list", { name: "Replaced" });
  const plain = button("Run again").textContent;
  await runAgain();

  expect(list).toBeNull();
  expect(plain).toBe("Run again");
  expect(JSON.parse(bodies[1]!)).not.toHaveProperty("overwrite");
  expect(opened.getByRole("list", { name: "Replaced" })).toBeDefined();
});

test("the project's usual values changed meanwhile, the projects read again, keep the list of a run again: the job's settings are what it sends, and Replace and run again sends the first request with overwrite", async () => {
  const held = server({ restart: () => replaces() });
  const { bodies, asked } = start(held);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  await runAgain();
  const reads = asked.filter((url) => url.pathname === "/api/projects").length;

  held.projects = projects({
    projects: { ...HOLIDAY.projects, holiday: { ...HOLIDAY.projects["holiday"]!, defaults: { "imgtool resize": { width: 100, out: "small" } } } },
  });
  await act(async () => hide(true));
  await act(async () => hide(false));
  const list = opened.queryByRole("list", { name: "Replaced" });
  await act(async () => {
    fireEvent.click(button("Replace and run again"));
  });

  const [first, second] = bodies.map((each) => JSON.parse(each) as Record<string, unknown>);
  expect(asked.filter((url) => url.pathname === "/api/projects").length).toBeGreaterThan(reads);
  expect(list).not.toBeNull();
  expect(first).toMatchObject({ given: { folder: "/data/in", width: 1024 } });
  expect(second).toEqual({ ...first, key: second!["key"], overwrite: true });
});

test("a run again asked about after its screen was left is a band, and back at the form its sentence with Run again plain", async () => {
  const { restart, answered } = held();
  start(server({ restart }));
  await form();
  await runAgain();
  go("#/tools");

  await answered(replaces());
  const band = screen.getByText(/was not run again/).textContent;
  fireEvent.click(button("Back to the form"));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const opened = await form();

  expect(band).toBe(
    "imgtool resize was not run again: the run again would replace what is there: run 2's log, status and result, made with imgtool 1.1; out: the folder /data/big and what it holds.",
  );
  expect(opened.getByRole("alert").textContent).toMatch(/^the run again would replace what is there: /);
  expect(opened.queryByRole("list", { name: "Replaced" })).toBeNull();
  expect(button("Run again")).toBeDefined();
});

test("under 640 px the list of what a run again replaces stands in the bar with its button", async () => {
  widths(true);
  measured();
  start(server({ restart: () => replaces() }));
  await form();

  await runAgain();
  const bar = FakeObserver.watched() as HTMLElement;

  expect(within(bar).getByRole("list", { name: "Replaced" })).toBeDefined();
  expect(within(bar).getByRole("button", { name: "Replace and run again" })).toBeDefined();
});

// -- settings the tool no longer has ------------------------------------------------

test("a job given a setting the tool no longer has says so above the form; Run again unedited sends the settings without it, the changed line naming it gone", async () => {
  const page = paged(FAILED, { settings: { folder: "/data/in", width: 640, sharpen: 2 } });
  const { bodies } = start(server({ page }));
  const opened = await form();
  const line = screen.getByText(/^The job was given/).textContent;
  const changed = opened.getByText(/^Changed from run/).textContent;

  await runAgain();

  expect(line).toBe("The job was given sharpen. imgtool 1.2 no longer has it: it is left out.");
  expect(changed).toBe("Changed from run 2: sharpen 2 → (gone)");
  expect(JSON.parse(bodies[0]!).given).toEqual({ folder: "/data/in", width: 640 });
});

test("a job given several settings the tool no longer has names them all, and an edit names them beside it", async () => {
  const page = paged(FAILED, { settings: { folder: "/data/in", width: 640, sharpen: 2, mode: "fast" } });
  start(server({ page }));
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  expect(screen.getByText(/^The job was given/).textContent).toBe(
    "The job was given sharpen and mode. imgtool 1.2 no longer has them: they are left out.",
  );
  expect(opened.getByText(/^Changed from run/).textContent).toBe("Changed from run 2: width 640 → 1024 · sharpen 2 → (gone) · mode fast → (gone)");
});

test("a job given only settings the tool has shows no such line, and Run again unedited still sends none", async () => {
  const { bodies } = start(server());
  await form();

  await runAgain();

  expect(screen.queryByText(/no longer has/)).toBeNull();
  expect("given" in JSON.parse(bodies[0]!)).toBe(false);
});
