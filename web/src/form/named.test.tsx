import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described, setting } from "../../test/described.ts";
import { answer, hide, PAGE, projects, row, serve, streams, tool } from "../../test/server.ts";
import App from "../App.tsx";
import type { Description, Problem, ProjectList, Row } from "../types.ts";

const VARIABLE = { positional: false, short: null, flag: null, envvar: "FORMTOOL_TOKEN", group: null };

// A command of secrets, any JSON and settings that cannot be set, as
// formtool's send and order have them.
const SEND = described(
  {
    file: { type: "string", format: "path", title: "File" },
    token: { type: "string", writeOnly: true, title: "Token", description: "The token it is sent with." },
    key: { anyOf: [{ type: "string", writeOnly: true }, { type: "null" }], writeOnly: true, title: "Key" },
    headers: { default: {}, title: "Headers", description: "Headers, as any JSON." },
    fill: { anyOf: [{ $ref: "#/$defs/Solid" }, { $ref: "#/$defs/Striped" }], default: { colour: "black" }, title: "Fill" },
    first: { type: "string", default: "", title: "First" },
    rule: { "x-not-settable": "core_schema.CallableSchema", title: "Rule" },
  },
  {
    file: { required: true },
    token: { required: true, secret: true, hint: VARIABLE },
    key: { secret: true },
    first: { keys: [["words", 0]], settable: false, why: "it is read only through an alias path" },
    rule: { settable: false, why: "pydantic cannot describe its type: core_schema.CallableSchema" },
  },
  {
    Solid: { type: "object", title: "Solid", properties: { colour: { type: "string", default: "black" } } },
    Striped: {
      type: "object",
      title: "Striped",
      properties: { colour: { type: "string", default: "black" }, width: { type: "integer", default: 2 } },
    },
  },
);

const LOGIN = described(
  { login: { $ref: "#/$defs/Login" } },
  {
    login: {
      settings: {
        user: setting({ keys: ["user"] }),
        password: setting({ keys: ["password"], secret: true, hint: { ...VARIABLE, envvar: "FORMTOOL_PASSWORD" } }),
      },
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

function start(command: Row, hash: string, listed: ProjectList = projects(), problems: Problem[] = []) {
  window.history.replaceState(null, "", hash);
  const bodies: string[] = [];
  serve((url, init) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: [tool({ name: "formtool", commands: [command] })] });
    }
    if (url.pathname === "/api/projects") {
      return answer(listed);
    }
    if (url.pathname === "/api/check") {
      bodies.push(String(init?.body));
      return answer(problems.length === 0 ? { ok: true, notices: [] } : { ok: false, problems });
    }
    return undefined;
  });
  render(<App page={PAGE} />);
  return bodies;
}

async function opened(command: string) {
  return within(await screen.findByRole("region", { name: `Form of formtool ${command}` }));
}

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
}

function setLine(): string | null {
  return screen.queryByText("Set:")?.parentElement?.textContent ?? null;
}

// A setting's part of the form: its title, words, box and what is said of it.
function setting_(form: ReturnType<typeof within>, title: string): HTMLElement {
  return form.getByText(title, { selector: "span, label" }).closest(".flex-col") as HTMLElement;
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

test("a setting of any JSON is a text area in the mono type, its default grey, and sends what it holds as typed once it is JSON", async () => {
  const bodies = start(row(["send"], { description: SEND }), "#/run/default/formtool/send");
  const form = await opened("send");
  const headers = form.getByRole("textbox", { name: "Headers" }) as HTMLTextAreaElement;
  const unset = [headers.tagName, headers.placeholder, headers.className.includes("font-mono")];

  type(headers, '{"a": 1.0,');
  const refused = [
    screen.getByRole("link", { name: "Headers" }).parentElement!.textContent,
    (screen.getByRole("button", { name: "Check" }) as HTMLButtonElement).disabled,
  ];
  type(headers, '{"a": 1.0}');
  type(form.getByRole("textbox", { name: "File" }), "/data/f");
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
  });

  expect(unset).toEqual(["TEXTAREA", "{}", true]);
  expect(refused).toEqual(['Headers: {"a": 1.0, is not JSON', true]);
  expect(setLine()).toBe('Set: file /data/f (typed) · headers {"a": 1.0} (typed)');
  expect(bodies).toEqual(['{"app":"formtool","words":["send"],"given":{"file":"/data/f","headers":{"a": 1.0}}}']);
});

test("text of several lines that is no JSON is named by its first 40 characters on one line", async () => {
  start(row(["send"], { description: SEND }), "#/run/default/formtool/send");
  const form = await opened("send");

  type(form.getByRole("textbox", { name: "Headers" }), '{"a": [1, 2, 3],\n  "b": {"c": "a long text that goes on"}');

  expect(screen.getByRole("link", { name: "Headers" }).parentElement!.textContent).toBe(
    'Headers: {"a": [1, 2, 3], "b": {"c": "a long te… is not JSON',
  );
});

test("a choice of two models that no tag tells apart is a JSON box", async () => {
  start(row(["send"], { description: SEND }), "#/run/default/formtool/send");
  const form = await opened("send");
  const fill = form.getByRole("textbox", { name: "Fill" }) as HTMLTextAreaElement;

  type(fill, '{"colour": "red", "width": 3}');

  expect(fill.tagName).toBe("TEXTAREA");
  expect(setLine()).toBe('Set: fill {"colour": "red", "width": 3} (typed)');
});

test("a secret says where the job reads it, with no box, no * and no required, and is not in Needed", async () => {
  start(row(["send"], { description: SEND }), "#/run/default/formtool/send");
  const form = await opened("send");

  expect(setting_(form, "Token").textContent).toBe(
    "TokenSecret: read from FORMTOOL_TOKEN where the job runs.The token it is sent with.",
  );
  expect(setting_(form, "Key").textContent).toBe("KeySecret: cannot be given through the server.");
  expect(form.queryByRole("textbox", { name: "Token" })).toBeNull();
  expect(form.getByText("Needed:").parentElement!.textContent).toBe("Needed: file");
});

test("a setting that cannot be set shows its title and its reason in grey", async () => {
  start(row(["send"], { description: SEND }), "#/run/default/formtool/send");
  const form = await opened("send");

  expect(setting_(form, "First").textContent).toBe("Firstit is read only through an alias path");
  expect(setting_(form, "Rule").textContent).toBe("Rulepydantic cannot describe its type: core_schema.CallableSchema");
  expect(form.getByText("First").className).toContain("text-ink-muted");
  expect(form.queryByText("not editable here yet")).toBeNull();
});

test("the tool's problem at a secret stands under it", async () => {
  start(row(["send"], { description: SEND }), "#/run/default/formtool/send", projects(), [
    { path: ["key"], kind: "string_type", message: "Input should be a valid string" },
  ]);
  const form = await opened("send");
  type(form.getByRole("textbox", { name: "File" }), "/f");

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
  });

  expect(setting_(form, "Key").textContent).toBe("KeySecret: cannot be given through the server.Input should be a valid string");
  expect(within(screen.getByRole("alert")).getByRole("link", { name: "key" }).getAttribute("href")).toBe(
    `#${setting_(form, "Key").id}`,
  );
});

test("a file-only command says so under the form's head, and its secret cannot be given through the server", async () => {
  start(row(["send"], { description: SEND, marks: ["file_only"] }), "#/run/default/formtool/send");
  const form = await opened("send");

  expect(form.getByText(/^Settings from a file/).textContent).toBe(
    "Settings from a file: on the command line it reads --config only; here the form is that file.",
  );
  expect(setting_(form, "Token").textContent).toContain("Secret: cannot be given through the server.");
});

test("a secret inside a framed box says its sentence at that setting only", async () => {
  start(row(["login"], { description: LOGIN }), "#/run/default/formtool/login");
  const form = await opened("login");
  const login = within(form.getByRole("group", { name: "Login" }));

  expect(login.getByText("Secret: read from FORMTOOL_PASSWORD where the job runs.")).toBeDefined();
  expect(form.getAllByText(/^Secret:/)).toHaveLength(1);
  type(login.getByRole("textbox", { name: "User" }), "ana");
  expect(setLine()).toBe('Set: login {"user":"ana"} (typed)');
});

function holiday(defaults: { [key: string]: unknown }): ProjectList {
  return projects({
    projects: {
      ...projects().projects,
      holiday: { format: 1, roots: [], locations: { here: { kind: "local", setup: [] } }, defaults: { "formtool count": defaults as never }, ai_destructive: false },
    },
  });
}

const COUNT: Description = described({
  count: { type: "integer", title: "Count" },
  sizes: { type: "array", items: { type: "integer" }, title: "Sizes" },
  token: { type: "string", writeOnly: true, title: "Token" },
});
COUNT.settings["token"] = setting({ keys: ["token"], secret: true });

test("a usual value no box shows is a JSON box holding it, sent as stored; a part of one in a JSON box at its place; one at a secret stays unfilled", async () => {
  start(row(["count"], { description: COUNT }), "#/run/holiday/formtool/count", holiday({ count: "8", sizes: [1, "x"], token: "w0rd" }));
  const form = await opened("count");
  const count = form.getByRole("textbox", { name: "Count" });
  const sizes = within(form.getByRole("group", { name: "Sizes" }));

  expect([count.tagName, (count as HTMLTextAreaElement).value]).toEqual(["TEXTAREA", '"8"']);
  expect(setting_(form, "Count").textContent).toContain("usual value of holiday · reset");
  expect(sizes.getAllByRole("textbox").map((box) => [box.tagName, (box as HTMLInputElement).value])).toEqual([
    ["INPUT", "1"],
    ["TEXTAREA", '"x"'],
  ]);
  expect(setLine()).toBe('Set: count "8" (usual value of holiday) · sizes [1,"x"] (usual value of holiday)');
  fireEvent.click(within(setting_(form, "Count")).getByRole("button", { name: /^reset / }));
  expect((form.getByRole("textbox", { name: "Count" }) as HTMLInputElement).tagName).toBe("INPUT");
});
