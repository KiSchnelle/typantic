import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { answer, FakeSource, hide, job, PAGE, projects, serve, streams, tool } from "../test/server.ts";
import { LONG } from "./api.ts";
import App from "./App.tsx";
import { AGAIN } from "./live.ts";
import { EVERY, TAIL, VIEW } from "./log.ts";
import type { DeletedJob, JobPage, LogPiece, Summary } from "./types.ts";

const ID = "20261119-140212-8c97";
const FOLDER = `/home/ana/.X/jobs/${ID}`;

const FAILED = job({
  name: "holiday d16",
  run: 2,
  project: "holiday",
  location: "gpu",
  kind: "slurm",
  scheduler_id: "98765",
  state: "failed",
  message: "exit status 1",
  launched: "2026-11-19T14:02:12Z",
  ended: "2026-11-19T14:09:40Z",
  log_size: 120,
});

const TRACE =
  "resizing /data/in/sail_0405.png\n" +
  "WARNING: 3 files skipped\n" +
  "Traceback (most recent call last):\n" +
  '  File "/opt/imgtool/run.py", line 12, in resize\n' +
  "RuntimeError: the disk is full\n" +
  "  while writing sail_0406.png\n";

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
      location: { name: "gpu", kind: "slurm", partition: "gpu", cpus: null, gpus: null, mem: null, time_minutes: 120, extra: [] },
      outputs: { out: `${FOLDER}/resized` },
      launched: summary.launched,
      scheduler_id: summary.scheduler_id,
      state: null,
    },
    settings: { folder: "/data/in", width: 640 },
    status: [],
    result: null,
    places: [
      { place: "job", path: FOLDER },
      { place: "output:out", path: `${FOLDER}/resized` },
      { place: "output:out2", path: "/data/lab/resized" },
    ],
    ...patch,
  };
}

// A log as the server reads it: from an offset, or from 0 past its end, at
// most `most` characters a read. A log that ends inside a character counts
// the `held` bytes of it in its size, and no read answers them.
function logOf(text: string, { most = Infinity, held = 0 } = {}): (offset: number) => LogPiece {
  return (offset) => {
    const size = text.length + held;
    const from = offset <= size ? offset : 0;
    const piece = text.slice(from, from + most);
    return { run: 1, from, offset: from + piece.length, size, text: piece };
  };
}

// What a read of the log is answered: a piece, or another answer.
type Logged = LogPiece | Response;

// What the faked server answers, read at each request, so a test can change it.
type Server = {
  jobs: Summary[];
  pages: Map<string, JobPage>;
  logs: Map<string, (offset: number) => Logged | Promise<Logged>>;
  stop?: (id: string, signal?: AbortSignal) => Response | Promise<Response>;
  // A delete of a job the server holds; it may listen for the request's end.
  remove?: (id: string, signal?: AbortSignal) => Response | Promise<Response>;
  read?: (id: string) => Response | Promise<Response> | undefined;
  // An answer to every request, where the test sets it.
  every?: () => Response;
};

function server(...jobs: [Summary, JobPage?, string?][]): Server {
  return {
    jobs: jobs.map(([summary]) => summary),
    pages: new Map(jobs.map(([summary, page]) => [summary.id, page ?? paged(summary)])),
    logs: new Map(jobs.map(([summary, , log]) => [summary.id, logOf(log ?? "")])),
  };
}

function start(held: Server, hash = `#/job/${ID}`) {
  window.history.replaceState(null, "", hash);
  const asked = serve((url, init) => {
    const method = init?.method ?? "GET";
    if (held.every !== undefined) {
      return held.every();
    }
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: held.jobs });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: [tool()] });
    }
    if (url.pathname === "/api/projects") {
      return answer(projects());
    }
    if (url.pathname === "/api/ai") {
      return answer({ programs: [] });
    }
    if (url.pathname === "/api/files") {
      const place = url.searchParams.get("place") ?? "job";
      const path = url.searchParams.get("path") ?? "";
      return answer({ place, path, folder: true, entries: [{ name: `${place}.txt`, kind: "file", size: 5, modified: null }], total: 1, cut: false });
    }
    const [, , , id, rest] = url.pathname.split("/") as [string, string, string, string, string?];
    if (rest === "log") {
      const log = held.logs.get(id);
      if (log === undefined) {
        return undefined;
      }
      const piece = log(Number(url.searchParams.get("offset")));
      const answered = (each: Logged) => (each instanceof Response ? each : answer(each));
      return piece instanceof Promise ? piece.then(answered) : answered(piece);
    }
    if (rest === "stop" && method === "POST") {
      return held.stop?.(id, init?.signal ?? undefined);
    }
    if (rest === undefined && method === "DELETE") {
      return held.pages.has(id) ? held.remove?.(id, init?.signal ?? undefined) : answer({ error: `no job is named '${id}'` }, 404);
    }
    if (rest === undefined) {
      const read = held.read?.(id);
      if (read !== undefined) {
        return read;
      }
      const found = held.pages.get(id);
      return found === undefined ? answer({ error: `no job is named '${id}'` }, 404) : answer(found);
    }
    return undefined;
  });
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
  return asked;
}

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

async function head(): Promise<HTMLElement> {
  return (await screen.findByRole("heading", { level: 1 })).closest("header")!;
}

function card(name: string) {
  return within(screen.getByRole("region", { name }));
}

function reads(asked: URL[], path: string): number {
  return asked.filter((url) => url.pathname === path).length;
}

// Whether a Stop is off: marked off while its stop is on its way or asked, or
// switched off while the server does not answer.
function stopOff(button: HTMLElement): boolean {
  return (button as HTMLButtonElement).disabled || button.getAttribute("aria-disabled") === "true";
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

test("a job's row opens its page, the side bar marking Jobs; the head names the command, its state and sentence, where and when it runs", async () => {
  start(server([FAILED, undefined, TRACE]), "#/");
  const link = within(await screen.findByRole("table")).getByRole("link", { name: "imgtool resize" });
  const href = link.getAttribute("href");

  go(href!);
  const header = await head();

  expect(href).toBe(`#/job/${ID}`);
  expect(screen.getByRole("link", { name: "Jobs", current: "page" })).toBeDefined();
  expect(within(header).getByRole("navigation", { name: "Breadcrumb" }).textContent).toBe(`Jobs${ID}`);
  expect(within(header).getByRole("heading", { level: 1 }).textContent).toBe("imgtool resize · holiday d16");
  expect(within(header).getByText("failed")).toBeDefined();
  expect(within(header).getByText("exit status 1")).toBeDefined();
  expect(within(header).getByText(/^run 2 · /).textContent).toBe(
    "run 2 · holiday · runs at gpu (slurm, job 98765) · 2026-11-19 14:02 UTC to 14:09 UTC",
  );
  expect(within(header).queryByRole("button", { name: "Stop" })).toBeNull();
  expect(within(header).getByRole("button", { name: "Delete" })).toBeDefined();
});

// A job helper launched, which ran a minute.
const BY_HELPER = job({
  project: "holiday",
  location: "here",
  kind: "local",
  state: "done",
  message: "exit status 0",
  by: "helper",
  launched: "2026-11-22T09:12:07Z",
  ended: "2026-11-22T09:13:40Z",
});

test("the head says which AI program launched the job's run, after where it runs and before the times", async () => {
  start(server([BY_HELPER]));
  const header = await head();

  expect(within(header).getByText(/^holiday · /).textContent).toBe(
    "holiday · runs at here (local) · by helper · 2026-11-22 09:12 UTC to 09:13 UTC",
  );
});

test("a job the person runs again from the page loses its AI program's name in the head with that run, as the stream tells it", async () => {
  const again = { ...BY_HELPER, run: 2, by: null, state: "queued" as const, message: "starting", launched: "2026-11-22T09:30:00Z", ended: null };
  const held = server([BY_HELPER]);
  start(held);
  const before = within(await head()).getByText(/^holiday · /).textContent;

  held.jobs = [again];
  held.pages.set(ID, paged(again));
  act(() => FakeSource.last().emit("job", again));
  await screen.findByText(/^run 2 · /);

  expect(before).toContain(" · by helper · ");
  expect(within(await head()).getByText(/^run 2 · /).textContent).toBe("run 2 · holiday · runs at here (local) · 2026-11-22 09:30 UTC");
});

test("the tabs Overview, Log, Settings and Result are each an address, and the head stands on every one", async () => {
  start(server([FAILED, undefined, TRACE]));
  await head();
  const tabs = within(screen.getByRole("navigation", { name: "Job" }));
  const addresses = tabs.getAllByRole("link").map((each) => [each.textContent, each.getAttribute("href")]);

  const shown: [string, string | null, boolean][] = [];
  for (const [name, href] of addresses) {
    go(href!);
    await head();
    shown.push([name!, tabs.getByRole("link", { current: "page" }).textContent, screen.queryByRole("heading", { level: 1 }) !== null]);
  }

  expect(addresses).toEqual([
    ["Overview", `#/job/${ID}`],
    ["Log", `#/job/${ID}/log`],
    ["Files", `#/job/${ID}/files`],
    ["Settings", `#/job/${ID}/settings`],
    ["Result", `#/job/${ID}/result`],
  ]);
  expect(shown).toEqual([
    ["Overview", "Overview", true],
    ["Log", "Log", true],
    ["Files", "Files", true],
    ["Settings", "Settings", true],
    ["Result", "Result", true],
  ]);
});

test("Overview: why it failed, the log's last lines with a link to its tab, the details, and the settings given with a link to theirs", async () => {
  const lines = Array.from({ length: 20 }, (_, at) => `line ${at}`).join("\n") + "\n" + TRACE;
  start(server([FAILED, paged(FAILED, { result: null }), lines]));
  await head();

  const why = await screen.findByRole("region", { name: "Why it failed" });
  const log = card("Log");
  const details = card("Details");
  const settings = card("Settings given");

  expect(why.textContent).toBe(
    "Why it failedexit status 1RuntimeError: the disk is full\n  while writing sail_0406.pngfrom the log's end",
  );
  expect(log.getByRole("link", { name: "Log tab" }).getAttribute("href")).toBe(`#/job/${ID}/log`);
  const body = log.getByText(/^line 14/).parentElement!;
  expect([...body.children].flatMap((each) => each.textContent!.split("\n"))).toEqual([
    "line 14",
    "line 15",
    "line 16",
    "line 17",
    "line 18",
    "line 19",
    ...TRACE.split("\n").slice(0, -1),
  ]);
  expect(log.queryByText(/are not shown/)).toBeNull();
  expect(details.getAllByRole("definition").map((each) => each.textContent)).toEqual([
    "holiday",
    "gpu (slurm, job 98765)",
    "2026-11-19 14:02 UTC",
    "2026-11-19 14:09 UTC",
    "2",
    "none: the command returned nothing",
  ]);
  expect(settings.getByText('{"folder": "/data/in", "width": 640}')).toBeDefined();
  expect(settings.getAllByRole("term").map((each) => each.textContent)).toEqual(["gpu", "for"]);
  expect(settings.getByText("slurm · partition gpu · time_minutes 120")).toBeDefined();
  expect(settings.getByText("imgtool 1.2")).toBeDefined();
  expect(settings.getByRole("link", { name: "Settings tab" }).getAttribute("href")).toBe(`#/job/${ID}/settings`);
});

test("a failed job whose log names no error has no box, and a job that did not fail has none either", async () => {
  start(server([FAILED, undefined, "resizing\nended\n"], [job({ id: "20261119-150000-aaaa", state: "done", message: "exit status 0", ended: "2026-11-19T15:01:00Z", log_size: 12 }), undefined, "RuntimeError: kept going\n"]));
  await head();
  await screen.findByText("resizing ended");
  const failed = screen.queryByRole("region", { name: "Why it failed" });
  go("#/job/20261119-150000-aaaa");
  await screen.findByText("RuntimeError: kept going");

  expect(failed).toBeNull();
  expect(screen.queryByRole("region", { name: "Why it failed" })).toBeNull();
});

test("the Settings tab shows what was given and the location as used; the Result tab the result's pairs, JSON where it nests", async () => {
  const result = { lines: 201, bytes: 12850, counts: { warnings: 1, errors: 1 }, note: "kept" };
  start(server([FAILED, paged(FAILED, { result })]), `#/job/${ID}/settings`);
  await head();
  const given = card("Settings given");
  const settings = [given.getByText(/"folder"/).textContent, given.queryByRole("link", { name: "Settings tab" })];
  go(`#/job/${ID}/result`);
  await head();

  expect(settings).toEqual(['{\n  "folder": "/data/in",\n  "width": 640\n}', null]);
  expect(
    card("Result")
      .getAllByRole("term")
      .map((term) => [term.textContent, term.nextElementSibling!.textContent]),
  ).toEqual([
    ["lines", "201"],
    ["bytes", "12850"],
    ["counts", '{"warnings": 1, "errors": 1}'],
    ["note", "kept"],
  ]);
});

test("each empty part says so in grey: no log, no result yet or none, no setting given", async () => {
  const running = job({ log_size: 0 });
  start(server([running, paged(running, { settings: {} })]));
  await head();
  const log = await screen.findByText("No log yet.");
  const sentences = [
    log.className,
    card("Log").queryByRole("link", { name: "download" }),
    card("Details").getByText("No result yet.").className,
    card("Settings given").getByText("No setting was given: the command ran with its defaults.").className,
  ];

  expect(sentences).toEqual(["m-0 px-5 py-3.5 text-ink-muted", null, "text-ink-muted", "m-0 text-ink-muted"]);
});

test("the Log tab reads the log from its last 256 KiB, from a whole line, says what is not shown, and links the download", async () => {
  const size = 300 * 1024;
  const text = Array.from({ length: size / 64 }, (_, at) => `line ${String(at).padStart(6, "0")}`.padEnd(63, ".") + "\n").join("");
  const big = { ...FAILED, log_size: size };
  const asked = start(server([big, undefined, text]), `#/job/${ID}/log`);
  await head();
  const lines = (await screen.findByText(/^line 000/)).textContent!.split("\n");
  const offsets = asked.filter((url) => url.pathname.endsWith("/log")).map((url) => url.searchParams.get("offset"));
  const log = card("Log");

  expect(offsets).toEqual([String(size - 256 * 1024)]);
  expect(lines[0]).toBe("line 000705".padEnd(63, "."));
  expect(lines.at(-1)).toBe("line 004799".padEnd(63, "."));
  expect(log.getByText(/are not shown/).textContent).toBe("The first 44.1 KB are not shown; download the log.");
  expect(log.getByRole("link", { name: "download the log" }).getAttribute("href")).toBe(
    `/api/file?job=${ID}&place=job&path=job.log&download=1`,
  );
  expect(log.getByText("job.log").parentElement!.textContent).toBe("job.log 300.0 KB");
  expect(log.getByRole("link", { name: "download" }).getAttribute("href")).toBe(
    `/api/file?job=${ID}&place=job&path=job.log&download=1`,
  );
});

test("the page reads the job again when the stream tells a change of its state or its run, and not for another change", async () => {
  const running = job();
  const held = server([running]);
  const asked = start(held);
  await head();
  const path = `/api/jobs/${ID}`;
  const first = reads(asked, path);

  act(() => FakeSource.last().emit("job", { ...running, log_size: 50 }));
  const other = reads(asked, path);
  held.pages.set(ID, paged({ ...running, state: "done", message: "exit status 0", ended: "2026-11-19T14:05:00Z" }, { result: { images: 3 } }));
  act(() => FakeSource.last().emit("job", { ...running, state: "done", message: "exit status 0", ended: "2026-11-19T14:05:00Z" }));
  await screen.findByText("images 3");

  expect([first, other, reads(asked, path)]).toEqual([1, 1, 2]);
  expect(within(await head()).getByText("exit status 0")).toBeDefined();
});

test("Stop in the head asks the stop; once asked it is off and the head reads stop asked; a 409 reads the job again", async () => {
  const running = job();
  const held = server([running]);
  const stops: string[] = [];
  held.stop = (id) => {
    stops.push(id);
    return stops.length === 1
      ? answer({ job: { ...running, stop_asked: true }, sent: true })
      : answer({ error: `job ${id} has ended` }, 409);
  };
  const asked = start(held);
  const header = await head();

  await act(async () => {
    fireEvent.click(within(header).getByRole("button", { name: "Stop" }));
  });
  const after = [stopOff(within(header).getByRole("button", { name: "Stop" })), header.textContent!.includes("on login1 since 14:02 · stop asked")];
  cleanup();
  streams();
  const again = start(held);
  const second = await head();
  const before = reads(again, `/api/jobs/${ID}`);
  await act(async () => {
    fireEvent.click(within(second).getByRole("button", { name: "Stop" }));
  });

  expect(stops).toEqual([ID, ID]);
  expect(after).toEqual([true, true]);
  expect(reads(asked, `/api/jobs/${ID}/stop`)).toBe(1);
  expect(screen.getByRole("alert").textContent).toBe(`job ${ID} has ended`);
  expect(reads(again, `/api/jobs/${ID}`)).toBe(before + 1);
});

test("Stop stands on a queued or running row of Jobs in the column Action; once asked it is off, and a refusal is said under it", async () => {
  const jobs = [
    job({ id: "20261119-140707-aaaa" }),
    job({ id: "20261119-140500-bbbb", state: "queued", message: "starting" }),
    job({ id: "20261119-140200-cccc", state: "done", message: "exit status 0" }),
  ];
  const held = server(...jobs.map((each): [Summary] => [each]));
  held.stop = (id) =>
    id === "20261119-140707-aaaa"
      ? answer({ job: { ...jobs[0]!, stop_asked: true }, sent: true })
      : answer({ error: `job ${id} is being deleted` }, 409);
  start(held, "#/");
  const table = await screen.findByRole("table");
  const rows = within(table).getAllByRole("row");
  const actions = rows.map((each) => (each as HTMLTableRowElement).cells[4]!.textContent);

  await act(async () => {
    fireEvent.click(within(rows[1]!).getByRole("button", { name: "Stop" }));
  });
  await act(async () => {
    fireEvent.click(within(rows[2]!).getByRole("button", { name: "Stop" }));
  });

  expect(actions).toEqual(["Action", "Stop", "Stop", ""]);
  expect(stopOff(within(rows[1]!).getByRole("button", { name: "Stop" }))).toBe(true);
  expect(within(rows[2]!).getByText("job 20261119-140500-bbbb is being deleted")).toBeDefined();
  expect(stopOff(within(rows[2]!).getByRole("button", { name: "Stop" }))).toBe(false);
});

test("Delete opens a line from the job's places under the head, a running job's saying it is stopped first; Keep closes it", async () => {
  const running = job();
  start(server([running]));
  const header = await head();

  fireEvent.click(within(header).getByRole("button", { name: "Delete" }));
  const line = screen.getByText(/^Deletes /);
  const said = line.textContent;
  fireEvent.click(screen.getByRole("button", { name: "Keep" }));

  expect(said).toBe(
    `Deletes ${FOLDER} and all in it, out included. Keeps /data/lab/resized (out2, outside it). ` +
      "It is stopped first; this takes up to a minute.",
  );
  expect(screen.queryByText(/^Deletes /)).toBeNull();
  expect(within(header).getByRole("button", { name: "Delete" }).getAttribute("aria-expanded")).toBe("false");
});

test("Stop in the head and in a row keeps the focus while its stop is on its way and once it is asked, marked off and taking no second press", async () => {
  const running = job();
  let release: (response: Response) => void = () => {};
  const held = server([running]);
  held.stop = () => new Promise<Response>((resolve) => (release = resolve));
  const asked = start(held);
  const pressed = within(await head()).getByRole("button", { name: "Stop" }) as HTMLButtonElement;
  pressed.focus();

  await act(async () => {
    fireEvent.click(pressed);
  });
  const sending = [pressed.disabled, pressed.getAttribute("aria-disabled"), document.activeElement === pressed];
  fireEvent.click(pressed);
  await act(async () => release(answer({ job: { ...running, stop_asked: true }, sent: true })));
  const answered = [pressed.isConnected, pressed.disabled, pressed.getAttribute("aria-disabled"), document.activeElement === pressed];
  fireEvent.click(pressed);
  cleanup();
  streams();
  const listed = start(held, "#/");
  const row = within(await screen.findByRole("table")).getAllByRole("row")[1]!;
  const inRow = within(row).getByRole("button", { name: "Stop" }) as HTMLButtonElement;
  inRow.focus();
  await act(async () => {
    fireEvent.click(inRow);
  });
  const rowSending = [inRow.disabled, inRow.getAttribute("aria-disabled"), document.activeElement === inRow];
  fireEvent.click(inRow);
  await act(async () => release(answer({ job: { ...running, stop_asked: true }, sent: true })));

  expect(sending).toEqual([false, "true", true]);
  expect(answered).toEqual([true, false, "true", true]);
  expect(reads(asked, `/api/jobs/${ID}/stop`)).toBe(1);
  expect(rowSending).toEqual([false, "true", true]);
  expect([inRow.disabled, inRow.getAttribute("aria-disabled"), document.activeElement === inRow]).toEqual([false, "true", true]);
  expect(reads(listed, `/api/jobs/${ID}/stop`)).toBe(1);
});

test("Keep in the delete line closes it and gives the focus to Delete", async () => {
  start(server([job()]));
  const toggle = within(await head()).getByRole("button", { name: "Delete" });
  fireEvent.click(toggle);
  const keep = screen.getByRole("button", { name: "Keep" });
  keep.focus();

  fireEvent.click(keep);

  expect(keep.isConnected).toBe(false);
  expect(document.activeElement).toBe(toggle);
});

test("Delete it deletes the job: Jobs then says so in a grey band, with the note and what was left, until Jobs is left", async () => {
  let done: (response: Response) => void = () => {};
  const held = server([job()]);
  held.remove = () =>
    new Promise<Response>((resolve) => {
      done = resolve;
    });
  start(held);
  fireEvent.click(within(await head()).getByRole("button", { name: "Delete" }));

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Delete it" }));
  });
  const waiting = (screen.getByRole("button", { name: "Deleting…" }) as HTMLButtonElement).disabled;
  act(() => FakeSource.last().emit("deleted", { id: ID }));
  const kept = screen.queryByText(/it was deleted, or never was/);
  const deleted: DeletedJob = {
    id: ID,
    left: ["/data/in/locked", "/data/in/held"],
    note: "the job had not ended after 60 s; it may still run at this machine",
  };
  await act(async () => done(answer(deleted)));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  const band = screen.getByText(`Job ${ID} was deleted.`).closest("[role=status]")!;
  const said = [...band.querySelectorAll("span")].map((each) => each.textContent);
  const where = window.location.hash;
  go("#/?state=failed");
  const chip = screen.queryByText(`Job ${ID} was deleted.`);
  go("#/new");
  go("#/");

  expect(waiting).toBe(true);
  expect(kept).toBeNull();
  expect(where).toBe("#/");
  expect(said).toEqual([
    `Job ${ID} was deleted.`,
    "the job had not ended after 60 s; it may still run at this machine",
    "Left in place: /data/in/locked, /data/in/held",
  ]);
  expect(band.className).toContain("bg-sunk");
  expect(chip).not.toBeNull();
  expect(screen.queryByText(`Job ${ID} was deleted.`)).toBeNull();
});

test("a job deleted while its page is open, and an address that names none, say so", async () => {
  start(server([job()]));
  await head();

  act(() => FakeSource.last().emit("deleted", { id: ID }));
  const deleted = screen.getByText(`No job ${ID} here: it was deleted, or never was.`).className;
  go("#/job/20261119-000000-dead");

  expect(deleted).toBe("m-0 text-ink-muted");
  expect(await screen.findByText("No job 20261119-000000-dead here: it was deleted, or never was.")).toBeDefined();
  expect(screen.getByRole("navigation", { name: "Breadcrumb" }).textContent).toBe("Jobs20261119-000000-dead");
});

test("a read of the job that gets no answer shows the band, and is asked again until it is answered", async () => {
  vi.useFakeTimers();
  let failing = true;
  const held = server([job()]);
  held.read = () => (failing ? answer({ error: "the server is stopping" }, 503) : undefined);
  const asked = start(held);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const band = screen.getByRole("status").textContent;
  const reading = screen.queryByText("Reading the job from the server…");

  failing = false;
  await act(() => vi.advanceTimersByTimeAsync(AGAIN - 1));
  const waited = reads(asked, `/api/jobs/${ID}`);
  await act(() => vi.advanceTimersByTimeAsync(1));

  expect(band).toContain("The server does not answer");
  expect(reading).toBeNull();
  expect(waited).toBe(1);
  expect(reads(asked, `/api/jobs/${ID}`)).toBe(2);
  expect(screen.queryByText(/The server does not answer/)).toBeNull();
  expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("imgtool resize");
});

test("a stop or a delete that gets no answer says so", async () => {
  const held = server([job()]);
  held.stop = () => answer({ error: "the server is stopping" }, 503);
  held.remove = () => answer({ error: "the server is stopping" }, 503);
  start(held);
  const header = await head();

  await act(async () => {
    fireEvent.click(within(header).getByRole("button", { name: "Stop" }));
  });
  fireEvent.click(within(header).getByRole("button", { name: "Delete" }));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Delete it" }));
  });

  expect(screen.getByText("The stop got no answer.").className).toContain("text-waiting");
  expect(screen.getByText("The delete got no answer.").className).toContain("text-waiting");
  expect(stopOff(within(header).getByRole("button", { name: "Stop" }))).toBe(false);
});

test("a delete answered once its page was left changes nothing", async () => {
  let done: (response: Response) => void = () => {};
  const held = server([job()]);
  held.remove = () =>
    new Promise<Response>((resolve) => {
      done = resolve;
    });
  start(held);
  fireEvent.click(within(await head()).getByRole("button", { name: "Delete" }));
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Delete it" }));
  });
  go("#/tools");

  await act(async () => done(answer({ id: ID, left: [], note: null })));

  expect(window.location.hash).toBe("#/tools");
  expect(screen.queryByText(/was deleted/)).toBeNull();
});

// A log that grows as the test writes to it, of the run the test sets, read
// at most `most` characters at a time.
function growing(most = Infinity): { log: (offset: number) => LogPiece; write: (text: string) => void; run: (run: number) => void } {
  let text = "";
  let run = 1;
  return {
    log: (offset) => {
      const from = offset <= text.length ? offset : 0;
      const piece = text.slice(from, from + most);
      return { run, from, offset: from + piece.length, size: text.length, text: piece };
    },
    write: (more) => {
      text += more;
    },
    run: (next) => {
      run = next;
      text = "";
    },
  };
}

function offsets(asked: URL[]): string[] {
  return asked.filter((url) => url.pathname.endsWith("/log")).map((url) => url.searchParams.get("offset")!);
}

test("while the job runs and the tab is visible, its log is read on every 1.5 s from where the last read ended, and once more after it ended", async () => {
  vi.useFakeTimers();
  const running = job({ log_size: 6 });
  const held = server([running]);
  const log = growing();
  log.write("first\n");
  held.logs.set(ID, log.log);
  const asked = start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const first = offsets(asked);

  log.write("second\n");
  await act(() => vi.advanceTimersByTimeAsync(EVERY));
  const on = offsets(asked);
  const shown = screen.getByText(/^first/).textContent;
  hide(true);
  log.write("third\n");
  await act(() => vi.advanceTimersByTimeAsync(EVERY * 3));
  const hidden = offsets(asked);
  hide(false);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const visible = offsets(asked);
  log.write("last\n");
  held.pages.set(ID, paged({ ...running, state: "done", message: "exit status 0", ended: "2026-11-19T14:05:00Z" }));
  act(() => FakeSource.last().emit("job", { ...running, state: "done", message: "exit status 0", ended: "2026-11-19T14:05:00Z" }));
  await act(() => vi.advanceTimersByTimeAsync(0));
  const ended = offsets(asked);
  await act(() => vi.advanceTimersByTimeAsync(EVERY * 3));

  expect(first).toEqual(["0"]);
  expect(on).toEqual(["0", "6"]);
  expect(shown).toBe("first\nsecond");
  expect(hidden).toEqual(["0", "6", "13"]);
  expect(visible).toEqual(["0", "6", "13", "19"]);
  expect(ended).toEqual(["0", "6", "13", "19", "19"]);
  expect(offsets(asked)).toEqual(ended);
  expect(screen.getByText(/^first/).textContent).toBe("first\nsecond\nthird\nlast");
});

test("a log of another run than the one shown is read again from its tail, and never appended to it", async () => {
  vi.useFakeTimers();
  const running = job({ log_size: 8 });
  const held = server([running]);
  const log = growing();
  log.write("run one\n");
  held.logs.set(ID, log.log);
  const asked = start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));

  log.run(2);
  log.write("run two begins\n");
  await act(() => vi.advanceTimersByTimeAsync(EVERY));

  expect(offsets(asked)).toEqual(["0", "8", "0"]);
  expect(screen.getByText(/^run two/).textContent).toBe("run two begins");
  expect(screen.queryByText(/run one/)).toBeNull();
});

test("a log the server answers in parts is read on at once while a piece moves on and more is there, then every 1.5 s", async () => {
  vi.useFakeTimers();
  const held = server([job({ log_size: 24 })]);
  const log = growing(8);
  log.write("one\ntwo\nthree\nfour\nfive\n");
  held.logs.set(ID, log.log);
  const asked = start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const first = offsets(asked);
  await act(() => vi.advanceTimersByTimeAsync(EVERY - 1));
  const waited = offsets(asked);
  await act(() => vi.advanceTimersByTimeAsync(1));

  expect(first).toEqual(["0", "8", "16"]);
  expect(waited).toEqual(first);
  expect(offsets(asked)).toEqual([...first, "24"]);
  expect(screen.getByText(/^one/).textContent).toBe("one\ntwo\nthree\nfour\nfive");
});

test("a log that ends inside a character is read at the page's pace while the job runs, and once more when it ended", async () => {
  vi.useFakeTimers();
  const running = job({ log_size: 6 });
  const failed = { ...running, state: "failed" as const, message: "exit status 1", ended: "2026-11-19T14:05:00Z" };
  const held = server([running]);
  // The stand-in answers ten reads and no more, so that reads asked without a
  // pause come to an end and are counted.
  const log = logOf("done\n", { held: 1 });
  let answers = 10;
  held.logs.set(ID, (offset) => {
    answers -= 1;
    return answers >= 0 ? log(offset) : new Promise<LogPiece>(() => {});
  });
  const asked = start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const first = offsets(asked);
  await act(() => vi.advanceTimersByTimeAsync(EVERY - 1));
  const waited = offsets(asked);
  await act(() => vi.advanceTimersByTimeAsync(1));
  const paced = offsets(asked);
  held.pages.set(ID, paged(failed));
  act(() => FakeSource.last().emit("job", failed));
  await act(() => vi.advanceTimersByTimeAsync(EVERY * 4));

  expect(first).toEqual(["0", "5"]);
  expect(waited).toEqual(first);
  expect(paced).toEqual(["0", "5", "5"]);
  expect(offsets(asked)).toEqual(["0", "5", "5", "5"]);
  expect(screen.getByText("done").textContent).toBe("done");
});

test("a job's end heard while the first read of its log is on its way is followed by one more read", async () => {
  vi.useFakeTimers();
  const running = job({ log_size: 6 });
  const failed = { ...running, state: "failed" as const, message: "exit status 1", ended: "2026-11-19T14:05:00Z" };
  const held = server([running]);
  const log = growing();
  log.write("first\n");
  let release: () => void = () => {};
  let slow = true;
  held.logs.set(ID, (offset) => {
    const piece = log.log(offset);
    if (!slow) {
      return piece;
    }
    slow = false;
    return new Promise<LogPiece>((resolve) => {
      release = () => resolve(piece);
    });
  });
  const asked = start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));

  // The job writes its error and ends; the stream tells it before the log, as
  // it was read, and the job read again answer.
  let reread: (response: Response) => void = () => {};
  held.read = () =>
    new Promise<Response>((resolve) => {
      reread = resolve;
    });
  log.write("RuntimeError: the disk is full\n");
  act(() => FakeSource.last().emit("job", failed));
  await act(async () => {
    release();
    await vi.advanceTimersByTimeAsync(0);
  });
  await act(async () => {
    reread(answer(paged({ ...failed, log_size: 37 })));
    await vi.advanceTimersByTimeAsync(EVERY * 4);
  });

  expect(offsets(asked)).toEqual(["0", "6"]);
  expect(screen.getByText(/^first/).parentElement!.textContent).toBe("firstRuntimeError: the disk is full");
});

test("the log's lines are rose and amber where they name an error or a warning, and an indented line keeps the tone above", async () => {
  start(server([FAILED, undefined, TRACE]), `#/job/${ID}/log`);
  await head();
  const line = async (text: string) => (await screen.findByText(text)).parentElement!;
  const tones: [string, boolean][] = [];
  for (const text of [
    "WARNING: 3 files skipped",
    "Traceback (most recent call last):",
    'File "/opt/imgtool/run.py", line 12, in resize',
    "RuntimeError: the disk is full",
    "while writing sail_0406.png",
  ]) {
    const found = await line(text);
    tones.push([found.className.includes("text-log-warned") ? "amber" : found.className.includes("text-log-failed") ? "rose" : "plain", found.querySelector("svg") !== null]);
  }

  expect(screen.getByText("resizing /data/in/sail_0405.png").className).toBe("pr-5 pl-11.5");
  expect(tones).toEqual([
    ["amber", true],
    ["rose", true],
    ["rose", false],
    ["rose", true],
    ["rose", false],
  ]);
});

test("the Log tab follows the end of the log while the person is at the bottom, and stays where the person scrolled to", async () => {
  vi.useFakeTimers();
  const running = job({ log_size: 6 });
  const held = server([running]);
  const log = growing();
  log.write("first\n");
  held.logs.set(ID, log.log);
  const heights = vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(function (this: Element) {
    return this.textContent!.length * 10;
  });
  const shown = vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(20);
  start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const box = screen.getByText(/^first/).parentElement!;
  const opened = box.scrollTop;

  log.write("second\n");
  await act(() => vi.advanceTimersByTimeAsync(EVERY));
  const followed = box.scrollTop;
  box.scrollTop = 5;
  fireEvent.scroll(box);
  log.write("third\n");
  await act(() => vi.advanceTimersByTimeAsync(EVERY));

  heights.mockRestore();
  shown.mockRestore();
  expect([opened, followed, box.scrollTop]).toEqual([50, 120, 5]);
});

test("on the Log tab a person scrolled up keeps the line they read while the log grows and its first lines leave the view", async () => {
  vi.useFakeTimers();
  // Each line is 64 bytes and one row of 22 px.
  const row = 22;
  const line = (at: number) => `step ${String(at).padStart(7, "0")} `.padEnd(63, "x") + "\n";
  let written = 0;
  const write = (count: number) => {
    for (let at = 0; at < count; at += 1) {
      written += 1;
      log.write(line(written));
    }
  };
  const log = growing();
  write(TAIL / 64);
  const held = server([job({ log_size: TAIL })]);
  held.logs.set(ID, log.log);
  vi.spyOn(Element.prototype, "scrollHeight", "get").mockImplementation(function (this: Element) {
    return this.textContent!.split("\n").length * row;
  });
  vi.spyOn(Element.prototype, "clientHeight", "get").mockReturnValue(20 * row);
  start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const box = screen.getByText(/^step 0000001 /).parentElement!;
  box.style.lineHeight = `${row}px`;

  // The log grows past 2 MB while the box follows its end.
  write(VIEW / 64 - TAIL / 64 + 100);
  await act(() => vi.advanceTimersByTimeAsync(EVERY));
  const followed = [box.textContent!.split("\n")[0], box.scrollTop === box.scrollHeight];
  // The person scrolls up to the box's thousandth line; thirty more lines
  // drop thirty from the top.
  box.scrollTop = 1000 * row;
  fireEvent.scroll(box);
  const read = box.textContent!.split("\n")[1000];
  write(30);
  await act(() => vi.advanceTimersByTimeAsync(EVERY));
  const after = box.textContent!.split("\n");

  vi.restoreAllMocks();
  expect(followed).toEqual([line(101).trimEnd(), true]);
  expect([after[0], box.scrollTop]).toEqual([line(131).trimEnd(), 970 * row]);
  expect(after[box.scrollTop / row]).toBe(read);
  expect(box.className.split(" ")).toContain("[overflow-anchor:none]");
});

test("a line a progress bar rewrote two hundred times shows once, as it was written last, on the Log tab and in Overview", async () => {
  const states = Array.from({ length: 200 }, (_, at) => `\r${String(at + 1).padStart(3)} of 200`).join("");
  const text = `resizing\n${states}\ndone\n`;
  start(server([{ ...FAILED, log_size: text.length }, undefined, text]), `#/job/${ID}/log`);
  const tab = (await screen.findByText(/^resizing/)).textContent;
  go(`#/job/${ID}`);
  const overview = (await screen.findByText(/^resizing/)).textContent;

  expect([tab, overview]).toEqual(["resizing\n200 of 200\ndone", "resizing\n200 of 200\ndone"]);
});

test("Overview's last lines of the log keep the colours they have in the log, under a traceback that starts above them too", async () => {
  const frames = Array.from({ length: 6 }, (_, at) => `  File "/opt/imgtool/m${at}.py", line ${at + 1}, in f\n    g()\n`).join("");
  const trace = `resizing\nTraceback (most recent call last):\n${frames}RuntimeError: the disk is full\n`;
  start(server([{ ...FAILED, log_size: trace.length }, undefined, trace]));
  await screen.findByRole("region", { name: "Why it failed" });
  // Each line of the log's box: its tone, and whether it bears its sign.
  const drawn = () =>
    [...screen.getByRole("region", { name: "Log" }).querySelector(".overflow-auto")!.children].flatMap((each) =>
      each.textContent!.split("\n").map(() => [
        each.className.includes("text-log-failed") ? "rose" : each.className.includes("text-log-warned") ? "amber" : "plain",
        each.querySelector("svg") !== null,
      ]),
    );
  const overview = drawn();
  go(`#/job/${ID}/log`);

  expect(overview).toEqual([...Array.from({ length: 11 }, () => ["rose", false]), ["rose", true]]);
  expect(drawn().slice(-12)).toEqual(overview);
});

test("once a read of the log finds the tab not let in, the job's page and its log ask nothing, also when the tab is hidden and shown again", async () => {
  vi.useFakeTimers();
  const held = server([job({ log_size: 6 })]);
  const log = growing();
  log.write("first\n");
  held.logs.set(ID, log.log);
  const asked = start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));

  // The server starts again: every request with the old cookie is refused.
  held.every = () => answer({ error: "not let in" }, 401);
  log.write("second\n");
  await act(() => vi.advanceTimersByTimeAsync(EVERY));
  const sentence = screen.queryByText(/This tab is not let in/) !== null;
  const count = asked.length;
  // The cookie works again, set from another tab.
  held.every = undefined;
  hide(true);
  hide(false);
  await act(() => vi.advanceTimersByTimeAsync(30_000));
  go("#/job/20261119-150000-aaaa");
  await act(() => vi.advanceTimersByTimeAsync(0));

  expect(sentence).toBe(true);
  expect(asked.length).toBe(count);
  expect(screen.getByText(/This tab is not let in/)).toBeDefined();
});

test("once another request finds the tab not let in, the log of the job's page is read no more", async () => {
  vi.useFakeTimers();
  const held = server([job({ log_size: 6 })]);
  const log = growing();
  log.write("first\n");
  held.logs.set(ID, log.log);
  const asked = start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const before = offsets(asked);

  held.every = () => answer({ error: "not let in" }, 401);
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Stop" }));
  });
  const sentence = screen.queryByText(/This tab is not let in/) !== null;
  hide(true);
  hide(false);
  await act(() => vi.advanceTimersByTimeAsync(30_000));

  expect(sentence).toBe(true);
  expect(offsets(asked)).toEqual(before);
});

test("a job's page opened before the jobs are in reads the job again where the first summary it is told differs in state from the job read", async () => {
  const running = job({ log_size: 4 });
  const done = { ...running, state: "done" as const, message: "exit status 0", ended: "2026-11-19T14:05:00Z", log_size: 8 };
  // The job ends after the server answered the job's read, before the list.
  const held = server([done, paged(done, { result: { images: 3 } }), "one\ntwo\n"]);
  let first = true;
  held.read = () => {
    const was = first;
    first = false;
    return was ? answer(paged(running)) : undefined;
  };
  const asked = start(held, `#/job/${ID}/result`);
  await screen.findByText("images");
  const header = await head();

  expect(reads(asked, `/api/jobs/${ID}`)).toBe(2);
  expect(within(header).getByText("done")).toBeDefined();
  expect(card("Result").getByText("3")).toBeDefined();
});

test("a job's page opened before the jobs are in reads the job again where the first summary it is told is of another run", async () => {
  const running = job({ log_size: 4 });
  const again = { ...running, run: 2, message: "run 2 on login1", log_size: 5 };
  const held = server([again, paged(again, { settings: { folder: "/data/run2" } }), "run2\n"]);
  let first = true;
  held.read = () => {
    const was = first;
    first = false;
    return was ? answer(paged(running, { settings: { folder: "/data/run1" } })) : undefined;
  };
  const asked = start(held, `#/job/${ID}/settings`);
  await screen.findByText(/run2/);

  expect(reads(asked, `/api/jobs/${ID}`)).toBe(2);
  expect(card("Settings given").getByText(/"folder"/).textContent).toBe('{\n  "folder": "/data/run2"\n}');
});

test("a job's page opened with its summary in hand, and a first summary that matches the job read, read the job once", async () => {
  const running = job();
  const held = server([running]);
  const asked = start(held, "#/");
  go(`#/job/${ID}`);
  await head();
  const opened = reads(asked, `/api/jobs/${ID}`);
  cleanup();
  streams();
  const fresh = start(server([running]));
  await head();
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });

  expect([opened, reads(fresh, `/api/jobs/${ID}`)]).toEqual([1, 1]);
});

test("a row whose stop was asked adds stop asked to its sentence until the job's state changes, as one the server says was asked does", async () => {
  const queued = job({ id: "20261119-140500-bbbb", state: "queued", message: "starting", launched: "2026-11-19T14:05:00Z" });
  const asked = job({ id: "20261119-140707-aaaa", stop_asked: true, launched: "2026-11-19T14:07:07Z" });
  const held = server([queued], [asked]);
  held.stop = () => answer({ job: { ...queued, stop_asked: true }, sent: true });
  start(held, "#/");
  await screen.findByRole("table");
  const row = (id: string) => screen.getAllByRole("row").find((each) => each.querySelector(`a[href="#/job/${id}"]`) !== null)!;
  const said = (id: string) => [row(id).querySelector("td:nth-child(2) > div:last-child")!.textContent, stopOff(within(row(id)).getByRole("button", { name: "Stop" }))];
  const before = [said(queued.id), said(asked.id)];

  await act(async () => {
    fireEvent.click(within(row(queued.id)).getByRole("button", { name: "Stop" }));
  });
  const stopped = said(queued.id);
  act(() => FakeSource.last().emit("job", { ...queued, state: "running", message: "on node12 since 14:07" }));
  const running = said(queued.id);
  act(() => FakeSource.last().emit("job", { ...asked, state: "stopped", message: "stopped on request; exit status 143" }));

  expect(before).toEqual([
    ["starting", false],
    ["on login1 since 14:02 · stop asked", true],
  ]);
  expect(stopped).toEqual(["starting · stop asked", true]);
  expect(running).toEqual(["on node12 since 14:07", false]);
  expect(row(asked.id).querySelector("td:nth-child(2) > div:last-child")!.textContent).toBe("stopped on request; exit status 143");
  expect(within(row(asked.id)).queryByRole("button", { name: "Stop" })).toBeNull();
});

test("a stop asked from the head belongs to its run: once the job runs again, also in the state the stop was asked in, the head no longer reads stop asked, and Stop is on", async () => {
  const running = job();
  const held = server([running]);
  held.stop = () => answer({ job: { ...running, stop_asked: true }, sent: true });
  start(held);
  const header = await head();
  await act(async () => {
    fireEvent.click(within(header).getByRole("button", { name: "Stop" }));
  });
  const asked = [header.textContent!.includes("· stop asked"), stopOff(within(header).getByRole("button", { name: "Stop" }))];
  const ended = { ...running, state: "stopped" as const, message: "stopped on request; exit status 143", ended: "2026-11-19T14:05:00Z", stop_asked: true };
  held.pages.set(ID, paged(ended));
  act(() => FakeSource.last().emit("job", ended));
  const next = { ...running, run: 2, state: "queued" as const, message: "starting", launched: "2026-11-19T14:06:00Z" };
  held.pages.set(ID, paged(next));
  act(() => FakeSource.last().emit("job", next));
  const resumed = { ...next, state: "running" as const, message: "on login1 since 14:06" };
  held.pages.set(ID, paged(resumed));
  act(() => FakeSource.last().emit("job", resumed));
  const again = await head();

  expect(asked).toEqual([true, true]);
  expect(again.textContent).toContain("on login1 since 14:06");
  expect(again.textContent).not.toContain("stop asked");
  expect(stopOff(within(again).getByRole("button", { name: "Stop" }))).toBe(false);
});

test("a row's stop asked belongs to its run: a job stopped while queued and run again reads no stop asked, and its Stop is on", async () => {
  const queued = job({ state: "queued", message: "starting" });
  const held = server([queued]);
  held.stop = () => answer({ job: { ...queued, stop_asked: true }, sent: true });
  start(held, "#/");
  await screen.findByRole("table");
  const said = () => [
    screen.getByRole("link", { name: "imgtool resize" }).closest("td")!.querySelector("div:last-child")!.textContent,
    stopOff(screen.getByText("Stop", { selector: "button" })),
  ];
  await act(async () => {
    fireEvent.click(screen.getByText("Stop", { selector: "button" }));
  });
  const asked = said();
  act(() => FakeSource.last().emit("job", { ...queued, state: "stopped", message: "stopped on request", stop_asked: true }));
  act(() => FakeSource.last().emit("job", { ...queued, run: 2 }));

  expect(asked).toEqual(["starting · stop asked", true]);
  expect(said()).toEqual(["starting", false]);
});

test("the head's Delete is off while a delete is on its way, as Keep is, so the line and what the delete answers stay in view", async () => {
  let done: (response: Response) => void = () => {};
  const held = server([job({ state: "done", message: "exit status 0", ended: "2026-11-19T14:05:00Z" })]);
  held.remove = () =>
    new Promise<Response>((resolve) => {
      done = resolve;
    });
  start(held);
  const toggle = within(await head()).getByRole("button", { name: "Delete" }) as HTMLButtonElement;
  fireEvent.click(toggle);
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Delete it" }));
  });
  const waiting = [toggle.disabled, (screen.getByRole("button", { name: "Keep" }) as HTMLButtonElement).disabled];
  fireEvent.click(toggle);
  const open = screen.queryByRole("button", { name: "Deleting…" }) !== null;

  await act(async () => done(answer({ error: `job ${ID} is being deleted` }, 409)));

  expect(waiting).toEqual([true, true]);
  expect(open).toBe(true);
  expect(screen.getByRole("alert").textContent).toBe(`job ${ID} is being deleted`);
  expect(toggle.disabled).toBe(false);
});

test("a stop waits 75 s for its answer, on the job's page and in a row: one not answered by then got none, and one answered just before is taken", async () => {
  vi.useFakeTimers();
  const running = job();
  const held = server([running]);
  const answers: ((response: Response) => void)[] = [];
  held.stop = (_id, signal) =>
    new Promise<Response>((resolve, reject) => {
      answers.push(resolve);
      signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    });
  start(held);
  await act(() => vi.advanceTimersByTimeAsync(0));
  const header = screen.getByRole("heading", { level: 1 }).closest("header")!;

  await act(async () => {
    fireEvent.click(within(header).getByRole("button", { name: "Stop" }));
  });
  await act(() => vi.advanceTimersByTimeAsync(LONG));
  const lost = screen.queryByText("The stop got no answer.") !== null;
  await act(async () => {
    fireEvent.click(within(header).getByRole("button", { name: "Stop" }));
  });
  await act(() => vi.advanceTimersByTimeAsync(LONG - 1));
  const waiting = screen.queryByText("The stop got no answer.") === null;
  await act(async () => answers[1]!(answer({ job: { ...running, stop_asked: true }, sent: true })));
  const page = header.textContent!.includes("· stop asked");
  cleanup();
  streams();
  start(held, "#/");
  await act(() => vi.advanceTimersByTimeAsync(0));
  const row = within(screen.getByRole("table")).getAllByRole("row")[1]!;
  await act(async () => {
    fireEvent.click(within(row).getByRole("button", { name: "Stop" }));
  });
  await act(() => vi.advanceTimersByTimeAsync(LONG - 1));
  const rowWaiting = within(row).queryByText("The stop got no answer.") === null;
  await act(async () => answers[2]!(answer({ job: { ...running, stop_asked: true }, sent: true })));

  expect([lost, waiting, page, rowWaiting]).toEqual([true, true, true, true]);
  expect(row.textContent).toContain("· stop asked");
  expect(LONG).toBe(75_000);
});

test("a delete waits 75 s for its answer: one not answered by then got none, and one answered just before is taken", async () => {
  vi.useFakeTimers();
  const held = server([job({ state: "done", message: "exit status 0", ended: "2026-11-19T14:05:00Z" })]);
  const answers: ((response: Response) => void)[] = [];
  held.remove = (_id, signal) =>
    new Promise<Response>((resolve, reject) => {
      answers.push(resolve);
      signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    });
  start(held);
  await act(() => vi.advanceTimersByTimeAsync(0));
  fireEvent.click(within(screen.getByRole("heading", { level: 1 }).closest("header")!).getByRole("button", { name: "Delete" }));

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Delete it" }));
  });
  await act(() => vi.advanceTimersByTimeAsync(LONG));
  const lost = screen.queryByText("The delete got no answer.") !== null;
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Delete it" }));
  });
  await act(() => vi.advanceTimersByTimeAsync(LONG - 1));
  const waiting = screen.queryByRole("button", { name: "Deleting…" }) !== null;
  await act(async () => answers[1]!(answer({ id: ID, left: [], note: null })));
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));

  expect([lost, waiting]).toEqual([true, true]);
  expect(screen.getByText(`Job ${ID} was deleted.`)).toBeDefined();
});

test("a delete is sent for the job shown, and a delete of a job the server does not hold is refused", async () => {
  const held = server([job()]);
  const removed: string[] = [];
  held.remove = (id) => {
    removed.push(id);
    return answer({ id, left: [], note: null });
  };
  start(held);
  fireEvent.click(within(await head()).getByRole("button", { name: "Delete" }));

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Delete it" }));
  });
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));

  expect(removed).toEqual([ID]);
  expect(screen.getByText(`Job ${ID} was deleted.`)).toBeDefined();
});

test("an answer to a read of the job that a newer read replaced, or that comes once the page was left, changes nothing", async () => {
  const running = job();
  const done = { ...running, state: "done" as const, message: "exit status 0", ended: "2026-11-19T14:05:00Z" };
  const held = server([running]);
  const reads: ((response: Response) => void)[] = [];
  held.read = () => new Promise<Response>((resolve) => reads.push(resolve));
  start(held);
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0));
  });

  // The stream tells the job done while its first read is on its way; the
  // second read answers first.
  act(() => FakeSource.last().emit("job", done));
  await act(async () => reads[1]!(answer(paged(done, { result: { images: 3 } }))));
  await screen.findByText("images 3");
  await act(async () => reads[0]!(answer(paged(running))));
  const kept = [card("Details").queryByText("No result yet."), within(await head()).queryByText("done") !== null];
  // A change of run reads the job again; the page is left before it answers.
  act(() => FakeSource.last().emit("job", { ...done, run: 2 }));
  go("#/tools");
  await act(async () => reads[2]!(answer({ error: "the server is stopping" }, 503)));

  expect(reads).toHaveLength(3);
  expect(kept).toEqual([null, true]);
  expect(screen.queryByText(/The server does not answer/)).toBeNull();
});

test("an answer to a read of the log that a newer read replaced, or that comes once the page was left, changes nothing", async () => {
  vi.useFakeTimers();
  const running = job({ log_size: 8 });
  const again = { ...running, run: 2, log_size: 9 };
  const held = server([running]);
  const pieces: ((piece: Logged) => void)[] = [];
  held.logs.set(ID, () => new Promise<Logged>((resolve) => pieces.push(resolve)));
  start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));

  // The job runs again while the first read of the log is on its way: the
  // job's read of run 2 reads the log again from its tail.
  held.pages.set(ID, paged(again));
  act(() => FakeSource.last().emit("job", again));
  await act(() => vi.advanceTimersByTimeAsync(0));
  await act(async () => pieces[1]!({ run: 2, from: 0, offset: 9, size: 9, text: "run two\n" }));
  await act(async () => pieces[0]!({ run: 1, from: 0, offset: 8, size: 8, text: "run one\n" }));
  const shown = card("Log").getByText(/^run (one|two)/).textContent;
  // The next read is on its way when the page is left.
  await act(() => vi.advanceTimersByTimeAsync(EVERY));
  go("#/tools");
  await act(async () => pieces[2]!(answer({ error: "the server is stopping" }, 503)));

  expect(pieces).toHaveLength(3);
  expect(shown).toBe("run two");
  expect(screen.queryByText(/The server does not answer/)).toBeNull();
});

test("a job read of another run than the log shown reads the log again from its tail", async () => {
  vi.useFakeTimers();
  const ended = job({ state: "done", message: "exit status 0", ended: "2026-11-19T14:05:00Z", log_size: 8 });
  const held = server([ended]);
  const log = growing();
  log.write("run one\n");
  held.logs.set(ID, log.log);
  const asked = start(held, `#/job/${ID}/log`);
  await act(() => vi.advanceTimersByTimeAsync(0));

  const size = 300 * 1024;
  log.run(2);
  log.write(("run two".padEnd(63, ".") + "\n").repeat(size / 64));
  const again = { ...ended, run: 2, state: "running" as const, message: "on login1 since 14:06", ended: null, log_size: size };
  held.pages.set(ID, paged(again));
  act(() => FakeSource.last().emit("job", again));
  await act(() => vi.advanceTimersByTimeAsync(0));

  expect(offsets(asked)).toEqual(["0", String(size - TAIL)]);
  expect(screen.getByText(/^run two/)).toBeDefined();
  expect(screen.queryByText(/run one/)).toBeNull();
});

test("a rerun that removes the viewed Output() place resets the Files tab to a remaining place instead of rendering blank", async () => {
  const ended = job({ state: "done", message: "exit status 0", ended: "2026-11-19T14:05:00Z" });
  const held = server([ended]);
  start(held, `#/job/${ID}/files`);
  expect(await screen.findByText("output:out.txt")).toBeDefined();

  const again = { ...ended, run: 2, state: "running" as const, message: "on login1 since 14:06", ended: null };
  held.pages.set(ID, paged(again, { places: [{ place: "job", path: FOLDER }] }));
  act(() => FakeSource.last().emit("job", again));

  expect(await screen.findByText("job.txt")).toBeDefined();
});

test("Delete it ignores a second click before rerender and keeps deleting state until navigation finishes so a late SSE deleted does not flash missing", async () => {
  vi.useFakeTimers();
  let deleteCalls = 0;
  let done: (response: Response) => void = () => {};
  const held = server([job()]);
  held.remove = () => {
    deleteCalls += 1;
    return new Promise<Response>((resolve) => {
      done = resolve;
    });
  };
  start(held);
  await act(() => vi.advanceTimersByTimeAsync(0));
  fireEvent.click(within(screen.getByRole("heading", { level: 1 }).closest("header")!).getByRole("button", { name: "Delete" }));
  const confirm = screen.getByRole("button", { name: "Delete it" });

  // Two clicks in one act batch before React commits disabled state must send only 1 DELETE.
  act(() => {
    confirm.click();
    confirm.click();
  });
  expect(deleteCalls).toBe(1);

  // Resolve DELETE 200 OK while fake timers hold off jsdom's async hashchange navigation,
  // then deliver an SSE deleted event before JobPage unmounts.
  await act(async () => {
    done(answer({ id: ID, left: [], note: null }));
    await Promise.resolve();
    await Promise.resolve();
  });
  act(() => FakeSource.last().emit("deleted", { id: ID }));
  expect(screen.queryByText(/it was deleted, or never was/)).toBeNull();
});
