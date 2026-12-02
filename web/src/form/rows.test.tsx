import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { described } from "../../test/described.ts";
import { answer, hide, PAGE, projects, row, serve, streams, tool } from "../../test/server.ts";
import App from "../App.tsx";
import type { Problem, ProjectList } from "../types.ts";

// A command of lists, a mapping and a pair, as formtool's pack has them.
const PACK = described({
  names: { type: "array", items: { type: "string" }, default: [], title: "Names", description: "A name for each box." },
  sizes: { type: "array", items: { type: "integer" }, default: [1, 2], title: "Sizes" },
  labels: { type: "object", additionalProperties: { type: "integer" }, default: {}, title: "Labels" },
  size: {
    type: "array",
    prefixItems: [{ type: "integer" }, { type: "integer" }],
    minItems: 2,
    maxItems: 2,
    default: [10, 20],
    title: "Size",
  },
});

function holiday(defaults: { [key: string]: unknown }): ProjectList {
  return projects({
    projects: {
      ...projects().projects,
      holiday: { format: 1, roots: [], locations: { here: { kind: "local", setup: [] } }, defaults: { "formtool pack": defaults as never }, ai_destructive: false },
    },
  });
}

function start(hash = "#/run/default/formtool/pack", listed = projects(), problems: Problem[] = []) {
  window.history.replaceState(null, "", hash);
  const bodies: string[] = [];
  serve((url, init) => {
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: [tool({ name: "formtool", commands: [row(["pack"], { description: PACK })] })] });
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

async function opened() {
  return within(await screen.findByRole("region", { name: "Form of formtool pack" }));
}

function type(box: HTMLElement, text: string) {
  fireEvent.change(box, { target: { value: text } });
}

function setLine(): string | null {
  return screen.queryByText("Set:")?.parentElement?.textContent ?? null;
}

function value(box: HTMLElement): string {
  return (box as HTMLInputElement).value;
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

test("a list reads No lines. while it has none; a line is added empty, filled and removed, and Set: says what is sent", async () => {
  start();
  const form = await opened();
  const names = within(form.getByRole("group", { name: "Names" }));
  const empty = names.queryByText("No lines.") !== null;

  fireEvent.click(names.getByRole("button", { name: "Add a line" }));
  const added = value(names.getByRole("textbox", { name: "Names, line 1" }));
  type(names.getByRole("textbox", { name: "Names, line 1" }), "a");
  fireEvent.click(names.getByRole("button", { name: "Add a line" }));
  type(names.getByRole("textbox", { name: "Names, line 2" }), "b");
  const two = setLine();
  fireEvent.click(names.getByRole("button", { name: "Remove Names, line 1" }));
  const one = [value(names.getByRole("textbox", { name: "Names, line 1" })), setLine()];
  fireEvent.click(names.getByRole("button", { name: "Remove Names, line 1" }));

  expect([empty, added]).toEqual([true, ""]);
  expect(two).toBe('Set: names ["a","b"] (typed)');
  expect(one).toEqual(["b", 'Set: names ["b"] (typed)']);
  expect(names.getByText("No lines.")).toBeDefined();
  expect(setLine()).toBe("Set: names [] (typed)");
  expect(form.getByText("Names").parentElement!.textContent).toContain("set · reset");
});

test("an unset list shows its default's lines grey, and an edit sets it from them; reset unsets it", async () => {
  start();
  const form = await opened();
  const sizes = within(form.getByRole("group", { name: "Sizes" }));
  const shown = sizes.getAllByRole("textbox").map(value);
  const grey = () => sizes.getByRole("textbox", { name: "Sizes, line 1" }).className.split(" ").includes("text-ink-muted");
  const unset = grey();

  type(sizes.getByRole("textbox", { name: "Sizes, line 2" }), "3");
  const set = [setLine(), grey()];
  fireEvent.click(form.getByText("Sizes").parentElement!.querySelector("button")!);

  expect(shown).toEqual(["1", "2"]);
  expect(unset).toBe(true);
  expect(form.getByText("default [1,2]")).toBeDefined();
  expect(set).toEqual(["Set: sizes [1,3] (typed)", false]);
  expect(setLine()).toBeNull();
  expect(sizes.getAllByRole("textbox").map(value)).toEqual(["1", "2"]);
});

test("a number's line that is empty or no number is named above the buttons, a link to its box, and Check is off", async () => {
  start();
  const form = await opened();
  const sizes = within(form.getByRole("group", { name: "Sizes" }));
  fireEvent.click(sizes.getByRole("button", { name: "Add a line" }));
  const empty = screen.getByText("Sizes, line 3").parentElement!.textContent;

  type(sizes.getByRole("textbox", { name: "Sizes, line 3" }), "0,5");
  const link = screen.getByRole("link", { name: "Sizes, line 3" });
  fireEvent.click(link);

  expect(empty).toBe("Sizes, line 3 is empty");
  expect(link.parentElement!.textContent).toBe("Sizes, line 3: 0,5 is not a number");
  expect((screen.getByRole("button", { name: "Check" }) as HTMLButtonElement).disabled).toBe(true);
  expect(document.activeElement).toBe(sizes.getByRole("textbox", { name: "Sizes, line 3" }));
  expect(link.getAttribute("href")).toBe(`#${document.activeElement!.id}`);
});

test("an empty line of text is sent as empty text", async () => {
  start();
  const form = await opened();
  const names = within(form.getByRole("group", { name: "Names" }));

  fireEvent.click(names.getByRole("button", { name: "Add a line" }));

  expect(setLine()).toBe('Set: names [""] (typed)');
});

test("a mapping's line is a key and a value, and a key given twice is named", async () => {
  start();
  const form = await opened();
  const labels = within(form.getByRole("group", { name: "Labels" }));
  fireEvent.click(labels.getByRole("button", { name: "Add a line" }));
  type(labels.getByRole("textbox", { name: "Labels, line 1, key" }), "a");
  type(labels.getByRole("textbox", { name: "Labels, line 1" }), "1");
  const one = setLine();

  fireEvent.click(labels.getByRole("button", { name: "Add a line" }));
  type(labels.getByRole("textbox", { name: "Labels, line 2, key" }), "a");
  type(labels.getByRole("textbox", { name: "Labels, line 2" }), "2");

  expect(one).toBe('Set: labels {"a":1} (typed)');
  expect(screen.getByRole("link", { name: "Labels" }).parentElement!.textContent).toBe(
    "Labels: the key a is given twice",
  );
  type(labels.getByRole("textbox", { name: "Labels, line 2, key" }), "__proto__");
  expect(setLine()).toBe('Set: labels {"a":1,"__proto__":2} (typed)');
});

test("removing a mapping's line takes its key with its value", async () => {
  start();
  const form = await opened();
  const labels = within(form.getByRole("group", { name: "Labels" }));
  for (const [at, key, count] of [[1, "a", "1"], [2, "b", "2"]] as const) {
    fireEvent.click(labels.getByRole("button", { name: "Add a line" }));
    type(labels.getByRole("textbox", { name: `Labels, line ${at}, key` }), key);
    type(labels.getByRole("textbox", { name: `Labels, line ${at}` }), count);
  }

  fireEvent.click(labels.getByRole("button", { name: "Remove Labels, line 1" }));

  expect(setLine()).toBe('Set: labels {"b":2} (typed)');
  expect([value(labels.getByRole("textbox", { name: "Labels, line 1, key" })), value(labels.getByRole("textbox", { name: "Labels, line 1" }))]).toEqual(["b", "2"]);
  expect(labels.queryByRole("textbox", { name: "Labels, line 2" })).toBeNull();
});

test("two new lines of a mapping name their empty key as given twice", async () => {
  start();
  const form = await opened();
  const labels = within(form.getByRole("group", { name: "Labels" }));
  fireEvent.click(labels.getByRole("button", { name: "Add a line" }));
  fireEvent.click(labels.getByRole("button", { name: "Add a line" }));
  type(labels.getByRole("textbox", { name: "Labels, line 1" }), "1");
  type(labels.getByRole("textbox", { name: "Labels, line 2" }), "2");

  expect(screen.getByRole("link", { name: "Labels" }).parentElement!.textContent).toBe("Labels: the empty key is given twice");
});

test("a list's and a tuple's group is described by its setting's description and what the check says of it", async () => {
  start("#/run/default/formtool/pack", projects(), [
    { path: ["names"], kind: "too_short", message: "List should have at least 1 item" },
    { path: ["size"], kind: "tuple_type", message: "Input should be a valid tuple" },
  ]);
  const form = await opened();
  const said = (group: HTMLElement) =>
    (group.getAttribute("aria-describedby") ?? "").split(" ").map((id) => document.getElementById(id)?.textContent ?? null);
  const unchecked = [said(form.getByRole("group", { name: "Names" })), form.getByRole("group", { name: "Size" }).getAttribute("aria-describedby")];

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
  });

  expect(unchecked).toEqual([["A name for each box."], null]);
  expect(said(form.getByRole("group", { name: "Names" }))).toEqual(["A name for each box.", "List should have at least 1 item"]);
  expect(said(form.getByRole("group", { name: "Size" }))).toEqual(["Input should be a valid tuple"]);
});

test("a tuple is one box for each slot, side by side, and a slot left empty is named", async () => {
  start();
  const form = await opened();
  const size = within(form.getByRole("group", { name: "Size" }));
  const slots = size.getAllByRole("textbox").map((box) => [box.getAttribute("aria-label"), value(box)]);

  type(size.getByRole("textbox", { name: "Size, slot 2" }), "");

  expect(slots).toEqual([
    ["Size, slot 1", "10"],
    ["Size, slot 2", "20"],
  ]);
  expect(screen.getByRole("link", { name: "Size, slot 2" }).parentElement!.textContent).toBe("Size, slot 2 is empty");
  type(size.getByRole("textbox", { name: "Size, slot 2" }), "30");
  expect(setLine()).toBe("Set: size [10,30] (typed)");
});

test("the tool's problem deep in a list stands under its line, describes its box, and the line above links it", async () => {
  start("#/run/default/formtool/pack", projects(), [
    { path: ["sizes", 1], kind: "greater_than", message: "Input should be greater than 2" },
  ]);
  const form = await opened();
  const sizes = within(form.getByRole("group", { name: "Sizes" }));
  type(sizes.getByRole("textbox", { name: "Sizes, line 2" }), "2");

  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: "Check" }));
  });

  const box = sizes.getByRole("textbox", { name: "Sizes, line 2" });
  const said = document.getElementById(box.getAttribute("aria-describedby")!)!;
  expect(said.textContent).toBe("Input should be greater than 2");
  expect(box.getAttribute("aria-invalid")).toBe("true");
  expect(sizes.getByRole("textbox", { name: "Sizes, line 1" }).getAttribute("aria-invalid")).toBeNull();
  const link = within(screen.getByRole("alert")).getByRole("link", { name: "sizes.1" });
  expect(link.getAttribute("href")).toBe(`#${box.id}`);
});

test("a project's usual list fills its lines, a line its box cannot show a JSON box holding it", async () => {
  start("#/run/holiday/formtool/pack", holiday({ sizes: [5], names: ["a", 1] }));
  const form = await opened();

  const sizes = within(form.getByRole("group", { name: "Sizes" }));
  const names = within(form.getByRole("group", { name: "Names" }));
  expect(sizes.getAllByRole("textbox").map(value)).toEqual(["5"]);
  expect(names.getAllByRole("textbox").map((box) => [box.tagName, value(box)])).toEqual([
    ["INPUT", "a"],
    ["TEXTAREA", "1"],
  ]);
  expect(setLine()).toBe('Set: names ["a",1] (usual value of holiday) · sizes [5] (usual value of holiday)');
});
