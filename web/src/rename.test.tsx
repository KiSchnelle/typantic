import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { answer, FakeSource, hide, job, PAGE, projects, serve, streams, tool } from "../test/server.ts";
import { LONG } from "./api.ts";
import App from "./App.tsx";
import type { JobPage, Summary } from "./types.ts";

const ID = "20261119-140212-8c97";
const LOST = "The rename got no answer; the name shows here if it still arrives.";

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
      location: { name: "here", kind: "local", setup: [] },
      outputs: {},
      launched: summary.launched,
      scheduler_id: summary.scheduler_id,
      state: null,
    },
    settings: { folder: "/data/in" },
    status: [],
    result: null,
    places: [{ place: "job", path: `/home/ana/.X/jobs/${summary.id}` }],
  };
}

// The renames the faked server took, each its job's id and its body, and
// what it answers them: the job renamed, unless a test sets another answer.
type Renames = {
  sent: [string, unknown][];
  answer?: (id: string, signal?: AbortSignal) => Response | Promise<Response>;
};

function start(jobs: Summary[], hash: string): { asked: URL[]; renames: Renames } {
  window.history.replaceState(null, "", hash);
  const renames: Renames = { sent: [] };
  const asked = serve((url, init) => {
    const method = init?.method ?? "GET";
    if (url.pathname === "/api/jobs") {
      return answer({ jobs });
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
    const [, , , id, rest] = url.pathname.split("/") as [string, string, string, string, string?];
    const found = jobs.find((each) => each.id === id);
    if (rest === "name" && method === "PUT") {
      const body = JSON.parse(String(init?.body)) as { name: string | null };
      renames.sent.push([id, body]);
      if (renames.answer !== undefined) {
        return renames.answer(id, init?.signal ?? undefined);
      }
      return answer({ ...found!, name: body.name === "" ? null : body.name });
    }
    if (rest === "log") {
      return answer({ run: 1, from: 0, offset: 0, size: 0, text: "" });
    }
    if (rest === undefined && found !== undefined) {
      return answer(paged(found));
    }
    return undefined;
  });
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
  return { asked, renames };
}

async function title(): Promise<HTMLElement> {
  return screen.findByRole("heading", { level: 1 });
}

function header(): HTMLElement {
  return screen.getByRole("heading", { level: 1 }).closest("header")!;
}

function box(within_: HTMLElement = document.body): HTMLInputElement {
  return within(within_).getByRole("textbox", { name: "Job name" }) as HTMLInputElement;
}

function reads(asked: URL[], path: string): number {
  return asked.filter((url) => url.pathname === path).length;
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

test("Rename beside the title opens a box holding the name, selected; Enter saves it, the box closes and the title takes the name the stream tells, without a reread", async () => {
  const running = job({ name: "holiday" });
  const { asked, renames } = start([running], `#/job/${ID}`);
  await title();
  const before = reads(asked, `/api/jobs/${ID}`);

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  const opened = box(header());
  const held = [opened.value, document.activeElement === opened, opened.selectionStart, opened.selectionEnd];
  fireEvent.change(opened, { target: { value: "beach photos" } });
  await act(async () => {
    fireEvent.submit(opened.closest("form")!);
  });
  const closed = within(header()).queryByRole("textbox") === null;
  const renamer = within(header()).getByRole("button", { name: "Rename" });
  act(() => FakeSource.last().emit("job", { ...running, name: "beach photos" }));

  expect(held).toEqual(["holiday", true, 0, 7]);
  expect(renames.sent).toEqual([[ID, { name: "beach photos" }]]);
  expect(closed).toBe(true);
  expect(document.activeElement).toBe(renamer);
  expect((await title()).textContent).toBe("imgtool resize · beach photos");
  expect(reads(asked, `/api/jobs/${ID}`)).toBe(before);
});

test("Save sends the rename, as Enter does", async () => {
  const { renames } = start([job()], `#/job/${ID}`);
  await title();

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  fireEvent.change(box(), { target: { value: "beach" } });
  await act(async () => {
    fireEvent.click(within(header()).getByRole("button", { name: "Save" }));
  });

  expect(renames.sent).toEqual([[ID, { name: "beach" }]]);
});

test("Escape and Cancel close the box, send nothing and give the focus back to Rename", async () => {
  const { renames } = start([job({ name: "holiday" })], `#/job/${ID}`);
  await title();

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  fireEvent.change(box(), { target: { value: "other" } });
  fireEvent.keyDown(box(), { key: "Escape" });
  const escaped = [within(header()).queryByRole("textbox") === null, document.activeElement?.textContent];
  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  const reopened = box().value;
  fireEvent.keyDown(box(), { key: "a" });
  fireEvent.click(within(header()).getByRole("button", { name: "Cancel" }));

  expect(escaped).toEqual([true, "Rename"]);
  expect(reopened).toBe("holiday");
  expect(within(header()).queryByRole("textbox")).toBeNull();
  expect(document.activeElement?.textContent).toBe("Rename");
  expect(renames.sent).toEqual([]);
});

test("an empty box takes the name away: the title then names the command alone", async () => {
  const running = job({ name: "holiday" });
  const { renames } = start([running], `#/job/${ID}`);
  await title();

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  fireEvent.change(box(), { target: { value: "" } });
  await act(async () => {
    fireEvent.submit(box().closest("form")!);
  });
  act(() => FakeSource.last().emit("job", { ...running, name: null }));

  expect(renames.sent).toEqual([[ID, { name: "" }]]);
  expect((await title()).textContent).toBe("imgtool resize");
});

test("a rename the server refuses says its sentence and keeps the box open with its text", async () => {
  const { renames } = start([job()], `#/job/${ID}`);
  renames.answer = () => answer({ error: "name: a job's name is one line" }, 400);
  await title();

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  fireEvent.change(box(), { target: { value: "two lines" } });
  await act(async () => {
    fireEvent.submit(box().closest("form")!);
  });

  expect(screen.getByRole("alert").textContent).toBe("name: a job's name is one line");
  expect(box().value).toBe("two lines");
});

test("a rename that gets no answer says it may still arrive, closes the box, and the line goes once the name arrives in the title", async () => {
  const running = job();
  const { renames } = start([running], `#/job/${ID}`);
  renames.answer = () => answer({ error: "the server is stopping" }, 503);
  await title();

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  fireEvent.change(box(), { target: { value: "beach" } });
  await act(async () => {
    fireEvent.submit(box().closest("form")!);
  });
  const line = within(header()).getByRole("status");
  const said = [line.textContent, line.className.includes("text-waiting"), within(header()).queryByRole("textbox") === null];
  act(() => FakeSource.last().emit("job", { ...running, name: "beach" }));

  expect(said).toEqual([LOST, true, true]);
  expect(screen.queryByText(LOST)).toBeNull();
  expect((await title()).textContent).toBe("imgtool resize · beach");
});

test("a rename answered not let in tells the page, which says so, and keeps the box with its text", async () => {
  const { renames } = start([job()], `#/job/${ID}`);
  renames.answer = () => answer({ error: "not let in" }, 401);
  await title();

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  fireEvent.change(box(), { target: { value: "beach" } });
  await act(async () => {
    fireEvent.submit(box().closest("form")!);
  });

  expect(await screen.findByText(/This tab is not let in/)).toBeDefined();
  expect(box().value).toBe("beach");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("Save, Cancel and Escape take no press while the rename is on its way: Save and Cancel are marked off, not switched off, and the box is read-only", async () => {
  let done: (response: Response) => void = () => {};
  const running = job();
  const { renames } = start([running], `#/job/${ID}`);
  renames.answer = () => new Promise<Response>((resolve) => (done = resolve));
  await title();

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  fireEvent.change(box(), { target: { value: "beach" } });
  await act(async () => {
    fireEvent.submit(box().closest("form")!);
  });
  const saving = within(header()).getByRole("button", { name: "Saving…" }) as HTMLButtonElement;
  const cancel = within(header()).getByRole("button", { name: "Cancel" }) as HTMLButtonElement;
  const marked = [saving.disabled, saving.getAttribute("aria-disabled"), cancel.disabled, cancel.getAttribute("aria-disabled"), box().readOnly];
  fireEvent.keyDown(box(), { key: "Escape" });
  fireEvent.click(cancel);
  await act(async () => {
    fireEvent.click(saving);
  });
  const open = within(header()).queryByRole("textbox") !== null;
  await act(async () => done(answer({ ...running, name: "beach" })));

  expect(marked).toEqual([false, "true", false, "true", true]);
  expect(open).toBe(true);
  expect(renames.sent).toHaveLength(1);
  expect(within(header()).queryByRole("textbox")).toBeNull();
});

test("Save pressed by keyboard keeps the focus while the rename is on its way, and where the server refuses it", async () => {
  let done: (response: Response) => void = () => {};
  const { renames } = start([job()], `#/job/${ID}`);
  renames.answer = () => new Promise<Response>((resolve) => (done = resolve));
  await title();

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  fireEvent.change(box(), { target: { value: "two lines" } });
  const save = within(header()).getByRole("button", { name: "Save" }) as HTMLButtonElement;
  save.focus();
  await act(async () => {
    fireEvent.click(save);
  });
  // A browser takes the focus from a button that is switched off.
  const waiting = [document.activeElement === save, save.disabled];
  await act(async () => done(answer({ error: "name: a job's name is one line" }, 400)));

  expect(waiting).toEqual([true, false]);
  expect(screen.getByRole("alert").textContent).toBe("name: a job's name is one line");
  expect(document.activeElement).toBe(save);
  expect(box().readOnly).toBe(false);
});

test("Save is off while the server does not answer, and Enter then sends nothing", async () => {
  vi.useFakeTimers();
  const { renames } = start([job()], `#/job/${ID}`);
  await act(() => vi.advanceTimersByTimeAsync(0));
  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));

  serve(() => answer({ error: "the server is stopping" }, 503));
  act(() => FakeSource.last().emit("error"));
  await act(() => vi.advanceTimersByTimeAsync(2_000));
  const save = within(header()).getByRole("button", { name: "Save" }) as HTMLButtonElement;
  await act(async () => {
    fireEvent.submit(box().closest("form")!);
  });

  expect(screen.getByText("not answering")).toBeDefined();
  expect(save.disabled).toBe(true);
  expect(renames.sent).toEqual([]);
});

test("a rename waits 75 s for its answer: one not answered by then got none", async () => {
  vi.useFakeTimers();
  const { renames } = start([job()], `#/job/${ID}`);
  renames.answer = (_id, signal) =>
    new Promise<Response>((_resolve, reject) => {
      signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    });
  await act(() => vi.advanceTimersByTimeAsync(0));

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  fireEvent.change(box(), { target: { value: "beach" } });
  await act(async () => {
    fireEvent.submit(box().closest("form")!);
  });
  await act(() => vi.advanceTimersByTimeAsync(LONG - 1));
  const waiting = screen.queryByText(LOST) === null;
  await act(() => vi.advanceTimersByTimeAsync(1));

  expect(waiting).toBe(true);
  expect(screen.getByText(LOST)).toBeDefined();
});

test("a row of Jobs has a small Rename at the end of its command's line, a pencil that adds no text to the row, which opens the box in the row and renames that job", async () => {
  const jobs = [
    job({ id: "20261119-140707-aaaa", name: "first" }),
    job({ id: "20261119-140200-cccc", state: "done", message: "exit status 0" }),
  ];
  const { renames } = start(jobs, "#/");
  const table = await screen.findByRole("table");
  const [, first, second] = within(table).getAllByRole("row") as HTMLTableRowElement[];

  const control = within(second!).getByRole("button", { name: "Rename" });
  const placed = [first!.cells[1]!.contains(within(first!).getByRole("button", { name: "Rename" })), second!.cells[1]!.contains(control)];
  fireEvent.click(control);
  const opened = box(second!);
  const held = [opened.value, document.activeElement === opened, within(first!).queryByRole("textbox")];
  fireEvent.change(opened, { target: { value: "  later  " } });
  await act(async () => {
    fireEvent.submit(opened.closest("form")!);
  });
  act(() => FakeSource.last().emit("job", { ...jobs[1]!, name: "later" }));

  expect(placed).toEqual([true, true]);
  expect(control.textContent).toBe("");
  expect(held).toEqual(["", true, null]);
  expect(renames.sent).toEqual([["20261119-140200-cccc", { name: "  later  " }]]);
  expect(within(second!).queryByRole("textbox")).toBeNull();
  expect(document.activeElement).toBe(within(second!).getByRole("button", { name: "Rename" }));
  expect(second!.textContent).toContain("· later");
});

test("a row's rename says a refusal and a lost answer under the command, as its Stop does", async () => {
  const jobs = [job({ id: "20261119-140707-aaaa" }), job({ id: "20261119-140500-bbbb" })];
  const { renames } = start(jobs, "#/");
  renames.answer = (id) =>
    id === "20261119-140707-aaaa" ? answer({ error: `job ${id} is being deleted` }, 409) : answer({ error: "stopping" }, 503);
  const table = await screen.findByRole("table");
  const [, first, second] = within(table).getAllByRole("row") as HTMLTableRowElement[];

  for (const row of [first!, second!]) {
    fireEvent.click(within(row).getByRole("button", { name: "Rename" }));
    fireEvent.change(box(row), { target: { value: "beach" } });
    fireEvent.keyDown(box(row), { key: "Enter" });
    await act(async () => {
      fireEvent.submit(box(row).closest("form")!);
    });
  }

  expect(within(first!.cells[1]!).getByRole("alert").textContent).toBe("job 20261119-140707-aaaa is being deleted");
  expect(box(first!).value).toBe("beach");
  expect(within(second!.cells[1]!).getByRole("status").textContent).toBe(LOST);
  expect(within(second!).queryByRole("textbox")).toBeNull();
});

test("a rename answered once its page was left changes nothing", async () => {
  let done: (response: Response) => void = () => {};
  const running = job();
  const { renames } = start([running], `#/job/${ID}`);
  renames.answer = () => new Promise<Response>((resolve) => (done = resolve));
  await title();

  fireEvent.click(within(header()).getByRole("button", { name: "Rename" }));
  await act(async () => {
    fireEvent.submit(box().closest("form")!);
  });
  act(() => {
    window.location.hash = "#/";
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  await act(async () => done(answer({ error: "stopping" }, 503)));

  expect(screen.queryByText(LOST)).toBeNull();
  expect(renames.sent).toEqual([[ID, { name: "" }]]);
});
