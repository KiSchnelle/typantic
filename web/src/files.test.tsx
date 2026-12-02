import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { answer, FakeSource, hide, job, PAGE, projects, serve, streams, tool, widths } from "../test/server.ts";
import App from "./App.tsx";
import { pictureAt, TEXT } from "./browse.ts";
import { AGAIN } from "./live.ts";
import type { Entry, JobPage, Listing, Summary } from "./types.ts";

const ID = "20261119-140212-8c97";
const FOLDER = `/home/ana/.X/jobs/${ID}`;
const DONE = job({ state: "done", message: "done", ended: "2026-11-19T14:09:40Z" });
const TIME = "2026-11-19T14:08:00Z";

function paged(summary: Summary, places: JobPage["places"]): JobPage {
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
      location: { name: "here", kind: "local" },
      outputs: {},
      launched: summary.launched,
      scheduler_id: null,
      state: null,
    },
    settings: {},
    status: [],
    result: null,
    places,
  };
}

const PLACES = [
  { place: "job", path: FOLDER },
  { place: "output:out", path: `${FOLDER}/filled` },
  { place: "output:copy", path: "/data/copy" },
];

function file(name: string, size = 2048, patch: Partial<Entry> = {}): Entry {
  return { name, kind: "file", size, modified: TIME, ...patch };
}

function folder(name: string): Entry {
  return { name, kind: "folder", size: null, modified: TIME };
}

// A listing as the server answers it: every entry it read, the first 50,000
// answered.
function listing(place: string, path: string, entries: Entry[], total = entries.length, isFolder = true): Listing {
  return { place, path, folder: isFolder, entries, total, cut: total > entries.length };
}

// What the stand-in answers to /api/files, by place and path: a listing, or
// another answer, or a promise of one.
type Answered = Listing | Response | Promise<Listing | Response>;

// What the stand-in answers to /api/file, by place and path, as the server
// answers a file: its bytes, or a refusal.
type Read = Map<string, () => Response | Promise<Response>>;

// What the server answers for a place or a path inside it that is not there.
function missing(places: JobPage["places"], place: string, path: string): Response {
  const at = places.find((each) => each.place === place);
  if (at === undefined) {
    return answer({ error: `no place ${place} in job ${ID}` }, 404);
  }
  const label = place.replace(/^output:/, "");
  return answer({ error: path === "" ? `${label}: ${at.path} is not there` : `${path} is not there` }, 404);
}

function start(folders: Map<string, () => Answered>, places = PLACES, hash = `#/job/${ID}/files`, read: Read = new Map()) {
  window.history.replaceState(null, "", hash);
  const asked = serve(async (url) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [DONE] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: [tool()] });
    }
    if (url.pathname === "/api/projects") {
      return answer(projects());
    }
    if (url.pathname === `/api/jobs/${ID}`) {
      return answer(paged(DONE, places));
    }
    if (url.pathname === `/api/jobs/${ID}/log`) {
      return answer({ run: 1, from: 0, offset: 0, size: 0, text: "" });
    }
    if (url.pathname === "/api/files") {
      const place = url.searchParams.get("place")!;
      const path = url.searchParams.get("path") ?? "";
      const found = folders.get(`${place} ${path}`);
      if (found === undefined) {
        return missing(places, place, path);
      }
      const given = await found();
      return given instanceof Response ? given : answer(given);
    }
    if (url.pathname === "/api/file") {
      const place = url.searchParams.get("place")!;
      const path = url.searchParams.get("path")!;
      const found = read.get(`${place} ${path}`);
      return found === undefined ? missing(places, place, path) : found();
    }
    return undefined;
  });
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
  return asked;
}

function listings(asked: URL[]): string[] {
  return asked.filter((url) => url.pathname === "/api/files").map((url) => `${url.pathname}${url.search}`);
}

// The pictures the card shows: a tile's has no name of its own, its button
// names it.
function pictured(): HTMLImageElement[] {
  return [...screen.getByRole("region", { name: "Files of the job" }).querySelectorAll("img")];
}

function reads(asked: URL[]): string[] {
  return asked.filter((url) => url.pathname === "/api/file").map((url) => `${url.pathname}${url.search}`);
}

// A file's bytes as the server answers them, typed by its name.
function bytes(text: string, type = "text/plain; charset=utf-8"): Response {
  return new Response(text, { status: 200, headers: { "content-type": type } });
}

async function opened(): Promise<void> {
  await screen.findByRole("region", { name: "Files of the job" });
}

function card() {
  return within(screen.getByRole("region", { name: "Files of the job" }));
}

function rows(): string[][] {
  const table = card().getByRole("table");
  return within(table)
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row).getAllByRole("cell").map((each) => each.textContent ?? ""));
}

const OUT = listing("output:out", "", [folder("sub"), file("notes.txt", 2048), file("long.txt", 2 * 1024 * 1024 + 30)]);
const SUB = listing("output:out", "sub", [folder("deeper"), file("photo_0001.png", 180)]);
const DEEPER = listing("output:out", "sub/deeper", [file("notes.txt", 13)]);

function folders(...pairs: [string, Answered | (() => Answered)][]): Map<string, () => Answered> {
  return new Map(pairs.map(([key, given]) => [key, typeof given === "function" ? given : () => given]));
}

// What brings an element into view; jsdom has none.
const scrolled = vi.fn();

beforeEach(() => {
  streams();
  hide(false);
  window.sessionStorage.clear();
  scrolled.mockClear();
  Element.prototype.scrollIntoView = scrolled;
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

// Where the top of what opens stands in the window from now on, which jsdom
// does not lay out.
function standing(top: number): void {
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue({ top } as DOMRect);
}

test("Files stands between Log and Settings and has its own address", async () => {
  start(folders(["output:out ", OUT]), PLACES, `#/job/${ID}`);
  const tabs = within(await screen.findByRole("navigation", { name: "Job" }));

  expect(tabs.getAllByRole("link").map((each) => [each.textContent, each.getAttribute("href")])).toEqual([
    ["Overview", `#/job/${ID}`],
    ["Log", `#/job/${ID}/log`],
    ["Files", `#/job/${ID}/files`],
    ["Settings", `#/job/${ID}/settings`],
    ["Result", `#/job/${ID}/result`],
  ]);
});

test("the Files tab opens on the job's first Output() place; Places names each with its path and marks the one shown", async () => {
  const asked = start(folders(["output:out ", OUT]));
  await screen.findByRole("table");

  const places = within(card().getByRole("heading", { name: "Places" }).parentElement!.parentElement!)
    .getAllByRole("button")
    .filter((each) => each.hasAttribute("aria-pressed"))
    .map((each) => [each.textContent, each.getAttribute("aria-pressed")]);
  expect(places).toEqual([
    [`job folder${FOLDER}`, "false"],
    [`out${FOLDER}/filledshown`, "true"],
    ["copy/data/copy", "false"],
  ]);
  expect(card().getByRole("navigation", { name: "Folder" }).textContent).toBe("out/");
  expect(listings(asked)).toEqual([`/api/files?job=${ID}&place=output%3Aout`]);
});

test("a job without an Output() place opens on its folder", async () => {
  const asked = start(folders(["job ", listing("job", "", [file("job.log", 10)])]), [{ place: "job", path: FOLDER }]);
  await screen.findByRole("table");

  expect(card().getByRole("button", { pressed: true }).textContent).toBe(`job folder${FOLDER}shown`);
  expect(listings(asked)).toEqual([`/api/files?job=${ID}&place=job`]);
});

test("the rows are the server's, in its order: a folder with its time, a file with its size, its time and its download", async () => {
  start(folders(["output:out ", OUT]));
  await screen.findByRole("table");

  expect(within(card().getByRole("table")).getAllByRole("columnheader").map((each) => each.textContent)).toEqual([
    "Name",
    "Size",
    "Modified",
  ]);
  expect(rows()).toEqual([
    ["sub/", "", "2026-11-19 14:08 UTC", ""],
    ["notes.txt", "2.0 KB", "2026-11-19 14:08 UTC", "download"],
    ["long.txt", "2.0 MB", "2026-11-19 14:08 UTC", "download"],
  ]);
  expect(card().getAllByRole("link", { name: "download" }).map((each) => each.getAttribute("href"))).toEqual([
    `/api/file?job=${ID}&place=output%3Aout&path=notes.txt&download=1`,
    `/api/file?job=${ID}&place=output%3Aout&path=long.txt&download=1`,
  ]);
});

test("a folder's name opens it, its crumbs go back, and another place opens at its top", async () => {
  const asked = start(folders(["output:out ", OUT], ["output:out sub", SUB], ["output:out sub/deeper", DEEPER], ["job ", listing("job", "", [])]));
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "sub/" }));
  fireEvent.click(await card().findByRole("button", { name: "deeper/" }));
  await card().findByText("13 B");
  const crumbs = within(card().getByRole("navigation", { name: "Folder" }));
  expect(crumbs.getAllByRole("button").map((each) => each.textContent)).toEqual(["out", "sub"]);
  expect(crumbs.getByText("deeper").getAttribute("aria-current")).toBe("location");
  expect(card().getByRole("link", { name: "download" }).getAttribute("href")).toBe(
    `/api/file?job=${ID}&place=output%3Aout&path=sub%2Fdeeper%2Fnotes.txt&download=1`,
  );

  fireEvent.click(crumbs.getByRole("button", { name: "out" }));
  await card().findByRole("button", { name: "sub/" });
  fireEvent.click(card().getByRole("button", { name: /^job folder/ }));

  expect(await card().findByText("The folder is empty.")).toBeDefined();
  expect(card().getByRole("navigation", { name: "Folder" }).textContent).toBe("job folder/");
  expect(listings(asked)).toEqual([
    `/api/files?job=${ID}&place=output%3Aout`,
    `/api/files?job=${ID}&place=output%3Aout&path=sub`,
    `/api/files?job=${ID}&place=output%3Aout&path=sub%2Fdeeper`,
    `/api/files?job=${ID}&place=output%3Aout`,
    `/api/files?job=${ID}&place=job`,
  ]);
});

// The rows the table draws, by their names: counted from its markup, since a
// query by role over a thousand rows is slow.
function drawn(): (string | null)[] {
  return [...card().getByRole("table").querySelectorAll("tbody tr")].map((row) => row.firstElementChild!.textContent);
}

// A folder of `count` files, named in order.
function many(count: number, end = "dat"): Entry[] {
  return Array.from({ length: count }, (_, at) => file(`file_${String(at).padStart(5, "0")}.${end}`, 180));
}

// The button under a listing's rows, found by its text: a query by role would
// compute the name of every button of the rows drawn.
function more(): HTMLElement | null {
  return card().queryByText("Show 500 more", { selector: "button" });
}

// Drawing 1,201 rows takes seconds on a loaded machine, so this test is given
// longer than the others.
test("a listing shows 500 rows, and 500 more at each press of Show 500 more", { timeout: 20_000 }, async () => {
  const photos = Array.from({ length: 1_201 }, (_, at) => file(`photo_${String(at).padStart(4, "0")}.png`));
  start(folders(["output:out ", listing("output:out", "", photos)]));
  await screen.findByRole("table");

  expect(drawn()).toHaveLength(500);
  fireEvent.click(more()!);
  expect(drawn()).toHaveLength(1_000);
  fireEvent.click(more()!);

  expect(drawn()).toHaveLength(1_201);
  expect(drawn().at(-1)).toBe("photo_1200.png");
  expect(more()).toBeNull();
});

test.each([
  [499, 499, false],
  [500, 500, false],
  [501, 500, true],
])("a folder of %i entries shows %i rows; Show 500 more is offered: %s", async (count, shown, offered) => {
  start(folders(["output:out ", listing("output:out", "", many(count))]));
  await screen.findByRole("table");

  expect(drawn()).toHaveLength(shown);
  expect(card().queryByRole("button", { name: "Show 500 more" }) !== null).toBe(offered);
});

test("a listing the server cut says above its rows how many it answered of how many it read", async () => {
  start(folders(["output:out ", listing("output:out", "", many(50_000), 61_200)]));
  await opened();

  expect(await card().findByText("The first 50,000 of 61,200 are listed.")).toBeDefined();
  expect(drawn()).toHaveLength(500);
  expect(card().getByText("The first 50,000 of 61,200 are listed.").compareDocumentPosition(card().getByRole("table"))).toBe(
    Node.DOCUMENT_POSITION_FOLLOWING,
  );
  expect(card().getByRole("button", { name: "Show 500 more" })).toBeDefined();
});

test("a place not written yet shows the server's sentence, and Reload asks again", async () => {
  let written = false;
  const asked = start(
    folders(["output:out ", () => (written ? OUT : answer({ error: `out: ${FOLDER}/filled is not there` }, 404))]),
  );
  await opened();

  expect((await card().findByRole("alert")).textContent).toBe(`out: ${FOLDER}/filled is not there`);
  expect(card().queryByRole("table")).toBeNull();
  written = true;
  fireEvent.click(card().getByRole("button", { name: "Reload" }));

  await card().findByRole("table");
  expect(card().queryByRole("alert")).toBeNull();
  expect(listings(asked)).toHaveLength(2);
});

test("a reload the server refuses says so and leaves the rows shown", async () => {
  let gone = false;
  start(folders(["output:out ", () => (gone ? answer({ error: "output:out cannot be read: Permission denied" }, 403) : OUT)]));
  await screen.findByRole("table");

  gone = true;
  fireEvent.click(card().getByRole("button", { name: "Reload" }));

  expect((await card().findByRole("alert")).textContent).toBe("output:out cannot be read: Permission denied");
  expect(rows()).toHaveLength(3);
});

test("a listing that gets no answer says so where it stands, shows the band, and is asked again until it is answered", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let silent = true;
  const asked = start(folders(["output:out ", () => (silent ? answer({ error: "the server is stopping" }, 503) : OUT)]));
  await opened();

  expect((await card().findByText("The folder got no answer.")).getAttribute("role")).toBe("status");
  expect(screen.getByText(/The server does not answer/)).toBeDefined();
  silent = false;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(AGAIN);
  });

  await card().findByRole("table");
  expect(card().queryByText("The folder got no answer.")).toBeNull();
  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(listings(asked)).toHaveLength(2);
});

test("a listing answered after the person went to another folder changes nothing", async () => {
  let late: (given: Listing) => void = () => {};
  start(
    folders(
      ["output:out ", OUT],
      ["output:out sub", () => new Promise<Listing>((resolve) => (late = resolve))],
      ["job ", listing("job", "", [file("job.log", 10)])],
    ),
  );
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "sub/" }));
  fireEvent.click(card().getByRole("button", { name: /^job folder/ }));
  await card().findByText("job.log");
  await act(async () => late(SUB));

  expect(rows().map((row) => row[0])).toEqual(["job.log"]);
  expect(card().getByRole("navigation", { name: "Folder" }).textContent).toBe("job folder/");
});

// Go to another address of the page, as a link does.
function go(hash: string): void {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

test("a listing that gets no answer after the Files tab was left shows no band and is asked no more", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let late: (given: Response) => void = () => {};
  const asked = start(folders(["output:out ", () => new Promise<Response>((resolve) => (late = resolve))]));
  await opened();
  await card().findByText("Reading the files from the server…");

  go(`#/job/${ID}/log`);
  await screen.findByRole("region", { name: "Log" });
  await act(async () => late(answer({ error: "the server is stopping" }, 503)));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(3 * AGAIN);
  });

  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(listings(asked)).toHaveLength(1);
});

test("leaving the Files tab while its listing got no answer takes the band away, and the listing is asked no more", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const asked = start(folders(["output:out ", () => answer({ error: "the server is stopping" }, 503)]));
  await opened();
  await card().findByText("The folder got no answer.");
  expect(screen.getByText(/The server does not answer/)).toBeDefined();

  go(`#/job/${ID}/log`);
  await screen.findByRole("region", { name: "Log" });
  await act(async () => {
    await vi.advanceTimersByTimeAsync(3 * AGAIN);
  });

  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(listings(asked)).toHaveLength(1);
});

test("once the tab is found not let in, a text previewed and a folder opened ask nothing", async () => {
  let reloaded = false;
  const expired = answer({ error: "this address is no longer valid: the server printed a new one when it started" }, 401);
  const asked = start(
    folders(["output:out ", () => (reloaded ? expired : OUT)]),
    PLACES,
    `#/job/${ID}/files`,
    new Map([["output:out notes.txt", () => bytes("a short text")]]),
  );
  await screen.findByRole("table");
  reloaded = true;
  fireEvent.click(card().getByRole("button", { name: "Reload" }));
  await screen.findByText(/This tab is not let in/);

  fireEvent.click(card().getByRole("button", { name: "notes.txt" }));
  fireEvent.click(card().getByRole("button", { name: "sub/" }));
  await act(async () => {});

  expect([listings(asked), reads(asked)]).toEqual([
    [`/api/files?job=${ID}&place=output%3Aout`, `/api/files?job=${ID}&place=output%3Aout`],
    [],
  ]);
});

test("a file place lists the file alone, and downloads it at the place itself", async () => {
  const report = { place: "output:report", path: "/data/report.html" };
  start(folders(["output:report ", listing("output:report", "", [file("report.html", 10)], 1, false)]), [{ place: "job", path: FOLDER }, report]);
  await screen.findByRole("table");

  expect(card().getByRole("link", { name: "download" }).getAttribute("href")).toBe(
    `/api/file?job=${ID}&place=output%3Areport&path=&download=1`,
  );
});

test("a folder place holding a single file with the same name downloads it at its file path inside the folder", async () => {
  const out = { place: "output:out", path: "/data/out" };
  start(folders(["output:out ", listing("output:out", "", [file("out", 10)], 1, true)]), [{ place: "job", path: FOLDER }, out]);
  await screen.findByRole("table");

  expect(card().getByRole("link", { name: "download" }).getAttribute("href")).toBe(
    `/api/file?job=${ID}&place=output%3Aout&path=out&download=1`,
  );
});

test("a name that holds markup is shown as text, and what is neither a file nor a folder offers nothing", async () => {
  start(
    folders([
      "output:out ",
      listing("output:out", "", [
        file("<b>bold</b>.txt"),
        { name: "pipe", kind: "other", size: null, modified: TIME },
        { name: "gone", kind: "other", size: null, modified: null },
      ]),
    ]),
  );
  await screen.findByRole("table");

  expect(rows()).toEqual([
    ["<b>bold</b>.txt", "2.0 KB", "2026-11-19 14:08 UTC", "download"],
    ["pipe", "", "2026-11-19 14:08 UTC", ""],
    ["gone", "", "", ""],
  ]);
  expect(card().getByRole("table").querySelector("b")).toBeNull();
});

test("while the first listing is on its way the tab says so; a listing answered 401 shows the tab's sentence", async () => {
  let refuse: (given: Response) => void = () => {};
  start(folders(["output:out ", () => new Promise<Response>((resolve) => (refuse = resolve))]));
  await opened();

  expect(await card().findByText("Reading the files from the server…")).toBeDefined();
  await act(async () => refuse(answer({ error: "this address is no longer valid: the server printed a new one when it started" }, 401)));

  expect(await screen.findByText(/This tab is not let in/)).toBeDefined();
  expect(card().queryByText("Reading the files from the server…")).toBeNull();
});

const KINDS = listing("output:out", "", [
  folder("sub"),
  file("beach.png", 180),
  file("drawing.svg", 300),
  file("panorama.png", 23 * 1024 * 1024),
  file("notes.txt", 42),
  file("page.html", 215),
  file("long.txt", 2 * 1024 * 1024),
  file("data.bin", 1024),
]);

test("a file's name previews it below the list: a picture up to 2 MB as an <img> at its address, opened alone in a new tab, downloaded", async () => {
  const asked = start(folders(["output:out ", KINDS]));
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "beach.png" }));
  const shown = card().getByRole("region", { name: "beach.png" });

  const address = `/api/file?job=${ID}&place=output%3Aout&path=beach.png`;
  expect(shown.textContent).toBe("──beach.png──open alone·download");
  expect(within(shown).getByRole("img", { name: "beach.png" }).getAttribute("src")).toBe(
    pictureAt(address, file("beach.png", 180), 1),
  );
  const alone = within(shown).getByRole("link", { name: "open alone" });
  expect([alone.getAttribute("href"), alone.getAttribute("target"), alone.getAttribute("rel")]).toEqual([address, "_blank", "noopener"]);
  expect(within(shown).getByRole("link", { name: "download" }).getAttribute("href")).toBe(`${address}&download=1`);
  fireEvent.click(card().getByRole("button", { name: "drawing.svg" }));
  expect(within(card().getByRole("region", { name: "drawing.svg" })).getByRole("img").getAttribute("src")).toBe(
    pictureAt(`/api/file?job=${ID}&place=output%3Aout&path=drawing.svg`, file("drawing.svg", 300), 2),
  );
  expect(card().queryByRole("region", { name: "beach.png" })).toBeNull();
  expect(reads(asked)).toEqual([]);
});

test("a picture that fails to load has no preview", async () => {
  start(folders(["output:out ", KINDS]));
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "beach.png" }));
  fireEvent.error(card().getByRole("img", { name: "beach.png" }));

  expect(card().getByRole("region", { name: "beach.png" }).textContent).toBe("──beach.png──open alone·downloadNo preview; download it.");
});

test("a text up to 1 MiB is read by the page and shown as text, never as markup; an HTML file too", async () => {
  const asked = start(
    folders(["output:out ", KINDS]),
    PLACES,
    `#/job/${ID}/files`,
    new Map([
      ["output:out notes.txt", () => bytes("A short text a job wrote.\n<b>not bold</b>\n")],
      ["output:out page.html", () => bytes("<script>document.title = 'ran'</script><p>a page</p>", "text/html; charset=utf-8")],
    ]),
  );
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "notes.txt" }));
  const text = await within(card().getByRole("region", { name: "notes.txt" })).findByText(/A short text/);
  fireEvent.click(card().getByRole("button", { name: "page.html" }));
  const page = await within(card().getByRole("region", { name: "page.html" })).findByText(/a page/);

  expect(text.tagName).toBe("PRE");
  expect(text.textContent).toBe("A short text a job wrote.\n<b>not bold</b>\n");
  expect(page.textContent).toBe("<script>document.title = 'ran'</script><p>a page</p>");
  expect([text.children.length, page.children.length]).toEqual([0, 0]);
  expect(reads(asked)).toEqual([
    `/api/file?job=${ID}&place=output%3Aout&path=notes.txt`,
    `/api/file?job=${ID}&place=output%3Aout&path=page.html`,
  ]);
});

test("a picture over 2 MB, a text over 1 MiB and a file of no kind the page shows are not previewed, and nothing is read", async () => {
  const asked = start(folders(["output:out ", KINDS]));
  await screen.findByRole("table");

  const said = [];
  for (const name of ["panorama.png", "long.txt", "data.bin"]) {
    fireEvent.click(card().getByRole("button", { name }));
    said.push(card().getByRole("region", { name }).textContent);
  }

  expect(said).toEqual([
    "──panorama.png──open alone·downloadNo preview; download it.",
    "──long.txt──open alone·downloadNo preview; download it.",
    "──data.bin──open alone·downloadNo preview; download it.",
  ]);
  expect(card().queryByRole("img")).toBeNull();
  expect(reads(asked)).toEqual([]);
});

test("a text listed up to 1 MiB that holds more when it is read has no preview, and is not asked for again", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const asked = start(
    folders(["output:out ", KINDS]),
    PLACES,
    `#/job/${ID}/files`,
    new Map([["output:out notes.txt", () => bytes("a".repeat(TEXT + 1))]]),
  );
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "notes.txt" }));
  const shown = card().getByRole("region", { name: "notes.txt" });
  expect(await within(shown).findByText("No preview; download it.")).toBeDefined();
  await act(async () => {
    await vi.advanceTimersByTimeAsync(3 * AGAIN);
  });

  expect(shown.querySelector("pre")).toBeNull();
  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(reads(asked)).toHaveLength(1);
});

test("a text preview the server refuses shows the server's sentence", async () => {
  start(
    folders(["output:out ", KINDS]),
    PLACES,
    `#/job/${ID}/files`,
    new Map([["output:out notes.txt", () => answer({ error: "notes.txt cannot be read: Permission denied" }, 403)]]),
  );
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "notes.txt" }));

  expect((await within(card().getByRole("region", { name: "notes.txt" })).findByRole("alert")).textContent).toBe(
    "notes.txt cannot be read: Permission denied",
  );
});

test("a text preview that gets no answer has no preview, shows the band, and is read again until it is answered", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let silent = true;
  const asked = start(
    folders(["output:out ", KINDS]),
    PLACES,
    `#/job/${ID}/files`,
    new Map([["output:out notes.txt", () => (silent ? answer({ error: "the server is stopping" }, 503) : bytes("now\n"))]]),
  );
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "notes.txt" }));
  const shown = card().getByRole("region", { name: "notes.txt" });
  expect(await within(shown).findByText("No preview; download it.")).toBeDefined();
  expect(screen.getByText(/The server does not answer/)).toBeDefined();
  silent = false;
  await act(async () => {
    await vi.advanceTimersByTimeAsync(AGAIN);
  });

  expect((await within(shown).findByText("now")).tagName).toBe("PRE");
  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(reads(asked)).toHaveLength(2);
});

test("a name previewed is pressed, and its preview is scrolled to the window's top where its top is out of the window", async () => {
  start(folders(["output:out ", KINDS]));
  await screen.findByRole("table");

  standing(window.innerHeight + 2_000);
  fireEvent.click(card().getByRole("button", { name: "notes.txt" }));
  const below = card().getByRole("region", { name: "notes.txt" });
  standing(window.innerHeight);
  fireEvent.click(card().getByRole("button", { name: "page.html" }));
  standing(-300);
  fireEvent.click(card().getByRole("button", { name: "data.bin" }));
  standing(0);
  fireEvent.click(card().getByRole("button", { name: "beach.png" }));
  standing(window.innerHeight - 1);
  fireEvent.click(card().getByRole("button", { name: "drawing.svg" }));

  expect(scrolled.mock.calls).toEqual([[{ block: "start" }], [{ block: "start" }], [{ block: "start" }]]);
  expect(scrolled.mock.contexts[0]).toBe(below);
  expect(within(card().getByRole("table")).getAllByRole("button", { pressed: true }).map((each) => each.textContent)).toEqual([
    "drawing.svg",
  ]);
  expect(card().getByRole("button", { name: "notes.txt" }).getAttribute("aria-pressed")).toBe("false");
});

test("a tile previewed is pressed, and its preview is scrolled to the window's top where it is out of the window", async () => {
  start(folders(["output:out ", KINDS]));
  await screen.findByRole("table");
  fireEvent.click(card().getByRole("button", { name: "Pictures (3)" }));

  standing(window.innerHeight + 2_000);
  fireEvent.click(card().getByRole("button", { name: /^beach\.png/ }));
  fireEvent.click(card().getByRole("button", { name: "panorama.png" }));

  expect(scrolled.mock.calls).toEqual([[{ block: "start" }], [{ block: "start" }]]);
  expect(card().getByRole("button", { name: /^beach\.png/ }).getAttribute("aria-pressed")).toBe("false");
  expect(card().getByRole("button", { name: "panorama.png" }).getAttribute("aria-pressed")).toBe("true");
});

test("after Reload, a press on the name of the file previewed reads it again", async () => {
  let written = "first\n";
  const asked = start(
    folders(["output:out ", () => listing("output:out", "", [file("progress.txt", written.length)])]),
    PLACES,
    `#/job/${ID}/files`,
    new Map([["output:out progress.txt", () => bytes(written)]]),
  );
  await screen.findByRole("table");
  fireEvent.click(card().getByRole("button", { name: "progress.txt" }));
  await card().findByText("first");

  written = "first\nsecond\n";
  fireEvent.click(card().getByRole("button", { name: "Reload" }));
  await card().findByText("13 B");
  fireEvent.click(card().getByRole("button", { name: "progress.txt" }));

  expect((await card().findByText(/second/)).textContent).toBe("first\nsecond\n");
  expect(reads(asked)).toHaveLength(2);
});

test("each press on a picture's name, a press after Reload too, draws it from an address of its own; open alone and download stay at the file's address", async () => {
  let listed = file("loss.png", 180);
  start(folders(["output:out ", () => listing("output:out", "", [listed])]));
  await screen.findByRole("table");
  const address = `/api/file?job=${ID}&place=output%3Aout&path=loss.png`;
  const drawn = () => card().getByRole("img", { name: "loss.png" }).getAttribute("src");

  fireEvent.click(card().getByRole("button", { name: "loss.png" }));
  const first = drawn();
  fireEvent.click(card().getByRole("button", { name: "loss.png" }));
  const again = drawn();
  listed = file("loss.png", 960, { modified: "2026-11-19T14:09:00Z" });
  fireEvent.click(card().getByRole("button", { name: "Reload" }));
  await card().findByText("960 B");
  fireEvent.click(card().getByRole("button", { name: "loss.png" }));
  const reloaded = drawn();
  const shown = card().getByRole("region", { name: "loss.png" });

  expect([first, again, reloaded]).toEqual([
    pictureAt(address, file("loss.png", 180), 1),
    pictureAt(address, file("loss.png", 180), 2),
    pictureAt(address, listed, 3),
  ]);
  expect(within(shown).getByRole("link", { name: "open alone" }).getAttribute("href")).toBe(address);
  expect(within(shown).getByRole("link", { name: "download" }).getAttribute("href")).toBe(`${address}&download=1`);
});

test("a tile of Pictures is drawn from an address that changes once Reload lists its file with another time or size", async () => {
  let listed = [file("loss.png", 180), file("panorama.png", 23 * 1024 * 1024)];
  start(folders(["output:out ", () => listing("output:out", "", listed)]));
  await screen.findByRole("table");
  fireEvent.click(card().getByRole("button", { name: "Pictures (2)" }));
  const address = `/api/file?job=${ID}&place=output%3Aout&path=loss.png`;
  const before = pictured().map((each) => each.getAttribute("src"));

  listed = [file("loss.png", 960, { modified: "2026-11-19T14:09:00Z" }), file("panorama.png", 23 * 1024 * 1024)];
  fireEvent.click(card().getByRole("button", { name: "Reload" }));
  await card().findByText("960 B");
  const after = pictured().map((each) => each.getAttribute("src"));
  const panorama = card().getByRole("button", { name: "panorama.png" }).parentElement!;

  expect(before).toEqual([pictureAt(address, file("loss.png", 180))]);
  expect(after).toEqual([pictureAt(address, listed[0]!)]);
  expect(within(panorama).getByRole("link", { name: "open alone" }).getAttribute("href")).toBe(
    `/api/file?job=${ID}&place=output%3Aout&path=panorama.png`,
  );
});

test("a preview answered after another file was chosen changes nothing, and another folder takes the preview away", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let late: (given: Response) => void = () => {};
  const asked = start(
    folders(["output:out ", KINDS], ["output:out sub", SUB]),
    PLACES,
    `#/job/${ID}/files`,
    new Map<string, () => Response | Promise<Response>>([
      ["output:out notes.txt", () => new Promise<Response>((resolve) => (late = resolve))],
      ["output:out page.html", () => bytes("the page")],
    ]),
  );
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "notes.txt" }));
  fireEvent.click(card().getByRole("button", { name: "page.html" }));
  await card().findByText("the page");
  await act(async () => late(answer({ error: "the server is stopping" }, 503)));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(3 * AGAIN);
  });

  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(reads(asked)).toHaveLength(2);
  expect(card().queryByRole("region", { name: "notes.txt" })).toBeNull();
  fireEvent.click(card().getByRole("button", { name: "sub/" }));
  await card().findByRole("button", { name: "deeper/" });
  expect(card().queryByRole("region", { name: "page.html" })).toBeNull();
});

test("another file chosen while a text preview got no answer takes the band away, and that text is read no more", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  const asked = start(
    folders(["output:out ", KINDS]),
    PLACES,
    `#/job/${ID}/files`,
    new Map([["output:out notes.txt", () => answer({ error: "the server is stopping" }, 503)]]),
  );
  await screen.findByRole("table");
  fireEvent.click(card().getByRole("button", { name: "notes.txt" }));
  await within(card().getByRole("region", { name: "notes.txt" })).findByText("No preview; download it.");
  expect(screen.getByText(/The server does not answer/)).toBeDefined();

  fireEvent.click(card().getByRole("button", { name: "beach.png" }));
  await act(async () => {
    await vi.advanceTimersByTimeAsync(3 * AGAIN);
  });

  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(reads(asked)).toHaveLength(1);
});

test("List and Pictures are offered where the folder holds a picture, and Pictures counts them", async () => {
  start(folders(["output:out ", KINDS], ["output:out sub", listing("output:out", "sub", [file("notes.txt")])]));
  await screen.findByRole("table");

  const views = within(card().getByRole("group", { name: "View" }));
  expect(views.getAllByRole("button").map((each) => [each.textContent, each.getAttribute("aria-pressed")])).toEqual([
    ["List", "true"],
    ["Pictures (3)", "false"],
  ]);
  fireEvent.click(card().getByRole("button", { name: "sub/" }));
  await card().findByRole("button", { name: "notes.txt" });
  expect(card().queryByRole("group", { name: "View" })).toBeNull();
});

test("the heading of a folder's pictures breaks the folder's name of one long word anywhere", async () => {
  const long = `holiday_pictures_${"x".repeat(80)}`;
  start(folders(["output:out ", listing("output:out", "", [folder(long)])], [`output:out ${long}`, listing("output:out", long, [file("beach.png", 180)])]));
  await screen.findByRole("table");
  fireEvent.click(card().getByRole("button", { name: `${long}/` }));
  fireEvent.click(await card().findByRole("button", { name: "Pictures (1)" }));

  expect(card().getByText(`1 in ${long}`).closest(".\\[overflow-wrap\\:anywhere\\]")).not.toBeNull();
});

test("Pictures shows the folder's pictures, 60 at a time, each loaded when it is scrolled to; a tile previews it below", async () => {
  const many = [folder("deeper"), ...Array.from({ length: 130 }, (_, at) => file(`photo_${String(at + 1).padStart(4, "0")}.png`, 180)), file("notes.txt")];
  start(folders(["output:out ", listing("output:out", "", many)]));
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "Pictures (130)" }));

  const grid = () => pictured();
  expect(rows().map((each) => each[0])).toEqual(["deeper/", "notes.txt"]);
  expect(card().getByRole("heading", { name: "Pictures" }).parentElement!.textContent).toBe("Pictures130 in out");
  expect(grid()).toHaveLength(60);
  expect(grid().every((each) => each.getAttribute("loading") === "lazy")).toBe(true);
  expect(grid()[0]!.getAttribute("src")).toBe(pictureAt(`/api/file?job=${ID}&place=output%3Aout&path=photo_0001.png`, file("photo_0001.png", 180)));
  expect(card().getByText("60 at a time, each loaded when scrolled to.")).toBeDefined();
  fireEvent.click(card().getByRole("button", { name: "Show 60 more" }));
  expect(grid()).toHaveLength(120);
  fireEvent.click(card().getByRole("button", { name: "Show 60 more" }));
  expect(grid()).toHaveLength(130);
  expect(card().queryByRole("button", { name: "Show 60 more" })).toBeNull();

  fireEvent.click(card().getByRole("button", { name: /^photo_0007\.png/ }));
  expect(within(card().getByRole("region", { name: "photo_0007.png" })).getByRole("img").getAttribute("src")).toBe(
    pictureAt(`/api/file?job=${ID}&place=output%3Aout&path=photo_0007.png`, file("photo_0007.png", 180), 1),
  );
  fireEvent.click(card().getByRole("button", { name: "List" }));
  expect(card().queryByRole("heading", { name: "Pictures" })).toBeNull();
  expect(card().getByRole("table").querySelectorAll("tbody tr")).toHaveLength(132);
});

test("in Pictures the folders and the other files stand as rows above the grid, and a folder opened from there heads its grid with its own name", async () => {
  start(folders(["output:out ", KINDS], ["output:out sub", SUB]));
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "Pictures (3)" }));

  expect(rows().map((each) => each[0])).toEqual(["sub/", "notes.txt", "page.html", "long.txt", "data.bin"]);
  const heading = card().getByRole("heading", { name: "Pictures" });
  expect(card().getByRole("table").compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  fireEvent.click(card().getByRole("button", { name: "sub/" }));
  expect(await card().findByRole("button", { name: "deeper/" })).toBeDefined();
  expect(card().getByRole("heading", { name: "Pictures" }).parentElement!.textContent).toBe("Pictures1 in sub");
});

test.each([
  [59, false],
  [60, false],
  [61, true],
])("a grid of %i pictures shows 60 at most; Show 60 more and its line are offered: %s", async (count, offered) => {
  start(folders(["output:out ", listing("output:out", "", many(count, "png"))]));
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: `Pictures (${count})` }));

  expect(pictured()).toHaveLength(Math.min(count, 60));
  expect(card().queryByRole("button", { name: "Show 60 more" }) !== null).toBe(offered);
  expect(card().queryByText("60 at a time, each loaded when scrolled to.") !== null).toBe(offered);
});

test("with Pictures chosen, a folder that holds no picture shows its rows alone, and List and Pictures are not offered", async () => {
  start(folders(["output:out ", KINDS], ["output:out sub", SUB], ["output:out sub/deeper", DEEPER]));
  await screen.findByRole("table");
  fireEvent.click(card().getByRole("button", { name: "Pictures (3)" }));
  fireEvent.click(card().getByRole("button", { name: "sub/" }));
  fireEvent.click(await card().findByRole("button", { name: "deeper/" }));

  expect(await card().findByRole("button", { name: "notes.txt" })).toBeDefined();
  expect(rows().map((each) => each[0])).toEqual(["notes.txt"]);
  expect(card().queryByRole("heading", { name: "Pictures" })).toBeNull();
  expect(card().queryByRole("group", { name: "View" })).toBeNull();
});

test("in Pictures a folder of pictures alone shows no rows above the grid", async () => {
  start(folders(["output:out ", listing("output:out", "", [file("a.png", 180), file("b.png", 180)])]));
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "Pictures (2)" }));

  expect(card().queryByRole("table")).toBeNull();
  expect(card().queryByText("The folder is empty.")).toBeNull();
  expect(pictured()).toHaveLength(2);
});

test("a picture over 2 MB is a tile of its name, its size and a link that opens it alone, nothing loaded", async () => {
  start(folders(["output:out ", KINDS]));
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "Pictures (3)" }));

  const tile = card().getByRole("button", { name: "panorama.png" }).parentElement!;
  expect(tile.textContent).toBe("panorama.png23.0 MB · open alone");
  const alone = within(tile).getByRole("link", { name: "open alone" });
  expect([alone.getAttribute("href"), alone.getAttribute("target"), alone.getAttribute("rel")]).toEqual([
    `/api/file?job=${ID}&place=output%3Aout&path=panorama.png`,
    "_blank",
    "noopener",
  ]);
  expect(tile.querySelector("img")).toBeNull();
  expect(pictured().map((each) => each.getAttribute("src"))).toEqual([
    pictureAt(`/api/file?job=${ID}&place=output%3Aout&path=beach.png`, file("beach.png", 180)),
    pictureAt(`/api/file?job=${ID}&place=output%3Aout&path=drawing.svg`, file("drawing.svg", 300)),
  ]);
  fireEvent.click(card().getByRole("button", { name: "panorama.png" }));
  expect(card().getByRole("region", { name: "panorama.png" }).textContent).toBe("──panorama.png──open alone·downloadNo preview; download it.");
});

test("a tile whose picture fails to load stays, empty, and retries after Reload", async () => {
  let version = 1;
  start(
    new Map([
      [
        "output:out ",
        () =>
          listing("output:out", "", [
            file("beach.png", version === 1 ? 180 : 181, { modified: version === 1 ? TIME : "2026-11-19T14:09:00Z" }),
            file("drawing.svg", 300),
          ]),
      ],
    ]),
  );
  await screen.findByRole("table");
  fireEvent.click(card().getByRole("button", { name: "Pictures (2)" }));

  fireEvent.error(pictured()[0]!);
  expect(pictured()).toHaveLength(1);
  expect(card().getByRole("button", { name: /^beach\.png/ })).toBeDefined();

  // Reload with unchanged metadata still retries the failed tile.
  await act(async () => {
    fireEvent.click(card().getByRole("button", { name: "Reload" }));
  });
  expect(pictured()).toHaveLength(2);

  // Fail again, then Reload with updated size/modified: tile retries with updated src.
  fireEvent.error(pictured()[0]!);
  expect(pictured()).toHaveLength(1);
  version = 2;
  await act(async () => {
    fireEvent.click(card().getByRole("button", { name: "Reload" }));
  });
  expect(pictured()).toHaveLength(2);
});

test("at 640 px and wider a preview stands below the list with no Close, and nothing is inert", async () => {
  start(folders(["output:out ", KINDS]), PLACES, `#/job/${ID}/files`, new Map([["output:out notes.txt", () => bytes("a text\n")]]));
  await screen.findByRole("table");

  fireEvent.click(card().getByRole("button", { name: "notes.txt" }));
  const preview = within(card().getByRole("region", { name: "notes.txt" }));
  await preview.findByText("a text");

  expect(preview.queryByRole("button", { name: "Close" })).toBeNull();
  expect(document.querySelectorAll("[inert]")).toHaveLength(0);
});

// Whether anything around `element` was inert each time the focus came to it:
// a browser refuses the focus on an inert element, which jsdom gives.
function arrivals(element: HTMLElement): boolean[] {
  const found: boolean[] = [];
  element.addEventListener("focus", () => found.push(element.closest("[inert]") !== null));
  return found;
}

test("under 640 px a preview fills the window with Close at its top: the focus goes to it, the rest of the page is inert, and Close gives back the list and the focus to the name pressed", async () => {
  widths(true);
  start(folders(["output:out ", KINDS]), PLACES, `#/job/${ID}/files`, new Map([["output:out notes.txt", () => bytes("a text\n")]]));
  await screen.findByRole("table");
  const name = card().getByRole("button", { name: "notes.txt" });
  const arrived = arrivals(name);
  expect(document.activeElement).toBe(document.body);

  fireEvent.click(name);
  const preview = card().getByRole("region", { name: "notes.txt" });
  await within(preview).findByText("a text");
  const head = within(preview).getByRole("button", { name: "Close" }).parentElement!;
  expect(document.activeElement).toBe(preview);
  expect(within(head).getByRole("link", { name: "open alone" })).toBeDefined();
  expect(name.closest("[inert]")).not.toBeNull();
  expect(document.querySelector("aside")!.hasAttribute("inert")).toBe(true);
  expect(preview.closest("[inert]")).toBeNull();

  fireEvent.click(within(preview).getByRole("button", { name: "Close" }));
  expect(card().queryByRole("region", { name: "notes.txt" })).toBeNull();
  expect(document.querySelectorAll("[inert]")).toHaveLength(0);
  expect(document.activeElement).toBe(name);
  expect(arrived).toEqual([false]);
  expect(name.getAttribute("aria-pressed")).toBe("false");
});

test("under 640 px Close gives the focus back to the picture's tile pressed, the rest of the page given back first", async () => {
  widths(true);
  start(folders(["output:out ", KINDS]), PLACES, `#/job/${ID}/files`, new Map([["output:out beach.png", () => bytes("x", "image/png")]]));
  await screen.findByRole("table");
  fireEvent.click(card().getByRole("button", { name: "Pictures (3)" }));
  const tile = card().getByRole("button", { name: /^beach\.png/ });
  const arrived = arrivals(tile);
  expect(document.activeElement).toBe(document.body);

  fireEvent.click(tile);
  const preview = card().getByRole("region", { name: "beach.png" });
  expect(document.activeElement).toBe(preview);
  fireEvent.click(within(preview).getByRole("button", { name: "Close" }));

  expect(card().queryByRole("region", { name: "beach.png" })).toBeNull();
  expect(document.activeElement).toBe(tile);
  expect(arrived).toEqual([false]);
});
