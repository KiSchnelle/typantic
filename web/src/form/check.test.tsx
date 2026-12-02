import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described, RESIZE } from "../../test/described.ts";
import { answer, FakeSource, hide, PAGE, projects, row, serve, streams, tool } from "../../test/server.ts";
import App from "../App.tsx";
import type { Description, Problem, ProjectList } from "../types.ts";

type Checking = (body: string) => Response | Promise<Response>;

const TRAIN: Description = described(
  {
    ...Object.fromEntries(
      Array.from({ length: 14 }, (_, at) => [`rate_${at}`, { type: "number", default: 0.5, title: `Rate ${at}` }]),
    ),
    epochs: { type: "integer", default: 100, title: "Epochs" },
  },
  {
    ...Object.fromEntries(Array.from({ length: 14 }, (_, at) => [`rate_${at}`, { group: "Hyperparameters" }])),
    epochs: { group: "Run" },
  },
);

const SORT: Description = described({
  keep: { type: "boolean", default: false, title: "Keep", description: "Keep the originals." },
  order: { enum: ["name", "date"], default: "name", title: "Order", description: "How the images are sorted." },
  skip: { default: [], title: "Skip" },
});

function start(checking: Checking, hash = "#/run/default/imgtool/resize", listed: ProjectList = projects()) {
  window.history.replaceState(null, "", hash);
  const bodies: string[] = [];
  const asked = serve((url, init) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({
        tools: [
          tool({ commands: [row(["resize"], { description: RESIZE }), row(["sort"], { description: SORT })] }),
          tool({ name: "formtool", commands: [row(["train"], { description: TRAIN })] }),
        ],
      });
    }
    if (url.pathname === "/api/projects") {
      return answer(listed);
    }
    if (url.pathname === "/api/check") {
      expect(init?.method).toBe("POST");
      expect(new Headers(init?.headers).get("content-type")).toBe("application/json");
      bodies.push(String(init?.body));
      return checking(String(init?.body));
    }
    return undefined;
  });
  render(<App page={PAGE} />);
  return { asked, bodies };
}

function refusing(...problems: Problem[]): Checking {
  return () => answer({ ok: false, problems });
}

async function form(name = "Form of imgtool resize") {
  return within(await screen.findByRole("region", { name }));
}

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
}

async function check() {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
  });
}

// The text of each part a control's aria-describedby names.
function description(control: HTMLElement): string[] {
  return (control.getAttribute("aria-describedby") ?? "")
    .split(" ")
    .filter((id) => id !== "")
    .map((id) => document.getElementById(id)!.textContent!);
}

// Checks held on their way until the test answers them, the first first.
function held() {
  const waiting: ((response: Response) => void)[] = [];
  const checking: Checking = () => new Promise<Response>((resolve) => waiting.push(resolve));
  const answered = (response: Response) => act(async () => waiting.shift()!(response));
  return { checking, answered };
}

// Checks answered in turn, one answer each.
function answering(...answers: (() => Response)[]): Checking {
  return () => answers.shift()!();
}

function project(name: string) {
  const form = within(screen.getByRole("region", { name: /^Form of / }));
  fireEvent.change(form.getByRole("combobox", { name: "Project of this job" }), { target: { value: name } });
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
}

const TWO = projects({
  projects: {
    ...projects().projects,
    holiday: {
      format: 1,
      roots: [],
      locations: { here: { kind: "local", setup: [] } },
      defaults: { "imgtool resize": { width: 50 } },
      ai_destructive: false,
    },
  },
});

const WIDE = "Input should be greater than or equal to 100";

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

test("Check asks the tool with what is set, reads Checking… until it answers, and keeps the focus, marked off and taking no second press", async () => {
  let answered: (response: Response) => void = () => {};
  const { bodies } = start(
    () => new Promise<Response>((resolve) => {
      answered = resolve;
    }),
  );
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Width" }), "1024.0");
  const pressed = screen.getByRole("button", { name: "Check" }) as HTMLButtonElement;
  pressed.focus();

  fireEvent.click(pressed);

  const waiting = (await screen.findByRole("button", { name: "Checking…" })) as HTMLButtonElement;
  const busy = [waiting === pressed, waiting.disabled, waiting.getAttribute("aria-disabled"), document.activeElement === waiting];
  fireEvent.click(waiting);
  expect(busy).toEqual([true, false, "true", true]);
  expect(bodies).toEqual(['{"app":"imgtool","words":["resize"],"given":{"width":1024.0}}']);
  await act(async () => answered(answer({ ok: true, notices: [] })));
  expect(screen.getByRole("button", { name: "Check" })).toBe(pressed);
  expect([pressed.disabled, pressed.getAttribute("aria-disabled"), document.activeElement === pressed]).toEqual([false, null, true]);
});

test("Check sends what Set: lists, a project's usual values among them, one in its box and one as stored", async () => {
  const usual = projects({
    projects: {
      ...projects().projects,
      holiday: {
        format: 1,
        roots: [],
        locations: { here: { kind: "local", setup: [] } },
        defaults: { "imgtool resize": { width: 1024, out: 5 } },
        ai_destructive: false,
      },
    },
  });
  const { bodies } = start(() => answer({ ok: true, notices: [] }), "#/run/holiday/imgtool/resize", usual);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");

  await check();

  expect(screen.getByText("Set:").parentElement!.textContent).toBe(
    "Set: folder /data/in (typed) · width 1024 (usual value of holiday) · out 5 (usual value of holiday)",
  );
  expect(bodies).toEqual(['{"app":"imgtool","words":["resize"],"given":{"folder":"/data/in","width":1024,"out":5}}']);
});

test("a problem stands under its setting, and a line above the form counts it", async () => {
  start(refusing({ path: ["folder"], kind: "missing", message: "Field required" }));
  const opened = await form();

  await check();

  expect(opened.getByRole("alert").textContent).toBe("The tool refuses these settings: 1 problem, at folder.");
  const folder = opened.getByRole("textbox", { name: "Folder" });
  expect(folder.getAttribute("aria-invalid")).toBe("true");
  expect(opened.getByText("Field required")).toBeDefined();
  fireEvent.click(within(opened.getByRole("alert")).getByRole("link", { name: "folder" }));
  expect(document.activeElement).toBe(folder);
});

test("editing a refused setting dims its problem, from before the change", async () => {
  start(refusing({ path: ["width"], kind: "greater_than_equal", message: "Input should be greater than or equal to 100" }));
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  type(opened.getByRole("textbox", { name: "Width" }), "50");
  await check();
  const problem = opened.getByText("Input should be greater than or equal to 100");
  expect(problem.parentElement!.textContent).not.toContain("from before your change");

  type(opened.getByRole("textbox", { name: "Width" }), "500");

  expect(problem.parentElement!.textContent).toContain("from before your change");
  expect(opened.getByRole("textbox", { name: "Width" }).getAttribute("aria-invalid")).toBeNull();
});

test("a setting edited while its check is on its way has the answer's problem dimmed", async () => {
  const { checking, answered } = held();
  const { bodies } = start(checking);
  const opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/in");
  type(opened.getByRole("textbox", { name: "Width" }), "50");
  fireEvent.click(screen.getByRole("button", { name: "Check" }));
  await screen.findByRole("button", { name: "Checking…" });

  type(opened.getByRole("textbox", { name: "Width" }), "500");
  await answered(answer({ ok: false, problems: [{ path: ["width"], kind: "greater_than_equal", message: WIDE }] }));

  expect(JSON.parse(bodies[0]!).given).toEqual({ folder: "/data/in", width: 50 });
  expect(opened.getByText(WIDE).parentElement!.textContent).toBe(`${WIDE} · from before your change`);
  expect(opened.getByRole("textbox", { name: "Width" }).getAttribute("aria-invalid")).toBeNull();
});

test("the accepted sentence is grey where a setting was edited or reset while its check was on its way", async () => {
  const { checking, answered } = held();
  start(checking);
  const opened = await form();
  const said = () => opened.getByText(/^The tool accepts these settings\./).textContent;
  type(opened.getByRole("textbox", { name: "Width" }), "500");
  fireEvent.click(screen.getByRole("button", { name: "Check" }));
  await screen.findByRole("button", { name: "Checking…" });

  type(opened.getByRole("textbox", { name: "Width" }), "50");
  await answered(answer({ ok: true, notices: [] }));
  const edited = said();
  fireEvent.click(screen.getByRole("button", { name: "Check" }));
  await screen.findByRole("button", { name: "Checking…" });
  fireEvent.click(opened.getByRole("button", { name: /^reset / }));
  await answered(answer({ ok: true, notices: [] }));
  const reset = said();

  expect([edited, reset]).toEqual([
    "The tool accepts these settings. · from before your change",
    "The tool accepts these settings. · from before your change",
  ]);
});

test("an answer that comes after a change of Project is marked as from before the change", async () => {
  const { checking, answered } = held();
  const { bodies } = start(checking, "#/run/default/imgtool/resize", TWO);
  const opened = await form();
  fireEvent.click(screen.getByRole("button", { name: "Check" }));
  await screen.findByRole("button", { name: "Checking…" });

  project("holiday");
  await answered(answer({ ok: false, problems: [{ path: ["folder"], kind: "missing", message: "Field required" }] }));

  expect(bodies).toEqual(['{"app":"imgtool","words":["resize"],"given":{}}']);
  expect(opened.getByText("Field required").parentElement!.textContent).toBe(
    "Field required · from before your change",
  );
  expect(opened.getByRole("textbox", { name: "Folder" }).getAttribute("aria-invalid")).toBeNull();
});

test("a change of Project dims every problem and notice under a setting, and marks no box invalid", async () => {
  start(
    answering(
      () =>
        answer({
          ok: false,
          problems: [
            { path: ["folder"], kind: "missing", message: "Field required" },
            { path: ["width"], kind: "greater_than_equal", message: WIDE },
          ],
        }),
      () => answer({ ok: true, notices: [{ path: ["out"], control: ["folder"], message: "dropped: it does not count" }] }),
    ),
    "#/run/holiday/imgtool/resize",
    TWO,
  );
  const opened = await form();
  await check();
  const invalid = () => opened.queryAllByRole("textbox").filter((box) => box.getAttribute("aria-invalid") !== null);
  const before = invalid().length;

  project("default");
  const problems = [opened.getByText("Field required"), opened.getByText(WIDE)].map(
    (each) => each.parentElement!.textContent,
  );
  const after = invalid().length;
  await check();
  project("holiday");
  const notice = opened.getByText("dropped: it does not count").parentElement!.textContent;

  expect([before, after]).toEqual([2, 0]);
  expect(problems).toEqual([
    "Field required · from before your change",
    `${WIDE} · from before your change`,
  ]);
  expect(notice).toBe("dropped: it does not count · from before your change");
});
test("the problems and notices under a box are part of its description, after the setting's own", async () => {
  start(
    answering(
      () =>
        answer({
          ok: false,
          problems: [
            { path: ["folder"], kind: "missing", message: "Field required" },
            { path: ["width"], kind: "greater_than_equal", message: WIDE },
          ],
        }),
      () => answer({ ok: true, notices: [{ path: ["out"], control: ["folder"], message: "dropped: it does not count" }] }),
    ),
  );
  const opened = await form();
  const box = (name: string) => description(opened.getByRole("textbox", { name }));
  const unchecked = [box("Folder"), box("Width"), box("Out")];
  await check();
  const refused = [box("Folder"), box("Width")];
  type(opened.getByRole("textbox", { name: "Width" }), "500");
  const edited = box("Width");
  await check();

  expect(unchecked).toEqual([["Folder with the images."], [], ["Where the resized images go."]]);
  expect(refused).toEqual([["Folder with the images.", "Field required"], [WIDE]]);
  expect(edited).toEqual([`${WIDE} · from before your change`]);
  expect([box("Folder"), box("Out")]).toEqual([
    ["Folder with the images."],
    ["Where the resized images go.", "dropped: it does not count"],
  ]);
});

test("a checkbox and a select are described by their setting's description and what the check says of them", async () => {
  start(
    refusing(
      { path: ["keep"], kind: "bool_parsing", message: "Input should be a valid boolean" },
      { path: ["order"], kind: "enum", message: "Input should be 'name' or 'date'" },
    ),
    "#/run/default/imgtool/sort",
  );
  const opened = await form("Form of imgtool sort");
  const keep = opened.getByRole("checkbox", { name: "Keep" });
  const order = opened.getByRole("combobox", { name: "Order" });
  const unchecked = [description(keep), description(order)];

  await check();

  expect(unchecked).toEqual([["Keep the originals."], ["How the images are sorted."]]);
  expect([description(keep), description(order)]).toEqual([
    ["Keep the originals.", "Input should be a valid boolean"],
    ["How the images are sorted.", "Input should be 'name' or 'date'"],
  ]);
  expect([keep.getAttribute("aria-invalid"), order.getAttribute("aria-invalid")]).toEqual(["true", "true"]);
});

test("settings the tool accepts are said so in green", async () => {
  start(() => answer({ ok: true, notices: [] }));
  await form();

  await check();

  expect(screen.getByText("The tool accepts these settings.").className).toContain("text-done");
});

test("the accepted sentence turns grey once a setting, a reset or the project changes, until the next check", async () => {
  const two = projects({
    projects: {
      ...projects().projects,
      holiday: { format: 1, roots: [], locations: { here: { kind: "local", setup: [] } }, defaults: {}, ai_destructive: false },
    },
  });
  start(() => answer({ ok: true, notices: [] }), "#/run/default/imgtool/resize", two);
  const opened = await form();
  const said = () => opened.getByText(/^The tool accepts these settings\./);
  const fresh = "The tool accepts these settings.";
  const stale = "The tool accepts these settings. · from before your change";
  type(opened.getByRole("textbox", { name: "Width" }), "500");
  await check();
  const accepted = [said().textContent, said().className.includes("text-done")];

  type(opened.getByRole("textbox", { name: "Width" }), "600");
  const edited = [said().textContent, said().className.includes("text-ink-muted")];
  await check();
  const checked = said().textContent;
  fireEvent.click(opened.getByRole("button", { name: /^reset / }));
  const reset = said().textContent;
  await check();
  fireEvent.change(opened.getByRole("combobox", { name: "Project of this job" }), { target: { value: "holiday" } });
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const moved = (await form()).getByText(/^The tool accepts these settings\./).textContent;

  expect(accepted).toEqual([fresh, true]);
  expect(edited).toEqual([stale, true]);
  expect(checked).toBe(fresh);
  expect(reset).toBe(stale);
  expect(moved).toBe(stale);
});

test("a notice stands under its setting, and one that names none above the form", async () => {
  start(() =>
    answer({
      ok: true,
      notices: [
        { path: ["out"], control: ["folder"], message: "dropped: it does not count" },
        { path: ["gone"], control: [], message: "dropped, elsewhere" },
      ],
    }),
  );
  const opened = await form();

  await check();

  const field = (name: string) => opened.getByRole("textbox", { name }).closest(".flex-col")!;
  const notice = opened.getByText("dropped: it does not count").parentElement!;
  expect(field("Out").contains(notice)).toBe(true);
  expect(field("Folder").textContent).not.toContain("dropped: it does not count");
  expect(notice.className).toContain("text-waiting");
  expect(opened.getByText("gone: dropped, elsewhere")).toBeDefined();
});

test("a problem the tool names inside a JSON box stands under the box", async () => {
  start(
    refusing({ path: ["skip", 0], kind: "string_type", message: "Input should be a valid string" }),
    "#/run/default/imgtool/sort",
  );
  const opened = await form("Form of imgtool sort");

  await check();

  const box = opened.getByRole("textbox", { name: "Skip" });
  expect(box.tagName).toBe("TEXTAREA");
  expect(description(box)).toEqual(["Input should be a valid string"]);
  expect(opened.getByRole("alert").textContent).toBe("The tool refuses these settings: 1 problem, at skip.0.");
  expect(opened.getByRole("link", { name: "skip.0" }).getAttribute("href")).toBe(`#${box.id}`);
});

test("problems whose path names no setting are held in the line above the form", async () => {
  start(
    refusing(
      { path: [], kind: "value_error", message: "Value error, folder and out are the same" },
      { path: ["width"], kind: "int_parsing", message: "not a whole number" },
      { path: ["height"], kind: "extra_forbidden", message: "Extra inputs are not permitted" },
    ),
  );
  const opened = await form();

  await check();

  const line = opened.getByRole("alert");
  expect(line.textContent).toBe(
    "The tool refuses these settings: 3 problems, at width." +
      "Value error, folder and out are the same" +
      "height: Extra inputs are not permitted",
  );
});

test("a problem opens the folded section of its setting", async () => {
  start(refusing({ path: ["rate_9"], kind: "k", message: "too large" }), "#/run/default/formtool/train");
  const opened = await form("Form of formtool train");
  expect(opened.getByRole("button", { name: /^Hyperparameters/ }).getAttribute("aria-expanded")).toBe("false");

  await check();

  expect(opened.getByRole("button", { name: /^Hyperparameters/ }).getAttribute("aria-expanded")).toBe("true");
  expect(opened.getByText("too large")).toBeDefined();
});

test("a notice opens the folded section of its setting, as a problem does", async () => {
  start(
    () => answer({ ok: true, notices: [{ path: ["rate_9"], control: ["epochs"], message: "dropped: it does not count" }] }),
    "#/run/default/formtool/train",
  );
  const opened = await form("Form of formtool train");
  expect(opened.getByRole("button", { name: /^Hyperparameters/ }).getAttribute("aria-expanded")).toBe("false");

  await check();

  expect(opened.getByRole("button", { name: /^Hyperparameters/ }).getAttribute("aria-expanded")).toBe("true");
  expect(opened.getByText("dropped: it does not count")).toBeDefined();
});

test("a refusal of the server is its sentence above the button", async () => {
  start(() => answer({ error: "imgtool resize cannot be used: a model error" }, 409));
  await form();

  await check();

  expect(screen.getByText("imgtool resize cannot be used: a model error")).toBeDefined();
});

test("a refusal of the server turns grey once a setting or the project changes, until the next check", async () => {
  const sentence = "the request body holds a number beyond a float's range";
  start(() => answer({ error: sentence }, 400), "#/run/default/imgtool/resize", TWO);
  const opened = await form();
  const said = () => {
    const line = screen.getByRole("alert");
    return [line.textContent, ["text-failed", "text-ink-muted"].filter((tone) => line.className.includes(tone))];
  };
  type(opened.getByRole("textbox", { name: "Width" }), "1e999");
  await check();
  const refused = said();

  type(opened.getByRole("textbox", { name: "Width" }), "1e9");
  const edited = said();
  await check();
  const again = said();
  project("holiday");
  const moved = said();

  const stale = `${sentence} · from before your change`;
  expect([refused, edited, again, moved]).toEqual([
    [sentence, ["text-failed"]],
    [stale, ["text-ink-muted"]],
    [sentence, ["text-failed"]],
    [stale, ["text-ink-muted"]],
  ]);
});

test("text the page cannot send turns Check off", async () => {
  start(() => answer({ ok: true, notices: [] }));
  const opened = await form();

  type(opened.getByRole("textbox", { name: "Width" }), "0,5");

  expect((screen.getByRole("button", { name: "Check" }) as HTMLButtonElement).disabled).toBe(true);
});

test("a check the server does not let in shows the tab's sentence and turns Check off", async () => {
  start(() => answer({ error: "this address is no longer valid" }, 401));
  await form();

  await check();

  expect(screen.getByText(/This tab is not let in/)).toBeDefined();
  expect((screen.getByRole("button", { name: "Check" }) as HTMLButtonElement).disabled).toBe(true);
});

test("a check that gets no answer leaves the form, and every mark, as it was", async () => {
  start(
    answering(
      () => answer({ error: "the server is stopping" }, 503),
      () => answer({ ok: false, problems: [{ path: ["width"], kind: "greater_than_equal", message: WIDE }] }),
      () => answer({ error: "the server is stopping" }, 503),
    ),
  );
  const opened = await form();
  await check();
  const unanswered = opened.queryByRole("alert");
  type(opened.getByRole("textbox", { name: "Width" }), "50");
  await check();
  type(opened.getByRole("textbox", { name: "Width" }), "500");

  await check();

  expect(unanswered).toBeNull();
  expect(opened.getByRole("alert").textContent).toBe("The tool refuses these settings: 1 problem, at width.");
  expect(opened.getByText(WIDE).parentElement!.textContent).toBe(`${WIDE} · from before your change`);
  expect(opened.getByRole("textbox", { name: "Width" }).getAttribute("aria-invalid")).toBeNull();
  expect(screen.getByRole("button", { name: "Check" })).toBeDefined();
});

test("while the server does not answer, Check is off under the band", async () => {
  vi.useFakeTimers();
  start(() => answer({ ok: true, notices: [] }));
  await act(() => vi.advanceTimersByTimeAsync(10));
  expect(screen.getByRole("region", { name: "Form of imgtool resize" })).toBeDefined();
  expect((screen.getByRole("button", { name: "Check" }) as HTMLButtonElement).disabled).toBe(false);

  serve(() => answer({ error: "the server is stopping" }, 503));
  act(() => FakeSource.last().emit("error"));
  await act(() => vi.advanceTimersByTimeAsync(2_000));

  expect(screen.getByText(/The server does not answer/)).toBeDefined();
  expect((screen.getByRole("button", { name: "Check" }) as HTMLButtonElement).disabled).toBe(true);
});
