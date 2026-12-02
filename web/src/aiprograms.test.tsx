import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { answer, clipboard, FakeSource, hide, job, PAGE, projects, serve, streams, tool, widths } from "../test/server.ts";
import { AGAIN } from "./live.ts";
import App from "./App.tsx";
import type { AiProgram, JsonValue, Summary } from "./types.ts";

// Tools' AI programs, against a stand-in of the server's routes for them:
// GET /api/ai lists the programs, PUT /api/ai/{name} writes two limits, each
// a whole number from 1 to 1,000,000 (pydantic's sentences, in the key's
// name), and
// DELETE /api/ai/{name} removes one and counts its jobs that have not ended
// with ai remove's sentence; a name not added is refused 404. A test can
// answer a request itself in their place.

const SAID =
  "The AI programs that may use this server, each held to its two limits. A limit changed here holds from the AI program's next launch. Copy here the address of an AI program that takes one; each address is valid until this server stops.";

const HELPER: AiProgram = {
  name: "helper",
  per_minute: 6,
  at_once: 4,
  added: "2026-11-22",
  key: "Hq3vR8mWbT2nYx0sPq4Lc7Ja",
};
const OTHER: AiProgram = {
  name: "other",
  per_minute: 20,
  at_once: 20,
  added: "2026-11-20",
  key: "p0WdK5zNe9gUi3oLh6Vb1Ms_",
};

type Answering = (url: URL, init?: RequestInit) => Response | Promise<Response> | undefined;

type Server = {
  jobs: Summary[];
  programs: AiProgram[];
  // An answer to a read of the list, a change or a removal, where the test
  // gives one; else the stand-in's own.
  read?: Answering;
  change?: Answering;
  remove?: Answering;
};

const FINAL = new Set(["done", "stopped", "failed"]);

// ai remove's sentence.
function removedLine(name: string, running: number): string {
  const said = `Removed the AI program ${name}.`;
  if (running === 1) {
    return `${said} Its 1 job that has not ended goes on; stop it on Jobs.`;
  }
  return running === 0 ? said : `${said} Its ${running} jobs that have not ended go on; stop them on Jobs.`;
}

// A limit as the server's model reads it: a whole number from 1 to 1,000,000.
function limitProblem(key: string, value: JsonValue | undefined): string | null {
  if (value === undefined) {
    return `${key}: Field required`;
  }
  if (typeof value !== "number" || !Number.isInteger(value)) {
    return `${key}: Input should be a valid integer`;
  }
  if (value < 1) {
    return `${key}: Input should be greater than or equal to 1`;
  }
  return value > 1_000_000 ? `${key}: Input should be less than or equal to 1000000` : null;
}

function start(server: Server, hash = "#/tools", page = PAGE) {
  window.history.replaceState(null, "", hash);
  const bodies: string[] = [];
  const asked = serve((url, init) => {
    const method = init?.method ?? "GET";
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: server.jobs });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: [tool()] });
    }
    if (url.pathname === "/api/projects") {
      return answer(projects());
    }
    if (url.pathname === "/api/ai" && method === "GET") {
      return server.read?.(url, init) ?? answer({ programs: server.programs });
    }
    if (!url.pathname.startsWith("/api/ai/")) {
      return undefined;
    }
    const name = decodeURIComponent(url.pathname.slice("/api/ai/".length));
    const held = server.programs.find((each) => each.name === name);
    if (method === "PUT") {
      bodies.push(String(init?.body));
      const told = server.change?.(url, init);
      if (told !== undefined) {
        return told;
      }
      const body = JSON.parse(String(init?.body)) as { [key: string]: JsonValue };
      const problems = ["per_minute", "at_once"].flatMap((key) => limitProblem(key, body[key]) ?? []);
      if (problems.length > 0) {
        return answer({ error: problems.join("; ") }, 400);
      }
      if (held === undefined) {
        return answer({ error: `no AI program is named '${name}'` }, 404);
      }
      const entry = { ...held, per_minute: body["per_minute"] as number, at_once: body["at_once"] as number };
      server.programs = server.programs.map((each) => (each.name === name ? entry : each));
      return answer(entry);
    }
    const told = server.remove?.(url, init);
    if (told !== undefined) {
      return told;
    }
    if (held === undefined) {
      return answer({ error: `no AI program is named '${name}'` }, 404);
    }
    server.programs = server.programs.filter((each) => each.name !== name);
    const running = server.jobs.filter((each) => each.by === name && !FINAL.has(each.state)).length;
    return answer({ removed: name, said: removedLine(name, running) });
  });
  render(<App page={page} />);
  act(() => FakeSource.last().emit("open"));
  return { asked, bodies };
}

function held(patch: Partial<Server> = {}): Server {
  return { jobs: [], programs: [HELPER, OTHER], ...patch };
}

function row(name: string) {
  return within(screen.getByRole("region", { name: `AI program ${name}` }));
}

async function rows(): Promise<HTMLElement[]> {
  const card = await screen.findByRole("region", { name: "AI programs" });
  return within(card).getAllByRole("region");
}

function box(name: string, label: string): HTMLInputElement {
  return row(name).getByRole("textbox", { name: label }) as HTMLInputElement;
}

function button(name: string): HTMLButtonElement {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

function type(element: HTMLElement, text: string) {
  fireEvent.change(element, { target: { value: text } });
}

async function press(name: string) {
  await act(async () => {
    fireEvent.click(button(name));
  });
}

// The status lines that say something: an address's stands empty until a copy.
function spoken(inside: Pick<typeof screen, "getAllByRole"> = screen): HTMLElement[] {
  return inside.getAllByRole("status").filter((each) => each.textContent !== "");
}

// What describes a box: the text of each element its aria-describedby names.
function describing(element: HTMLElement): string {
  return (element.getAttribute("aria-describedby") ?? "")
    .split(" ")
    .filter((id) => id !== "")
    .map((id) => document.getElementById(id)!.textContent)
    .join(" ");
}

beforeEach(() => {
  streams();
  hide(false);
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test("under the tools' card stand the AI programs: a title, its sentence, and a card of a row per program in the order of their names", async () => {
  start(held({ programs: [HELPER, OTHER] }));

  const sections = await rows();
  const title = screen.getByRole("heading", { level: 2, name: "AI programs" });
  const tools = screen.getByRole("region", { name: "Tools" });
  const card = screen.getByRole("region", { name: "AI programs" });

  expect(title.nextElementSibling!.textContent).toBe(SAID);
  expect(sections.map((each) => each.getAttribute("aria-label"))).toEqual(["AI program helper", "AI program other"]);
  expect(tools.compareDocumentPosition(title) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(title.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(card.closest(".max-w-xl")).toBe(tools.closest(".max-w-xl"));
  expect(screen.getByText("Every tool installed beside the server, with its version and how many commands New job offers of it. A tool or a command that cannot be used says why.")).toBeTruthy();
});

test("under its sentence the title says what an AI program does and may not, as the server's page data tells it", async () => {
  start(held({ programs: [HELPER] }));

  await rows();
  const title = screen.getByRole("heading", { level: 2, name: "AI programs" });
  const said = title.nextElementSibling!;

  expect([said.nextElementSibling!, said.nextElementSibling!.nextElementSibling!].map((each) => each.textContent)).toEqual(
    PAGE.ai_able,
  );
  expect(said.nextElementSibling!.className).toBe("m-0 text-ink-muted");
  expect(said.nextElementSibling!.nextElementSibling!.nextElementSibling).toBeNull();
});

test("with no AI program added, the title says what one would do and may not; another server's sentences are its own", async () => {
  const told = { ...PAGE, ai_able: ["One sentence of this server.", "And its second."] };
  start(held({ programs: [] }), "#/tools", told);

  await screen.findByText(/^No AI program yet/);

  expect(screen.getByText("One sentence of this server.").tagName).toBe("P");
  expect(screen.getByText("And its second.").tagName).toBe("P");
  expect(screen.queryByText(PAGE.ai_able[0]!)).toBeNull();
});

test("a row names its program, when it was added and last launched a job in UTC, its two limits in boxes, Save and Remove", async () => {
  start(
    held({
      jobs: [
        job({ id: "20261122-091207-aaaa", by: "helper", launched: "2026-11-22T09:12:07Z" }),
        job({ id: "20261122-080000-bbbb", by: "helper", launched: "2026-11-22T08:00:00Z", state: "done", message: "exit status 0" }),
      ],
    }),
  );
  await rows();

  const helper = row("helper");
  expect(helper.getByRole("heading", { level: 3 }).textContent).toBe("helper");
  expect(helper.getByText(/^added /).textContent).toBe("added 2026-11-22 · last launched a job 2026-11-22 09:12 UTC");
  expect(row("other").getByText(/^added /).textContent).toBe("added 2026-11-20 · never launched a job");
  expect([box("helper", "Launches a minute").value, box("helper", "Jobs not yet ended").value]).toEqual(["6", "4"]);
  expect([box("other", "Launches a minute").value, box("other", "Jobs not yet ended").value]).toEqual(["20", "20"]);
  expect(box("helper", "Launches a minute").getAttribute("inputmode")).toBe("numeric");
  expect([button("Save helper").textContent, button("Remove helper").textContent]).toEqual(["Save", "Remove"]);
  expect(button("Save helper").disabled).toBe(true);
});

test("while the jobs are on their way a row says only when it was added", async () => {
  window.history.replaceState(null, "", "#/tools");
  serve((url) => {
    if (url.pathname === "/api/jobs") {
      return new Promise<Response>(() => {});
    }
    if (url.pathname === "/api/ai") {
      return answer({ programs: [HELPER] });
    }
    return url.pathname === "/api/tools" ? answer({ tools: [tool()] }) : url.pathname === "/api/projects" ? answer(projects()) : undefined;
  });
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
  await rows();

  expect(row("helper").getByText(/^added /).textContent).toBe("added 2026-11-22");
});

test("while the list is on its way a grey line says so, and none added says how to add one in a terminal", async () => {
  let release: (response: Response) => void = () => {};
  start(held({ read: () => new Promise<Response>((resolve) => (release = resolve)) }));
  const reading = (await screen.findByText("Reading the AI programs from the server…")).className;

  await act(async () => release(answer({ programs: [] })));

  const none = screen.getByText(/^No AI program yet/);
  expect(reading).toBe("m-0 text-ink-muted");
  expect(none.textContent).toBe(
    "No AI program yet: add one in a terminal with X ai add NAME, which prints the line to give it; then open Tools again for its address.",
  );
  expect(within(none).getByText("X ai add NAME").tagName).toBe("CODE");
  expect(screen.queryByRole("region", { name: "AI programs" })).toBeNull();
});

test("an ai.json that cannot be read is said in rose in place of the rows", async () => {
  const why = "/home/ana/.X/ai.json cannot be read: no JSON document";
  start(held({ read: () => answer({ error: why }, 409) }));

  const said = await screen.findByText(why);

  expect(said.className).toContain("text-failed");
  expect(screen.queryByRole("region", { name: "AI programs" })).toBeNull();
});

test("a read that gets no answer shows the band and is asked again until it is answered; it is read each time Tools opens", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let failing = true;
  const { asked } = start(held({ read: () => (failing ? answer({ error: "the server is stopping" }, 503) : undefined) }));
  await act(() => vi.advanceTimersByTimeAsync(0));
  const band = screen.getByRole("status").textContent;

  failing = false;
  await act(() => vi.advanceTimersByTimeAsync(AGAIN));
  const read = await rows();
  const reads = () => asked.filter((url) => url.pathname === "/api/ai").length;
  const twice = reads();
  act(() => {
    window.location.hash = "#/";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  act(() => {
    window.location.hash = "#/tools";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  await rows();

  expect(band).toContain("The server does not answer");
  expect(read).toHaveLength(2);
  expect(twice).toBe(2);
  expect(reads()).toBe(3);
  expect(screen.queryByText(/The server does not answer/)).toBeNull();
});

test("a read that got no answer is settled once Tools is left: when the server answers again the band goes", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let failing = true;
  start(held({ read: () => (failing ? answer({ error: "the server is stopping" }, 503) : undefined) }));
  await act(() => vi.advanceTimersByTimeAsync(0));
  const band = screen.getByRole("status").textContent;

  act(() => {
    window.location.hash = "#/";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  failing = false;
  await act(() => vi.advanceTimersByTimeAsync(AGAIN * 3));

  expect(band).toContain("The server does not answer");
  expect(screen.queryByText(/The server does not answer/)).toBeNull();
});

test("a read answered 401 shows that the tab is not let in", async () => {
  start(held({ read: () => answer({ error: "this address is no longer valid" }, 401) }));

  expect(await screen.findByText(/This tab is not let in/)).toBeTruthy();
  expect(screen.queryByText("Reading the AI programs from the server…")).toBeNull();
});

test("a box the page cannot send says why under it in the box's label, describes it, and turns Save off", async () => {
  start(held());
  await rows();
  const minute = box("helper", "Launches a minute");
  const ended = box("helper", "Jobs not yet ended");
  const seen: [string, string, string | null, boolean, boolean][] = [];

  for (const [element, text] of [
    [minute, ""],
    [minute, "0,5"],
    [minute, "2.5"],
    [minute, "0"],
    [minute, " 2000000 "],
    [ended, ""],
    [ended, "0,5"],
    [ended, "2.5"],
    [ended, "0"],
    [ended, "2000000"],
  ] as const) {
    type(minute, "6");
    type(ended, "4");
    type(element, text);
    // The sentence stands under its box, in rose.
    const under = element.nextElementSibling!;
    seen.push([
      text,
      describing(element),
      element.getAttribute("aria-invalid"),
      button("Save helper").disabled,
      under.textContent === describing(element) && under.className.includes("text-failed"),
    ]);
  }
  type(minute, "6");
  type(ended, "4");

  expect(seen).toEqual([
    ["", "Launches a minute is empty", "true", true, true],
    ["0,5", "Launches a minute: 0,5 is not a number", "true", true, true],
    ["2.5", "Launches a minute: 2.5 is not a whole number", "true", true, true],
    ["0", "Launches a minute: 0 is below 1", "true", true, true],
    [" 2000000 ", "Launches a minute: 2000000 is above 1,000,000", "true", true, true],
    ["", "Jobs not yet ended is empty", "true", true, true],
    ["0,5", "Jobs not yet ended: 0,5 is not a number", "true", true, true],
    ["2.5", "Jobs not yet ended: 2.5 is not a whole number", "true", true, true],
    ["0", "Jobs not yet ended: 0 is below 1", "true", true, true],
    ["2000000", "Jobs not yet ended: 2000000 is above 1,000,000", "true", true, true],
  ]);
  expect([describing(minute), minute.getAttribute("aria-invalid"), button("Save helper").disabled]).toEqual(["", null, true]);
});

test("a limit written with an exponent or 22 digits is said above 1,000,000 and never sent; 1000000 is sent", async () => {
  const { bodies } = start(held());
  await rows();
  const minute = box("helper", "Launches a minute");
  const seen: [string, string, boolean][] = [];

  for (const text of ["1e19", "1000000000000000000000", "1000000"]) {
    type(minute, text);
    seen.push([text, describing(minute), button("Save helper").disabled]);
  }
  await press("Save helper");

  expect(seen).toEqual([
    ["1e19", "Launches a minute: 1e19 is above 1,000,000", true],
    ["1000000000000000000000", "Launches a minute: 1000000000000000000000 is above 1,000,000", true],
    ["1000000", "", false],
  ]);
  expect(bodies).toEqual(['{"per_minute":1000000,"at_once":4}']);
  expect(row("helper").getByText("Saved.")).toBeTruthy();
  expect(box("helper", "Launches a minute").value).toBe("1000000");
});

test("Save is on where a box holds another limit, sends both as typed, reads Saving… and is off while its answer is on its way, then Saved. takes the focus", async () => {
  let release: (response: Response) => void = () => {};
  const server = held();
  server.change = () => new Promise<Response>((resolve) => (release = resolve));
  const { bodies } = start(server);
  await rows();
  type(box("helper", "Launches a minute"), "20");
  type(box("helper", "Jobs not yet ended"), " 20");
  const on = !button("Save helper").disabled;
  button("Save helper").focus();

  await press("Save helper");
  const during = [button("Save helper").textContent, button("Save helper").disabled, button("Remove helper").disabled];
  await act(async () => release(answer({ ...HELPER, per_minute: 20, at_once: 20 })));

  const saved = row("helper").getByText("Saved.");
  expect(on).toBe(true);
  expect(bodies).toEqual(['{"per_minute":20,"at_once":20}']);
  expect(during).toEqual(["Saving…", true, false]);
  expect(document.activeElement).toBe(saved);
  expect(saved.tabIndex).toBe(-1);
  expect(saved.className).toContain("text-done");
  expect([box("helper", "Launches a minute").value, box("helper", "Jobs not yet ended").value]).toEqual(["20", "20"]);
  expect(button("Save helper").disabled).toBe(true);
});

test("Enter in a box presses Save: Save is its row's form's submit button, and the form's submit saves", async () => {
  const { bodies } = start(held());
  await rows();
  type(box("other", "Jobs not yet ended"), "3");
  const form = box("other", "Jobs not yet ended").closest("form")!;
  // A browser's Enter in a box submits the form through its submit button.
  const submits = [button("Save other").type, button("Save other").form === form];

  await act(async () => {
    fireEvent.submit(form);
  });

  expect(submits).toEqual(["submit", true]);
  expect(bodies).toEqual(['{"per_minute":20,"at_once":3}']);
  expect(row("other").getByText("Saved.")).toBeTruthy();
});

test("Enter does nothing where Save is off", async () => {
  const { bodies } = start(held());
  await rows();
  type(box("other", "Jobs not yet ended"), "0");

  await act(async () => {
    fireEvent.submit(box("other", "Jobs not yet ended").closest("form")!);
  });

  expect(bodies).toEqual([]);
});

test("a save refused says the server's sentence under the row in rose, and takes the focus", async () => {
  const server = held();
  start(server);
  await rows();
  server.programs = [OTHER];
  type(box("helper", "Launches a minute"), "8");
  button("Save helper").focus();

  await press("Save helper");

  const said = row("helper").getByRole("alert");
  expect(said.textContent).toBe("no AI program is named 'helper'");
  expect(said.className).toContain("text-failed");
  expect(document.activeElement).toBe(said);
  expect(box("helper", "Launches a minute").value).toBe("8");
});

test("a save that got no answer says so, takes the focus, and leaves the boxes as they were", async () => {
  const server = held();
  server.change = () => answer({ error: "the server is stopping" }, 503);
  start(server);
  await rows();
  type(box("helper", "Launches a minute"), "8");
  button("Save helper").focus();

  await press("Save helper");

  const said = row("helper").getByText("The save got no answer.");
  expect(document.activeElement).toBe(said);
  expect(box("helper", "Launches a minute").value).toBe("8");
  expect(button("Save helper").disabled).toBe(false);
});

test("a box edited while the save waits keeps what it holds, and the answer turns grey from before the change", async () => {
  let release: (response: Response) => void = () => {};
  const server = held();
  server.change = () => new Promise<Response>((resolve) => (release = resolve));
  start(server);
  await rows();
  type(box("helper", "Launches a minute"), "20");
  type(box("helper", "Jobs not yet ended"), "20");
  await press("Save helper");
  type(box("helper", "Jobs not yet ended"), "8");
  box("helper", "Jobs not yet ended").focus();

  await act(async () => release(answer({ ...HELPER, per_minute: 20, at_once: 20 })));

  const [saved] = spoken(row("helper")) as [HTMLElement];
  expect(saved.textContent).toBe("Saved. · from before your change");
  expect(saved.className).toContain("text-ink-muted");
  expect([box("helper", "Launches a minute").value, box("helper", "Jobs not yet ended").value]).toEqual(["20", "8"]);
  expect(document.activeElement).toBe(box("helper", "Jobs not yet ended"));
  expect(button("Save helper").disabled).toBe(false);
});

test("a refusal answered after a box was edited turns grey from before the change", async () => {
  let release: (response: Response) => void = () => {};
  const server = held();
  server.change = () => new Promise<Response>((resolve) => (release = resolve));
  start(server);
  await rows();
  type(box("helper", "Launches a minute"), "20");
  await press("Save helper");
  type(box("helper", "Launches a minute"), "21");

  await act(async () => release(answer({ error: "no AI program is named 'helper'" }, 404)));

  const said = row("helper").getByRole("alert");
  expect(said.textContent).toBe("no AI program is named 'helper' · from before your change");
  expect(said.className).toContain("text-ink-muted");
});

test("a save answered 401 shows that the tab is not let in", async () => {
  const server = held();
  server.change = () => answer({ error: "this address is no longer valid" }, 401);
  start(server);
  await rows();
  type(box("helper", "Launches a minute"), "8");

  await press("Save helper");

  expect(screen.getByText(/This tab is not let in/)).toBeTruthy();
  expect(row("helper").queryByText("Saved.")).toBeNull();
});

test("Remove opens its line under the row; Keep closes it and gives the focus back to Remove", async () => {
  start(held());
  await rows();

  await press("Remove helper");
  const line = row("helper").getByText(/^Removes the AI program helper/);
  const expanded = button("Remove helper").getAttribute("aria-expanded");
  fireEvent.click(row("helper").getByRole("button", { name: "Keep" }));

  expect(line.textContent).toBe(
    "Removes the AI program helper: the server refuses its calls from then on. Its jobs go on, and keep its name.",
  );
  expect(expanded).toBe("true");
  expect(row("helper").queryByText(/^Removes the AI program/)).toBeNull();
  expect(document.activeElement).toBe(button("Remove helper"));
});

test("Remove it removes the program: its row goes, a grey band above the card says ai remove's sentence and takes the focus, and its jobs still say by helper", async () => {
  let release: (response: Response) => void = () => {};
  const jobs = [
    job({ id: "20261122-091207-aaaa", by: "helper", project: "holiday" }),
    job({ id: "20261122-091000-bbbb", by: "helper", project: "holiday" }),
  ];
  const server = held({ jobs });
  const real = server;
  const { bodies } = start(server);
  await rows();
  server.remove = () => new Promise<Response>((resolve) => (release = resolve));
  // A box that differs, so that only the removal on its way turns Save off.
  type(box("helper", "Launches a minute"), "8");
  const before = button("Save helper").disabled;
  await press("Remove helper");
  const removeIt = row("helper").getByRole("button", { name: "Remove it" });
  removeIt.focus();

  await act(async () => {
    fireEvent.click(removeIt);
  });
  const during = [
    row("helper").getByRole("button", { name: "Removing…" }).hasAttribute("disabled"),
    row("helper").getByRole("button", { name: "Keep" }).hasAttribute("disabled"),
    button("Save helper").disabled,
  ];
  await act(async () => {
    fireEvent.submit(box("helper", "Launches a minute").closest("form")!);
  });
  real.programs = [OTHER];
  await act(async () =>
    release(
      answer({ removed: "helper", said: "Removed the AI program helper. Its 2 jobs that have not ended go on; stop them on Jobs." }),
    ),
  );

  const band = screen.getByText(/^Removed the AI program helper/).closest("[role=status]") as HTMLElement;
  expect(before).toBe(false);
  expect(during).toEqual([true, true, true]);
  expect(bodies).toEqual([]);
  expect(screen.queryByRole("region", { name: "AI program helper" })).toBeNull();
  expect(band.textContent).toBe("Removed the AI program helper. Its 2 jobs that have not ended go on; stop them on Jobs.");
  expect(band.className).toContain("bg-sunk");
  expect(document.activeElement).toBe(band);
  expect(band.compareDocumentPosition(screen.getByRole("region", { name: "AI programs" })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  act(() => {
    window.location.hash = "#/";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  const where = within(await screen.findByRole("table"))
    .getAllByRole("row")
    .slice(1)
    .map((each) => (each as HTMLTableRowElement).cells[2]!.textContent);
  expect(where).toEqual(["holiday · here · by helper", "holiday · here · by helper"]);
});

test("the band says the server's own sentence, which counts the jobs the server holds, not those the page holds", async () => {
  const server = held();
  start(server);
  await rows();
  // The page holds no job of helper; the server counts one it has not yet told.
  server.remove = () =>
    answer({ removed: "helper", said: "Removed the AI program helper. Its 1 job that has not ended goes on; stop it on Jobs." });

  await press("Remove helper");
  await press("Remove it");

  expect(spoken().map((each) => each.textContent)).toEqual([
    "Removed the AI program helper. Its 1 job that has not ended goes on; stop it on Jobs.",
  ]);
});

test("the band stays until Tools is left, and another removal answered takes its place", async () => {
  start(held());
  await rows();
  await press("Remove helper");
  await press("Remove it");
  const first = spoken()[0]!.textContent;
  await press("Remove other");
  await press("Remove it");
  const second = spoken().map((each) => each.textContent);
  act(() => {
    window.location.hash = "#/";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  act(() => {
    window.location.hash = "#/tools";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  await screen.findByText(/^No AI program yet/);

  expect(first).toBe("Removed the AI program helper.");
  expect(second).toEqual(["Removed the AI program other."]);
  expect(screen.queryByText(/^Removed the AI program/)).toBeNull();
});

test("a remove refused, or one that got no answer, is said in its line and takes the focus", async () => {
  const server = held();
  start(server);
  await rows();
  server.remove = () => answer({ error: "/home/ana/.X/ai.lock cannot be locked: No locks available" }, 500);
  await press("Remove helper");
  row("helper").getByRole("button", { name: "Remove it" }).focus();

  await press("Remove it");
  const refused = document.activeElement as HTMLElement;
  const refusedSaid = [refused.textContent, refused.getAttribute("role"), refused.tabIndex];
  server.remove = () => answer({ error: "the server is stopping" }, 503);
  await press("Remove it");
  const lost = document.activeElement as HTMLElement;

  expect(refusedSaid).toEqual(["/home/ana/.X/ai.lock cannot be locked: No locks available", "alert", -1]);
  expect([lost.textContent, lost.tabIndex]).toEqual(["The remove got no answer.", -1]);
  expect(row("helper").getByText(/^Removes the AI program helper/)).toBeTruthy();
});

test.each([
  ["is refused", () => answer({ error: "/home/ana/.X/ai.lock cannot be locked: No locks available" }, 500)],
  ["gets no answer", () => answer({ error: "the server is stopping" }, 503)],
])("the band of a removal is gone once a later remove %s", async (_, answered) => {
  const server = held();
  start(server);
  await rows();
  await press("Remove helper");
  await press("Remove it");
  const first = spoken()[0]!.textContent;
  server.remove = answered;

  await press("Remove other");
  await press("Remove it");

  expect(first).toBe("Removed the AI program helper.");
  expect(screen.queryByText(/^Removed the AI program/)).toBeNull();
  expect(row("other").getByText(/^Removes the AI program other/)).toBeTruthy();
});

test.each([
  ["taken", () => answer({ removed: "helper", said: "Removed the AI program helper." }), "Removed the AI program helper."],
  [
    "refused",
    () => answer({ error: "/home/ana/.X/ai.lock cannot be locked: No locks available" }, 500),
    "/home/ana/.X/ai.lock cannot be locked: No locks available",
  ],
  ["that got no answer", () => answer({ error: "the server is stopping" }, 503), "The remove got no answer."],
])("a remove %s after the focus was moved to another row's box leaves the focus in that box", async (_, answered, said) => {
  let release: (response: Response) => void = () => {};
  const server = held();
  start(server);
  await rows();
  server.remove = () => new Promise<Response>((resolve) => (release = resolve));
  await press("Remove helper");
  await press("Remove it");
  const other = box("other", "Launches a minute");
  other.focus();
  type(other, "9");

  await act(async () => release(answered()));

  expect(screen.getByText(said)).toBeTruthy();
  expect(document.activeElement).toBe(box("other", "Launches a minute"));
});

test("a remove answered 401 shows that the tab is not let in, as a save's does, and its line says nothing of it", async () => {
  const server = held();
  start(server);
  await rows();
  server.remove = () => answer({ error: "this address is no longer valid" }, 401);
  await press("Remove helper");

  await press("Remove it");

  expect(screen.getByText(/This tab is not let in/)).toBeTruthy();
  expect(screen.queryByText("The remove got no answer.")).toBeNull();
  expect(screen.queryByText("this address is no longer valid")).toBeNull();
});

test("while Tools is open a row's last launch follows a job the stream tells", async () => {
  start(held());
  await rows();
  const before = row("helper").getByText(/^added /).textContent;

  act(() => FakeSource.last().emit("job", job({ id: "20261122-101500-eeee", by: "helper", launched: "2026-11-22T10:15:00Z" })));

  expect(before).toBe("added 2026-11-22 · never launched a job");
  expect(row("helper").getByText(/^added /).textContent).toBe("added 2026-11-22 · last launched a job 2026-11-22 10:15 UTC");
});

// The stream breaks and every request gets 503, until the band shows.
async function silenced() {
  act(() => FakeSource.last().emit("error"));
  serve(() => answer({ error: "x" }, 503));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(2_000);
  });
}

test("while the server does not answer, Save and Remove it are off, and Remove is marked off, stays in the Tab order and takes no press", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  start(held());
  await rows();
  type(box("helper", "Launches a minute"), "8");
  await press("Remove helper");

  await silenced();
  await press("Remove helper");

  expect(screen.getByText(/The server does not answer/)).toBeTruthy();
  expect([
    button("Save helper").disabled,
    button("Remove helper").disabled,
    button("Remove helper").getAttribute("aria-disabled"),
    row("helper").getByRole("button", { name: "Remove it" }).hasAttribute("disabled"),
    row("helper").getByRole("button", { name: "Keep" }).hasAttribute("disabled"),
  ]).toEqual([true, false, "true", true, false]);
  expect(button("Remove helper").getAttribute("aria-expanded")).toBe("true");
  expect(row("helper").getByText(/^Removes the AI program helper/)).toBeTruthy();
});

test("Keep pressed while the server does not answer gives the focus back to Remove, which then opens nothing", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  start(held());
  await rows();
  await press("Remove helper");
  const keep = row("helper").getByRole("button", { name: "Keep" });
  keep.focus();

  await silenced();
  fireEvent.click(keep);
  const focused = document.activeElement;
  await press("Remove helper");

  expect(screen.getByText(/The server does not answer/)).toBeTruthy();
  expect(focused).toBe(button("Remove helper"));
  expect(button("Remove helper").getAttribute("aria-disabled")).toBe("true");
  expect(row("helper").queryByText(/^Removes the AI program/)).toBeNull();
  expect(button("Remove helper").getAttribute("aria-expanded")).toBe("false");
});

test("what is typed is not kept once Tools is left", async () => {
  start(held());
  await rows();
  type(box("helper", "Launches a minute"), "8");

  act(() => {
    window.location.hash = "#/";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  act(() => {
    window.location.hash = "#/tools";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  await rows();

  expect(box("helper", "Launches a minute").value).toBe("6");
});

test("under 640 px a row's boxes are each as wide as the column, Save and Remove on a line under them, and no part joins the bar", async () => {
  widths(true);
  start(held());
  await rows();

  const minute = box("helper", "Launches a minute").parentElement!;
  const buttons = button("Save helper").parentElement!;
  const part = screen.getByRole("region", { name: "AI programs" }).parentElement!;

  expect(minute.className.split(" ")).toEqual(expect.arrayContaining(["w-32", "max-sm:w-full"]));
  expect(buttons).toBe(button("Remove helper").parentElement);
  expect(part.querySelector("[class*='max-sm:fixed']")).toBeNull();
});

// An address's line in a row: its label, the address with its key hidden,
// Copy, and the status line beside Copy.
function addressAt(name: string, label: string) {
  const said = row(name).getByText(label, { selector: "p" });
  return within(said.parentElement!);
}

function copyButton(name: string): HTMLButtonElement {
  return screen.getByRole("button", { name }) as HTMLButtonElement;
}

// The status line beside a Copy.
function status(copy: HTMLButtonElement): HTMLElement {
  return copy.nextElementSibling as HTMLElement;
}

async function copied(name: string) {
  const copy = copyButton(name);
  copy.focus();
  await act(async () => {
    fireEvent.click(copy);
  });
  return copy;
}

const HELPER_HERE = `http://127.0.0.1:3000/mcp/helper/${HELPER.key}`;

test("at the server's own port a row shows one address, its key hidden, under the row's head and above its boxes", async () => {
  clipboard(async () => {});
  start(held());
  await rows();

  const line = addressAt("helper", "MCP server address");
  const shown = line.getByText("key hidden").parentElement!;
  const head = row("helper").getByRole("heading", { level: 3 });

  expect(shown.textContent).toBe("http://127.0.0.1:3000/mcp/helper/ key hidden");
  expect(row("helper").getAllByRole("button", { name: /^Copy / })).toHaveLength(1);
  expect(copyButton("Copy helper's address").textContent).toBe("Copy");
  expect(status(copyButton("Copy helper's address")).getAttribute("role")).toBe("status");
  expect(status(copyButton("Copy helper's address")).textContent).toBe("");
  expect(head.compareDocumentPosition(shown) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(shown.compareDocumentPosition(box("helper", "Launches a minute")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(document.body.textContent).not.toContain(HELPER.key);
});

test("through a tunnel at another port a row shows two addresses, the second at the server's port for its machine", async () => {
  clipboard(async () => {});
  start(held(), "#/tools", { ...PAGE, port: 8800 });
  await rows();

  const here = addressAt("helper", "MCP server address, for an AI program on this computer");
  const there = addressAt("helper", "For one on login1.cluster.example");

  expect(here.getByText("key hidden").parentElement!.textContent).toBe("http://127.0.0.1:3000/mcp/helper/ key hidden");
  expect(there.getByText("key hidden").parentElement!.textContent).toBe("http://127.0.0.1:8800/mcp/helper/ key hidden");
  expect(here.getByRole("button").getAttribute("aria-label")).toBe("Copy helper's address");
  expect(there.getByRole("button").getAttribute("aria-label")).toBe("Copy helper's address for login1.cluster.example");
});

test("the list's sentence says to copy the address here, and none added says to open Tools again for it", async () => {
  start(held({ programs: [] }));

  const none = await screen.findByText(/^No AI program yet/);

  expect(screen.getByRole("heading", { level: 2, name: "AI programs" }).nextElementSibling!.textContent).toBe(SAID);
  expect(none.textContent).toBe(
    "No AI program yet: add one in a terminal with X ai add NAME, which prints the line to give it; then open Tools again for its address.",
  );
  expect(within(none).getByText("X ai add NAME").tagName).toBe("CODE");
});

test("Copy writes the whole address, key included, keeps the focus, and its status line says Copied. with the tick", async () => {
  const written = clipboard(async () => {});
  start(held());
  await rows();

  const copy = await copied("Copy helper's address");

  expect(written).toEqual([HELPER_HERE]);
  expect(document.activeElement).toBe(copy);
  expect(status(copy).textContent).toBe("Copied.");
  expect(status(copy).querySelector("svg")!.getAttribute("aria-hidden")).toBe("true");
  expect(status(copy).className).toContain("text-done");
});

test("one copy's outcome stands at a time: a copy in another row or of the same row's other address empties the first's", async () => {
  const written = clipboard(async () => {});
  start(held(), "#/tools", { ...PAGE, port: 8800 });
  await rows();

  const first = await copied("Copy helper's address");
  const other = await copied("Copy other's address");
  const afterOther = [status(first).textContent, status(other).textContent];
  await copied("Copy helper's address");
  const there = await copied("Copy helper's address for login1.cluster.example");

  expect(afterOther).toEqual(["", "Copied."]);
  expect([status(first).textContent, status(other).textContent, status(there).textContent]).toEqual(["", "", "Copied."]);
  expect(written.at(-1)).toBe(`http://127.0.0.1:8800/mcp/helper/${HELPER.key}`);
});

test.each([
  ["has no clipboard", null],
  [
    "refuses the write",
    async () => {
      throw new DOMException("Write permission denied.", "NotAllowedError");
    },
  ],
])("where the browser %s, the address shows whole in a box, selected, focused, named and described", async (_, write) => {
  clipboard(write);
  start(held());
  await rows();

  const copy = await copied("Copy helper's address");
  const shown = row("helper").getByRole("textbox", { name: "helper's address" }) as HTMLTextAreaElement;

  expect(status(copy).textContent).toBe("");
  expect(shown.value).toBe(HELPER_HERE);
  expect(shown.readOnly).toBe(true);
  expect(document.activeElement).toBe(shown);
  expect([shown.selectionStart, shown.selectionEnd]).toEqual([0, HELPER_HERE.length]);
  expect(describing(shown)).toBe(
    "The browser did not copy it: copy it from the box. It shows the key: share no picture of it.",
  );
  expect(shown.className.split(" ")).toEqual(
    expect.arrayContaining(["[field-sizing:content]", "[overflow-wrap:anywhere]", "min-h-[calc(2lh+1rem+2px)]"]),
  );
  expect(shown.rows).toBe(2);
});

test("at two ports the first Copy copies the first address and the second the second", async () => {
  const written = clipboard(async () => {});
  start(held(), "#/tools", { ...PAGE, port: 8800 });
  await rows();

  await copied("Copy helper's address");
  await copied("Copy helper's address for login1.cluster.example");

  expect(written).toEqual([HELPER_HERE, `http://127.0.0.1:8800/mcp/helper/${HELPER.key}`]);
});

test("at two ports, where the browser refuses, the first box shows the first address and the second the second", async () => {
  clipboard(null);
  start(held(), "#/tools", { ...PAGE, port: 8800 });
  await rows();
  const value = (name: string) => (row("helper").getByRole("textbox", { name }) as HTMLTextAreaElement).value;

  await copied("Copy helper's address");
  const first = value("helper's address");
  await copied("Copy helper's address for login1.cluster.example");
  const second = value("helper's address for login1.cluster.example");

  expect([first, second]).toEqual([HELPER_HERE, `http://127.0.0.1:8800/mcp/helper/${HELPER.key}`]);
});

test("a copy answered after a later press shows nothing: the later Copied. and the focus stay, and no box shows", async () => {
  let refuse: () => void = () => {};
  clipboard((text) =>
    text.includes("/helper/")
      ? new Promise<void>((_, reject) => {
          refuse = () => reject(new DOMException("Write permission denied.", "NotAllowedError"));
        })
      : Promise.resolve(),
  );
  start(held());
  await rows();

  await copied("Copy helper's address");
  const other = await copied("Copy other's address");
  await act(async () => refuse());

  expect(status(other).textContent).toBe("Copied.");
  expect(row("helper").queryByRole("textbox", { name: "helper's address" })).toBeNull();
  expect(document.activeElement).toBe(other);
});

// Every attribute's value in the document, and every box's value.
function attributes(): string[] {
  return [...document.querySelectorAll("*")].flatMap((element) => [
    ...[...element.attributes].map((attribute) => attribute.value),
    ...(element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement ? [element.value] : []),
  ]);
}

test("while the key is hidden it is in no attribute and no box's value, at two ports, before copies and after", async () => {
  clipboard(async () => {});
  start(held(), "#/tools", { ...PAGE, port: 8800 });
  await rows();
  const before = attributes();

  for (const name of ["Copy helper's address", "Copy helper's address for login1.cluster.example", "Copy other's address"]) {
    await copied(name);
  }
  const after = attributes();

  for (const key of [HELPER.key, OTHER.key]) {
    expect([...before, ...after].filter((value) => value.includes(key))).toEqual([]);
  }
  expect(after.length).toBeGreaterThan(100);
});

test("the second address's box is heard with its machine, and the box goes once another Copy is pressed", async () => {
  clipboard(null);
  start(held(), "#/tools", { ...PAGE, port: 8800 });
  await rows();

  await copied("Copy helper's address for login1.cluster.example");
  const shown = row("helper").getByRole("textbox", { name: "helper's address for login1.cluster.example" }) as HTMLTextAreaElement;
  const value = shown.value;
  await copied("Copy other's address");

  expect(value).toBe(`http://127.0.0.1:8800/mcp/helper/${HELPER.key}`);
  expect(row("helper").queryByRole("textbox", { name: /address/ })).toBeNull();
  expect(row("other").getByRole("textbox", { name: "other's address" })).toBeTruthy();
});

test("what a copy was answered is not kept once Tools is left", async () => {
  clipboard(null);
  start(held());
  await rows();
  await copied("Copy helper's address");

  act(() => {
    window.location.hash = "#/";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  act(() => {
    window.location.hash = "#/tools";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  await rows();

  expect(row("helper").queryByRole("textbox", { name: "helper's address" })).toBeNull();
  expect(document.body.textContent).not.toContain(HELPER.key);
});

test("while the server does not answer, Copy is marked off, stays in the Tab order and writes nothing, and the address stays as it is", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const written = clipboard(async () => {});
  start(held());
  await rows();
  const copy = copyButton("Copy helper's address");
  copy.focus();

  await silenced();
  await act(async () => {
    fireEvent.click(copy);
  });

  expect(screen.getByText(/The server does not answer/)).toBeTruthy();
  expect([copy.disabled, copy.getAttribute("aria-disabled"), copy.tabIndex]).toEqual([false, "true", 0]);
  expect(document.activeElement).toBe(copy);
  expect(written).toEqual([]);
  expect(status(copy).textContent).toBe("");
  expect(addressAt("helper", "MCP server address").getByText("key hidden").parentElement!.className).toContain("text-ink-strong");
});

test("once the tab is not let in, Copy is marked off and writes nothing", async () => {
  const server = held();
  const written = clipboard(async () => {});
  start(server);
  await rows();
  server.change = () => answer({ error: "this address is no longer valid" }, 401);
  type(box("helper", "Launches a minute"), "8");
  await press("Save helper");

  const copy = copyButton("Copy helper's address");
  await act(async () => {
    fireEvent.click(copy);
  });

  expect(screen.getByText(/This tab is not let in/)).toBeTruthy();
  expect(copy.getAttribute("aria-disabled")).toBe("true");
  expect(written).toEqual([]);
});

test("key hidden is grey and cannot be selected, and the address breaks only after its slashes", async () => {
  clipboard(async () => {});
  start(held());
  await rows();

  const hidden = addressAt("helper", "MCP server address").getByText("key hidden");
  const shown = hidden.parentElement!;
  const origin = within(shown).getByText("http://127.0.0.1:3000/");
  const name = within(shown).getByText("helper/");

  expect(hidden.className.split(" ")).toEqual(expect.arrayContaining(["text-ink-muted", "select-none", "whitespace-nowrap"]));
  expect(origin.className).toBe("whitespace-nowrap");
  expect(name.className).toBe("[overflow-wrap:anywhere]");
  expect(shown.querySelectorAll("wbr")).toHaveLength(2);
  expect(shown.tagName).not.toBe("CODE");
});

test("under 640 px Copy and its status line stand on a line under the address", async () => {
  widths(true);
  clipboard(async () => {});
  start(held());
  await rows();

  const shown = addressAt("helper", "MCP server address").getByText("key hidden").parentElement!;
  const copy = copyButton("Copy helper's address");

  expect(shown.className.split(" ")).toEqual(expect.arrayContaining(["max-sm:basis-full", "min-w-0"]));
  expect(copy.parentElement).toBe(status(copy).parentElement);
  expect(copy.parentElement!.previousElementSibling).toBe(shown);
  expect(shown.parentElement!.className.split(" ")).toContain("flex-wrap");
});

// helper's key at the server's next start.
const NEW_KEY = "Zr5tY1uI3oP7aS9dF2gH4jK6";

// The stream breaks and is back 2 s later, as when the server started again
// and this tab was let in by the Open: line opened in another tab of the
// browser: the page reads the tools and the projects again.
async function back() {
  act(() => FakeSource.last().emit("error"));
  await act(() => vi.advanceTimersByTimeAsync(AGAIN));
  act(() => FakeSource.last().emit("open"));
  await act(() => vi.advanceTimersByTimeAsync(0));
}

function reads(asked: URL[]): number {
  return asked.filter((url) => url.pathname === "/api/ai").length;
}

test("the stream gone and back, Tools reads the AI programs again, and Copy then copies the new address", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const written = clipboard(async () => {});
  const server = held();
  const { asked } = start(server);
  await rows();
  server.programs = [{ ...HELPER, key: NEW_KEY }, OTHER];

  await back();
  await copied("Copy helper's address");

  expect(reads(asked)).toBe(2);
  expect(written).toEqual([`http://127.0.0.1:3000/mcp/helper/${NEW_KEY}`]);
});

test.each([
  ["✓ Copied.", async () => {}, ["Copied.", false]],
  ["box", null, ["", true]],
] as const)("the stream gone and back, a copy's %s goes with the list read before", async (_, write, shown) => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  clipboard(write);
  const server = held();
  start(server);
  await rows();
  const copy = await copied("Copy helper's address");
  const boxed = () => row("helper").queryByRole("textbox", { name: "helper's address" }) !== null;
  const before = [status(copy).textContent, boxed()];
  server.programs = [{ ...HELPER, key: NEW_KEY }, OTHER];

  await back();

  expect(before).toEqual(shown);
  expect([status(copyButton("Copy helper's address")).textContent, boxed()]).toEqual(["", false]);
  expect(document.body.textContent).not.toContain(HELPER.key);
});

test("a copy pressed before the list is read anew and answered after it shows nothing", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let take: () => void = () => {};
  clipboard(() => new Promise<void>((resolve) => (take = resolve)));
  const server = held();
  start(server);
  await rows();
  const copy = await copied("Copy helper's address");
  server.programs = [{ ...HELPER, key: NEW_KEY }, OTHER];

  await back();
  await act(async () => take());

  expect(status(copy).textContent).toBe("");
});

test("the stream gone and back, a box a person edited keeps what it holds and the others show the limits read anew", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const server = held();
  start(server);
  await rows();
  type(box("helper", "Launches a minute"), "8");
  server.programs = [{ ...HELPER, at_once: 5, key: NEW_KEY }, { ...OTHER, per_minute: 7 }];

  await back();

  expect([box("helper", "Launches a minute").value, box("helper", "Jobs not yet ended").value]).toEqual(["8", "5"]);
  expect(box("other", "Launches a minute").value).toBe("7");
});

test("while the list is read anew the rows stay, with no grey line; where no list is shown yet, the grey line stands", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let release: (response: Response) => void = () => {};
  const why = "/home/ana/.X/ai.json cannot be read: no JSON document";
  const server = held();
  start(server);
  await rows();
  server.read = () => new Promise<Response>((resolve) => (release = resolve));

  await back();
  const kept = [screen.queryAllByRole("region", { name: /^AI program / }).length, screen.queryByText("Reading the AI programs from the server…")];
  await act(async () => release(answer({ error: why }, 409)));
  await back();
  const refused = screen.queryByText("Reading the AI programs from the server…") !== null;
  await act(async () => release(answer({ programs: [HELPER] })));

  expect(kept).toEqual([2, null]);
  expect(refused).toBe(true);
  expect(await rows()).toHaveLength(1);
});

test("no second read while Tools is not open, nor when the tab comes to the front with nothing lost", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const { asked } = start(held(), "#/");
  await act(() => vi.advanceTimersByTimeAsync(0));

  await back();
  const away = reads(asked);
  act(() => {
    window.location.hash = "#/tools";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  await rows();
  act(() => hide(true));
  act(() => hide(false));
  await act(() => vi.advanceTimersByTimeAsync(0));
  act(() => FakeSource.last().emit("open"));
  await act(() => vi.advanceTimersByTimeAsync(0));

  expect(away).toBe(0);
  expect(reads(asked)).toBe(1);
});

test("retries of GET /api/ai do not overlap while a retry is already in flight", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let calls = 0;
  let release: (response: Response) => void = () => {};
  const server = held({
    read: () => {
      calls += 1;
      if (calls === 1) {
        return answer({ error: "the server is stopping" }, 503);
      }
      return new Promise<Response>((resolve) => {
        release = resolve;
      });
    },
  });
  // Fail /api/tools temporarily so live.ts keeps ticking again() every AGAIN ms while GET /api/ai #2 is in flight.
  let toolsFail = true;
  window.history.replaceState(null, "", "#/tools");
  serve((url, init) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: server.jobs });
    }
    if (url.pathname === "/api/tools") {
      return toolsFail ? answer({ error: "busy" }, 503) : answer({ tools: [tool()] });
    }
    if (url.pathname === "/api/projects") {
      return answer(projects());
    }
    if (url.pathname === "/api/ai") {
      return server.read?.(url, init);
    }
    return undefined;
  });
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(calls).toBe(1);

  await act(() => vi.advanceTimersByTimeAsync(AGAIN));
  expect(calls).toBe(2);
  await act(() => vi.advanceTimersByTimeAsync(AGAIN * 3));
  expect(calls).toBe(2);

  toolsFail = false;
  await act(async () => release(answer({ programs: [HELPER] })));
  expect(await rows()).toHaveLength(1);
});

test("a late pre-mutation GET /api/ai response neither overwrites saved limits nor resurrects a removed AI program", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let release: (response: Response) => void = () => {};
  const server = held();
  start(server);
  await rows();
  server.read = () => new Promise<Response>((resolve) => (release = resolve));

  await back();
  type(box("helper", "Launches a minute"), "12");
  await act(async () => {
    fireEvent.click(row("helper").getByRole("button", { name: "Save helper" }));
  });
  expect(box("helper", "Launches a minute").value).toBe("12");

  await act(async () => release(answer({ programs: [HELPER, OTHER] })));
  expect(box("helper", "Launches a minute").value).toBe("12");

  await back();
  fireEvent.click(row("helper").getByRole("button", { name: "Remove helper" }));
  await act(async () => {
    fireEvent.click(row("helper").getByRole("button", { name: "Remove it" }));
  });
  expect(screen.queryByRole("region", { name: "AI program helper" })).toBeNull();

  await act(async () => release(answer({ programs: [HELPER, OTHER] })));
  expect(screen.queryByRole("region", { name: "AI program helper" })).toBeNull();
  expect(screen.getByRole("region", { name: "AI program other" })).toBeDefined();
});
