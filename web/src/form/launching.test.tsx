import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { RESIZE } from "../../test/described.ts";
import { answer, job, PAGE, projects, row, serve, streams, tool, hide } from "../../test/server.ts";
import { LONG } from "../api.ts";
import App from "../App.tsx";
import { LOST } from "./launch.ts";
import type { Description, Launched, ProjectList, Slurm, Tooled } from "../types.ts";

type Launching = (body: string, init: RequestInit) => Response | Promise<Response>;

const RESIZING = row(["resize"], { help: "Resize every image in a folder.", description: RESIZE });
const THUMBS = row(["thumbs"], { help: "Make thumbnails of the images in a folder.", description: RESIZE });

const HOLIDAY: ProjectList = projects({
  projects: {
    ...projects().projects,
    holiday: {
      format: 1,
      roots: [],
      locations: {
        gpu: { kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] },
        here: { kind: "local", setup: [] },
      },
      defaults: {},
      ai_destructive: false,
    },
  },
});

// What the faked server answers, read at each request, so a test can change it.
type Server = { tools: Tooled[]; projects: ProjectList };

function start(
  launching: Launching,
  hash = "#/run/default/imgtool/resize",
  server: Server = { tools: [tool({ commands: [RESIZING] })], projects: projects() },
) {
  window.history.replaceState(null, "", hash);
  const bodies: string[] = [];
  // What each check sent; the server here answers none.
  const checks: string[] = [];
  const asked = serve((url, init) => {
    if (url.pathname === "/api/check") {
      checks.push(String(init?.body));
    }
    if (url.pathname === "/api/jobs" && init?.method === "POST") {
      expect(new Headers(init.headers).get("content-type")).toBe("application/json");
      bodies.push(String(init.body));
      return launching(String(init.body), init);
    }
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: server.tools });
    }
    if (url.pathname === "/api/projects") {
      return answer(server.projects);
    }
    return undefined;
  });
  const view = render(<App page={PAGE} />);
  return { asked, bodies, checks, view };
}

function started(patch: Partial<Launched> = {}): Response {
  return answer({ job: job({ state: "queued", message: "starting" }), existing: false, notices: [], ...patch }, 201);
}

// Launches held on their way until the test answers them, the first first.
function held() {
  const waiting: ((response: Response) => void)[] = [];
  const launching: Launching = () => new Promise<Response>((resolve) => waiting.push(resolve));
  const answered = (response: Response) => act(async () => waiting.shift()!(response));
  return { launching, answered };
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

async function launch(name: string | RegExp = /^Launch at /) {
  await act(async () => {
    fireEvent.click(button(name));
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

test("Runs at offers the project's locations in its order, the first chosen; the line beside says what it saves, and Launch names it", async () => {
  start(() => started(), "#/run/holiday/imgtool/resize", { tools: [tool({ commands: [RESIZING] })], projects: HOLIDAY });
  const opened = await form();
  const select = opened.getByRole("combobox", { name: "Runs at" }) as HTMLSelectElement;
  const line = () => document.getElementById(select.getAttribute("aria-describedby")!)!.textContent;
  const first = [[...select.options].map((option) => option.value), select.value, line(), button(/^Launch at /).textContent];

  fireEvent.change(select, { target: { value: "here" } });

  expect(first).toEqual([["gpu", "here"], "gpu", "slurm · partition gpu · cpus 8", "Launch at gpu"]);
  expect([select.value, line(), button(/^Launch at /).textContent]).toEqual([
    "here",
    "local · this machine",
    "Launch at here",
  ]);
});

test("with here the project's only location, the line beside it says how to run elsewhere", async () => {
  start(() => started());
  const opened = await form();
  const select = opened.getByRole("combobox", { name: "Runs at" });

  expect(document.getElementById(select.getAttribute("aria-describedby")!)!.textContent).toBe(
    "local · this machine · add a location to the project to run elsewhere",
  );
});

test("Launch sends the key, where it runs, the command, the version, what is set and the name, and reads Launching… until it answers", async () => {
  const { launching, answered } = held();
  const { bodies } = start(launching, "#/run/holiday/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: HOLIDAY,
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  type(opened.getByRole("textbox", { name: "Width" }), "1024.0");
  type(opened.getByRole("textbox", { name: "Job name" }), "holiday d16");

  await launch();
  const waiting = [button("Launching…").disabled, button("Check").disabled];
  await answered(started());

  expect(waiting).toEqual([true, true]);
  expect(bodies).toHaveLength(1);
  expect(bodies[0]).toMatch(/^\{"key":"[0-9a-f]{32}","project":"holiday","location":"gpu","app":"imgtool",/);
  expect(bodies[0]).toContain(',"given":{"folder":"/data/in","width":1024.0},"name":"holiday d16"}');
  expect(JSON.parse(bodies[0]!)).toMatchObject({ words: ["resize"], version: "1.2" });
  expect(window.location.hash).toBe("#/job/20261119-140212-8c97");
});

test("an empty name is not sent, and a name takes at most 200 characters", async () => {
  const { bodies } = start(() => started());
  const opened = await form();
  const name = opened.getByRole("textbox", { name: "Job name" }) as HTMLInputElement;

  await launch();

  expect(name.maxLength).toBe(200);
  expect(opened.getByText("optional")).toBeDefined();
  expect("name" in JSON.parse(bodies[0]!)).toBe(false);
});

test("a launch that gets no answer says so and keeps its key: sent again, it sends the same key; once answered, the next launch has a new one", async () => {
  const answers = [answer({ error: "the server is stopping" }, 503), started(), started()];
  const { bodies } = start(() => answers.shift()!);
  await form();

  await launch();
  const said = screen.getByText(LOST).className;
  await launch();
  const gone = screen.queryByText(LOST);
  go("#/run/default/imgtool/resize");
  await form();
  await launch();

  const keys = bodies.map((body) => JSON.parse(body).key);
  expect(said).toContain("text-waiting");
  expect(gone).toBeNull();
  expect(keys[0]).toBe(keys[1]);
  expect(keys[2]).not.toBe(keys[1]);
});

test("a launch that got no answer says so whenever the tab keeps its key and none is on its way: back at the form and after a reload, until the next answer", async () => {
  const { launching, answered } = held();
  const first = start(launching);
  await form();
  await launch();
  await answered(answer({ error: "the server is stopping" }, 503));
  const said = screen.queryByText(LOST) !== null;
  go("#/tools");
  go("#/run/default/imgtool/resize");
  await form();
  const back = screen.queryByText(LOST) !== null;
  first.view.unmount();
  start(launching);
  await form();
  const reloaded = screen.queryByText(LOST) !== null;
  await launch();
  const sending = screen.queryByText(LOST);
  await answered(answer({ error: "project default cannot be read" }, 404));

  expect([said, back, reloaded]).toEqual([true, true, true]);
  expect(sending).toBeNull();
  expect(screen.getByRole("alert").textContent).toBe("project default cannot be read");
  expect(screen.queryByText(LOST)).toBeNull();
});

test("the tab keeps the key only while its launch waits for an answer", async () => {
  const { launching, answered } = held();
  const { bodies } = start(launching);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Job name" }), "first");
  const kept = () => JSON.parse(window.sessionStorage.getItem("launches")!)['["imgtool","resize"]'];
  const before = kept();

  await launch();
  const waiting = kept();
  await answered(started());

  expect(before).toEqual({ name: "first", location: null, key: null, given: false, changes: {} });
  expect(waiting).toEqual({ name: "first", location: "here", key: JSON.parse(bodies[0]!).key, given: false, changes: {} });
  expect(kept()).toEqual({ name: "first", location: "here", key: null, given: false, changes: {} });
});

test("after a reload while Launching… shows, the button stands again and sends what was sent, with the same key", async () => {
  const { launching } = held();
  const first = start(launching, "#/run/holiday/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: HOLIDAY,
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "640");
  type(opened.getByRole("textbox", { name: "Job name" }), "again");
  fireEvent.change(opened.getByRole("combobox", { name: "Runs at" }), { target: { value: "here" } });
  await launch();
  first.view.unmount();

  const second = start(() => started(), "#/run/holiday/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: HOLIDAY,
  });
  await form();
  const standing = button(/^Launch at /);
  const label = [standing.textContent, standing.disabled];
  await launch();

  expect(label).toEqual(["Launch at here", false]);
  expect(second.bodies).toEqual(first.bodies);
});

test("a kept location the project no longer has falls back to its first", async () => {
  window.sessionStorage.setItem(
    "launches",
    JSON.stringify({ '["imgtool","resize"]': { name: "", location: "gone", key: null, given: false, changes: {} } }),
  );
  start(() => started(), "#/run/holiday/imgtool/resize", { tools: [tool({ commands: [RESIZING] })], projects: HOLIDAY });
  const opened = await form();

  expect((opened.getByRole("combobox", { name: "Runs at" }) as HTMLSelectElement).value).toBe("gpu");
  expect(button(/^Launch at /).textContent).toBe("Launch at gpu");
});

test("a launch the tool refuses puts its problems on their settings, as a check does", async () => {
  start(() =>
    answer(
      {
        error: "the tool refuses these settings",
        problems: [{ path: ["width"], kind: "greater_than_equal", message: "Input should be greater than or equal to 100" }],
      },
      422,
    ),
  );
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "50");

  await launch();

  expect(opened.getByRole("alert").textContent).toBe("The tool refuses these settings: 1 problem, at width.");
  expect(opened.getByRole("textbox", { name: "Width" }).getAttribute("aria-invalid")).toBe("true");
  expect(window.location.hash).toBe("#/run/default/imgtool/resize");
});

test("another refusal is its sentence above the buttons, grey once a setting changes", async () => {
  start(() => answer({ error: "project default has no location named 'gpu'" }, 404));
  const opened = await form();

  await launch();
  const said = screen.getByRole("alert");
  const fresh = [said.textContent, said.className.includes("text-failed")];
  type(opened.getByRole("textbox", { name: "Width" }), "640");

  expect(fresh).toEqual(["project default has no location named 'gpu'", true]);
  expect(screen.getByRole("alert").textContent).toBe(
    "project default has no location named 'gpu' · from before your change",
  );
});

test("a launch answered after a change of Project has its problems from before the change", async () => {
  const { launching, answered } = held();
  start(launching, "#/run/default/imgtool/resize", { tools: [tool({ commands: [RESIZING] })], projects: HOLIDAY });
  const opened = await form();
  await launch();

  fireEvent.change(opened.getByRole("combobox", { name: "Project of this job" }), { target: { value: "holiday" } });
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  await answered(
    answer({ error: "the tool refuses these settings", problems: [{ path: ["folder"], kind: "missing", message: "Field required" }] }, 422),
  );

  expect(opened.getByText("Field required").parentElement!.textContent).toBe("Field required · from before your change");
});

test("a tool changed since the form was prepared: its sentence and a button that prepares the form again, keeping what still fits", async () => {
  const newer: Description = {
    ...RESIZE,
    schema: {
      ...RESIZE.schema,
      properties: {
        folder: (RESIZE.schema["properties"] as { [key: string]: unknown })["folder"],
        width: (RESIZE.schema["properties"] as { [key: string]: unknown })["width"],
        height: { default: 600, title: "Height", type: "integer" },
      },
    },
    settings: { folder: RESIZE.settings["folder"]!, width: RESIZE.settings["width"]!, height: { ...RESIZE.settings["width"]!, keys: ["height"] } },
  };
  const server: Server = { tools: [tool({ commands: [RESIZING] })], projects: projects() };
  const sentence = "imgtool is 1.3 now; the form was prepared for 1.2";
  const answers = [() => answer({ error: sentence }, 409), () => started()];
  const { asked, bodies } = start(() => {
    server.tools = [tool({ version: "1.3", commands: [row(["resize"], { help: "Resize.", description: newer })] })];
    return answers.shift()!();
  }, "#/run/default/imgtool/resize", server);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "640");
  const tools = () => asked.filter((url) => url.pathname === "/api/tools").length;
  const before = tools();

  await launch();
  const kept = [opened.queryByRole("textbox", { name: "Out" }) !== null, opened.queryByRole("textbox", { name: "Height" })];
  fireEvent.click(await screen.findByRole("button", { name: "Prepare the form for 1.3" }));
  const prepared = [
    opened.queryByRole("textbox", { name: "Out" }),
    opened.queryByRole("textbox", { name: "Height" }) !== null,
    (opened.getByRole("textbox", { name: "Width" }) as HTMLInputElement).value,
    screen.queryByText(sentence),
  ];
  await launch();

  expect(tools()).toBe(before + 1);
  expect(kept).toEqual([true, null]);
  expect(prepared).toEqual([null, true, "640", null]);
  expect(JSON.parse(bodies[1]!)).toMatchObject({ version: "1.3", given: { width: 640 } });
});

test("Launch is off where Check is off: text the page cannot send", async () => {
  start(() => started());
  const opened = await form();

  type(opened.getByRole("textbox", { name: "Width" }), "0,5");

  expect([button("Check").disabled, button(/^Launch at /).disabled]).toEqual([true, true]);
});

test("a launch refused after its form was left is a band above the open place; Back to the form shows its problems there", async () => {
  const { launching, answered } = held();
  start(launching);
  await form();
  await launch();
  go("#/tools");

  await answered(
    answer(
      {
        error: "the tool refuses these settings",
        problems: [{ path: ["folder"], kind: "missing", message: "Field required" }],
      },
      422,
    ),
  );
  const band = screen.getByText(/was not launched/).parentElement!;
  const said = band.textContent;
  fireEvent.click(within(band).getByRole("button", { name: "Back to the form" }));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const opened = await form();

  expect(said).toBe("imgtool resize was not launched: the tool refuses these settings.Back to the form");
  expect(window.location.hash).toBe("#/run/default/imgtool/resize");
  expect(screen.queryByText(/was not launched/)).toBeNull();
  expect(opened.getByText("Field required").parentElement!.textContent).toBe("Field required");
  expect(opened.getByRole("textbox", { name: "Folder" }).getAttribute("aria-invalid")).toBe("true");
});

test("a launch that started a job after its form was left opens nothing, and a band of an earlier launch goes", async () => {
  const { launching, answered } = held();
  start(launching, "#/run/default/imgtool/resize", { tools: [tool({ commands: [RESIZING, THUMBS] })], projects: projects() });
  await form();
  await launch();
  go("#/tools");
  await answered(answer({ error: "project default cannot be read" }, 409));
  const band = screen.queryByText(/imgtool resize was not launched/) !== null;
  go("#/run/default/imgtool/thumbs");
  await form("Form of imgtool thumbs");
  await launch();
  go("#/projects");
  const standing = screen.queryByText(/imgtool resize was not launched/) !== null;

  await answered(started({ job: job({ state: "queued", message: "starting", words: ["thumbs"] }) }));

  expect([band, standing]).toEqual([true, true]);
  expect(window.location.hash).toBe("#/projects");
  expect(screen.queryByText(/was not launched/)).toBeNull();
});

test("a launch's answer reaches the form of its own command: a refusal heard while another command's form is open is a band, and leaves that form as it was", async () => {
  const { launching, answered } = held();
  start(launching, "#/run/default/imgtool/resize", { tools: [tool({ commands: [RESIZING, THUMBS] })], projects: projects() });
  await form();
  await launch();
  go("#/run/default/imgtool/thumbs");
  const thumbs = await form("Form of imgtool thumbs");

  await answered(
    answer({ error: "the tool refuses these settings", problems: [{ path: ["folder"], kind: "missing", message: "Field required" }] }, 422),
  );

  expect(screen.getByText(/was not launched/).textContent).toBe("imgtool resize was not launched: the tool refuses these settings.");
  expect(thumbs.queryByRole("alert")).toBeNull();
  expect(thumbs.getByRole("textbox", { name: "Folder" }).getAttribute("aria-invalid")).toBeNull();
});

test("a launch's answer reaches the form of its own command: a job started while another command's form is open leaves the tab on that form", async () => {
  const { launching, answered } = held();
  start(launching, "#/run/default/imgtool/resize", { tools: [tool({ commands: [RESIZING, THUMBS] })], projects: projects() });
  await form();
  await launch();
  go("#/run/default/imgtool/thumbs");
  await form("Form of imgtool thumbs");

  await answered(started());

  expect(window.location.hash).toBe("#/run/default/imgtool/thumbs");
  expect(screen.queryByText(/was not launched/)).toBeNull();
});

test("an answer makes a new key while the form stays open: a launch refused for its key is followed by one with another", async () => {
  const bodies: string[] = [];
  const answers = [
    () => answer({ error: "the server is stopping" }, 503),
    () => answer({ error: `the key ${JSON.parse(bodies[0]!).key} launched job 20261119-140212-8c97 with other settings` }, 409),
    () => started(),
  ];
  start((body) => {
    bodies.push(body);
    return answers.shift()!();
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "640");
  await launch();
  type(opened.getByRole("textbox", { name: "Width" }), "1024");
  await launch();
  await launch();

  const keys = bodies.map((body) => JSON.parse(body).key);
  expect(keys[1]).toBe(keys[0]);
  expect(keys[2]).not.toBe(keys[1]);
});

test("a launch sends the version the form was prepared for, not one installed since", async () => {
  const server: Server = { tools: [tool({ commands: [RESIZING] })], projects: projects() };
  const { bodies } = start(() => {
    server.tools = [tool({ version: "1.3", commands: [RESIZING] })];
    return answer({ error: "project default cannot be read: x" }, 409);
  }, "#/run/default/imgtool/resize", server);
  await form();

  await launch();
  await launch();

  expect(bodies.map((body) => JSON.parse(body).version)).toEqual(["1.2", "1.2"]);
});

test("a launch waits 75 s for its answer: one not answered by then got none, and one answered just before is taken", async () => {
  vi.useFakeTimers();
  const waiting: ((response: Response) => void)[] = [];
  start((_body, init) =>
    new Promise<Response>((resolve, reject) => {
      waiting.push(resolve);
      init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    }),
  );
  await act(() => vi.advanceTimersByTimeAsync(0));

  await launch();
  await act(() => vi.advanceTimersByTimeAsync(LONG));
  const lost = screen.queryByText(LOST) !== null;
  await launch();
  await act(() => vi.advanceTimersByTimeAsync(LONG - 1));
  const sending = button("Launching…").disabled;
  await act(async () => waiting[1]!(started()));

  expect([lost, sending]).toEqual([true, true]);
  expect(window.location.hash).toBe("#/job/20261119-140212-8c97");
});

test("a launch that got no answer after its form was left is a band too; back at the form, it says so there", async () => {
  const { launching, answered } = held();
  start(launching);
  await form();
  await launch();
  go("#/");

  await answered(answer({ error: "the server is stopping" }, 503));
  const said = screen.getByText(/got no answer/).parentElement!.textContent;
  fireEvent.click(screen.getByRole("button", { name: "Back to the form" }));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  await form();

  expect(said).toBe("imgtool resize got no answer to its launch.Back to the form");
  expect(screen.getByText(LOST)).toBeDefined();
});

test("a launch the server does not let in shows the tab's sentence", async () => {
  start(() => answer({ error: "this address is no longer valid" }, 401));
  await form();

  await launch();

  expect(screen.getByText(/This tab is not let in/)).toBeDefined();
  expect(button(/^Launch at /).disabled).toBe(true);
});

test("a launch that started a job opens its page, the launch's notices in amber on its Overview until the tab leaves the job", async () => {
  const launched = job({ state: "queued", message: "starting" });
  const notice = { path: ["out"], control: ["folder"], message: 'out is dropped: it counts only when folder is "x", and folder is "y"' };
  window.history.replaceState(null, "", "#/run/default/imgtool/resize");
  serve((url, init) => {
    if (url.pathname === "/api/jobs" && init?.method === "POST") {
      return started({ job: launched, notices: [notice] });
    }
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [launched] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: [tool({ commands: [RESIZING] })] });
    }
    if (url.pathname === "/api/projects") {
      return answer(projects());
    }
    if (url.pathname === `/api/jobs/${launched.id}/log`) {
      return answer({ run: 1, from: 0, offset: 0, size: 0, text: "" });
    }
    if (url.pathname === `/api/jobs/${launched.id}`) {
      return answer({
        job: launched,
        record: {
          format: 1,
          id: launched.id,
          run: 1,
          key: "k1",
          by: null,
          name: null,
          project: "default",
          app: "imgtool",
          words: ["resize"],
          version: "1.2",
          marks: [],
          location: { name: "here", kind: "local" },
          outputs: {},
          launched: launched.launched,
          scheduler_id: null,
          state: null,
        },
        settings: {},
        status: [],
        result: null,
        places: [{ place: "job", path: `/home/ana/.X/jobs/${launched.id}` }],
      });
    }
    return undefined;
  });
  render(<App page={PAGE} />);
  await form();

  await launch();
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const noticed = await screen.findByRole("region", { name: "Notices" });
  const said = noticed.textContent;
  const amber = within(noticed).getByText(notice.message).className.includes("text-waiting");
  go(`#/job/${launched.id}/log`);
  go(`#/job/${launched.id}`);
  const kept = (await screen.findByRole("region", { name: "Notices" })).textContent;
  go("#/");
  go(`#/job/${launched.id}`);
  await screen.findByRole("region", { name: "Details" });

  expect([said, kept, amber]).toEqual([notice.message, notice.message, true]);
  expect(screen.queryByRole("region", { name: "Notices" })).toBeNull();
});

test("a launch answered as its form is left keeps no key in the tab, so the next launch has a new one", async () => {
  let resolve: (response: Response) => void = () => {};
  const { bodies } = start(
    () =>
      new Promise<Response>((done) => {
        resolve = done;
      }),
  );
  await form();
  await launch();
  const kept = () => JSON.parse(window.sessionStorage.getItem("launches")!)['["imgtool","resize"]'].key;
  const waiting = kept();

  // The answer and the job's page it opens are rendered at once, as a
  // browser may do: the form is gone before its effects run.
  await act(async () => {
    resolve(started());
    while (!window.location.hash.startsWith("#/job/")) {
      await Promise.resolve();
    }
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });

  expect(waiting).toBe(JSON.parse(bodies[0]!).key);
  expect(kept()).toBeNull();
});

// The fold that changes the chosen location for one job.
function fold() {
  return within(screen.getByRole("group", { name: "Change gpu for this job" }));
}

test("Change gpu for this job opens the location's settings, what the project saves as their defaults, grey", async () => {
  start(() => started(), "#/run/holiday/imgtool/resize", { tools: [tool({ commands: [RESIZING] })], projects: HOLIDAY });
  const opened = await form();
  const head = opened.getByRole("button", { name: "Change gpu for this job" });

  const closed = [head.getAttribute("aria-expanded"), screen.queryByRole("group", { name: "Change gpu for this job" })];
  fireEvent.click(head);

  expect(closed).toEqual(["false", null]);
  expect(head.getAttribute("aria-expanded")).toBe("true");
  const partition = fold().getByRole("textbox", { name: "Partition" }) as HTMLInputElement;
  const cpus = fold().getByRole("textbox", { name: "Cpus" }) as HTMLInputElement;
  expect([partition.value, cpus.value]).toEqual(["gpu", "8"]);
  expect(cpus.className).toContain("text-ink-muted");
  const words = fold()
    .getAllByText(/^default /)
    .map((each) => each.textContent);
  expect(words).toEqual([
    "default gpu",
    "default 8",
    "default nothing",
    "default nothing",
    "default nothing",
    "default []",
    "default []",
  ]);
  expect(fold().queryByRole("button", { name: /^reset / })).toBeNull();
  fireEvent.click(head);
  expect(screen.queryByRole("group", { name: "Change gpu for this job" })).toBeNull();
});

test("a location of this machine changes for one job only the lines it runs before the tool, sent as the launch's changes", async () => {
  const { bodies } = start(() => started(), "#/run/holiday/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: HOLIDAY,
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  fireEvent.change(opened.getByRole("combobox", { name: "Runs at" }), { target: { value: "here" } });

  fireEvent.click(opened.getByRole("button", { name: "Change here for this job" }));
  const here = within(screen.getByRole("group", { name: "Change here for this job" }));
  const lines = within(here.getByRole("group", { name: "Before the tool" }));
  const shown = [here.queryByRole("textbox", { name: "Partition" }), lines.queryByText("No lines.") !== null];
  fireEvent.click(lines.getByRole("button", { name: "Add a line" }));
  type(lines.getByRole("textbox", { name: "Before the tool, line 1" }), "module load cuda");
  await launch();

  expect(shown).toEqual([null, true]);
  expect(here.getByText("Lines of shell the job runs before the tool starts, one per line, such as module load cuda.")).toBeTruthy();
  expect(JSON.parse(bodies[0]!)).toMatchObject({ location: "here", location_changes: { setup: ["module load cuda"] } });
});

test("a line added before the tool and left empty is no change, and is not sent", async () => {
  const { bodies } = start(() => started(), "#/run/holiday/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: HOLIDAY,
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  fireEvent.change(opened.getByRole("combobox", { name: "Runs at" }), { target: { value: "here" } });

  fireEvent.click(opened.getByRole("button", { name: "Change here for this job" }));
  const lines = within(within(screen.getByRole("group", { name: "Change here for this job" })).getByRole("group", { name: "Before the tool" }));
  fireEvent.click(lines.getByRole("button", { name: "Add a line" }));
  await launch();

  expect(JSON.parse(bodies[0]!)).not.toHaveProperty("location_changes");
});

test("what is set for one job goes with the launch as its changes and nowhere else; while set, the fold stays open", async () => {
  const { checks, bodies } = start(() => started(), "#/run/holiday/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: HOLIDAY,
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this job" }));
  fireEvent.change(fold().getByRole("combobox", { name: "Time Minutes" }), { target: { value: "a number" } });
  type(fold().getByRole("textbox", { name: "Time Minutes" }), "120.0");

  const head = screen.getByText("Change gpu for this job", { selector: "span" });
  const set = screen.getByText("Set:").parentElement!.textContent;
  await act(async () => {
    fireEvent.click(button("Check"));
  });
  await launch();

  expect([head.tagName, screen.queryByRole("button", { name: "Change gpu for this job" })]).toEqual(["SPAN", null]);
  expect(set).toBe("Set: folder /data/in (typed)");
  expect(JSON.parse(bodies[0]!)).toMatchObject({ location: "gpu", location_changes: { time_minutes: 120 } });
  expect(bodies[0]).toContain('"location_changes":{"time_minutes":120.0}');
  expect(JSON.parse(bodies[0]!).given).toEqual({ folder: "/data/in" });
  expect(checks.map((each) => JSON.parse(each))).toEqual([{ app: "imgtool", words: ["resize"], given: { folder: "/data/in" } }]);
});

test("a change reset gives the saved value back, and the fold its head", async () => {
  const { bodies } = start(() => started(), "#/run/holiday/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: HOLIDAY,
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this job" }));
  type(fold().getByRole("textbox", { name: "Cpus" }), "16");

  fireEvent.click(fold().getByRole("button", { name: /^reset / }));
  const shown = [
    (fold().getByRole("textbox", { name: "Cpus" }) as HTMLInputElement).value,
    screen.getByRole("button", { name: "Change gpu for this job" }).getAttribute("aria-expanded"),
  ];
  await launch();

  expect(shown).toEqual(["8", "true"]);
  expect(JSON.parse(bodies[0]!)).not.toHaveProperty("location_changes");
});

test("a change emptied in the fold sets nothing, and its kind chosen again and typed in is sent", async () => {
  const { bodies } = start(() => started(), "#/run/holiday/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: HOLIDAY,
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this job" }));
  const partition = fold().getByRole("textbox", { name: "Partition" }) as HTMLInputElement;
  partition.focus();

  type(partition, "gpu2");
  type(partition, "");
  const emptied = [
    partition.value,
    partition.isConnected && document.activeElement === partition,
    screen.getByRole("button", { name: "Change gpu for this job" }).getAttribute("aria-expanded"),
    fold().getByText("Partition").parentElement!.textContent,
  ];
  await launch();
  go("#/run/holiday/imgtool/resize");
  await form();
  fireEvent.click(screen.getByRole("button", { name: "Change gpu for this job" }));
  fireEvent.change(fold().getByRole("combobox", { name: "Partition" }), { target: { value: "nothing" } });
  fireEvent.change(fold().getByRole("combobox", { name: "Partition" }), { target: { value: "text" } });
  type(fold().getByRole("textbox", { name: "Partition" }), "big");
  await launch();

  expect(emptied).toEqual(["", true, "true", "Partitiondefault gpu"]);
  expect(JSON.parse(bodies[0]!)).not.toHaveProperty("location_changes");
  expect(JSON.parse(bodies[1]!)).toMatchObject({ location: "gpu", location_changes: { partition: "big" } });
});

test("the changes are kept in the tab for the location they were made for, after a reload too", async () => {
  const server = { tools: [tool({ commands: [RESIZING] })], projects: HOLIDAY };
  const first = start(() => started(), "#/run/holiday/imgtool/resize", server);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this job" }));
  type(fold().getByRole("textbox", { name: "Cpus" }), "16");
  first.view.unmount();
  cleanup();

  const second = start(() => started(), "#/run/holiday/imgtool/resize", server);
  await form();
  const kept = (fold().getByRole("textbox", { name: "Cpus" }) as HTMLInputElement).value;
  fireEvent.change(screen.getByRole("combobox", { name: "Runs at" }), { target: { value: "here" } });
  await launch();

  expect(kept).toBe("16");
  expect(JSON.parse(second.bodies[0]!)).toMatchObject({ location: "here" });
  expect(JSON.parse(second.bodies[0]!)).not.toHaveProperty("location_changes");
});

test("the changes are kept for the project they were made for: another project's gpu shows none and sends none, and the first's are there again", async () => {
  const work: Slurm = { kind: "slurm", partition: "big", cpus: 2, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] };
  const two: ProjectList = {
    ...HOLIDAY,
    projects: { ...HOLIDAY.projects, work: { format: 1, roots: [], locations: { gpu: work }, defaults: {}, ai_destructive: false } },
  };
  const { bodies } = start(() => started(), "#/run/holiday/imgtool/resize", { tools: [tool({ commands: [RESIZING] })], projects: two });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this job" }));
  type(fold().getByRole("textbox", { name: "Cpus" }), "16");

  go("#/run/work/imgtool/resize");
  await form();
  const other = [
    screen.getByRole("button", { name: "Change gpu for this job" }).getAttribute("aria-expanded"),
    screen.queryByRole("group", { name: "Change gpu for this job" }),
  ];
  await launch();
  go("#/run/holiday/imgtool/resize");
  await form();

  expect(other).toEqual(["false", null]);
  expect(JSON.parse(bodies[0]!)).toMatchObject({ project: "work", location: "gpu" });
  expect(JSON.parse(bodies[0]!)).not.toHaveProperty("location_changes");
  expect((fold().getByRole("textbox", { name: "Cpus" }) as HTMLInputElement).value).toBe("16");
});

test("a change that cannot be sent is named above the buttons, a link to its box; Launch is off and Check is not", async () => {
  start(() => started(), "#/run/holiday/imgtool/resize", { tools: [tool({ commands: [RESIZING] })], projects: HOLIDAY });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this job" }));
  const cpus = fold().getByRole("textbox", { name: "Cpus" });
  type(cpus, "0,5");

  const link = screen.getByRole("link", { name: "gpu, Cpus" });
  fireEvent.click(link);

  expect(link.parentElement!.textContent).toBe("gpu, Cpus: 0,5 is not a number");
  expect([button(/^Launch at /).disabled, button("Check").disabled]).toEqual([true, false]);
  expect(document.activeElement).toBe(cpus);
});

test("a change the server refuses is its sentence above the buttons, from before an edit of the changes", async () => {
  start(() => answer({ error: "location gpu: cpus: Input should be greater than or equal to 1" }, 400), "#/run/holiday/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: HOLIDAY,
  });
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  fireEvent.click(opened.getByRole("button", { name: "Change gpu for this job" }));
  type(fold().getByRole("textbox", { name: "Cpus" }), "0");

  await launch();
  const said = screen.getByRole("alert").textContent;
  type(fold().getByRole("textbox", { name: "Cpus" }), "2");

  expect(said).toBe("location gpu: cpus: Input should be greater than or equal to 1");
  expect(screen.getByRole("alert").textContent).toBe(
    "location gpu: cpus: Input should be greater than or equal to 1 · from before your change",
  );
});

// -- what a launch would replace ----------------------------------------------------

const REPLACED = [
  { kind: "file", setting: "out", path: "/data/big/a.png", said: "out: the file /data/big/a.png" },
  { kind: "job", setting: "out", path: "/data/big/a.png", said: "out: /data/big/a.png, the output of job 20261119-140212-8c97, which has not ended" },
];

function replaces(): Response {
  return answer(
    {
      error: "the launch would replace what is there: out: the file /data/big/a.png; out: /data/big/a.png, the output of job 20261119-140212-8c97, which has not ended",
      replaced: REPLACED,
    },
    409,
  );
}

test("a launch that would replace what exists lists it under the button, which reads Replace and launch and sends overwrite", async () => {
  const { launching, answered } = held();
  const { bodies, asked } = start(launching);
  const opened = await form();
  const launcher = button(/^Launch at /);
  launcher.focus();

  await launch();
  launcher.blur();
  await answered(replaces());
  const listed = within(opened.getByRole("list", { name: "Replaced" }))
    .getAllByRole("listitem")
    .map((each) => each.textContent);
  const line = opened.getByText("Launching replaces what is there:").closest("[role=alert]");
  const focused = document.activeElement;
  const tools = asked.filter((url) => url.pathname === "/api/tools").length;
  await launch("Replace and launch");
  await answered(started());

  expect(listed).toEqual(REPLACED.map((each) => each.said));
  expect(line).not.toBeNull();
  expect(focused).toBe(launcher);
  expect(tools).toBe(1);
  expect(JSON.parse(bodies[0]!)).not.toHaveProperty("overwrite");
  expect(JSON.parse(bodies[1]!)).toMatchObject({ app: "imgtool", overwrite: true });
  expect(JSON.parse(bodies[1]!).key).not.toBe(JSON.parse(bodies[0]!).key);
  expect(window.location.hash).toBe("#/job/20261119-140212-8c97");
});

test("a setting changed after a launch was asked about takes the list away, and Launch is plain again", async () => {
  const { bodies } = start(() => replaces());
  const opened = await form();
  await launch();
  const before = button("Replace and launch").textContent;
  type(opened.getByRole("textbox", { name: "Width" }), "1024");

  const list = opened.queryByRole("list", { name: "Replaced" });
  await launch();

  expect(before).toBe("Replace and launch");
  expect(list).toBeNull();
  expect(JSON.parse(bodies[1]!)).not.toHaveProperty("overwrite");
});

test("another location chosen after a launch was asked about takes the list away", async () => {
  start(() => replaces(), "#/run/holiday/imgtool/resize", { tools: [tool({ commands: [RESIZING] })], projects: HOLIDAY });
  const opened = await form();
  await launch();
  const asked = opened.queryByRole("list", { name: "Replaced" });

  fireEvent.change(opened.getByRole("combobox", { name: "Runs at" }), { target: { value: "here" } });

  expect(asked).not.toBeNull();
  expect(opened.queryByRole("list", { name: "Replaced" })).toBeNull();
  expect(button(/^Launch at here$/)).toBeDefined();
});

// The projects with a usual value of resize's output.
function usually(out: string): ProjectList {
  const listed = projects();
  return projects({ projects: { default: { ...listed.projects["default"]!, defaults: { "imgtool resize": { out } } } } });
}

// The tab hidden and seen again, the projects read again as it is.
async function seenAgain() {
  await act(async () => hide(true));
  await act(async () => hide(false));
}

test("a usual value changed meanwhile, the projects read again, takes the list away: the plain launch is sent, without overwrite", async () => {
  const server: Server = { tools: [tool({ commands: [RESIZING] })], projects: usually("small") };
  const { bodies, asked } = start(() => replaces(), "#/run/default/imgtool/resize", server);
  const opened = await form();
  await launch();
  const before = opened.queryByRole("list", { name: "Replaced" });
  const reads = asked.filter((url) => url.pathname === "/api/projects").length;

  server.projects = usually("big");
  await seenAgain();
  const list = opened.queryByRole("list", { name: "Replaced" });
  await launch();

  expect(before).not.toBeNull();
  expect(asked.filter((url) => url.pathname === "/api/projects").length).toBeGreaterThan(reads);
  expect(JSON.parse(bodies[0]!).given).toMatchObject({ out: "small" });
  expect(list).toBeNull();
  expect(JSON.parse(bodies[1]!).given).toMatchObject({ out: "big" });
  expect(JSON.parse(bodies[1]!)).not.toHaveProperty("overwrite");
});

test("the usual values as they were, the projects read again, keep the list: Replace and launch sends the first request with overwrite", async () => {
  const server: Server = { tools: [tool({ commands: [RESIZING] })], projects: usually("small") };
  const { bodies, asked } = start(() => replaces(), "#/run/default/imgtool/resize", server);
  await form();
  await launch();
  const reads = asked.filter((url) => url.pathname === "/api/projects").length;

  server.projects = usually("small");
  await seenAgain();
  await launch("Replace and launch");

  const [first, second] = bodies.map((each) => JSON.parse(each) as Record<string, unknown>);
  expect(asked.filter((url) => url.pathname === "/api/projects").length).toBeGreaterThan(reads);
  expect(second).toEqual({ ...first, key: second!["key"], overwrite: true });
});

test("a launch asked about after its form was left is a band, and back at the form its sentence with Launch plain", async () => {
  const { launching, answered } = held();
  start(launching);
  await form();
  await launch();
  go("#/tools");

  await answered(replaces());
  const band = screen.getByText(/was not launched/).textContent;
  fireEvent.click(button("Back to the form"));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const opened = await form();

  expect(band).toBe(
    "imgtool resize was not launched: the launch would replace what is there: out: the file /data/big/a.png; out: /data/big/a.png, the output of job 20261119-140212-8c97, which has not ended.",
  );
  expect(opened.getByRole("alert").textContent).toMatch(/^the launch would replace what is there: /);
  expect(opened.queryByRole("list", { name: "Replaced" })).toBeNull();
  expect(button(/^Launch at /)).toBeDefined();
});

test("a 409 that lists nothing to replace is a refusal as before: its sentence, and the tools read again", async () => {
  const { asked } = start(() => answer({ error: "the key k1 launched job x with other settings" }, 409));
  const opened = await form();

  await launch();

  expect(opened.getByRole("alert").textContent).toBe("the key k1 launched job x with other settings");
  expect(opened.queryByRole("list", { name: "Replaced" })).toBeNull();
  expect(asked.filter((url) => url.pathname === "/api/tools").length).toBe(2);
});

test("choosing another Runs at location marks a prior refusal as from before your change", async () => {
  const two = projects({
    projects: {
      default: {
        ...projects().projects["default"]!,
        locations: {
          here: { kind: "local", setup: [] },
          gpu: { kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] },
        },
      },
    },
  });
  start(() => answer({ error: "scheduler refused" }, 500), "#/run/default/imgtool/resize", {
    tools: [tool({ commands: [RESIZING] })],
    projects: two,
  });
  const opened = await form();

  await launch();
  expect(opened.getByRole("alert").textContent).toBe("scheduler refused");

  fireEvent.change(opened.getByRole("combobox", { name: "Runs at" }), { target: { value: "gpu" } });
  expect(opened.getByRole("alert").textContent).toBe("scheduler refused · from before your change");
});
