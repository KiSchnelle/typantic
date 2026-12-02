import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described } from "../../test/described.ts";
import { answer, FakeObserver, hide, measured, PAGE, projects, row, serve, streams, tool, widths } from "../../test/server.ts";
import App from "../App.tsx";
import { LOST } from "./launch.ts";
import type { Description, Tooled } from "../types.ts";

// Under 640 px a form's foot puts what cannot be sent, the arm box and the
// buttons in a bar fixed to the bottom of the window: the element the page
// measures, so that it keeps clear of it.

const CLEAR: Description = described(
  {
    folder: { type: "string", format: "path", title: "Folder", description: "The folder whose files go." },
    days: { type: "integer", default: 30, title: "Days" },
  },
  { folder: { required: true } },
);

const TOOLS: Tooled[] = [
  tool({
    name: "formtool",
    version: "0.1",
    commands: [row(["clear", "out"], { help: "Delete the files in a folder.", marks: ["destructive"], description: CLEAR })],
  }),
];

const ARM = "Type clear out to arm this destructive command.";

// What the faked server answers a launch, and the tools it serves, read at
// each request so that a launch can change them.
type Server = { launch: () => Response; tools: Tooled[] };

function start(server: Server = { launch: () => answer({ error: "Not Found" }, 404), tools: TOOLS }) {
  window.history.replaceState(null, "", "#/run/default/formtool/clear/out");
  serve((url, init) => {
    if (url.pathname === "/api/jobs" && init?.method === "POST") {
      return server.launch();
    }
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: server.tools });
    }
    if (url.pathname === "/api/projects") {
      return answer(projects());
    }
    return undefined;
  });
  render(<App page={PAGE} />);
}

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
}

// Whether `first` stands before `then` in the page.
function before(first: Node, then: Node): boolean {
  return (first.compareDocumentPosition(then) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
}

beforeEach(() => {
  streams();
  hide(false);
  window.sessionStorage.clear();
  measured();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  document.documentElement.style.removeProperty("--bar");
});

test("under 640 px what cannot be sent, the arm box and the buttons stand in the bar, after where the job runs and its name", async () => {
  widths(true);
  start();
  const form = within(await screen.findByRole("region", { name: "Form of formtool clear out" }));
  type(form.getByLabelText(/^Folder/), "/data/in");
  type(form.getByLabelText("Days"), "1,5");

  const bar = within(FakeObserver.watched() as HTMLElement);
  const parts = [
    bar.getByRole("link", { name: "Days" }),
    bar.getByLabelText(ARM),
    bar.getByRole("button", { name: "Check" }),
    bar.getByRole("button", { name: "Launch at here" }),
    bar.getByRole("button", { name: "Keep as default's usual values" }),
  ];
  expect(parts[0]!.parentElement!.textContent).toBe("Days: 1,5 is not a number");
  expect(parts.every((part, at) => at === 0 || before(parts[at - 1]!, part))).toBe(true);
  expect(before(form.getByLabelText("Runs at"), FakeObserver.watched())).toBe(true);
  expect(before(form.getByLabelText("Job name"), FakeObserver.watched())).toBe(true);
  expect(within(FakeObserver.watched() as HTMLElement).queryByText(/^Set:/)).toBeNull();
});

test("at 640 px and wider the foot is one: what cannot be sent stands above where the job runs, and no bar is measured", async () => {
  widths(false);
  start();
  const form = within(await screen.findByRole("region", { name: "Form of formtool clear out" }));
  type(form.getByLabelText("Days"), "1,5");

  expect(before(form.getByRole("link", { name: "Days" }), form.getByLabelText("Runs at"))).toBe(true);
  expect(before(form.getByLabelText("Job name"), form.getByLabelText(ARM))).toBe(true);
  expect(FakeObserver.made).toEqual([]);
});

test("a window that turns wider takes the bar away and the room kept for it, and one that turns narrow brings it back", async () => {
  const window = widths(true);
  start();
  const form = within(await screen.findByRole("region", { name: "Form of formtool clear out" }));
  type(form.getByLabelText("Days"), "1,5");
  const first = FakeObserver.made[0]!;
  const bar = FakeObserver.watched();
  Object.defineProperty(bar, "offsetHeight", { value: 132 });
  first.resize();
  expect(document.documentElement.style.getPropertyValue("--bar")).toBe("132px");

  act(() => window.cross(false));
  expect(first.disconnected).toBe(true);
  expect(document.documentElement.style.getPropertyValue("--bar")).toBe("");
  expect(before(form.getByRole("link", { name: "Days" }), form.getByLabelText("Runs at"))).toBe(true);

  act(() => window.cross(true));
  expect(FakeObserver.watched()).toBe(bar);
  expect(within(bar as HTMLElement).getByRole("button", { name: "Check" })).toBeDefined();
  expect(before(form.getByLabelText("Runs at"), form.getByRole("link", { name: "Days" }))).toBe(true);
});

test.each([
  ["the arm box", () => screen.getByLabelText(ARM)],
  ["Check", () => screen.getByRole("button", { name: "Check" })],
])("%s keeps the focus, and what it holds, as the window crosses 640 px either way", async (_, found) => {
  const window = widths(true);
  start();
  const form = within(await screen.findByRole("region", { name: "Form of formtool clear out" }));
  type(form.getByLabelText(/^Folder/), "/data/in");
  type(form.getByLabelText(ARM), "clear ou");
  const focused = found();
  focused.focus();

  act(() => window.cross(false));
  expect(document.activeElement).toBe(focused);
  act(() => window.cross(true));
  expect(document.activeElement).toBe(focused);
  expect((form.getByLabelText(ARM) as HTMLInputElement).value).toBe("clear ou");
});

// The form filled and armed, then launched under 640 px.
async function launched(server: Server) {
  widths(true);
  start(server);
  const form = within(await screen.findByRole("region", { name: "Form of formtool clear out" }));
  type(form.getByLabelText(/^Folder/), "/data/in");
  type(form.getByLabelText(ARM), "clear out");
  await act(async () => {
    fireEvent.click(form.getByRole("button", { name: "Launch at here" }));
  });
  return form;
}

test("under 640 px the server's refusal of a launch, with Prepare the form for the tool as installed, stands in the bar", async () => {
  const sentence = "formtool is 0.2 now; the form was prepared for 0.1";
  const server: Server = {
    launch: () => {
      server.tools = [tool({ ...TOOLS[0]!, version: "0.2" })];
      return answer({ error: sentence }, 409);
    },
    tools: TOOLS,
  };
  const form = await launched(server);

  const prepare = await form.findByRole("button", { name: "Prepare the form for 0.2" });
  const bar = FakeObserver.watched();
  expect(bar.contains(form.getByRole("alert"))).toBe(true);
  expect(form.getByRole("alert").textContent).toBe(sentence);
  expect(bar.contains(prepare)).toBe(true);
});

test("under 640 px the line of a launch that got no answer stands in the bar", async () => {
  const form = await launched({ launch: () => answer({ error: "the server is stopping" }, 503), tools: TOOLS });

  expect(FakeObserver.watched().contains(form.getByText(LOST))).toBe(true);
});
