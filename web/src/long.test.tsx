import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { RESIZE } from "../test/described.ts";
import { answer, FakeSource, hide, job, PAGE, projects, row, serve, streams, tool } from "../test/server.ts";
import App from "./App.tsx";
import { Band } from "./ui.tsx";
import type { JobPage, ProjectList } from "./types.ts";

// A word longer than any line, in what the server and a tool write: it breaks
// where it must, rather than widen the page. jsdom lays nothing out, so these
// tests hold the page-wide rule and that each such word stands whole inside
// an element that breaks it anywhere, where a flex item or a heading would
// otherwise be as wide as the word.

const WORD = `averyveryverylongjobname${"x".repeat(80)}`;
const ID = "20261119-140212-8c97";
const NAMED = job({ id: ID, name: WORD, state: "done", message: "exit status 0", ended: "2026-11-19T14:09:40Z" });
const PROJECT = `p${"q".repeat(63)}`;
// An AI program's name of 64 letters.
const CALLER = `h${"e".repeat(63)}`;
// A machine's name wider than the side bar, with no place to break.
const MACHINE = "workstation.department.university.example";

const PAGED: JobPage = {
  job: NAMED,
  record: {
    format: 1,
    id: ID,
    run: 1,
    key: "k1",
    by: null,
    name: WORD,
    project: "default",
    app: "imgtool",
    words: ["resize"],
    version: "1.2",
    marks: [],
    location: { name: "here", kind: "local" },
    outputs: {},
    launched: NAMED.launched,
    scheduler_id: null,
    state: null,
  },
  settings: {},
  status: [],
  result: null,
  places: [],
};

// A location of 64 letters, at a project of 64 letters whose usual values
// set a width, and a job that ran there.
const LOCATION = `l${"m".repeat(63)}`;
const FAR: ProjectList = projects({
  projects: {
    ...projects().projects,
    [PROJECT]: {
      format: 1,
      roots: [],
      locations: {
        [LOCATION]: { kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [], setup: [] },
      },
      defaults: { "imgtool resize": { width: 320 } },
      ai_destructive: false,
    },
  },
});
const THERE: JobPage = {
  ...PAGED,
  job: { ...NAMED, project: PROJECT, location: LOCATION, kind: "slurm" },
  record: {
    ...PAGED.record,
    project: PROJECT,
    location: { name: LOCATION, kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [] },
  },
  settings: { folder: "/data/in" },
};

function start(hash: string, page = PAGED, launched?: () => Response) {
  window.history.replaceState(null, "", hash);
  serve((url, init) => {
    if (url.pathname === "/api/jobs" && init?.method === "POST") {
      return launched?.();
    }
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [page.job] });
    }
    if (url.pathname === `/api/jobs/${ID}`) {
      return answer(page);
    }
    if (url.pathname === `/api/jobs/${ID}/log`) {
      return answer({ run: 1, from: 0, offset: 0, size: 0, text: "" });
    }
    if (url.pathname === "/api/tools") {
      return answer({
        tools: [
          tool({ commands: [row(["resize"], { help: "Resize every image in a folder.", description: RESIZE })] }),
          tool({ name: WORD, distribution: "broken", version: null, error: `ModuleNotFoundError: ${WORD}`, commands: [] }),
        ],
      });
    }
    if (url.pathname === "/api/projects") {
      return answer(FAR);
    }
    if (url.pathname === "/api/ai") {
      return answer({
        programs: [{ name: CALLER, per_minute: 6, at_once: 4, added: "2026-11-22", key: "Hq3vR8mWbT2nYx0sPq4Lc7Ja" }],
      });
    }
    if (url.pathname === `/api/ai/${CALLER}` && init?.method === "DELETE") {
      return answer({ removed: CALLER, said: `Removed the AI program ${CALLER}.` });
    }
    return undefined;
  });
  render(<App page={PAGE} />);
  act(() => FakeSource.last().emit("open"));
}

// Whether an element, or one around it, breaks a word anywhere.
function breaks(element: Element): boolean {
  return element.closest(".\\[overflow-wrap\\:anywhere\\]") !== null;
}

beforeEach(() => {
  streams();
  hide(false);
  window.sessionStorage.clear();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

test("the page's style sheet breaks a word that would overflow its line, and only then", () => {
  const sheet = readFileSync(fileURLToPath(import.meta.resolve("./index.css")), "utf-8");
  const body = /\nbody \{([^}]*)\}/.exec(sheet)![1]!;

  expect(body).toContain("overflow-wrap: break-word;");
});

test("a machine's name with no place to break stands whole in a code of the side bar, which the style sheet breaks anywhere", () => {
  const sheet = readFileSync(fileURLToPath(import.meta.resolve("./index.css")), "utf-8");
  const code = /\ncode \{([^}]*)\}/.exec(sheet)![1]!;
  window.history.replaceState(null, "", "#/");
  serve(() => undefined);
  render(<App page={{ ...PAGE, machine: MACHINE }} />);

  const side = screen.getByRole("complementary", { name: "X" });
  const machine = within(side).getByText(MACHINE);
  expect(code).toContain("overflow-wrap: anywhere;");
  expect(machine.tagName).toBe("CODE");
  expect(machine.className.split(" ")).toContain("min-w-0");
});

test("a job's name of one long word stands whole and breaks anywhere in its row, its head and its crumbs", async () => {
  start("#/");
  const row = await screen.findByText(`· ${WORD}`);
  expect(breaks(row)).toBe(true);

  act(() => {
    window.location.hash = `#/job/${ID}`;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  const head = await screen.findByRole("heading", { level: 1 });
  expect(head.textContent).toBe(`imgtool resize · ${WORD}`);
  expect(breaks(head)).toBe(true);
  expect(breaks(within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByText(ID))).toBe(true);
});

test("an AI program's name of 64 letters breaks anywhere in a job's head, and in its row under 640 px, where the row's cells wrap", async () => {
  const caller = CALLER;
  start("#/", { ...PAGED, job: { ...NAMED, by: caller } });
  const row = await screen.findByText(`· by ${caller}`);
  const cell = row.closest("td")!;

  act(() => {
    window.location.hash = `#/job/${ID}`;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
  const head = await screen.findByText(` · by ${caller} · `, { exact: false, selector: "p" });

  expect(breaks(row)).toBe(true);
  expect(cell.className.split(" ")).toEqual(expect.arrayContaining(["whitespace-nowrap", "max-sm:whitespace-normal"]));
  expect(head.textContent).toBe(`default · runs at here (local) · by ${caller} · 2026-11-19 14:02 UTC to 14:09 UTC`);
  expect(breaks(head)).toBe(true);
});

test("an AI program's name of 64 letters breaks anywhere in Tools' list, its line of Remove and its band", async () => {
  start("#/tools");
  const row = within(await screen.findByRole("region", { name: `AI program ${CALLER}` }));
  const name = row.getByRole("heading", { level: 3 });

  fireEvent.click(row.getByRole("button", { name: `Remove ${CALLER}` }));
  const line = row.getByText(/^Removes the AI program/);
  await act(async () => {
    fireEvent.click(row.getByRole("button", { name: "Remove it" }));
  });

  expect(name.textContent).toBe(CALLER);
  expect(breaks(name)).toBe(true);
  expect(breaks(line)).toBe(true);
  expect(breaks(screen.getByText(/^Removed the AI program/))).toBe(true);
});

test("an AI program's name of 64 letters breaks anywhere inside its own part of its address, and neither its origin nor key hidden breaks", async () => {
  start("#/tools");
  const row = within(await screen.findByRole("region", { name: `AI program ${CALLER}` }));
  const hidden = row.getByText("key hidden");
  const shown = hidden.parentElement!;
  const name = within(shown).getByText(`${CALLER}/`);
  const origin = within(shown).getByText("http://127.0.0.1:3000/");

  expect(shown.textContent).toBe(`http://127.0.0.1:3000/mcp/${CALLER}/ key hidden`);
  expect(breaks(name)).toBe(true);
  expect([breaks(origin), breaks(hidden), breaks(shown)]).toEqual([false, false, false]);
  expect(origin.className).toBe("whitespace-nowrap");
  expect(hidden.className.split(" ")).toContain("whitespace-nowrap");
});

test("a tool's name and its reason of long words break anywhere in Tools", async () => {
  start("#/tools");
  const name = await screen.findByRole("heading", { name: WORD });

  expect(breaks(name)).toBe(true);
  expect(breaks(screen.getByText(`not described: ModuleNotFoundError: ${WORD}`))).toBe(true);
});

test("a project's name of 64 letters breaks anywhere in its editor's crumbs and head", async () => {
  start(`#/project/${PROJECT}`);
  const head = await screen.findByRole("heading", { level: 1 });

  expect(head.textContent).toBe(`Project ${PROJECT}`);
  expect(breaks(head)).toBe(true);
  expect(breaks(within(screen.getByRole("navigation", { name: "Breadcrumb" })).getByText(PROJECT))).toBe(true);
});

test("a location's name of 64 letters breaks anywhere in Settings given, in a column of at most half its card", async () => {
  start(`#/job/${ID}`, THERE);
  const name = await screen.findByText(LOCATION, { selector: "dt" });

  expect(breaks(name)).toBe(true);
  expect(name.parentElement!.className).toContain("grid-cols-[fit-content(50%)_minmax(0,1fr)]");
});

test("a result's key of one long word breaks anywhere in the Result tab, in a column of at most half its card, its value beside it", async () => {
  const key = `images_resized_and_written_to_the_output_folder_${"x".repeat(40)}`;
  start(`#/job/${ID}/result`, { ...PAGED, result: { [key]: 12, skipped: 0 } });
  const name = await screen.findByText(key, { selector: "dt" });

  expect(breaks(name)).toBe(true);
  expect(name.parentElement!.className).toContain("grid-cols-[fit-content(50%)_minmax(0,1fr)]");
  expect(name.nextElementSibling!.textContent).toBe("12");
});

test("in a form a project and a location of 64 letters break anywhere: the line under Runs at, the fold, a box's words, Launch, Keep and the server's refusal", async () => {
  const refusal = `project ${PROJECT} has no location named '${LOCATION}'`;
  start(`#/run/${PROJECT}/imgtool/resize`, PAGED, () => answer({ error: refusal }, 409));
  const form = within(await screen.findByRole("region", { name: "Form of imgtool resize" }));
  fireEvent.change(form.getByLabelText(/^Folder/), { target: { value: "/data/in" } });

  expect(breaks(form.getByText("slurm · partition gpu · cpus 8"))).toBe(true);
  expect(breaks(form.getByRole("button", { name: `Change ${LOCATION} for this job` }))).toBe(true);
  expect(breaks(form.getByText(`usual value of ${PROJECT} ·`, { exact: false }))).toBe(true);
  expect(breaks(form.getByRole("button", { name: `Keep as ${PROJECT}'s usual values` }))).toBe(true);
  await act(async () => {
    fireEvent.click(form.getByRole("button", { name: `Launch at ${LOCATION}` }));
  });
  expect(breaks(form.getByRole("button", { name: `Launch at ${LOCATION}` }))).toBe(true);
  expect(form.getByRole("alert").textContent).toBe(refusal);
  expect(breaks(form.getByRole("alert"))).toBe(true);
});

test("the screen that runs a job again breaks its location of 64 letters anywhere, as before and in its fold, also while a change is set", async () => {
  start(`#/job/${ID}/again`, THERE);
  const form = within(await screen.findByRole("region", { name: "Form of imgtool resize" }));
  const fold = form.getByRole("button", { name: `Change ${LOCATION} for this run` });

  expect(breaks(form.getByText(`Runs at ${LOCATION}, as before`))).toBe(true);
  expect(breaks(fold)).toBe(true);
  fireEvent.click(fold);
  fireEvent.change(form.getByRole("textbox", { name: "Cpus" }), { target: { value: "16" } });
  expect(breaks(form.getByText(`Change ${LOCATION} for this run`))).toBe(true);
});

test("a band breaks a long word of the sentence it holds anywhere, a path in it too", () => {
  render(
    <Band tone="plain">
      <span>{`Left in place: /data/${WORD}/out`}</span>
    </Band>,
  );

  expect(breaks(screen.getByText(`Left in place: /data/${WORD}/out`))).toBe(true);
});

test("a mark beside a command's long name in New job stands whole on one line, the name breaking instead", async () => {
  window.history.replaceState(null, "", "#/new");
  serve((url) => {
    if (url.pathname === "/api/tools") {
      return answer({ tools: [tool({ commands: [row(["resizeeverypicture"], { marks: ["destructive", "service"] })] })] });
    }
    if (url.pathname === "/api/projects") {
      return answer(projects());
    }
    return url.pathname === "/api/jobs" ? answer({ jobs: [] }) : undefined;
  });
  render(<App page={PAGE} />);
  const name = await screen.findByText("resizeeverypicture");

  expect(breaks(name)).toBe(true);
  for (const mark of ["destructive", "service"]) {
    expect(screen.getByText(mark).closest(".whitespace-nowrap")).not.toBeNull();
  }
});
