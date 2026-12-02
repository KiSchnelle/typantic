import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described, setting } from "../../test/described.ts";
import { answer, hide, PAGE, projects, row, serve, streams, tool } from "../../test/server.ts";
import App from "../App.tsx";
import type { Description, Problem } from "../types.ts";

const SHAPES = {
  Circle: {
    type: "object",
    title: "Circle",
    properties: { kind: { const: "circle", default: "circle", title: "Kind" }, radius: { type: "number", default: 1.0, title: "Radius" } },
  },
  Square: {
    type: "object",
    title: "Square",
    properties: { kind: { const: "square", default: "square", title: "Kind" }, side: { type: "number", default: 1.0, title: "Side" } },
  },
};

const SHAPE = {
  oneOf: [{ $ref: "#/$defs/Circle" }, { $ref: "#/$defs/Square" }],
  discriminator: { propertyName: "kind", mapping: { circle: "#/$defs/Circle", square: "#/$defs/Square" } },
  default: { kind: "circle", radius: 1.0 },
  title: "Shape",
};

// A command of choices, as formtool's draw has them.
const DRAW = described(
  {
    shape: SHAPE,
    limit: { anyOf: [{ type: "integer" }, { type: "string" }, { type: "null" }], default: null, title: "Limit" },
  },
  {},
  SHAPES,
);

const SERVER = { host: setting({ keys: ["host"] }), port: setting({ keys: ["port"] }) };

const SERVED = {
  type: "object",
  title: "Server",
  properties: { host: { type: "string", default: "127.0.0.1", title: "Host" }, port: { type: "integer", default: 8000, title: "Port" } },
};

const RETRY = {
  type: "object",
  title: "Retry",
  properties: { times: { type: "integer", default: 1, title: "Times" }, wait: { type: "number", default: 1.0, title: "Wait" } },
};

// A model taken as one value that may be nothing.
const RECONNECT = described(
  { reconnect: { anyOf: [{ $ref: "#/$defs/Retry" }, { type: "null" }], default: { times: 5, wait: 1.0 }, title: "Reconnect" } },
  { reconnect: { whole: "its default holds values its author set" } },
  { Retry: RETRY },
);

// A command of nested models, as formtool's connect has them.
const CONNECT = described(
  {
    server: { $ref: "#/$defs/Server", default: { host: "127.0.0.1", port: 8000 } },
    retry: { $ref: "#/$defs/Retry", default: { times: 3, wait: 1.0 } },
    proxy: { anyOf: [{ $ref: "#/$defs/Proxy" }, { type: "null" }], default: null },
    login: { $ref: "#/$defs/Login", writeOnly: true },
  },
  {
    server: { settings: SERVER },
    retry: { whole: "its default holds values its author set" },
    proxy: { settings: { host: setting({ keys: ["host"], required: true }), port: setting({ keys: ["port"] }) } },
    login: {
      required: true,
      secret: true,
      settings: { user: setting({ keys: ["user"], required: true }), password: setting({ keys: ["password"], secret: true }) },
    },
  },
  {
    Server: SERVED,
    Retry: RETRY,
    Proxy: {
      type: "object",
      title: "Proxy",
      properties: { host: { type: "string", title: "Host" }, port: { type: "integer", default: 3128, title: "Port" } },
      required: ["host"],
    },
    Login: {
      type: "object",
      title: "Login",
      properties: { user: { type: "string", title: "User" }, password: { type: "string", writeOnly: true, title: "Password" } },
      required: ["user"],
    },
  },
);

// Settings whose defaults fill boxes: a nested model gone into that may be
// nothing, a choice with a tag, and a list of models.
const DEFAULTED = described(
  {
    mirror: { anyOf: [{ $ref: "#/$defs/Server" }, { type: "null" }], default: { host: "127.0.0.1", port: 8000 }, title: "Mirror" },
    shape: SHAPE,
    boxes: { type: "array", items: { $ref: "#/$defs/Box" }, default: [{ width: 2, height: 1 }], title: "Boxes" },
  },
  { mirror: { settings: SERVER } },
  {
    Server: SERVED,
    ...SHAPES,
    Box: {
      type: "object",
      title: "Box",
      properties: { width: { type: "integer", title: "Width" }, height: { type: "integer", default: 1, title: "Height" } },
      required: ["width"],
    },
  },
);

// A large command: twenty settings beside a nested model gone into.
const MANY: Description = described(
  {
    ...Object.fromEntries(Array.from({ length: 20 }, (_, at) => [`rate_${at}`, { type: "number", default: 0.5, title: `Rate ${at}` }])),
    server: { $ref: "#/$defs/Server" },
  },
  { server: { settings: SERVER } },
  { Server: SERVED },
);

function start(command: string, description: Description, problems: Problem[] = []) {
  window.history.replaceState(null, "", `#/run/default/formtool/${command}`);
  const bodies: string[] = [];
  serve((url, init) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: [tool({ name: "formtool", commands: [row([command], { description })] })] });
    }
    if (url.pathname === "/api/projects") {
      return answer(projects());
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

async function check() {
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
  });
}

async function opened(command: string) {
  return within(await screen.findByRole("region", { name: `Form of formtool ${command}` }));
}

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
}

function choose(box: HTMLElement, value: string) {
  fireEvent.change(box, { target: { value } });
}

function setLine(): string | null {
  return screen.queryByText("Set:")?.parentElement?.textContent ?? null;
}

// A setting's head: its title and the grey words at its right.
function head(form: ReturnType<typeof within>, title: string): string {
  return form.getAllByText(title)[0]!.parentElement!.textContent!;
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

test("a choice offers its kinds; each kind keeps what was typed, and only the chosen one is sent", async () => {
  start("draw", DRAW);
  const form = await opened("draw");
  const limit = form.getByRole("combobox", { name: "Limit" }) as HTMLSelectElement;
  const unset = [head(form, "Limit"), limit.value, [...limit.options].map((option) => option.textContent)];

  choose(limit, "a number");
  type(form.getByRole("textbox", { name: "Limit" }), "5");
  const number = setLine();
  choose(limit, "text");
  const empty = [setLine(), limit.value, (form.getByRole("textbox", { name: "Limit" }) as HTMLInputElement).value];
  type(form.getByRole("textbox", { name: "Limit" }), "all");
  const text = setLine();
  choose(limit, "a number");
  const back = (form.getByRole("textbox", { name: "Limit" }) as HTMLInputElement).value;
  choose(limit, "nothing");

  expect(unset).toEqual(["Limitdefault nothing", "nothing", ["nothing", "a number", "text"]]);
  expect([number, empty, text, back]).toEqual(["Set: limit 5 (typed)", [null, "text", ""], 'Set: limit "all" (typed)', "5"]);
  expect(form.queryByRole("textbox", { name: "Limit" })).toBeNull();
  expect(setLine()).toBe("Set: limit null (typed)");
});

test("a chosen kind whose box is emptied sets nothing, as an emptied box does, and its box stays where it is typed in", async () => {
  const bodies = start("draw", DRAW);
  const form = await opened("draw");
  const limit = form.getByRole("combobox", { name: "Limit" }) as HTMLSelectElement;
  choose(limit, "text");
  const box = form.getByRole("textbox", { name: "Limit" });
  box.focus();

  type(box, "all");
  const set = [setLine(), head(form, "Limit")];
  type(box, "");
  const emptied = [setLine(), head(form, "Limit"), limit.value, box.isConnected, document.activeElement === box];
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
  });
  type(box, "a");

  expect(set).toEqual(['Set: limit "all" (typed)', "Limitset · reset"]);
  expect(emptied).toEqual([null, "Limitdefault nothing", "text", true, true]);
  expect(JSON.parse(bodies[0]!).given).toEqual({});
  expect(setLine()).toBe('Set: limit "a" (typed)');
});

test("a required choice starts with nothing chosen, and nothing picked is sent as null", async () => {
  const layered = described(
    { layer: { anyOf: [{ type: "integer" }, { type: "null" }], title: "Layer" } },
    { layer: { required: true } },
  );
  start("layer", layered);
  const form = await opened("layer");
  const layer = form.getByRole("combobox", { name: "Layer" }) as HTMLSelectElement;
  const options = () => [...layer.options].map((option) => option.textContent);
  const unset = [layer.value, options(), head(form, "Layer"), form.getByText("Needed:").parentElement!.textContent];

  choose(layer, "nothing");

  expect(unset).toEqual(["", ["", "nothing", "a number"], "Layer *required", "Needed: layer"]);
  expect([layer.value, options(), setLine()]).toEqual(["nothing", ["nothing", "a number"], "Set: layer null (typed)"]);
  expect(form.queryByText("Needed:")).toBeNull();
});

test("a choice whose value a factory makes starts with nothing chosen beside set when it runs, and nothing picked is sent as null", async () => {
  const tagged = described({
    tags: { anyOf: [{ type: "array", items: { type: "string" } }, { type: "null" }], title: "Tags" },
    limit: { anyOf: [{ type: "integer" }, { type: "null" }], title: "Limit" },
  });
  const bodies = start("tag", tagged);
  const form = await opened("tag");
  const tags = form.getByRole("combobox", { name: "Tags" }) as HTMLSelectElement;
  const options = () => [...tags.options].map((option) => option.textContent);
  const limit = form.getByRole("combobox", { name: "Limit" }) as HTMLSelectElement;
  const unset = [tags.value, options(), head(form, "Tags"), limit.value, head(form, "Limit"), setLine()];

  await check();
  choose(tags, "nothing");
  const picked = [tags.value, options(), setLine()];
  await check();

  expect(unset).toEqual(["", ["", "nothing", "a list"], "Tagsset when it runs", "", "Limitset when it runs", null]);
  expect(JSON.parse(bodies[0]!).given).toEqual({});
  expect(picked).toEqual(["nothing", ["nothing", "a list"], "Set: tags null (typed)"]);
  expect(JSON.parse(bodies[1]!).given).toEqual({ tags: null });
});

test("a text setting whose default is a text that is not empty offers set empty while unset: a JSON box of the empty text, listed and sent; reset and an emptied box unset it", async () => {
  const ops = described({
    pipeline: { type: "string", default: "TR", title: "Pipeline" },
    maybe: { anyOf: [{ type: "string" }, { type: "null" }], default: "TR", title: "Maybe" },
    out: { type: "string", format: "path", default: "resized", title: "Out" },
    none: { type: "string", default: "", title: "None" },
  });
  const bodies = start("ops", ops);
  const form = await opened("ops");
  const offered = ["Pipeline", "Maybe", "Out", "None"].map((title) => head(form, title));

  fireEvent.click(form.getByRole("button", { name: "set empty Pipeline" }));
  fireEvent.click(form.getByRole("button", { name: "set empty Maybe" }));
  const box = (name: string) => form.getByRole("textbox", { name }) as HTMLTextAreaElement;
  const set = [head(form, "Pipeline"), box("Pipeline").tagName, box("Pipeline").value, box("Maybe").value, setLine()];
  await check();
  fireEvent.click(form.getByRole("button", { name: "reset Pipeline" }));
  type(box("Maybe"), "");
  const unset = [head(form, "Pipeline"), head(form, "Maybe"), (form.getByRole("combobox", { name: "Maybe" }) as HTMLSelectElement).value, setLine()];

  expect(offered).toEqual(["Pipelinedefault TR · set empty", "Maybedefault TR · set empty", "Outdefault resized", 'Nonedefault ""']);
  expect(set).toEqual(["Pipelineset · reset", "TEXTAREA", '""', '""', 'Set: pipeline "" (typed) · maybe "" (typed)']);
  expect(JSON.parse(bodies[0]!).given).toEqual({ pipeline: "", maybe: "" });
  expect(unset).toEqual(["Pipelinedefault TR · set empty", "Maybedefault TR · set empty", "text", null]);
});

test("a choice's number left empty sets nothing, and a choice with a tag sends its variant with its tag", async () => {
  start("draw", DRAW);
  const form = await opened("draw");
  choose(form.getByRole("combobox", { name: "Limit" }), "a number");
  const check = screen.getByRole("button", { name: "Check" }) as HTMLButtonElement;
  const empty = [screen.queryByRole("link", { name: "Limit" }), setLine(), head(form, "Limit"), check.disabled];
  choose(form.getByRole("combobox", { name: "Limit" }), "nothing");
  const shape = form.getByRole("combobox", { name: "Shape" }) as HTMLSelectElement;
  const circle = [shape.value, within(form.getByRole("group", { name: "Shape" })).getAllByText(/^(Kind|Radius|Side)$/).map((each) => each.textContent)];

  choose(shape, "square");
  type(form.getByRole("textbox", { name: "Side" }), "2");

  expect(empty).toEqual([null, null, "Limitdefault nothing", false]);
  expect(circle).toEqual(["circle", ["Radius"]]);
  expect(form.queryByRole("textbox", { name: "Radius" })).toBeNull();
  expect(setLine()).toBe('Set: shape {"kind":"square","side":2} (typed) · limit null (typed)');
});

test("a nested model gone into is a framed box of its settings that sends only what is set; its reset unsets all of it", async () => {
  start("connect", CONNECT);
  const form = await opened("connect");
  const server = within(form.getByRole("group", { name: "Server" }));
  const unset = [head(form, "Server"), (server.getByRole("textbox", { name: "Port" }) as HTMLInputElement).placeholder];

  type(server.getByRole("textbox", { name: "Port" }), "9000");
  type(server.getByRole("textbox", { name: "Host" }), "h");
  const set = [setLine(), head(form, "Server"), head(server, "Port")];
  fireEvent.click(within(form.getAllByText("Server")[0]!.parentElement!).getByRole("button", { name: /^reset / }));

  expect(unset).toEqual(["Server", "8000"]);
  expect(set).toEqual(['Set: server {"host":"h","port":9000} (typed)', "Serverset · reset", "Portset · reset"]);
  expect(setLine()).toBeNull();
  expect((server.getByRole("textbox", { name: "Port" }) as HTMLInputElement).value).toBe("");
});

test("a setting reset inside a framed box leaves the others, and the last one reset unsets the model", async () => {
  start("connect", CONNECT);
  const form = await opened("connect");
  const server = within(form.getByRole("group", { name: "Server" }));
  type(server.getByRole("textbox", { name: "Port" }), "9000");
  type(server.getByRole("textbox", { name: "Host" }), "h");

  fireEvent.click(within(server.getByText("Port").parentElement!).getByRole("button", { name: /^reset / }));
  const one = setLine();
  type(server.getByRole("textbox", { name: "Host" }), "");

  expect(one).toBe('Set: server {"host":"h"} (typed)');
  expect(setLine()).toBeNull();
  expect(form.getByRole("group", { name: "Server" })).toBeDefined();
});

test("a nested model taken as one value shows its default and Replace, which gives its framed box empty until reset", async () => {
  start("connect", CONNECT);
  const form = await opened("connect");
  const unset = [head(form, "Retry"), form.queryByRole("group", { name: "Retry" })];

  fireEvent.click(form.getByRole("button", { name: "Replace" }));
  const retry = within(form.getByRole("group", { name: "Retry" }));
  const replaced = [setLine(), (retry.getByRole("textbox", { name: "Times" }) as HTMLInputElement).placeholder];
  type(retry.getByRole("textbox", { name: "Times" }), "5");
  const typed = setLine();
  fireEvent.click(within(form.getAllByText("Retry")[0]!.parentElement!).getByRole("button", { name: /^reset / }));

  expect(unset).toEqual(['Retrydefault {"times":3,"wait":1}', null]);
  expect(replaced).toEqual(["Set: retry {} (typed)", "1"]);
  expect(typed).toBe('Set: retry {"times":5} (typed)');
  expect(form.queryByRole("group", { name: "Retry" })).toBeNull();
  expect(form.getByRole("button", { name: "Replace" })).toBeDefined();
});

test("Replace on a model taken as one value that may be nothing gives its framed box, nothing still a kind of its select", async () => {
  start("reconnect", RECONNECT);
  const form = await opened("reconnect");
  const unset = head(form, "Reconnect");

  fireEvent.click(form.getByRole("button", { name: "Replace" }));
  const select = form.getByRole("combobox", { name: "Reconnect" }) as HTMLSelectElement;
  const retry = within(form.getByRole("group", { name: "Reconnect" }));
  const replaced = [select.value, [...select.options].map((option) => option.textContent), setLine()];
  const times = retry.getByRole("textbox", { name: "Times" }) as HTMLInputElement;
  choose(select, "nothing");

  expect(unset).toBe('Reconnectdefault {"times":5,"wait":1}');
  expect(replaced).toEqual(["Retry", ["nothing", "Retry"], "Set: reconnect {} (typed)"]);
  expect([times.value, times.placeholder]).toEqual(["", "1"]);
  expect(setLine()).toBe("Set: reconnect null (typed)");
});

test("a box read from the schema with a default of its own shows that default and Replace, which gives its box empty", async () => {
  const sheet = described(
    { sheet: { $ref: "#/$defs/Sheet", default: { width: 5, height: 1 }, title: "Sheet" } },
    {},
    {
      Sheet: {
        type: "object",
        title: "Sheet",
        properties: { width: { type: "integer", default: 1, title: "Width" }, height: { type: "integer", default: 1, title: "Height" } },
      },
    },
  );
  start("sheet", sheet);
  const form = await opened("sheet");
  const unset = [head(form, "Sheet"), form.queryByRole("group", { name: "Sheet" })];

  fireEvent.click(form.getByRole("button", { name: "Replace" }));
  const box = within(form.getByRole("group", { name: "Sheet" }));
  type(box.getByRole("textbox", { name: "Height" }), "2");

  expect(unset).toEqual(['Sheetdefault {"width":5,"height":1}', null]);
  expect((box.getByRole("textbox", { name: "Width" }) as HTMLInputElement).placeholder).toBe("1");
  expect(setLine()).toBe('Set: sheet {"height":2} (typed)');
});

test("a nested model that may be nothing is a choice of nothing and its title, its box framed under the choice", async () => {
  start("connect", CONNECT);
  const form = await opened("connect");
  const proxy = form.getByRole("combobox", { name: "Proxy" }) as HTMLSelectElement;
  const unset = [head(form, "Proxy"), [...proxy.options].map((option) => option.textContent)];

  choose(proxy, "Proxy");
  const frame = within(form.getByRole("group", { name: "Proxy" }));
  const empty = [setLine(), head(frame, "Host")];
  type(frame.getByRole("textbox", { name: "Host" }), "p");

  expect(unset).toEqual(["Proxydefault nothing", ["nothing", "Proxy"]]);
  expect(empty).toEqual(["Set: proxy {} (typed)", "Host *required"]);
  expect(setLine()).toBe('Set: proxy {"host":"p"} (typed)');
});

test("a nested model that may be nothing takes nothing of its default: its settings show their own, and an edit sends what was typed", async () => {
  start("defaulted", DEFAULTED);
  const form = await opened("defaulted");
  const mirror = within(form.getByRole("group", { name: "Mirror" }));
  const unset = [
    (form.getByRole("combobox", { name: "Mirror" }) as HTMLSelectElement).value,
    head(mirror, "Host"),
    head(mirror, "Port"),
    (mirror.getByRole("textbox", { name: "Port" }) as HTMLInputElement).value,
  ];

  type(mirror.getByRole("textbox", { name: "Port" }), "9000");

  expect(unset).toEqual(["Server", "Hostdefault 127.0.0.1", "Portdefault 8000", ""]);
  expect(setLine()).toBe('Set: mirror {"port":9000} (typed)');
  expect([head(mirror, "Host"), head(mirror, "Port")]).toEqual(["Hostdefault 127.0.0.1 · set empty", "Portset · reset"]);
});

test("what an unset setting's default draws reads as that default, grey and without reset, until a change sets it", async () => {
  start("defaulted", DEFAULTED);
  const form = await opened("defaulted");
  const shape = within(form.getByRole("group", { name: "Shape" }));
  const line = within(form.getByRole("group", { name: "Boxes, line 1" }));
  const grey = (box: HTMLElement) => box.className.split(" ").includes("text-ink-muted");
  const unset = [
    head(shape, "Radius"),
    grey(shape.getByRole("textbox", { name: "Radius" })),
    head(line, "Width"),
    head(line, "Height"),
    grey(line.getByRole("textbox", { name: "Width" })),
    form.queryAllByRole("button", { name: /^reset / }).length,
    setLine(),
  ];

  type(shape.getByRole("textbox", { name: "Radius" }), "2");
  type(line.getByRole("textbox", { name: "Height" }), "3");

  expect(unset).toEqual(["Radiusdefault 1", true, "Width *default 2", "Heightdefault 1", true, 0, null]);
  expect(setLine()).toBe('Set: shape {"kind":"circle","radius":2} (typed) · boxes [{"width":2,"height":3}] (typed)');
  expect([head(shape, "Radius"), head(line, "Width"), grey(line.getByRole("textbox", { name: "Width" }))]).toEqual([
    "Radiusset · reset",
    "Width *set · reset",
    false,
  ]);
});

test("Needed names the top-level setting; a required setting inside its framed box shows * and required there", async () => {
  start("connect", CONNECT);
  const form = await opened("connect");
  const login = within(form.getByRole("group", { name: "Login" }));

  expect(form.getByText("Needed:").parentElement!.textContent).toBe("Needed: login");
  expect(head(login, "User")).toBe("User *required");
  type(login.getByRole("textbox", { name: "User" }), "ana");
  expect(form.queryByText("Needed:")).toBeNull();
  expect(setLine()).toBe('Set: login {"user":"ana"} (typed)');
});

test("a required nested model with nothing set is sent as {}, so the tool's problem inside it stands under its box", async () => {
  const bodies = start("connect", CONNECT, [{ path: ["login", "user"], kind: "missing", message: "Field required" }]);
  const form = await opened("connect");
  const unset = [setLine(), form.getByText("Needed:").parentElement!.textContent];

  await check();

  const user = within(form.getByRole("group", { name: "Login" })).getByRole("textbox", { name: "User" });
  expect(unset).toEqual([null, "Needed: login"]);
  expect(JSON.parse(bodies[0]!).given).toEqual({ login: {} });
  expect(document.getElementById(user.getAttribute("aria-describedby")!.split(" ").at(-1)!)!.textContent).toBe("Field required");
  expect(user.getAttribute("aria-invalid")).toBe("true");
});

test("a required nested model whose only required setting is a secret is not needed, and is sent as {}", async () => {
  const fetching = described(
    { store: { $ref: "#/$defs/Store" } },
    {
      store: {
        required: true,
        secret: true,
        settings: {
          host: setting({ keys: ["host"] }),
          key: setting({ keys: ["key"], required: true, secret: true, hint: { positional: false, short: null, flag: null, envvar: "FORMTOOL_KEY", group: null } }),
        },
      },
    },
    {
      Store: {
        type: "object",
        title: "Store",
        properties: { host: { type: "string", default: "127.0.0.1", title: "Host" }, key: { type: "string", writeOnly: true, title: "Key" } },
        required: ["key"],
      },
    },
  );
  const bodies = start("fetch", fetching);
  const form = await opened("fetch");

  await check();

  expect([form.queryByText("Needed:"), setLine(), head(form, "Store")]).toEqual([null, null, "Store *required"]);
  expect(bodies).toEqual(['{"app":"formtool","words":["fetch"],"given":{"store":{}}}']);
  expect(screen.getByText("The tool accepts these settings.")).toBeDefined();
});

test("a framed box draws a setting that does not count only once it counts, and sends it only then", async () => {
  const cleaning = described(
    { inner: { $ref: "#/$defs/Inner", title: "Inner" } },
    { inner: { settings: { mode: setting({ keys: ["mode"] }), days: setting({ keys: ["days"], applies_when: [{ mode: ["older"] }] }) } } },
    {
      Inner: {
        type: "object",
        title: "Inner",
        properties: { mode: { enum: ["all", "older"], default: "all", title: "Mode" }, days: { type: "integer", default: 30, title: "Days" } },
      },
    },
  );
  start("clean", cleaning);
  const form = await opened("clean");
  const inner = within(form.getByRole("group", { name: "Inner" }));
  const all = inner.queryByRole("textbox", { name: "Days" });

  choose(inner.getByRole("combobox", { name: "Mode" }), "1");
  type(inner.getByRole("textbox", { name: "Days" }), "3");
  const older = setLine();
  choose(inner.getByRole("combobox", { name: "Mode" }), "0");

  expect(all).toBeNull();
  expect(older).toBe('Set: inner {"mode":"older","days":3} (typed)');
  expect([inner.queryByRole("textbox", { name: "Days" }), setLine()]).toEqual([null, 'Set: inner {"mode":"all"} (typed)']);
});

test("the tool's problem at a choice's kind and at a tuple's slot stands under that box and describes it", async () => {
  const picking = described({
    limit: { anyOf: [{ type: "integer" }, { type: "string" }, { type: "null" }], default: null, title: "Limit" },
    size: { type: "array", prefixItems: [{ type: "integer" }, { type: "integer" }], default: [10, 20], title: "Size" },
  });
  start("pick", picking, [
    { path: ["limit", "int"], kind: "greater_than", message: "Input should be greater than 0" },
    { path: ["size", 1], kind: "greater_than", message: "Input should be greater than 20" },
  ]);
  const form = await opened("pick");
  choose(form.getByRole("combobox", { name: "Limit" }), "a number");
  type(form.getByRole("textbox", { name: "Limit" }), "0");

  await check();

  const said = (box: HTMLElement) =>
    (box.getAttribute("aria-describedby") ?? "").split(" ").map((id) => document.getElementById(id)?.textContent ?? null);
  const limit = form.getByRole("textbox", { name: "Limit" });
  const slot = form.getByRole("textbox", { name: "Size, slot 2" });
  expect([said(limit), said(slot)]).toEqual([["Input should be greater than 0"], ["Input should be greater than 20"]]);
  expect([limit.getAttribute("aria-invalid"), slot.getAttribute("aria-invalid")]).toEqual(["true", "true"]);
  expect(form.getByRole("textbox", { name: "Size, slot 1" }).getAttribute("aria-invalid")).toBeNull();
});

test("the tool's problem in a framed box stands under its box, and the line above links it", async () => {
  start("connect", CONNECT, [{ path: ["server", "port"], kind: "less_than_equal", message: "Input should be less than or equal to 65535" }]);
  const form = await opened("connect");
  const server = within(form.getByRole("group", { name: "Server" }));
  type(server.getByRole("textbox", { name: "Port" }), "70000");

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
  });

  const port = server.getByRole("textbox", { name: "Port" });
  expect(document.getElementById(port.getAttribute("aria-describedby")!)!.textContent).toBe(
    "Input should be less than or equal to 65535",
  );
  expect(within(screen.getByRole("alert")).getByRole("link", { name: "server.port" }).getAttribute("href")).toBe(`#${port.id}`);
});

test("a search finds the settings inside a framed box and shows the box with its matches", async () => {
  start("many", MANY);
  const form = await opened("many");
  const find = form.getByRole("searchbox", { name: "Find a setting" });

  type(find, "port");
  const server = () => within(form.getByRole("group", { name: "Server" }));
  const port = [
    form.queryAllByText(/^Rate /).length,
    server().queryByRole("textbox", { name: "Port" }) !== null,
    server().queryByRole("textbox", { name: "Host" }),
  ];
  type(find, "server");

  expect(port).toEqual([0, true, null]);
  expect(["Host", "Port"].map((name) => server().queryByRole("textbox", { name }) !== null)).toEqual([true, true]);
});
