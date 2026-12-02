import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described, RESIZE } from "../../test/described.ts";
import { answer, hide, job, PAGE, projects, row, serve, streams, tool } from "../../test/server.ts";
import App from "../App.tsx";
import type { Description, ProjectList, Tooled } from "../types.ts";

const CLEAR: Description = described(
  {
    folder: { type: "string", format: "path", title: "Folder", description: "The folder whose files go." },
    mode: { enum: ["all", "older"], default: "all", title: "Mode" },
    days: { type: "integer", default: 30, title: "Days" },
  },
  { folder: { required: true } },
);

const TOOLS: Tooled[] = [
  tool({ commands: [row(["resize"], { description: RESIZE })] }),
  tool({
    name: "formtool",
    version: "0.1",
    commands: [row(["clear", "out"], { help: "Delete the files in a folder.", marks: ["destructive"], description: CLEAR })],
  }),
  tool({ name: "wipe", version: "2.0", commands: [row([], { help: "Wipe a folder.", marks: ["destructive"], description: CLEAR })] }),
];

const TWO: ProjectList = projects({
  projects: {
    ...projects().projects,
    holiday: { format: 1, roots: [], locations: { here: { kind: "local", setup: [] } }, defaults: {}, ai_destructive: false },
  },
});

const ARM = "Type clear out to arm this destructive command.";

function start(hash = "#/run/default/formtool/clear/out", launching: () => Response = () => answer({}, 500)) {
  window.history.replaceState(null, "", hash);
  const bodies: string[] = [];
  serve((url, init) => {
    if (url.pathname === "/api/jobs" && init?.method === "POST") {
      bodies.push(String(init.body));
      return launching();
    }
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: TOOLS });
    }
    if (url.pathname === "/api/projects") {
      return answer(TWO);
    }
    if (url.pathname === "/api/check") {
      return answer({ ok: false, problems: [{ path: ["folder"], kind: "missing", message: "Field required" }] });
    }
    return undefined;
  });
  return { bodies, view: render(<App page={PAGE} />) };
}

async function form(name = "Form of formtool clear out") {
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

function launcher(): HTMLButtonElement {
  return screen.getByRole("button", { name: /^Launch at / }) as HTMLButtonElement;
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
});

test("a destructive command's foot says so in rose, and Launch is off until its words are typed, exactly", async () => {
  start();
  const opened = await form();
  const box = opened.getByRole("textbox", { name: ARM });
  const state = () => [launcher().disabled, opened.getByText(/^(not )?armed$/).textContent];
  const unarmed = state();
  const check = (screen.getByRole("button", { name: "Check" }) as HTMLButtonElement).disabled;
  type(box, "clear ou");
  const near = state();
  type(box, "clear out");
  const armed = [...state(), launcher().className.includes("bg-danger"), box.className.includes("border-failed")];
  type(box, "clear out ");

  expect(opened.getByText("This command can delete or overwrite what it is given.").parentElement!.className).toContain(
    "bg-failed-wash",
  );
  expect(unarmed).toEqual([true, "not armed"]);
  expect(check).toBe(false);
  expect(near).toEqual([true, "not armed"]);
  expect(armed).toEqual([false, "armed", true, true]);
  expect(state()).toEqual([true, "not armed"]);
});

test("an armed command stays armed through a check, its problems, an edit and a change of Project", async () => {
  start();
  const opened = await form();
  type(opened.getByRole("textbox", { name: ARM }), "clear out");

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
  });
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/old");
  fireEvent.change(opened.getByRole("combobox", { name: "Project of this job" }), { target: { value: "holiday" } });
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));

  expect(window.location.hash).toBe("#/run/holiday/formtool/clear/out");
  expect(opened.getByText("Field required")).toBeDefined();
  expect((opened.getByRole("textbox", { name: ARM }) as HTMLInputElement).value).toBe("clear out");
  expect(launcher().disabled).toBe(false);
});

test("leaving the form, or a reload, empties the box; the drafts come back", async () => {
  const first = start();
  let opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/old");
  type(opened.getByRole("textbox", { name: ARM }), "clear out");

  go("#/new");
  go("#/run/default/formtool/clear/out");
  opened = await form();
  const left = [
    (opened.getByRole("textbox", { name: ARM }) as HTMLInputElement).value,
    (opened.getByRole("textbox", { name: "Folder" }) as HTMLInputElement).value,
  ];
  type(opened.getByRole("textbox", { name: ARM }), "clear out");
  first.view.unmount();
  start();
  opened = await form();

  expect(left).toEqual(["", "/data/old"]);
  expect((opened.getByRole("textbox", { name: ARM }) as HTMLInputElement).value).toBe("");
  expect((opened.getByRole("textbox", { name: "Folder" }) as HTMLInputElement).value).toBe("/data/old");
  expect(launcher().disabled).toBe(true);
});

test("after a launch that started a job the box is empty, and the drafts stay", async () => {
  const { bodies } = start(undefined, () =>
    answer({ job: job({ app: "formtool", words: ["clear", "out"] }), existing: false, notices: [] }, 201),
  );
  let opened = await form();
  type(opened.getByRole("textbox", { name: "Folder" }), "/data/old");
  type(opened.getByRole("textbox", { name: ARM }), "clear out");

  await act(async () => {
    fireEvent.click(launcher());
  });
  const away = window.location.hash;
  go("#/run/default/formtool/clear/out");
  opened = await form();

  expect(JSON.parse(bodies[0]!)).toMatchObject({ app: "formtool", words: ["clear", "out"], given: { folder: "/data/old" } });
  expect(away).not.toBe("#/run/default/formtool/clear/out");
  expect((opened.getByRole("textbox", { name: ARM }) as HTMLInputElement).value).toBe("");
  expect((opened.getByRole("textbox", { name: "Folder" }) as HTMLInputElement).value).toBe("/data/old");
});

test("a destructive command of no words is armed by its tool's name", async () => {
  start("#/run/default/wipe");
  const opened = await form("Form of wipe");

  type(opened.getByRole("textbox", { name: "Type wipe to arm this destructive command." }), "wipe");

  expect(launcher().disabled).toBe(false);
});

test("a command that is not destructive has no arm box and no rose sentence", async () => {
  start("#/run/default/imgtool/resize");
  const opened = await form("Form of imgtool resize");

  expect(opened.queryByText(/to arm this destructive command/)).toBeNull();
  expect(opened.queryByText("This command can delete or overwrite what it is given.")).toBeNull();
  expect(launcher().className).toContain("bg-accent");
});
