import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described, RESIZE, setting } from "../../test/described.ts";
import { answer, hide, PAGE, projects, row, serve, streams, tool, widths } from "../../test/server.ts";
import App from "../App.tsx";
import type { Description, ProjectList, Tooled } from "../types.ts";

const RESIZING = row(["resize"], { help: "Resize every image in a folder.", description: RESIZE });

function holiday(defaults: ProjectList["projects"][string]["defaults"] = {}): ProjectList {
  return projects({
    projects: {
      ...projects().projects,
      holiday: { format: 1, roots: [], locations: { here: { kind: "local", setup: [] } }, defaults, ai_destructive: false },
    },
  });
}

function start(hash: string, tools: Tooled[] = [tool({ commands: [RESIZING] })], kept = holiday()) {
  window.history.replaceState(null, "", hash);
  serve((url) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools });
    }
    if (url.pathname === "/api/projects") {
      return answer(kept);
    }
    return undefined;
  });
  return render(<App page={PAGE} />);
}

function go(hash: string) {
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });
}

async function opened(name = "Form of imgtool resize") {
  return within(await screen.findByRole("region", { name }));
}

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
}

// The setting boxes a form shows, without the job's name at its foot.
function boxes(form: Awaited<ReturnType<typeof opened>>): HTMLElement[] {
  const name = form.getByRole("textbox", { name: "Job name" });
  return form.getAllByRole("textbox").filter((box) => box !== name);
}

function setLine(): string | null {
  return screen.queryByText("Set:")?.parentElement?.textContent ?? null;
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
  vi.restoreAllMocks();
});

test("New job's commands are links to their forms, and the open one is marked", async () => {
  start("#/new");

  const before = within(await screen.findByRole("region", { name: "Commands" }));
  const link = before.getByRole("link", { name: /resize/ });
  expect(link.getAttribute("href")).toBe("#/run/default/imgtool/resize");
  expect(link.getAttribute("aria-current")).toBeNull();
  go("#/run/holiday/imgtool/resize");

  await opened();
  const list = within(screen.getByRole("region", { name: "Commands" }));
  expect(list.getByRole("link", { name: /resize/ }).getAttribute("aria-current")).toBe("page");
  expect(list.getByRole("link", { name: /resize/ }).getAttribute("href")).toBe(
    "#/run/holiday/imgtool/resize",
  );
  const places = within(screen.getByRole("navigation", { name: "Places" }));
  expect(places.getByRole("link", { name: "New job" }).getAttribute("aria-current")).toBe("page");
});

test("New job keeps the sentence under its title while a form is open", async () => {
  start("#/run/default/imgtool/resize");
  await opened();

  expect(screen.getByRole("heading", { level: 1, name: "New job" }).nextElementSibling!.textContent).toBe(
    "Pick a command. Its form is made from the tool's own settings; the tool decides what is valid.",
  );
});

const SORTER = tool({
  name: "sorter",
  distribution: "sorter",
  commands: [row(["order"], { help: "Sort the files by date.", description: described({}) })],
});

const WAITING = row(["wait"], { help: "Wait until the time is up.", marks: ["service"], description: described({}) });

// The commands New job lists, as tool and words.
function commands(): string[] {
  const list = within(screen.getByRole("region", { name: "Commands" }));
  return list.queryAllByRole("link").map((link) => decodeURIComponent(link.getAttribute("href")!).split("/").slice(3).join(" "));
}

test("Find a command, above the list, keeps the commands whose tool's name, words or help hold its text, or the tool's name and words together; Esc empties it", async () => {
  start("#/new", [tool({ commands: [RESIZING, WAITING] }), SORTER]);
  const list = await screen.findByRole("region", { name: "Commands" });
  const find = within(list).getByRole("searchbox", { name: "Find a command" }) as HTMLInputElement;
  const found: [string[], string[]][] = [];

  for (const text of ["SORTER", "wait", "image", "by date", "imgtool resize", "Sorter Order"]) {
    type(find, text);
    found.push([commands(), within(list).queryAllByRole("heading").map((each) => each.textContent!)]);
  }
  fireEvent.keyDown(find, { key: "Escape" });

  expect(find.type).toBe("search");
  expect(
    find.compareDocumentPosition(within(list).getAllByRole("heading")[0]!) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  expect(found).toEqual([
    [["sorter order"], ["sorter"]],
    [["imgtool wait"], ["imgtool"]],
    [["imgtool resize"], ["imgtool"]],
    [["sorter order"], ["sorter"]],
    [["imgtool resize"], ["imgtool"]],
    [["sorter order"], ["sorter"]],
  ]);
  expect(find.value).toBe("");
  expect(commands()).toEqual(["imgtool resize", "imgtool wait", "sorter order"]);
});

test("a text no command holds says so, trimmed, in the list, and the sentence describes the box", async () => {
  start("#/new", [tool({ commands: [RESIZING, WAITING] }), SORTER]);
  const list = within(await screen.findByRole("region", { name: "Commands" }));
  const find = list.getByRole("searchbox", { name: "Find a command" });

  type(find, " resizee  ");

  const sentence = list.getByText("No command matches resizee.");
  expect(commands()).toEqual([]);
  expect(list.queryAllByRole("heading")).toEqual([]);
  expect(sentence.className).toBe("m-0 text-ink-muted");
  expect(find.getAttribute("aria-describedby")).toBe(sentence.id);
  type(find, "order");
  expect(find.getAttribute("aria-describedby")).toBeNull();
});

test("Find a command keeps its text while a form is open and when another command is chosen", async () => {
  start("#/new", [tool({ commands: [RESIZING, WAITING] }), SORTER]);
  const find = (await screen.findByRole("searchbox", { name: "Find a command" })) as HTMLInputElement;
  type(find, "imgtool");

  go("#/run/default/imgtool/resize");
  await opened();
  const open = [find.value, commands()];
  go("#/run/default/imgtool/wait");
  await opened("Form of imgtool wait");

  expect(open).toEqual(["imgtool", ["imgtool resize", "imgtool wait"]]);
  expect(screen.getByRole("searchbox", { name: "Find a command" })).toBe(find);
  expect(find.value).toBe("imgtool");
  expect(commands()).toEqual(["imgtool resize", "imgtool wait"]);
});

test("a form that opens out of what the window shows, as under the list, is brought to the window's top; one that opens in view, or the same form for another project, moves nothing", async () => {
  widths(true);
  let top = 1_900;
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(() => ({ top }) as DOMRect);
  const scrolled = vi.fn();
  Element.prototype.scrollIntoView = scrolled;
  start("#/new", [tool({ commands: [RESIZING, WAITING] })]);
  await screen.findByRole("region", { name: "Commands" });
  const holder = (name: string) => screen.getByRole("region", { name }).parentElement;

  go("#/run/default/imgtool/resize");
  await opened();
  const first = [...scrolled.mock.calls];
  const moved = scrolled.mock.contexts[0];
  go("#/run/holiday/imgtool/resize");
  await opened();
  const another = scrolled.mock.calls.length;
  top = 120;
  go("#/run/holiday/imgtool/wait");
  await opened("Form of imgtool wait");
  const inView = scrolled.mock.calls.length;
  top = -400;
  go("#/run/holiday/imgtool/resize");
  await opened();

  expect(first).toEqual([[{ block: "start" }]]);
  expect(moved).toBe(holder("Form of imgtool resize"));
  expect([another, inView]).toEqual([1, 1]);
  expect(scrolled.mock.calls).toEqual([[{ block: "start" }], [{ block: "start" }]]);
});

test("a form whose address is opened before the tools are in is brought to the window's top once they are, where it stands out of view", async () => {
  let top = 1_900;
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(() => ({ top }) as DOMRect);
  const scrolled = vi.fn();
  Element.prototype.scrollIntoView = scrolled;
  start("#/run/holiday/imgtool/resize");
  const before = scrolled.mock.calls.length;

  await opened();
  top = 2_400;
  go("#/new");
  await screen.findByRole("region", { name: "Commands" });

  expect(before).toBe(0);
  expect(scrolled.mock.calls).toEqual([[{ block: "start" }]]);
});

test("a screen reader hears whose reset, Browse and Remove each is; the form's Job name and Project are named apart from settings called name and project", async () => {
  const report = described(
    {
      folder: { type: "string", format: "path", title: "Folder" },
      width: { type: "integer", default: 800, title: "Width" },
      sizes: { type: "array", items: { type: "integer" }, default: [], title: "Sizes" },
      project: { anyOf: [{ type: "string" }, { type: "null" }], default: null, title: "Project" },
      name: { anyOf: [{ type: "string" }, { type: "null" }], default: null, title: "Name", description: "The run's name." },
    },
    { folder: { required: true } },
  );
  start("#/run/holiday/imgtool/report", [tool({ commands: [row(["report"], { description: report })] })]);
  const form = await opened("Form of imgtool report");
  type(form.getByRole("textbox", { name: "Folder" }), "/data/in");
  type(form.getByRole("textbox", { name: "Width" }), "640");
  fireEvent.click(form.getByRole("button", { name: "Add a line" }));
  fireEvent.change(form.getByRole("combobox", { name: "Name" }), { target: { value: "text" } });
  type(form.getByRole("textbox", { name: "Name" }), "first");
  const words = (name: string) => form.getByRole("button", { name }).textContent;
  const run = form.getByRole("textbox", { name: "Name" });
  const heard = (run.getAttribute("aria-describedby") ?? "").split(" ").map((id) => document.getElementById(id)?.textContent);

  expect(["reset Folder", "reset Width", "reset Sizes", "reset Name"].map(words)).toEqual(["reset", "reset", "reset", "reset"]);
  expect([words("Browse Folder"), words("Remove Sizes, line 1")]).toEqual(["Browse", "Remove"]);
  expect(form.queryAllByRole("button", { name: /^(reset|Browse|Remove)$/ })).toEqual([]);
  expect(form.getAllByRole("combobox", { name: "Project" })).toHaveLength(1);
  expect(form.getByRole("combobox", { name: "Project of this job" }).previousElementSibling!.textContent).toBe("Project");
  expect(form.getAllByRole("textbox", { name: "Name" })).toEqual([run]);
  expect(form.getByRole("textbox", { name: "Job name" })).not.toBe(run);
  expect(form.getByText("Job name").tagName).toBe("LABEL");
  expect(heard).toEqual(["The run's name."]);
  expect(within(screen.getByRole("complementary")).getByRole("combobox", { name: "Project" })).toBeDefined();
});

test("New job's list shows a command's first paragraph, and its form's head all of it, its paragraphs apart and its lines kept", async () => {
  const help = [
    "Read a sensor until stopped.",
    "",
    "The readings are printed once per interval,",
    "each on a line of its own.",
    "",
    "Attributes:",
    "    sensor: Which sensor.",
  ].join("\n");
  const monitor = row(["monitor"], { help, description: described({}) });
  start("#/new", [tool({ commands: [RESIZING, monitor] })]);
  const list = within(await screen.findByRole("region", { name: "Commands" }));
  const listed = list.getByRole("link", { name: /monitor/ }).textContent;
  type(list.getByRole("searchbox", { name: "Find a command" }), "sensor:");
  const missed = list.queryByRole("link", { name: /monitor/ });
  go("#/run/default/imgtool/monitor");
  const form = await opened("Form of imgtool monitor");
  const head = form.getByRole("heading", { level: 2, name: "imgtool monitor" }).parentElement!.parentElement!;

  expect(listed).toBe("monitorRead a sensor until stopped.");
  expect(missed).toBeNull();
  expect([...head.querySelectorAll("p")].map((each) => [each.textContent, each.className.includes("whitespace-pre-line")])).toEqual([
    ["Read a sensor until stopped.", true],
    ["The readings are printed once per interval,\neach on a line of its own.", true],
    ["Attributes:\n    sensor: Which sensor.", true],
  ]);
});

test("Tools links no command to its form: a tool's count of the commands New job offers leads to New job", async () => {
  start("#/tools", [
    tool({
      commands: [RESIZING, row(["train"], { error: "a setting cannot be described" })],
    }),
  ]);

  const card = within(await screen.findByRole("region", { name: "Tools" }));
  expect(card.getAllByRole("link").map((link) => [link.textContent, link.getAttribute("href")])).toEqual([
    ["1 command", "#/new"],
  ]);
  expect(card.getByText("train").closest("a")).toBeNull();
});

test("the form's head names the command, its help and marks, and the project", async () => {
  const waiting = row(["wait"], { help: "Wait.", marks: ["service"], description: described({}) });
  start("#/run/holiday/imgtool/wait", [tool({ commands: [RESIZING, waiting] })]);

  const form = await opened("Form of imgtool wait");
  expect(form.getByRole("heading", { name: "imgtool wait" })).toBeDefined();
  expect(form.getByText("Wait.")).toBeDefined();
  expect(form.getByText("service")).toBeDefined();
  const project = form.getByRole("combobox", { name: "Project of this job" }) as HTMLSelectElement;
  expect(project.value).toBe("holiday");
  expect([...project.options].map((option) => option.value)).toEqual(["default", "holiday"]);
  expect(form.queryByText("its usual values are filled in")).toBeNull();
  expect(setLine()).toBeNull();
});

test("an unset setting shows its default, and Needed names the required one", async () => {
  start("#/run/default/imgtool/resize");
  const form = await opened();

  expect(form.getByText("Needed:").parentElement!.textContent).toBe("Needed: folder");
  const width = form.getByRole("textbox", { name: "Width" }) as HTMLInputElement;
  expect([width.value, width.placeholder, width.inputMode]).toEqual(["", "800", "decimal"]);
  expect(form.getByText("default 800")).toBeDefined();
  expect(form.getByText("default resized")).toBeDefined();
  expect(form.getByText("required")).toBeDefined();
  expect(form.getByText("Folder with the images.")).toBeDefined();
  type(form.getByRole("textbox", { name: "Folder" }), "/data/in");

  expect(form.queryByText("Needed:")).toBeNull();
  expect(setLine()).toBe("Set: folder /data/in (typed)");
});

test("typing sets a value, white, with reset; reset and an empty box unset it", async () => {
  start("#/run/default/imgtool/resize");
  const form = await opened();
  const width = form.getByRole("textbox", { name: "Width" });

  type(width, "800");
  expect(form.getByText(/^set ·/)).toBeDefined();
  expect(setLine()).toBe("Set: width 800 (typed)");
  fireEvent.click(form.getByRole("button", { name: /^reset / }));
  expect(setLine()).toBeNull();
  type(width, "640");
  type(width, "");
  expect(form.getByText("default 800")).toBeDefined();
});

test("a number box keeps its text, and text that is no number names its box and is not sent", async () => {
  start("#/run/default/imgtool/resize");
  const form = await opened();

  type(form.getByRole("textbox", { name: "Width" }), "0,5");

  expect(screen.getByText(/is not a number/).textContent).toBe("Width: 0,5 is not a number");
  expect(setLine()).toBeNull();
  fireEvent.click(screen.getByRole("link", { name: "Width" }));
  expect(document.activeElement).toBe(form.getByRole("textbox", { name: "Width" }));
});

test("a relative or ~ path has a grey line under it; an absolute one has none", async () => {
  start("#/run/default/imgtool/resize");
  const form = await opened();
  const folder = form.getByRole("textbox", { name: "Folder" });
  const line = "~ is not expanded; a relative path lies inside the job's folder";

  expect(form.queryByText(line)).toBeNull();
  type(folder, "~/photos");
  expect(form.getByText(line)).toBeDefined();
  type(folder, "photos");
  expect(form.getByText(line)).toBeDefined();
  type(folder, "/data/photos");
  expect(form.queryByText(line)).toBeNull();
});

test("Set: says whose usual value a value is, so that one of the project named default is not read as the tool's default", async () => {
  const served = projects({
    projects: { default: { format: 1, roots: [], locations: { here: { kind: "local", setup: [] } }, defaults: { "imgtool resize": { width: 1024 } }, ai_destructive: false } },
  });
  start("#/run/default/imgtool/resize", undefined, served);
  const form = await opened();

  expect(setLine()).toBe("Set: width 1024 (usual value of default)");
  expect(form.getByText(/^usual value of default ·/)).toBeDefined();
  expect(form.getByText("default resized")).toBeDefined();
});

test("a project's usual values fill the form, marked; changing Project keeps what was typed", async () => {
  start("#/run/holiday/imgtool/resize", undefined, holiday({ "imgtool resize": { width: 1024 } }));
  const form = await opened();

  expect(form.getByText("its usual values are filled in")).toBeDefined();
  expect((form.getByRole("textbox", { name: "Width" }) as HTMLInputElement).value).toBe("1024");
  expect(form.getByText(/^usual value of holiday ·/)).toBeDefined();
  type(form.getByRole("textbox", { name: "Folder" }), "/data/in");
  expect(setLine()).toBe("Set: folder /data/in (typed) · width 1024 (usual value of holiday)");
  fireEvent.change(form.getByRole("combobox", { name: "Project of this job" }), { target: { value: "default" } });
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));

  expect(window.location.hash).toBe("#/run/default/imgtool/resize");
  expect(setLine()).toBe("Set: folder /data/in (typed)");
  expect(screen.queryByText("its usual values are filled in")).toBeNull();
});

test("a reset usual value stays away, also after a reload", async () => {
  const kept = holiday({ "imgtool resize": { width: 1024 } });
  const { unmount } = start("#/run/holiday/imgtool/resize", undefined, kept);
  const form = await opened();

  fireEvent.click(form.getByRole("button", { name: /^reset / }));
  expect(setLine()).toBeNull();
  unmount();
  start("#/run/holiday/imgtool/resize", undefined, kept);

  await opened();
  expect(setLine()).toBeNull();
});

test("a reset usual value stays away for its project, whatever is reset in another", async () => {
  const usual = (width: number): ProjectList["projects"][string] => ({
    format: 1,
    roots: [],
    locations: { here: { kind: "local", setup: [] } },
    defaults: { "imgtool resize": { width } },
    ai_destructive: false,
  });
  start(
    "#/run/holiday/imgtool/resize",
    undefined,
    projects({ projects: { ...projects().projects, holiday: usual(1024), lab: usual(2048) } }),
  );
  const choose = (name: string) => {
    const form = within(screen.getByRole("region", { name: /^Form of / }));
    fireEvent.change(form.getByRole("combobox", { name: "Project of this job" }), { target: { value: name } });
    act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
  };
  const form = await opened();
  fireEvent.click(form.getByRole("button", { name: /^reset / }));

  choose("lab");
  const lab = setLine();
  fireEvent.click(form.getByRole("button", { name: /^reset / }));
  type(form.getByRole("textbox", { name: "Out" }), "x");
  type(form.getByRole("textbox", { name: "Out" }), "");
  choose("holiday");
  const holiday = setLine();
  choose("lab");

  expect([lab, holiday, setLine()]).toEqual(["Set: width 2048 (usual value of lab)", null, null]);
});

test("the tab keeps the form's drafts, so the form opened again comes back to them", async () => {
  const { unmount } = start("#/run/default/imgtool/resize");
  type((await opened()).getByRole("textbox", { name: "Width" }), "640");
  unmount();

  start("#/run/default/imgtool/resize");

  const form = await opened();
  expect((form.getByRole("textbox", { name: "Width" }) as HTMLInputElement).value).toBe("640");
  expect(setLine()).toBe("Set: width 640 (typed)");
});

test("a usual value the form cannot show in its box is a JSON box holding it, sent as stored", async () => {
  start("#/run/holiday/imgtool/resize", undefined, holiday({ "imgtool resize": { width: "1024" } }));
  const form = await opened();

  const width = form.getByRole("textbox", { name: "Width" }) as HTMLTextAreaElement;
  expect([width.tagName, width.value]).toEqual(["TEXTAREA", '"1024"']);
  expect(form.queryByText("not editable here yet")).toBeNull();
  expect(setLine()).toBe("Set: width \"1024\" (usual value of holiday)");
});

test("a usual value at a secret setting, or at one that holds a secret, is not filled, not listed and not shown", async () => {
  const upload = described(
    {
      folder: { type: "string", format: "path", title: "Folder" },
      token: { type: "string", writeOnly: true, title: "Token" },
      login: { $ref: "#/$defs/Login", title: "Login" },
    },
    {
      folder: { required: true },
      token: { secret: true },
      login: {
        secret: true,
        settings: { user: setting({ keys: ["user"] }), password: setting({ keys: ["password"], secret: true }) },
      },
    },
    {
      Login: {
        type: "object",
        title: "Login",
        properties: { user: { type: "string", title: "User" }, password: { type: "string", writeOnly: true, title: "Password" } },
      },
    },
  );
  start(
    "#/run/holiday/imgtool/upload",
    [tool({ commands: [row(["upload"], { description: upload })] })],
    holiday({ "imgtool upload": { folder: "/data/in", token: "a-secret", login: { user: "ana", password: "a-secret", port: 1 } } }),
  );
  const form = await opened("Form of imgtool upload");
  const login = within(form.getByRole("group", { name: "Login" }));

  expect(setLine()).toBe("Set: folder /data/in (usual value of holiday)");
  expect(form.getByText("Token").parentElement!.textContent).toBe("TokenSecret: cannot be given through the server.");
  expect((login.getByRole("textbox", { name: "User" }) as HTMLInputElement).value).toBe("");
  expect(form.queryAllByRole("textbox").filter((box) => box.tagName === "TEXTAREA")).toEqual([]);
  expect(document.body.textContent).not.toContain("a-secret");
});

test.each([
  ["#/run/default/imgtool/resizee", "imgtool resizee is not a command the server serves."],
  ["#/run/default/nothere/resize", "nothere resize is not a command the server serves."],
  ["#/run/default/imgtool/train", "cannot be used: a setting cannot be described"],
  ["#/run/default/brokentool/x", "not described: describe ended with status 1"],
])("an address that names no command it can open says why: %s", async (hash, sentence) => {
  start(hash, [
    tool({ commands: [RESIZING, row(["train"], { error: "a setting cannot be described" })] }),
    tool({ name: "brokentool", error: "describe ended with status 1", commands: [] }),
  ]);

  const [app, ...words] = hash.split("/").slice(3);
  const card = await opened(`Form of ${[app, ...words].join(" ")}`);
  expect(card.getByText(sentence)).toBeDefined();
  expect(screen.getByRole("region", { name: "Commands" })).toBeDefined();
});

test.each([
  ["/api/tools", ["Reading the projects from the server…"]],
  ["/api/projects", ["Reading the tools from the server…"]],
])(
  "a form opened by its address says in grey what it waits for, the tools and the projects, until both are in (%s first)",
  async (first, between) => {
    window.history.replaceState(null, "", "#/run/holiday/imgtool/resize");
    const held = new Map<string, () => void>();
    serve((url) => {
      if (url.pathname === "/api/jobs") {
        return answer({ jobs: [] });
      }
      const body = url.pathname === "/api/tools" ? { tools: [tool({ commands: [RESIZING] })] } : holiday();
      return new Promise<Response>((resolve) => {
        held.set(url.pathname, () => resolve(answer(body)));
      });
    });
    render(<App page={PAGE} />);
    const lines = () => screen.queryAllByText(/^Reading the /).map((each) => each.textContent);
    const second = first === "/api/tools" ? "/api/projects" : "/api/tools";

    const both = lines();
    await act(async () => held.get(first)?.());
    const one = lines();
    await act(async () => held.get(second)?.());

    expect(both).toEqual(["Reading the tools from the server…", "Reading the projects from the server…"]);
    expect(one).toEqual(between);
    expect(lines()).toEqual([]);
    expect(await opened()).toBeDefined();
  },
);

test("an address that names a project not served says so beside the Project select", async () => {
  start("#/run/holiday3/imgtool/resize");

  const card = await opened();
  expect(card.getByText("There is no project holiday3.")).toBeDefined();
  const project = card.getByRole("combobox", { name: "Project of this job" }) as HTMLSelectElement;
  expect(project.value).toBe("");
  fireEvent.change(project, { target: { value: "holiday" } });

  expect(window.location.hash).toBe("#/run/holiday/imgtool/resize");
});

const LARGE: Description = described(
  {
    ...Object.fromEntries(
      Array.from({ length: 14 }, (_, at) => [`rate_${at}`, { type: "number", default: 0.5, title: `Rate ${at}` }]),
    ),
    epochs: { type: "integer", default: 100, title: "Epochs", description: "How many passes." },
    shuffle: { type: "boolean", default: true, title: "Shuffle" },
    cache: { $ref: "#/$defs/Cache", default: "none" },
    size: { enum: ["small", "large"], title: "Size" },
    classes: { anyOf: [{ type: "array", items: { type: "integer" } }, { type: "null" }], default: null, title: "Classes" },
    token: { type: "string", writeOnly: true, title: "Token" },
    sizes: { type: "array", items: { type: "integer" }, default: [], title: "Sizes" },
    ...Object.fromEntries(Array.from({ length: 4 }, (_, at) => [`flag_${at}`, { type: "boolean", default: false }])),
  },
  {
    ...Object.fromEntries(Array.from({ length: 14 }, (_, at) => [`rate_${at}`, { group: "Hyperparameters" }])),
    epochs: { group: "Run", hint: { positional: false, short: null, flag: "--passes", envvar: null, group: "Run" } },
    shuffle: { group: "Run" },
    cache: { group: "Run" },
    size: { group: "Run", required: true },
    classes: { group: "Run" },
    token: { group: "Run", secret: true },
    sizes: { group: "Run" },
    ...Object.fromEntries(Array.from({ length: 4 }, (_, at) => [`flag_${at}`, { group: "Output" }])),
  },
  { Cache: { enum: ["none", "disk"], type: "string" } },
);

function large() {
  return start("#/run/default/formtool/train", [
    tool({ name: "formtool", version: "0.1", commands: [row(["train"], { description: LARGE })] }),
  ]);
}

test("a large command folds its large sections with their counts, and a fold opens and closes", async () => {
  large();
  const form = await opened("Form of formtool train");

  const folds = form.getAllByRole("button", { expanded: false }).concat(form.getAllByRole("button", { expanded: true }));
  expect(folds.map((fold) => [fold.textContent, fold.getAttribute("aria-expanded")])).toEqual([
    ["Hyperparameters14 settings, 0 set", "false"],
    ["Change here for this job", "false"],
    ["Run7 settings, 0 set", "true"],
    ["Output4 settings, 0 set", "true"],
  ]);
  expect(form.queryByRole("textbox", { name: "Rate 0" })).toBeNull();
  fireEvent.click(folds[0]!);
  type(form.getByRole("textbox", { name: "Rate 3" }), "0.25");
  expect(form.getByRole("button", { name: /^Hyperparameters/ }).textContent).toBe(
    "Hyperparameters14 settings, 1 set",
  );
  fireEvent.click(form.getByRole("button", { name: /^Run/ }));
  expect(form.queryByRole("textbox", { name: "Epochs" })).toBeNull();
});

test("a section opened by a set value stays open, the cursor in its box, under an edit or a reset", async () => {
  start(
    "#/run/holiday/formtool/train",
    [tool({ name: "formtool", commands: [row(["train"], { description: LARGE })] })],
    holiday({ "formtool train": { rate_3: 0.25 } }),
  );
  const form = await opened("Form of formtool train");
  const head = form.getByRole("button", { name: /^Hyperparameters/ });
  const box = form.getByRole("textbox", { name: "Rate 3" });
  const open = [head.getAttribute("aria-expanded")];
  box.focus();

  type(box, "");
  open.push(head.getAttribute("aria-expanded"));
  type(document.activeElement as HTMLElement, "0.3");
  const typed = [document.activeElement === box, setLine()];
  fireEvent.click(form.getByRole("button", { name: /^reset / }));
  open.push(head.getAttribute("aria-expanded"));

  expect(open).toEqual(["true", "true", "true"]);
  expect(typed).toEqual([true, "Set: rate_3 0.3 (typed)"]);
  expect(head.textContent).toBe("Hyperparameters14 settings, 0 set");
  expect(form.getByRole("textbox", { name: "Rate 3" })).toBe(box);
});

test("a secret has its sentence and no box, and no setting is not editable here", async () => {
  large();
  const form = await opened("Form of formtool train");

  expect(form.getByText("Token").parentElement!.textContent).toBe("TokenSecret: cannot be given through the server.");
  expect(form.queryByText("not editable here yet")).toBeNull();
  expect(form.queryByRole("textbox", { name: "Token" })).toBeNull();
  expect(form.getByText("Needed:").parentElement!.textContent).toBe("Needed: size");
});

test("a checkbox shows its default unset, and a select offers its values", async () => {
  large();
  const form = await opened("Form of formtool train");

  const shuffle = form.getByRole("checkbox", { name: "Shuffle" }) as HTMLInputElement;
  expect(shuffle.checked).toBe(true);
  fireEvent.click(shuffle);
  expect(setLine()).toBe("Set: shuffle false (typed)");
  const cache = form.getByRole("combobox", { name: "Cache" }) as HTMLSelectElement;
  expect([...cache.options].map((option) => option.text)).toEqual(["none", "disk"]);
  fireEvent.change(cache, { target: { value: "1" } });
  const size = form.getByRole("combobox", { name: "Size" }) as HTMLSelectElement;
  expect([...size.options].map((option) => option.text)).toEqual(["", "small", "large"]);
  fireEvent.change(size, { target: { value: "1" } });
  expect(setLine()).toBe("Set: shuffle false (typed) · cache disk (typed) · size large (typed)");
  expect([...size.options].map((option) => option.text)).toEqual(["small", "large"]);
  fireEvent.click(within(form.getByText("Size").parentElement!).getByRole("button", { name: /^reset / }));
  expect(setLine()).toBe("Set: shuffle false (typed) · cache disk (typed)");
  expect([...size.options].map((option) => option.text)).toEqual(["", "small", "large"]);
  expect(form.getByText("Needed:").parentElement!.textContent).toBe("Needed: size");
});

test("a setting made when it runs says so, and a text box of a format names it in grey", async () => {
  const made = described({
    seed: { type: "integer", title: "Seed" },
    day: { type: "string", format: "date", default: "2026-01-01", title: "Day" },
  });
  start("#/run/default/imgtool/make", [tool({ commands: [row(["make"], { description: made })] })]);
  const form = await opened("Form of imgtool make");

  expect(form.getByText("Seed").parentElement!.textContent).toBe("Seedset when it runs");
  const day = form.getByRole("textbox", { name: "Day" });
  expect(day.parentElement!.textContent).toBe("date");
  expect(day.parentElement!.lastElementChild!.className).toContain("text-ink-muted");
});

test("a root model's command names its value in Needed and in Set:", async () => {
  const counted: Description = {
    version: 1,
    root: true,
    schema: { type: "integer", title: "Count" },
    settings: { root: setting({ required: true }) },
  };
  start("#/run/default/imgtool/count", [tool({ commands: [row(["count"], { description: counted })] })]);
  const form = await opened("Form of imgtool count");
  const needed = form.getByText("Needed:").parentElement!.textContent;

  type(form.getByRole("textbox", { name: "Count" }), "7");

  expect(needed).toBe("Needed: root");
  expect(setLine()).toBe("Set: root 7 (typed)");
});

test("a root model's value not set turns Check and Launch off and is named in Needed, also with a default", async () => {
  const counted: Description = {
    version: 1,
    root: true,
    schema: { type: "integer", title: "Count", default: 3 },
    settings: { root: setting() },
  };
  start("#/run/default/imgtool/count", [tool({ commands: [row(["count"], { description: counted })] })]);
  const form = await opened("Form of imgtool count");
  const buttons = () => ["Check", "Launch at here"].map((name) => (form.getByRole("button", { name }) as HTMLButtonElement).disabled);
  const unset = [form.getByText("Needed:").parentElement!.textContent, buttons()];

  type(form.getByRole("textbox", { name: "Count" }), "7");

  expect(unset).toEqual(["Needed: root", [true, true]]);
  expect(form.queryByText("Needed:")).toBeNull();
  expect(buttons()).toEqual([false, false]);
});

test("a settings model that holds itself has its boxes, read through the reference at its schema's top", async () => {
  const held: Description = {
    version: 1,
    root: false,
    schema: {
      $ref: "#/$defs/Node",
      $defs: { Node: { type: "object", title: "Node", properties: { label: { type: "string", title: "Label" } } } },
    },
    settings: { label: setting({ keys: ["label"] }) },
  };
  start("#/run/default/imgtool/node", [tool({ commands: [row(["node"], { description: held })] })]);
  const form = await opened("Form of imgtool node");

  type(form.getByRole("textbox", { name: "Label" }), "a");

  expect(setLine()).toBe("Set: label a (typed)");
});

const EXPORTING = described(
  {
    format: { enum: ["png", "jpeg", "svg"], default: "png", title: "Format" },
    compress: { type: "boolean", default: true, title: "Compress" },
    level: { type: "integer", default: 6, title: "Level" },
    quality: { type: "integer", default: 90, title: "Quality" },
  },
  {
    compress: { applies_when: [{ format: ["png", "jpeg"] }] },
    level: { applies_when: [{ compress: [true] }] },
    quality: { applies_when: [{ format: ["jpeg"] }] },
  },
);

test("a setting that does not count is not drawn and not sent, and comes back with what was typed", async () => {
  start("#/run/default/imgtool/export", [tool({ commands: [row(["export"], { description: EXPORTING })] })]);
  const form = await opened("Form of imgtool export");
  const titles = () => form.queryAllByText(/^(Format|Compress|Level|Quality)$/).map((each) => each.textContent);
  const first = titles();
  fireEvent.change(form.getByRole("combobox", { name: "Format" }), { target: { value: "1" } });
  type(form.getByRole("textbox", { name: "Quality" }), "50");

  fireEvent.change(form.getByRole("combobox", { name: "Format" }), { target: { value: "0" } });
  const gone = [titles(), setLine()];
  fireEvent.change(form.getByRole("combobox", { name: "Format" }), { target: { value: "1" } });

  expect(first).toEqual(["Format", "Compress", "Level"]);
  expect(gone).toEqual([["Format", "Compress", "Level"], "Set: format png (typed)"]);
  expect(titles()).toEqual(["Format", "Compress", "Level", "Quality"]);
  expect((form.getByRole("textbox", { name: "Quality" }) as HTMLInputElement).value).toBe("50");
  expect(setLine()).toBe("Set: format jpeg (typed) · quality 50 (typed)");
});

test("a chained setting reads an inactive control as its default, matching the launch", async () => {
  start("#/run/default/imgtool/export", [tool({ commands: [row(["export"], { description: EXPORTING })] })]);
  const form = await opened("Form of imgtool export");
  const level = () => form.queryByRole("textbox", { name: "Level" });
  type(level()!, "9");

  fireEvent.change(form.getByRole("combobox", { name: "Format" }), { target: { value: "2" } });
  const svg = [form.queryByRole("checkbox", { name: "Compress" }), level() !== null, setLine()];
  fireEvent.change(form.getByRole("combobox", { name: "Format" }), { target: { value: "0" } });
  fireEvent.click(form.getByRole("checkbox", { name: "Compress" }));
  const off = [level(), setLine()];
  fireEvent.change(form.getByRole("combobox", { name: "Format" }), { target: { value: "2" } });

  expect(svg).toEqual([null, true, "Set: format svg (typed) · level 9 (typed)"]);
  expect(off).toEqual([null, "Set: format png (typed) · compress false (typed)"]);
  expect(level()).not.toBeNull();
  expect(setLine()).toBe("Set: format svg (typed) · level 9 (typed)");
});

test("over 20 settings, a search filters every section, and Esc clears it", async () => {
  large();
  const form = await opened("Form of formtool train");
  const find = form.getByRole("searchbox", { name: "Find a setting" });

  type(find, "passes");
  expect(boxes(form).map((box) => box.getAttribute("id") !== null)).toEqual([true]);
  expect(form.getByRole("textbox", { name: "Epochs" })).toBeDefined();
  expect(form.queryByRole("button", { name: /^Hyperparameters/ })).toBeNull();
  type(find, "rate 1");
  expect(boxes(form).map((box) => (box as HTMLInputElement).placeholder)).toEqual([
    "0.5",
    "0.5",
    "0.5",
    "0.5",
    "0.5",
  ]);
  fireEvent.keyDown(find, { key: "Escape" });

  expect((find as HTMLInputElement).value).toBe("");
  expect(form.queryByRole("textbox", { name: "Rate 0" })).toBeNull();
});

test("while a search is on, a section's head is no button; emptied, each section folds as before", async () => {
  large();
  const form = await opened("Form of formtool train");
  const find = form.getByRole("searchbox", { name: "Find a setting" });
  const heads = () =>
    [...document.querySelectorAll("[aria-expanded]")].map((head) => [
      head.textContent,
      head.getAttribute("aria-expanded"),
    ]);
  fireEvent.click(form.getByRole("button", { name: /^Run/ }));
  const before = heads();

  type(find, "e");
  const searching = [heads(), form.getByText("Hyperparameters").closest("button")];
  const shown = boxes(form).length;
  type(find, "");

  expect(before).toEqual([
    ["Hyperparameters14 settings, 0 set", "false"],
    ["Run7 settings, 0 set", "false"],
    ["Output4 settings, 0 set", "true"],
    ["Change here for this job", "false"],
  ]);
  expect(searching).toEqual([[["Change here for this job", "false"]], null]);
  expect(shown).toBe(15);
  expect(heads()).toEqual(before);
});

test("a small command offers no search and draws no section heads", async () => {
  start("#/run/default/imgtool/resize");
  const form = await opened();

  expect(form.queryByRole("searchbox")).toBeNull();
  expect(form.queryByRole("button", { expanded: true })).toBeNull();
});

test("Needed's link opens the folded section of its setting and goes to its box", async () => {
  const required: Description = {
    ...LARGE,
    settings: { ...LARGE.settings, rate_7: { ...LARGE.settings["rate_7"]!, required: true } },
  };
  start("#/run/default/formtool/train", [
    tool({ name: "formtool", commands: [row(["train"], { description: required })] }),
  ]);
  const form = await opened("Form of formtool train");

  expect(form.getByRole("button", { name: /^Hyperparameters/ }).getAttribute("aria-expanded")).toBe("true");
  fireEvent.click(form.getByRole("button", { name: /^Hyperparameters/ }));
  fireEvent.click(form.getByRole("link", { name: "rate_7" }));

  expect(document.activeElement).toBe(form.getByRole("textbox", { name: "Rate 7" }));
});

// The side bar's Project, once the projects are in.
async function side(): Promise<HTMLSelectElement> {
  const bar = within(screen.getByRole("complementary"));
  return (await bar.findByRole("combobox", { name: "Project" })) as HTMLSelectElement;
}

// Where the commands of New job's list link to.
function links(name: "Commands"): string[] {
  return within(screen.getByRole("region", { name }))
    .getAllByRole("link")
    .map((link) => link.getAttribute("href")!);
}

function moved() {
  act(() => window.dispatchEvent(new HashChangeEvent("hashchange")));
}

test("the side bar's Project lists the served projects, default in a fresh tab, and New job's commands open for the one chosen, also after another place", async () => {
  start("#/new", undefined, { ...holiday(), refused: { broken: "roots: Field required" } });
  const project = await side();
  const before = [project.value, [...project.options].map((option) => option.value), links("Commands")];

  fireEvent.change(project, { target: { value: "holiday" } });
  const chosen = [window.location.hash, links("Commands")];
  go("#/tools");
  go("#/new");

  expect(before).toEqual(["default", ["default", "holiday"], ["#/run/default/imgtool/resize"]]);
  expect(chosen).toEqual(["#/new", ["#/run/holiday/imgtool/resize"]]);
  expect((await side()).value).toBe("holiday");
  expect(links("Commands")).toEqual(["#/run/holiday/imgtool/resize"]);
});

test("a form opened by its address makes its project the tab's: the side bar shows it, and New job's commands open for it", async () => {
  start("#/run/holiday/imgtool/resize");
  await opened();
  const shown = (await side()).value;

  go("#/tools");
  go("#/new");

  expect(shown).toBe("holiday");
  expect((await side()).value).toBe("holiday");
  expect(links("Commands")).toEqual(["#/run/holiday/imgtool/resize"]);
});

test("with a form open, the side bar's Project changes the form's address as the form's own does, and each shows the other's choice", async () => {
  start("#/run/default/imgtool/resize", undefined, holiday({ "imgtool resize": { width: 1024 } }));
  const form = await opened();
  const own = form.getByRole("combobox", { name: "Project of this job" }) as HTMLSelectElement;

  fireEvent.change(await side(), { target: { value: "holiday" } });
  moved();
  const chosen = [window.location.hash, own.value, setLine(), links("Commands")];
  fireEvent.change(own, { target: { value: "default" } });
  moved();

  expect(chosen).toEqual([
    "#/run/holiday/imgtool/resize",
    "holiday",
    "Set: width 1024 (usual value of holiday)",
    ["#/run/holiday/imgtool/resize"],
  ]);
  expect((await side()).value).toBe("default");
  expect(links("Commands")).toEqual(["#/run/default/imgtool/resize"]);
});

test("the tab keeps its project, so a reload comes back to it; one the server no longer serves reads default", async () => {
  const first = start("#/tools");
  fireEvent.change(await side(), { target: { value: "holiday" } });
  first.unmount();

  const second = start("#/new");
  const kept = [(await side()).value, links("Commands")];
  second.unmount();
  start("#/new", undefined, projects());

  expect(kept).toEqual(["holiday", ["#/run/holiday/imgtool/resize"]]);
  expect((await side()).value).toBe("default");
  expect(links("Commands")).toEqual(["#/run/default/imgtool/resize"]);
});

test("while the projects are on their way, the side bar draws no Project", async () => {
  window.history.replaceState(null, "", "#/tools");
  let release: () => void = () => {};
  serve((url) => {
    if (url.pathname === "/api/projects") {
      return new Promise<Response>((resolve) => {
        release = () => resolve(answer(holiday()));
      });
    }
    if (url.pathname === "/api/ai") {
      return answer({ programs: [] });
    }
    return url.pathname === "/api/tools" ? answer({ tools: [tool({ commands: [RESIZING] })] }) : answer({ jobs: [] });
  });
  render(<App page={PAGE} />);
  await screen.findByRole("region", { name: "Tools" });
  const before = within(screen.getByRole("complementary")).queryByRole("combobox");

  await act(async () => release());

  expect(before).toBeNull();
  expect((await side()).value).toBe("default");
});

test("a form for a project not served leaves the side bar's Project empty, and choosing one there opens the form for it", async () => {
  start("#/run/holiday3/imgtool/resize");
  await opened();
  const project = await side();
  const empty = [project.value, project.options[0]!.disabled];

  fireEvent.change(project, { target: { value: "holiday" } });

  expect(empty).toEqual(["", true]);
  expect(window.location.hash).toBe("#/run/holiday/imgtool/resize");
});

test("a command whose label matches an Object.prototype property ignores inherited defaults properties", async () => {
  const protoTool = tool({
    name: "constructor",
    commands: [row([], { help: "Build something.", description: described({ name: { type: "string" }, width: { type: "integer" } }) })],
  });
  start("#/run/holiday/constructor", [protoTool], holiday());
  const openedForm = await opened("Form of constructor");

  expect((openedForm.getByRole("textbox", { name: "Name" }) as HTMLInputElement).value).toBe("");
  expect(setLine()).toBeNull();
});
