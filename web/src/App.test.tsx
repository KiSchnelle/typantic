import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  answer,
  FakeSource,
  hide,
  job,
  PAGE,
  projects,
  row,
  serve,
  streams,
  tool,
} from "../test/server.ts";
import App from "./App.tsx";
import { AGAIN, SILENCE } from "./live.ts";
import type { AiProgram, PageData, ProjectList, Summary, Tooled } from "./types.ts";

// What the faked server answers, read at each request, so a test can change it.
type Server = {
  jobs?: Summary[];
  tools?: Tooled[];
  projects?: ProjectList;
  programs?: AiProgram[];
  status?: number;
};

function route(server: Server) {
  return (url: URL) => {
    const status = server.status ?? 200;
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: server.jobs ?? [] }, status);
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: server.tools ?? [tool()] }, status);
    }
    if (url.pathname === "/api/projects") {
      return answer(server.projects ?? projects(), status);
    }
    if (url.pathname === "/api/ai") {
      return answer({ programs: server.programs ?? [] }, status);
    }
    return undefined;
  };
}

// Load the page; its stream, where a visible tab opens one, says it is open,
// as the server's does once it listens.
function start(server: Server = {}, page: PageData = PAGE, hash = "#/") {
  window.history.replaceState(null, "", hash);
  const asked = serve(route(server));
  render(<App page={page} />);
  const stream = FakeSource.made.at(-1);
  if (stream !== undefined) {
    act(() => stream.emit("open"));
  }
  return asked;
}

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

// Each test opens on Jobs unless it says otherwise, whatever address the test
// before it left.
beforeEach(() => {
  window.history.replaceState(null, "", "#/");
  streams();
  hide(false);
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

// The parts of the side bar's foot, in order.
function foot(side: HTMLElement): string[] {
  return [...within(side).getByText("Machine").parentElement!.children].map((each) => each.textContent!);
}

test("the side bar names the package and the places, and at its foot the machine, the tab's project, the theme, the version and the dot", async () => {
  start();

  const side = screen.getByRole("complementary", { name: "X" });
  const project = (await within(side).findByRole("combobox", { name: "Project" })) as HTMLSelectElement;
  expect(within(side).getByText("X").className).toContain("text-accent");
  expect(foot(side)).toEqual([
    "Machinelogin1.cluster.example",
    "Projectdefault",
    "ThemeSystemLightDark",
    "0.4.0",
    "live",
  ]);
  expect(project.value).toBe("default");
  const places = within(screen.getByRole("navigation", { name: "Places" }));
  expect(places.getAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
    ["Jobs", "#/"],
    ["New job", "#/new"],
    ["Projects", "#/projects"],
    ["Tools", "#/tools"],
  ]);
  expect(places.getByRole("link", { name: "Jobs" }).getAttribute("aria-current")).toBe("page");
  expect(document.title).toBe("X · login1.cluster.example");
});

test("under 640 px the side bar is as high as what it holds and the place starts right under it, where the page is shorter than the window too", () => {
  start();

  const shell = screen.getByRole("complementary", { name: "X" }).parentElement!;
  expect(shell.className.split(" ")).toEqual(expect.arrayContaining(["min-h-screen", "flex-wrap", "max-sm:content-start"]));
});

// jsdom applies no style sheet and lays nothing out: these hold the classes
// that make it so, not that a browser keeps the side bar in view.
test("from the width of both columns' bases the side bar stands beside the place, as high as the window, held there while the page scrolls, and scrolls by itself", () => {
  start();

  const side = screen.getByRole("complementary", { name: "X" });
  const basis = (element: Element) => Number(/(?:^| )basis-(\d+)(?: |$)/.exec(element.className)![1]) / 4;
  expect(basis(side) + basis(screen.getByRole("main"))).toBe(49.5);
  expect(side.parentElement!.className.split(" ")).toContain("min-[49.5rem]:flex-nowrap");
  expect(side.className.split(" ")).toEqual(
    expect.arrayContaining(["min-[49.5rem]:sticky", "min-[49.5rem]:top-0", "min-[49.5rem]:h-dvh", "min-[49.5rem]:overflow-y-auto"]),
  );
  expect(side.className.split(" ").filter((each) => each.includes(":") && !each.startsWith("min-[49.5rem]:"))).toEqual([]);
});

// The sentence under each place's title.
const SAID = {
  jobs: "Every project's jobs, newest first. Rows change by themselves as the server learns of them.",
  new: "Pick a command. Its form is made from the tool's own settings; the tool decides what is valid.",
  projects: "A project holds the folders a form may browse, where its jobs run, and its usual values.",
  tools:
    "Every tool installed beside the server, with its version and how many commands New job offers of it. A tool or a command that cannot be used says why.",
};

// The header of the place shown: its title, the sentence under it, and what
// stands at its right.
function header(title: string) {
  return screen.getByRole("heading", { level: 1, name: title }).closest("header")!;
}

test("each place says in grey under its title what it lists", async () => {
  start({ jobs: [job()] });
  await screen.findByRole("table");
  const said: [string | null, string][] = [];
  for (const [hash, title] of [
    ["#/", "Jobs"],
    ["#/new", "New job"],
    ["#/projects", "Projects"],
    ["#/tools", "Tools"],
  ]) {
    go(hash!);
    const sentence = screen.getByRole("heading", { level: 1, name: title }).nextElementSibling!;
    said.push([sentence.textContent, sentence.className]);
  }

  const grey = "m-0 text-ink-muted";
  expect(said).toEqual([
    [SAID.jobs, grey],
    [SAID.new, grey],
    [SAID.projects, grey],
    [SAID.tools, grey],
  ]);
});

test("Jobs has New job at the right of its title, a link to New job, the first day too", async () => {
  start({ jobs: [] });
  await screen.findByText("No jobs yet: choose a command in New job.");
  const first = header("Jobs");
  const link = within(first).getByRole("link", { name: "New job" });
  const placed = [first.lastElementChild === link, link.getAttribute("href"), link.className];
  cleanup();

  start({ jobs: [job()] });
  await screen.findByRole("table");

  expect(placed).toEqual([true, "#/new", expect.stringContaining("bg-accent")]);
  expect(within(header("Jobs")).getByRole("link", { name: "New job" }).getAttribute("href")).toBe("#/new");
});

test("a brand names the page in its accent and keeps the package beside the version", async () => {
  const branded = { ...PAGE, brand: { name: "Zeta", accent: "#0F766E" } };
  start({}, branded);

  const side = screen.getByRole("complementary", { name: "Zeta" });
  await within(side).findByRole("combobox", { name: "Project" });
  expect(within(side).getByText("Zeta").style.color).toBe("rgb(15, 118, 110)");
  expect(foot(side)[3]).toBe("X 0.4.0");
  expect(document.title).toBe("Zeta · login1.cluster.example");
});

test("the stream is opened first, then the tools and the projects are read, and the jobs once it is open", async () => {
  const order: string[] = [];
  class Opened extends FakeSource {
    constructor(url: string) {
      super(url);
      order.push(url);
    }
  }
  vi.stubGlobal("EventSource", Opened);
  const answering = route({});
  serve((url) => {
    order.push(url.pathname);
    return answering(url);
  });
  render(<App page={PAGE} />);
  await act(async () => {});
  const before = [...order];

  act(() => FakeSource.last().emit("open"));
  await screen.findByText("No jobs yet: choose a command in New job.");

  expect(before).toEqual(["/api/events", "/api/tools", "/api/projects"]);
  expect(order).toEqual(["/api/events", "/api/tools", "/api/projects", "/api/jobs"]);
});

test("a change heard while the first list is on its way shows on top of it, not before", async () => {
  let release: () => void = () => {};
  const held = new Promise<void>((resolve) => {
    release = resolve;
  });
  const answering = route({});
  serve(async (url) => {
    if (url.pathname === "/api/jobs") {
      await held;
      return answer({
        jobs: [
          job({ id: "20261119-140212-0002", app: "two", message: "on login1 since 14:02" }),
          job({ id: "20261119-140212-0001", app: "one" }),
        ],
      });
    }
    return answering(url);
  });
  render(<App page={PAGE} />);
  const stream = FakeSource.last();

  act(() => stream.emit("open"));
  act(() => stream.emit("job", job({ id: "20261119-140212-0002", app: "two", state: "done", message: "exit status 0" })));
  act(() => stream.emit("deleted", { id: "20261119-140212-0001" }));
  const early = screen.getByRole("main").textContent;
  await act(async () => release());

  const rows = within(screen.getByRole("table")).getAllByRole("row").slice(1);
  expect(early).toBe(`Jobs${SAID.jobs}New jobReading the jobs from the server…`);
  expect(rows.map((each) => each.textContent)).toEqual([
    "donetwo resizeexit status 0default · here2026-11-19 14:02 UTC",
  ]);
});

test("a job that ends while the stream is away is shown once the new stream is open", async () => {
  vi.useFakeTimers();
  const server: Server = { jobs: [job()] };
  start(server);
  await act(() => vi.advanceTimersByTimeAsync(0));

  act(() => FakeSource.last().emit("error"));
  await act(() => vi.advanceTimersByTimeAsync(2_000));
  // The job ends after the page's ask was answered, before the new stream
  // listens: no stream hears it.
  server.jobs = [job({ state: "done", message: "exit status 0" })];
  act(() => FakeSource.last().emit("open"));
  await act(() => vi.advanceTimersByTimeAsync(0));

  expect(screen.getByText("live")).toBeDefined();
  expect(screen.getByText("exit status 0")).toBeDefined();
});

test("a hidden tab shown again reads the jobs once its stream is open", async () => {
  vi.useFakeTimers();
  const server: Server = { jobs: [job()] };
  start(server);
  await act(() => vi.advanceTimersByTimeAsync(0));

  act(() => hide(true));
  act(() => hide(false));
  await act(() => vi.advanceTimersByTimeAsync(0));
  server.jobs = [job({ state: "done", message: "exit status 0" })];
  act(() => FakeSource.last().emit("open"));
  await act(() => vi.advanceTimersByTimeAsync(0));

  expect(screen.getByText("exit status 0")).toBeDefined();
});

test("after a break the stream comes back and the tools and the projects are read again", async () => {
  vi.useFakeTimers();
  const server: Server = {};
  start(server, PAGE, "#/tools");
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(screen.getByText("1.2")).toBeDefined();

  server.tools = [tool({ version: "1.3" })];
  server.projects = projects({ refused: { broken: "roots: Field required" } });
  act(() => FakeSource.last().emit("error"));
  await act(() => vi.advanceTimersByTimeAsync(2_000));

  expect(screen.getByText("1.3")).toBeDefined();
  go("#/projects");
  expect(screen.getByText("refused: roots: Field required")).toBeDefined();
});

const JOBS = [
  job({ id: "20261119-140707-aaaa", name: "holiday day 16", project: "holiday", location: "gpu" }),
  job({ id: "20261119-135800-bbbb", state: "failed", message: "exit status 1", launched: "2026-11-19T13:58:00Z" }),
  job({ id: "20261119-134000-cccc", state: "done", message: "exit status 0", location: null }),
];

test("Jobs lists each job: its state, command, name, sentence, place and start", async () => {
  start({ jobs: JOBS });

  const table = await screen.findByRole("table");
  const rows = within(table).getAllByRole("row").map((each) => each.textContent);
  expect(rows).toEqual([
    "StateJobWhere it runsStartedAction",
    "runningimgtool resize· holiday day 16on login1 since 14:02holiday · gpu2026-11-19 14:02 UTCStop",
    "failedimgtool resizeexit status 1default · here2026-11-19 13:58 UTC",
    "doneimgtool resizeexit status 0default2026-11-19 14:02 UTC",
  ]);
});

// A job helper launched, one the person launched, and one other launched
// that ran nowhere the page names.
const LAUNCHED = [
  job({ id: "20261122-091207-aaaa", project: "holiday", location: "here", by: "helper", launched: "2026-11-22T09:12:07Z" }),
  job({ id: "20261122-091000-bbbb", project: "holiday", location: "here", launched: "2026-11-22T09:10:00Z" }),
  job({ id: "20261122-090000-cccc", location: null, by: "other", state: "done", message: "exit status 0", launched: "2026-11-22T09:00:00Z" }),
];

test("a job an AI program launched says which after where it runs, in the location's grey; one the person launched says nothing new", async () => {
  start({ jobs: LAUNCHED });

  const rows = within(await screen.findByRole("table")).getAllByRole("row").slice(1) as HTMLTableRowElement[];
  const cells = rows.map((row) => row.cells[2]!);
  const by = within(cells[0]!).getByText("· by helper");
  const location = within(cells[0]!).getByText("· here");
  expect(cells.map((cell) => cell.textContent)).toEqual(["holiday · here · by helper", "holiday · here", "default · by other"]);
  expect(by.className.split(" ")).toEqual(expect.arrayContaining(location.className.split(" ")));
  expect(rows[0]!.textContent).toBe("runningimgtool resizeon login1 since 14:02holiday · here · by helper2026-11-22 09:12 UTCStop");
});

test("a job the person runs again from the page loses its AI program's name with that run, as the stream tells it", async () => {
  start({ jobs: LAUNCHED });
  const table = await screen.findByRole("table");
  const before = within(table).getAllByRole("row")[1]!.textContent;

  act(() => FakeSource.last().emit("job", { ...LAUNCHED[0]!, run: 2, by: null, launched: "2026-11-22T09:30:00Z" }));

  expect(before).toContain("holiday · here · by helper");
  expect((within(table).getAllByRole("row")[1] as HTMLTableRowElement).cells[2]!.textContent).toBe("holiday · here");
  expect(screen.queryByText("· by helper")).toBeNull();
});

test("Find finds a job by the AI program that launched it, by its name and as the row writes it", async () => {
  start({ jobs: LAUNCHED });
  const find = await screen.findByRole("searchbox", { name: "Find" });
  // The cell under Where it runs of each row shown.
  const where = () =>
    within(screen.getByRole("table"))
      .getAllByRole("row")
      .slice(1)
      .map((row) => (row as HTMLTableRowElement).cells[2]!.textContent);
  const found: (string | null)[][] = [];

  for (const text of ["helper", "by helper", "BY OTHER", "by", "by nobody"]) {
    type(find, text);
    found.push(screen.queryByRole("table") === null ? [] : where());
  }

  expect(found).toEqual([
    ["holiday · here · by helper"],
    ["holiday · here · by helper"],
    ["default · by other"],
    ["holiday · here · by helper", "default · by other"],
    [],
  ]);
});

test("each row, a card under 640 px, keeps a cell under each of the head's five columns, an ended job's empty Action too", async () => {
  start({ jobs: JOBS });

  const table = await screen.findByRole("table");
  const heads = within(table).getAllByRole("columnheader").map((each) => each.textContent);
  const cells = within(table)
    .getAllByRole("row")
    .slice(1)
    .map((each) => within(each).getAllByRole("cell").map((cell) => cell.textContent));
  expect(heads).toEqual(["State", "Job", "Where it runs", "Started", "Action"]);
  expect(cells.map((each) => each.length)).toEqual([5, 5, 5]);
  expect(cells.map((each) => each[4])).toEqual(["Stop", "", ""]);
});

test("a job's row shows its run from the second on, and its command's marks as New job shows them", async () => {
  start({
    jobs: [
      job({ id: "20261119-140707-aaaa", name: "holiday d16", run: 2, state: "failed", message: "exit status 1" }),
      job({ id: "20261119-135500-bbbb", words: ["wait"], marks: ["service"] }),
      job({ id: "20261119-134000-cccc", words: ["clean"], marks: ["destructive", "file_only"], run: 3, state: "done", message: "exit status 0" }),
      job({ id: "20261119-133000-dddd", state: "done", message: "exit status 0" }),
    ],
    tools: TOOLS,
  });
  const rows = within(await screen.findByRole("table"))
    .getAllByRole("row")
    .slice(1) as HTMLTableRowElement[];
  const jobs = rows.map((row) => row.cells[1]!.textContent);
  const run = within(rows[0]!).getByText("run 2").className;
  // How a mark is drawn: its element, its classes, its words and its icon.
  const drawn = (mark: HTMLElement) => [mark.tagName, mark.className, mark.textContent, mark.querySelector("svg") !== null];
  const marks = [within(rows[1]!).getByText("service"), within(rows[2]!).getByText("destructive")].map(drawn);
  go("#/new");
  const listed = within(screen.getByRole("region", { name: "Commands" }));

  expect(jobs).toEqual([
    "imgtool resize· holiday d16run 2exit status 1",
    "imgtool waitserviceon login1 since 14:02",
    "imgtool cleanrun 3destructiveexit status 0",
    "imgtool resizeexit status 0",
  ]);
  expect(run).toBe("text-small text-ink-muted");
  expect(marks).toEqual([drawn(listed.getByText("service")), drawn(listed.getByText("destructive"))]);
  expect(marks[0]![3]).toBe(false);
  expect(marks[1]![1]).toContain("text-failed");
  expect(marks[1]![3]).toBe(true);
});

test("the chips count each state, and a chip, kept in the address, filters", async () => {
  start({ jobs: JOBS });
  const chips = within(await screen.findByRole("group", { name: "Filter by state" }));

  expect(chips.getAllByRole("button").map((each) => each.textContent)).toEqual([
    "all3",
    "running1",
    "queued0",
    "failed1",
    "stopped0",
    "done1",
  ]);
  fireEvent.click(chips.getByRole("button", { name: /^failed/ }));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));

  expect(window.location.hash).toBe("#/?state=failed");
  expect(chips.getByRole("button", { name: /^failed/ }).getAttribute("aria-pressed")).toBe("true");
  expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2);
  go("#/?state=queued");
  expect(screen.queryByRole("table")).toBeNull();
});

const FOUND = [
  job({ id: "20261119-140707-aaaa", name: "holiday day 16", project: "holiday", location: "gpu" }),
  job({ id: "20261119-135800-bbbb", state: "failed", message: "exit status 1" }),
  job({ id: "20261119-134000-cccc", words: ["wait"], project: "holiday", state: "done", message: "exit status 0" }),
  job({ id: "20261119-133000-dddd", words: ["wait"], state: "failed", message: "exit status 2" }),
];

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
}

function chips(): string[] {
  return within(screen.getByRole("group", { name: "Filter by state" }))
    .getAllByRole("button")
    .map((each) => each.textContent!);
}

// The Job cell of each row of the table.
function listed(): string[] {
  return within(screen.getByRole("table"))
    .getAllByRole("row")
    .slice(1)
    .map((each) => (each as HTMLTableRowElement).cells[1]!.textContent!);
}

test("Find, a search box bound to its label, narrows the rows and the chips' counts whatever the case, and Esc brings them back", async () => {
  start({ jobs: FOUND });
  const find = (await screen.findByRole("searchbox", { name: "Find" })) as HTMLInputElement;

  type(find, "HOLIDAY");
  const narrowed = [chips(), listed()];
  fireEvent.keyDown(find, { key: "Escape" });

  expect(find.type).toBe("search");
  expect(narrowed).toEqual([
    ["all2", "running1", "queued0", "failed0", "stopped0", "done1"],
    ["imgtool resize· holiday day 16on login1 since 14:02", "imgtool waitexit status 0"],
  ]);
  expect(find.value).toBe("");
  expect(chips()[0]).toBe("all4");
  expect(listed()).toHaveLength(4);
});

test("Find looks in all a row shows, as the row writes it, and in the job's id", async () => {
  const again = job({
    id: "20261118-093000-eeee",
    words: ["serve"],
    run: 2,
    marks: ["service", "hidden"],
    state: "stopped",
    message: "stopped on request",
    launched: "2026-11-18T09:30:00Z",
  });
  start({ jobs: [...FOUND, again] });
  const find = await screen.findByRole("searchbox", { name: "Find" });
  const row = within(screen.getByRole("table")).getAllByRole("row").at(-1)!.textContent;
  const found: number[] = [];

  for (const text of [
    "failed",
    "imgtool wait",
    "day 16",
    "run 2",
    "service",
    "status 2",
    "holiday",
    "gpu",
    "2026-11-18 09:30",
    "eeee",
    "run 1",
    "hidden",
  ]) {
    type(find, text);
    found.push(screen.queryByRole("table") === null ? 0 : listed().length);
  }

  expect(row).toBe("stoppedimgtool serverun 2servicestopped on requestdefault · here2026-11-18 09:30 UTC");
  expect(found).toEqual([2, 2, 1, 1, 1, 1, 2, 1, 1, 1, 0, 0]);
});

test("a text no row holds says so, trimmed, in place of the table, and the sentence describes the box", async () => {
  start({ jobs: FOUND });
  const find = await screen.findByRole("searchbox", { name: "Find" });
  const before = find.getAttribute("aria-describedby");

  type(find, "  resizee ");

  const sentence = screen.getByText("No job matches resizee.");
  expect(before).toBeNull();
  expect(screen.queryByRole("table")).toBeNull();
  expect(sentence.className).toBe("m-0 text-ink-muted");
  expect(find.getAttribute("aria-describedby")).toBe(sentence.id);
  expect(chips()).toEqual(["all0", "running0", "queued0", "failed0", "stopped0", "done0"]);
});

test("a chip chosen keeps Find's text; a chip with no match counts 0 and, chosen, says so", async () => {
  start({ jobs: FOUND });
  const find = await screen.findByRole("searchbox", { name: "Find" });

  type(find, "wait");
  go("#/?state=failed");
  const failed = [(find as HTMLInputElement).value, listed()];
  go("#/?state=running");

  expect(failed).toEqual(["wait", ["imgtool waitexit status 2"]]);
  expect(chips()[1]).toBe("running0");
  expect(screen.queryByRole("table")).toBeNull();
  expect(screen.getByText("No job matches wait.")).toBeDefined();
  type(find, "");
  expect(screen.queryByText(/^No job matches/)).toBeNull();
  expect(listed()).toEqual(["imgtool resize· holiday day 16on login1 since 14:02"]);
});

test("a chip with no job and no text shows no table and no sentence, as without Find", async () => {
  start({ jobs: FOUND });
  await screen.findByRole("table");

  go("#/?state=queued");

  expect(screen.queryByRole("table")).toBeNull();
  expect(screen.queryByText(/^No job matches/)).toBeNull();
});

test("the line under the table counts the jobs that match, and Show all shows them all", async () => {
  const many = Array.from({ length: 106 }, (_, index) =>
    job({ id: `${3000 - index}`, name: index < 103 ? "batch" : null }),
  );
  start({ jobs: many });
  const find = await screen.findByRole("searchbox", { name: "Find" });

  type(find, "batch");
  expect(screen.getByText("… the newest 100")).toBeDefined();
  fireEvent.click(screen.getByRole("button", { name: "Show all 103" }));

  expect(listed()).toHaveLength(103);
});

// Drawing 150 rows again at each keystroke takes seconds on a loaded machine, so
// this test is given longer than the others.
test("Show all holds for its chip whatever is typed, a text no row holds too, until the chip changes or Jobs is left", { timeout: 20_000 }, async () => {
  const many = Array.from({ length: 150 }, (_, index) =>
    job({ id: `${5000 - index}`, name: index < 120 ? "batch" : null }),
  );
  start({ jobs: many });
  const find = await screen.findByRole("searchbox", { name: "Find" });
  const rows = () => (screen.queryByRole("table") === null ? 0 : listed().length);
  fireEvent.click(screen.getByRole("button", { name: "Show all 150" }));

  const typed: [number, boolean][] = [];
  for (const text of ["b", "bz", "b", ""]) {
    type(find, text);
    typed.push([rows(), screen.queryByText("No job matches bz.") !== null]);
  }
  go("#/?state=running");
  const chosen = rows();
  go("#/");
  const back = rows();
  fireEvent.click(screen.getByRole("button", { name: "Show all 150" }));
  go("#/tools");
  go("#/");

  expect(typed).toEqual([
    [120, false],
    [0, true],
    [120, false],
    [150, false],
  ]);
  expect([chosen, back]).toEqual([100, 100]);
  expect(rows()).toBe(100);
});

test("Find is kept neither in the address nor in the tab: a place left and opened again finds it empty", async () => {
  start({ jobs: FOUND });
  type(await screen.findByRole("searchbox", { name: "Find" }), "holiday");
  const address = window.location.hash;
  const storage = window.sessionStorage;
  const kept = Object.fromEntries(
    Array.from({ length: storage.length }, (_, at) => [storage.key(at), storage.getItem(storage.key(at)!)]),
  );

  go("#/tools");
  go("#/");

  expect(address).toBe("#/");
  expect(kept).toEqual({ address: "#/", project: "default" });
  expect((screen.getByRole("searchbox", { name: "Find" }) as HTMLInputElement).value).toBe("");
});

// The served projects of the tests on Jobs' Project: default and holiday.
const TWO = projects({
  projects: { ...projects().projects, holiday: { ...projects().projects["default"]!, roots: ["/data"] } },
});

function choice(): HTMLSelectElement {
  return within(screen.getByRole("main")).getByRole("combobox", { name: "Project" }) as HTMLSelectElement;
}

function choose(name: string) {
  fireEvent.change(choice(), { target: { value: name } });
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
}

test("Jobs' Project, beside Find, offers All projects, which holds at first, and each project; a choice shows exactly its jobs, kept in the address", async () => {
  start({ jobs: [...FOUND, job({ id: "20261119-120000-eeee", project: "holiday day" })], projects: TWO });
  await screen.findByRole("searchbox", { name: "Find" });
  const offered = [...choice().options].map((each) => [each.value, each.textContent]);
  const first = choice().value;

  choose("holiday");

  expect(offered).toEqual([
    ["", "All projects"],
    ["default", "default"],
    ["holiday", "holiday"],
    ["holiday day", "holiday day"],
  ]);
  expect(first).toBe("");
  expect(window.location.hash).toBe("#/?project=holiday");
  expect(choice().value).toBe("holiday");
  expect(listed()).toEqual(["imgtool resize· holiday day 16on login1 since 14:02", "imgtool waitexit status 0"]);
  expect(chips()).toEqual(["all2", "running1", "queued0", "failed0", "stopped0", "done1"]);
  choose("");
  expect(window.location.hash).toBe("#/");
  expect(listed()).toHaveLength(5);
});

test("Project works with the chips and Find: the chips count what both leave, a chip keeps the project and a project the chip", async () => {
  start({ jobs: FOUND, projects: TWO });
  const find = await screen.findByRole("searchbox", { name: "Find" });

  choose("default");
  type(find, "wait");
  const narrowed = [chips(), listed()];
  fireEvent.click(within(screen.getByRole("group", { name: "Filter by state" })).getByRole("button", { name: /^done/ }));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const done = [window.location.hash, screen.getByText("No job matches wait.").textContent];
  choose("holiday");

  expect(narrowed).toEqual([
    ["all1", "running0", "queued0", "failed1", "stopped0", "done0"],
    ["imgtool waitexit status 2"],
  ]);
  expect(done).toEqual(["#/?state=done&project=default", "No job matches wait."]);
  expect(window.location.hash).toBe("#/?state=done&project=holiday");
  expect((find as HTMLInputElement).value).toBe("wait");
  expect(listed()).toEqual(["imgtool waitexit status 0"]);
});

test("the chosen project holds across a reload and the browser's Back", async () => {
  start({ jobs: FOUND, projects: TWO }, PAGE, "#/?state=failed&project=default");
  await screen.findByRole("table");
  const loaded = [choice().value, listed()];
  go("#/?project=holiday");
  go("#/tools");
  go("#/?project=holiday");
  const back = [choice().value, listed().length];
  go("#/?state=failed&project=default");

  expect(loaded).toEqual(["default", ["imgtool resizeexit status 1", "imgtool waitexit status 2"]]);
  expect(back).toEqual(["holiday", 2]);
  expect(choice().value).toBe("default");
  expect(window.sessionStorage.getItem("address")).toBe("#/?state=failed&project=default");
});

test("a chosen project with no job, or one that is gone, says so in place of the table, and All projects leaves it", async () => {
  start({ jobs: FOUND, projects: TWO }, PAGE, "#/?project=gone");
  const sentence = await screen.findByText("Project gone has no job.");
  const shown = [choice().value, [...choice().options].map((each) => each.value), choice().getAttribute("aria-describedby")];
  type(screen.getByRole("searchbox", { name: "Find" }), "wait");
  const typed = [screen.queryByText(/^No job matches/), screen.getByRole("searchbox", { name: "Find" }).getAttribute("aria-describedby")];

  choose("");

  expect(shown).toEqual(["gone", ["", "default", "holiday", "gone"], sentence.id]);
  expect(typed).toEqual([null, null]);
  expect(screen.queryByText("Project gone has no job.")).toBeNull();
  expect(listed()).toHaveLength(2);
});

test("a project chosen where no job is listed at all keeps its choice, to leave it", async () => {
  start({ jobs: [], projects: TWO }, PAGE, "#/?project=holiday");
  await screen.findByText("Project holiday has no job.");

  choose("");

  expect(screen.getByText("No jobs yet: choose a command in New job.")).toBeDefined();
  expect(within(screen.getByRole("main")).queryByRole("combobox", { name: "Project" })).toBeNull();
});

test("with one project only there is no Project on Jobs, unless the address names one", async () => {
  start({ jobs: FOUND.map((each) => ({ ...each, project: "default" })) });
  await screen.findByRole("searchbox", { name: "Find" });
  const alone = within(screen.getByRole("main")).queryByRole("combobox", { name: "Project" });

  go("#/?project=default");

  expect(alone).toBeNull();
  expect(choice().value).toBe("default");
  expect(listed()).toHaveLength(4);
});

test("Jobs' Project is its own: the side bar's Project neither sets it nor follows it", async () => {
  start({ jobs: FOUND, projects: TWO });
  await screen.findByRole("searchbox", { name: "Find" });
  const side = within(screen.getByRole("complementary"));
  const sideChoice = () => side.getByRole("combobox", { name: "Project" }) as HTMLSelectElement;

  fireEvent.change(sideChoice(), { target: { value: "holiday" } });
  const after = [choice().value, window.location.hash];
  choose("default");

  expect(after).toEqual(["", "#/"]);
  expect(sideChoice().value).toBe("holiday");
  expect(window.sessionStorage.getItem("project")).toBe("holiday");
});

test("with no job there is no Find", async () => {
  start({ jobs: [] });
  await screen.findByText("No jobs yet: choose a command in New job.");

  expect(screen.queryByRole("searchbox")).toBeNull();
});

test("the newest 100 are shown, and all on request", async () => {
  const many = Array.from({ length: 103 }, (_, index) => job({ id: `${2000 - index}` }));
  start({ jobs: many });

  await screen.findByText("… the newest 100");
  expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(101);
  fireEvent.click(screen.getByRole("button", { name: "Show all 103" }));

  expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(104);
  expect(screen.queryByText("… the newest 100")).toBeNull();
});

test("a job launched elsewhere goes live in the list, changes and goes, without a reload", async () => {
  start({ jobs: [] });
  await screen.findByText("No jobs yet: choose a command in New job.");
  const stream = FakeSource.last();

  act(() => stream.emit("job", job({ state: "queued", message: "starting" })));
  expect(await screen.findByText("starting")).toBeDefined();
  act(() => stream.emit("job", job({ state: "done", message: "exit status 0" })));
  expect(screen.getByText("exit status 0")).toBeDefined();
  expect(screen.queryByText("starting")).toBeNull();
  act(() => stream.emit("deleted", { id: job().id }));

  expect(screen.getByText("No jobs yet: choose a command in New job.")).toBeDefined();
});

test("a hidden tab counts the jobs that end in its title, and shown, forgets them", async () => {
  vi.useFakeTimers();
  const server: Server = { jobs: [job()] };
  start(server);
  await act(() => vi.advanceTimersByTimeAsync(0));

  act(() => hide(true));
  server.jobs = [job({ state: "failed", message: "exit status 1" })];
  await act(() => vi.advanceTimersByTimeAsync(15_000));
  expect(document.title).toBe("(1) X · login1.cluster.example");
  act(() => hide(false));

  expect(document.title).toBe("X · login1.cluster.example");
});

const FINISHED = [
  job({ id: "20261119-140212-0003", state: "done", message: "exit status 0" }),
  job({ id: "20261119-140212-0002", state: "failed", message: "exit status 1" }),
  job({ id: "20261119-140212-0001", state: "stopped", message: "stopped on request" }),
];

test("a tab opened in the background counts only the jobs that end after its first list", async () => {
  vi.useFakeTimers();
  hide(true);
  const server: Server = { jobs: [job({ id: "20261119-140212-0004" }), ...FINISHED] };
  start(server, PAGE, "#/tools");
  await act(() => vi.advanceTimersByTimeAsync(0));
  const first = document.title;

  server.jobs = [job({ id: "20261119-140212-0004", state: "done", message: "exit status 0" }), ...FINISHED];
  await act(() => vi.advanceTimersByTimeAsync(15_000));

  expect(first).toBe("X · login1.cluster.example");
  expect(document.title).toBe("(1) X · login1.cluster.example");
});

test("a hidden tab whose first ask is not answered takes the next list without counting", async () => {
  vi.useFakeTimers();
  hide(true);
  const server: Server = { jobs: FINISHED, status: 503 };
  start(server, PAGE, "#/tools");
  await act(() => vi.advanceTimersByTimeAsync(0));

  server.status = 200;
  await act(() => vi.advanceTimersByTimeAsync(15_000));

  expect(document.title).toBe("X · login1.cluster.example");
});

test("a change heard before the first list starts no count in a tab hidden then", async () => {
  vi.useFakeTimers();
  window.history.replaceState(null, "", "#/");
  let calls = 0;
  const answering = route({ jobs: FINISHED });
  serve((url) => {
    if (url.pathname === "/api/jobs" && ++calls === 1) {
      return new Promise<Response>(() => {});
    }
    return answering(url);
  });
  render(<App page={PAGE} />);

  act(() => FakeSource.last().emit("open"));
  act(() => FakeSource.last().emit("job", FINISHED[0]));
  act(() => hide(true));
  await act(() => vi.advanceTimersByTimeAsync(15_000));

  expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(4);
  expect(document.title).toBe("X · login1.cluster.example");
});

test("a tab not let in shows the sentence, keeps its screen, and Try again loads the page", async () => {
  vi.useFakeTimers();
  const reload = vi.fn();
  vi.stubGlobal("location", { ...window.location, reload, hash: "#/" });
  const server: Server = { jobs: [job()] };
  start(server);
  await act(() => vi.advanceTimersByTimeAsync(0));

  server.status = 401;
  act(() => FakeSource.last().emit("error"));
  await act(() => vi.advanceTimersByTimeAsync(2_000));

  const band = screen.getByRole("status");
  expect(band.textContent).toContain(
    "This tab is not let in: open the Open: line the server printed, here or in another tab of this browser.",
  );
  expect(screen.getByText("not let in")).toBeDefined();
  expect(within(screen.getByRole("table")).getAllByRole("row")).toHaveLength(2);
  expect(FakeSource.last().closed).toBe(true);
  fireEvent.click(within(band).getByRole("button", { name: "Try again" }));

  expect(reload).toHaveBeenCalledOnce();
});

test("a server that does not answer is said so above the place", async () => {
  vi.useFakeTimers();
  start({ jobs: [job()] });
  await vi.advanceTimersByTimeAsync(0);

  serve(() => answer({ error: "the server is stopping" }, 503));
  act(() => FakeSource.last().emit("error"));
  expect(screen.getByText("reconnecting")).toBeDefined();
  await act(() => vi.advanceTimersByTimeAsync(2_000));

  expect(screen.getByRole("status").textContent).toBe(
    "The server does not answer: it may have stopped, or the tunnel closed. The page tries again by itself.",
  );
  expect(screen.getByText("not answering")).toBeDefined();
  expect(screen.getByRole("table")).toBeDefined();
});

const SILENT =
  "The server does not answer: it may have stopped, or the tunnel closed. The page tries again by itself.";

test("a describe slower than 15 s is waited for, and Tools lists the tool it describes", async () => {
  vi.useFakeTimers();
  const answering = route({});
  serve((url, init) =>
    url.pathname === "/api/tools"
      ? new Promise<Response>((resolve, reject) => {
          setTimeout(() => resolve(answer({ tools: [tool()] })), 50_000);
          init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        })
      : answering(url),
  );
  window.history.replaceState(null, "", "#/tools");
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));

  // The server pings the stream every 15 s meanwhile.
  const pinging = setInterval(() => FakeSource.last().emit("ping", {}), 15_000);
  await act(() => vi.advanceTimersByTimeAsync(50_000));
  clearInterval(pinging);

  expect(screen.getByRole("heading", { name: "imgtool" })).toBeDefined();
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getByText("live")).toBeDefined();
  expect(FakeSource.made).toHaveLength(1);
});

test("a stream that goes silent turns the dot amber, and the band shows where the server does not answer", async () => {
  vi.useFakeTimers();
  start({ jobs: [job()] });
  await act(() => vi.advanceTimersByTimeAsync(0));
  const live = screen.getByText("live").className;
  serve(() => answer({ error: "the server is stopping" }, 503));

  await act(() => vi.advanceTimersByTimeAsync(SILENCE));
  const dot = screen.queryByText("reconnecting")?.className;
  await act(() => vi.advanceTimersByTimeAsync(AGAIN));

  // The dot's green is text-done, its amber text-waiting.
  expect(live).toContain("text-done");
  expect(dot).toContain("text-waiting");
  expect(FakeSource.made[0].closed).toBe(true);
  expect(screen.getByRole("status").textContent).toBe(SILENT);
  expect(screen.getByText("not answering").className).toContain("text-waiting");
  expect(screen.getByRole("table")).toBeDefined();
});

test("a read that is not answered shows the band and is asked again until it is", async () => {
  vi.useFakeTimers();
  let broken = true;
  const answering = route({});
  const asked = serve((url) =>
    url.pathname === "/api/projects" && broken
      ? new Response("Internal Server Error", { status: 500 })
      : answering(url),
  );
  window.history.replaceState(null, "", "#/projects");
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
  await act(() => vi.advanceTimersByTimeAsync(AGAIN));

  const band = screen.getByRole("status").textContent;
  const dot = screen.queryByText("not answering");
  broken = false;
  await act(() => vi.advanceTimersByTimeAsync(AGAIN));

  expect(band).toBe(SILENT);
  expect(dot).not.toBeNull();
  expect(asked.filter((url) => url.pathname === "/api/projects")).toHaveLength(3);
  expect(screen.queryByRole("status")).toBeNull();
  expect(screen.getByText("live")).toBeDefined();
  expect(screen.getByRole("region", { name: "Project default" })).toBeDefined();
});

test("a list of jobs the server refuses shows the band, and no change shows as a list until it is in", async () => {
  vi.useFakeTimers();
  const queued = job({ id: "20261119-150000-dddd", state: "queued", message: "starting" });
  const server: Server = { jobs: [job()], status: 500 };
  start(server);
  await act(() => vi.advanceTimersByTimeAsync(0));

  act(() => FakeSource.last().emit("job", queued));
  const main = screen.getByRole("main").textContent;
  server.jobs = [queued, job()];
  server.status = 200;
  await act(() => vi.advanceTimersByTimeAsync(AGAIN));

  expect(main).toBe(`${SILENT}Jobs${SAID.jobs}New job`);
  expect(screen.queryByRole("status")).toBeNull();
  expect(within(screen.getByRole("table")).getAllByRole("row").map((each) => each.textContent?.slice(0, 7))).toEqual([
    "StateJo",
    "queuedi",
    "running",
  ]);
});

function reading(what: string): string {
  return `Reading the ${what} from the server…`;
}

// The lines that say a read is on its way, with their classes.
function lines(): [string | null, string][] {
  return screen.queryAllByText(/^Reading the /).map((each) => [each.textContent, each.className]);
}

test("while a place's first read is on its way, it says so in grey where its list will stand", async () => {
  const waiting: (() => void)[] = [];
  const answering = route({ jobs: [job()] });
  serve(
    (url) =>
      new Promise<Response | undefined>((resolve) => {
        waiting.push(() => resolve(answering(url)));
      }),
  );
  window.history.replaceState(null, "", "#/");
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));

  const said: [string | null, string][][] = [lines()];
  for (const hash of ["#/new", "#/tools", "#/projects"]) {
    go(hash);
    said.push(lines());
  }
  await act(async () => {
    for (const answer of waiting) {
      answer();
    }
  });

  const grey = "m-0 text-ink-muted";
  expect(said).toEqual([
    [[reading("jobs"), grey]],
    [[reading("tools"), grey]],
    [
      [reading("tools"), grey],
      [reading("AI programs"), grey],
    ],
    [[reading("projects"), grey]],
  ]);
  expect(screen.getByRole("region", { name: "Project default" })).toBeDefined();
  expect(lines()).toEqual([]);
  go("#/");
  expect(screen.getByRole("table")).toBeDefined();
  expect(lines()).toEqual([]);
});

test.each([
  [503, "The server does not answer"],
  [401, "This tab is not let in"],
])(
  "no place, and no form opened by its address, says its read is on its way while the band or the tab's sentence says why nothing is listed (%s)",
  async (status, said) => {
    vi.useFakeTimers();
    serve((url, init) => {
      if (url.pathname === "/api/jobs") {
        return answer({ error: "x" }, status);
      }
      // The tools and the projects are on their way until the test ends.
      return new Promise<Response>((_, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      });
    });
    window.history.replaceState(null, "", "#/tools");
    render(<App page={PAGE} />);
    const before = lines().map(([text]) => text);
    go("#/run/default/imgtool/resize");
    const form = lines().map(([text]) => text);
    go("#/tools");

    act(() => FakeSource.last().emit("error"));
    await act(() => vi.advanceTimersByTimeAsync(AGAIN));
    const band = screen.getByRole("status").textContent;
    const seen = [lines()];
    for (const hash of ["#/", "#/new", "#/projects", "#/run/default/imgtool/resize"]) {
      go(hash);
      seen.push(lines());
    }

    expect(before).toEqual([reading("tools"), reading("AI programs")]);
    expect(form).toEqual([reading("tools"), reading("projects")]);
    expect(band).toContain(said);
    expect(seen).toEqual([[], [], [], [], []]);
  },
);

const TOOLS = [
  tool({
    commands: [
      row(["resize"], { help: "Resize every image in a folder." }),
      row(["wait"], { help: "Wait until the time is up.", marks: ["service"] }),
      row(["clean"], { help: "Delete the resized images.", marks: ["destructive", "file_only"] }),
      row(["secret"], { marks: ["hidden"] }),
      row(["train"], { error: "a setting cannot be described" }),
    ],
  }),
  tool({
    name: "brokentool",
    distribution: "brokentool",
    version: null,
    error: "describe ended with status 1: ModuleNotFoundError: No module named 'torch'",
    commands: [],
  }),
];

// A tool's entry on Tools: what it says, line by line, and where its links lead.
function entry(card: ReturnType<typeof within>, name: string): [string[], [string, string][]] {
  const block = card.getByRole("heading", { name }).parentElement!.parentElement!;
  const lines = [...block.children].map((each) => (each as HTMLElement).textContent!);
  const links = within(block)
    .queryAllByRole("link")
    .map((link) => [link.getAttribute("aria-label")!, link.getAttribute("href")!] as [string, string]);
  return [lines, links];
}

test("Tools lists each tool with its version and how many commands New job offers of it, and names only the commands that cannot be used, with why", async () => {
  start(
    {
      tools: [
        ...TOOLS,
        tool({ name: "sorter", distribution: "sorter", version: "0.3", commands: [row(["order"], { help: "Sort the files." })] }),
        tool({ name: "unusable", distribution: "unusable", commands: [row(["x"], { error: "no" }), row(["y"], { error: "no", marks: ["hidden"] })] }),
      ],
    },
    PAGE,
    "#/tools",
  );

  const card = within(await screen.findByRole("region", { name: "Tools" }));
  expect(card.getAllByRole("heading").map((each) => each.textContent)).toEqual(["imgtool", "brokentool", "sorter", "unusable"]);
  expect(entry(card, "imgtool")).toEqual([
    ["imgtool1.2", "3 commands", "traincannot be used: a setting cannot be described"],
    [["3 commands of imgtool, in New job", "#/new"]],
  ]);
  expect(entry(card, "brokentool")).toEqual([
    ["brokentool", "not described: describe ended with status 1: ModuleNotFoundError: No module named 'torch'"],
    [],
  ]);
  expect(entry(card, "sorter")).toEqual([["sorter0.3", "1 command"], [["1 command of sorter, in New job", "#/new"]]]);
  expect(entry(card, "unusable")).toEqual([["unusable1.2", "0 commands", "xcannot be used: no"], []]);
  expect(card.queryByText("Resize every image in a folder.")).toBeNull();
  expect(card.queryByText("service")).toBeNull();
  expect(card.getByText("train").className).toContain("text-ink-muted");
  expect(
    screen.getByRole("link", { name: "Tools" }).getAttribute("aria-current"),
  ).toBe("page");
});

test("with no tool, Tools and New job say how a tool is served", async () => {
  start({ tools: [] }, PAGE, "#/tools");
  const sentence =
    "No tool is served yet. A tool is served once its pyproject.toml names it in the entry-point group X.apps; reload this page after installing it.";

  expect(await screen.findByText(sentence)).toBeDefined();
  go("#/new");
  expect(screen.getByText(sentence)).toBeDefined();
});

test("New job lists the commands that can be used, by tool, with their marks, each a link", async () => {
  start({ tools: TOOLS }, PAGE, "#/new");

  const card = within(await screen.findByRole("region", { name: "Commands" }));
  expect(card.getAllByRole("heading").map((each) => each.textContent)).toEqual(["imgtool"]);
  expect(["resize", "wait", "clean"].map((words) => card.getByText(words).tagName)).toEqual([
    "SPAN",
    "SPAN",
    "SPAN",
  ]);
  expect(card.queryByText("secret")).toBeNull();
  expect(card.queryByText("train")).toBeNull();
  expect(card.getAllByRole("link").map((link) => link.getAttribute("href"))).toEqual([
    "#/run/default/imgtool/resize",
    "#/run/default/imgtool/wait",
    "#/run/default/imgtool/clean",
  ]);
  expect(card.queryByRole("button")).toBeNull();
});

test("while every location runs here, New job and Projects say how to run elsewhere", async () => {
  start({}, PAGE, "#/new");
  const sentence =
    "Jobs run on this machine. To run at Slurm or over ssh, add a location to a project.";

  expect(await screen.findByText(sentence)).toBeDefined();
  go("#/projects");
  expect(screen.getByText(sentence)).toBeDefined();
});

test("Projects lists each project's roots and locations, and each refused file's reason, each name opening its editor", async () => {
  const listed = projects({
    projects: {
      ...projects().projects,
      holiday: {
        format: 1,
        roots: ["/home/ana/photos"],
        locations: {
          gpu: { kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] },
          here: { kind: "local", setup: [] },
        },
        defaults: {},
        ai_destructive: false,
      },
      bare: { format: 1, roots: [], locations: { here: { kind: "local", setup: [] } }, defaults: {}, ai_destructive: false },
    },
    refused: { broken: "locations: Dictionary should have at least 1 item after validation, not 0" },
  });
  start({ projects: listed }, PAGE, "#/projects");

  const cards = await screen.findAllByRole("region");
  expect(cards.map((each) => each.textContent)).toEqual([
    "defaultroots /home/ana · runs at here",
    "holidayroots /home/ana/photos · runs at gpu, here",
    "bareruns at here",
    "brokenrefused: locations: Dictionary should have at least 1 item after validation, not 0",
  ]);
  expect(screen.queryByText(/Jobs run on this machine/)).toBeNull();
  expect(cards.map((each) => within(each).getByRole("link").getAttribute("href"))).toEqual([
    "#/project/default",
    "#/project/holiday",
    "#/project/bare",
    "#/project/broken",
  ]);
  expect(screen.getAllByRole("button").map((each) => each.textContent)).toEqual(["New project"]);
});

test("the tab keeps its address as it moves between places", () => {
  start();

  go("#/tools");

  expect(window.sessionStorage.getItem("address")).toBe("#/tools");
});

// The side bar's Theme, as a person reads it: which of its three is checked.
function themes(): [string, boolean][] {
  const group = within(screen.getByRole("complementary", { name: "X" })).getByRole("group", { name: "Theme" });
  return within(group)
    .getAllByRole("radio")
    .map((each) => [each.closest("label")!.textContent!, (each as HTMLInputElement).checked]);
}

test("the side bar's Theme holds System at first; a choice is marked, set on the root at once and kept by the browser", () => {
  window.localStorage.clear();
  start();
  const fresh = themes();
  const radios = within(screen.getByRole("group", { name: "Theme" })).getAllByRole("radio");

  fireEvent.click(screen.getByText("Dark"));
  const dark = [themes(), document.documentElement.getAttribute("data-theme"), window.localStorage.getItem("theme")];
  fireEvent.click(screen.getByText("System"));

  expect(fresh).toEqual([
    ["System", true],
    ["Light", false],
    ["Dark", false],
  ]);
  expect(new Set(radios.map((each) => each.getAttribute("name"))).size).toBe(1);
  expect(screen.getByText("Dark").className).not.toContain("font-semibold");
  expect(dark).toEqual([
    [
      ["System", false],
      ["Light", false],
      ["Dark", true],
    ],
    "dark",
    "dark",
  ]);
  expect(document.documentElement.hasAttribute("data-theme")).toBe(false);
  expect(window.localStorage.getItem("theme")).toBe("system");
});

test("the theme chosen holds when the page is loaded again", () => {
  window.localStorage.clear();
  start();
  fireEvent.click(screen.getByText("Light"));
  cleanup();

  start();

  expect(themes()).toEqual([
    ["System", false],
    ["Light", true],
    ["Dark", false],
  ]);
  expect(screen.getByText("Light").className).toContain("font-semibold");
  window.localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});

test("where the browser's storage is refused the Theme shows System, and a choice still holds for the page", () => {
  window.localStorage.setItem("theme", "light");
  vi.stubGlobal("localStorage", {
    getItem: () => {
      throw new Error("refused");
    },
    setItem: () => {
      throw new Error("refused");
    },
  });
  start();
  const fresh = themes();

  fireEvent.click(screen.getByText("Dark"));

  expect(fresh.map(([label, checked]) => checked && label).filter(Boolean)).toEqual(["System"]);
  expect(themes().map(([label, checked]) => checked && label).filter(Boolean)).toEqual(["Dark"]);
  expect(document.documentElement.getAttribute("data-theme")).toBe("dark");
  vi.unstubAllGlobals();
  expect(window.localStorage.getItem("theme")).toBe("light");
  window.localStorage.clear();
  document.documentElement.removeAttribute("data-theme");
});
