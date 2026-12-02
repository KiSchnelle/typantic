import { afterEach, expect, test } from "vitest";
import { described, RESIZE } from "../test/described.ts";
import { KINDS, projects, row, tool } from "../test/server.ts";
import {
  added,
  afterSave,
  counting,
  differs,
  drafted,
  entriesOf,
  fieldsOf,
  formOf,
  keepEditing,
  landing,
  listed,
  NEW,
  readEditing,
  retyped,
  unchanged,
  usual,
  taken,
  withoutProject,
  withoutUsual,
  withSaved,
  written,
  type LocationDraft,
  type ProjectDraft,
} from "./projects.ts";
import type { Draft } from "./form/state.ts";
import type { Problem, Project } from "./types.ts";

afterEach(() => {
  window.sessionStorage.clear();
});

const GPU = { kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: null, extra: [] } as const;

// A project as the server writes one: every setting of each location, its
// defaults included.
const HOLIDAY: Project = {
  format: 1,
  roots: ["/home/ana/photos", "/data/lab"],
  locations: {
    here: { kind: "local", setup: [] },
    gpu: { ...GPU, extra: [], setup: [] },
    far: { kind: "ssh", host: "gpu1", setup: [] },
    boxed: { kind: "container", engine: "podman", image: "ghcr.io/ana/imgtool:1.2" },
  },
  defaults: { "imgtool resize": { width: 1024 }, "imgtool wait": {} },
  ai_destructive: false,
};

function problem(path: (string | number)[], message = "Input should be greater than or equal to 1"): Problem {
  return { path, kind: "x", message };
}

test("a project's draft holds its folders, its locations in their order and its usual values", () => {
  const draft = drafted(HOLIDAY, KINDS);

  expect(draft.roots).toEqual([
    { kind: "text", text: "/home/ana/photos" },
    { kind: "text", text: "/data/lab" },
  ]);
  expect(draft.locations.map((location) => [location.name, location.kind])).toEqual([
    ["here", "local"],
    ["gpu", "slurm"],
    ["far", "ssh"],
    ["boxed", "container"],
  ]);
  expect(draft.defaults).toEqual(HOLIDAY.defaults);
});

test("a location's draft sets what it saves, but a value that is what its setting holds unset", () => {
  const draft = drafted({ ...HOLIDAY, locations: { ...HOLIDAY.locations, gpu: { ...GPU, extra: ["--account=imaging"], setup: [] } } }, KINDS);
  const [here, gpu, far, boxed] = draft.locations as [LocationDraft, LocationDraft, LocationDraft, LocationDraft];

  expect(here.entries).toEqual([]);
  expect(gpu.entries).toEqual([
    ["partition", { kind: "choice", chosen: "text", drafts: [["text", { kind: "text", text: "gpu" }]] }],
    ["cpus", { kind: "choice", chosen: "a number", drafts: [["a number", { kind: "text", text: "8" }]] }],
    ["extra", { kind: "rows", rows: [{ kind: "text", text: "--account=imaging" }] }],
  ]);
  expect(drafted(HOLIDAY, KINDS).locations[1]!.entries.map(([name]) => name)).toEqual(["partition", "cpus"]);
  expect(far.entries).toEqual([["host", { kind: "text", text: "gpu1" }]]);
  expect(boxed.entries).toEqual([
    ["engine", { kind: "select", value: "podman" }],
    ["image", { kind: "text", text: "ghcr.io/ana/imgtool:1.2" }],
  ]);
});

test("a kind the server does not list has no settings, and its location's values are left out", () => {
  const project = { ...HOLIDAY, locations: { odd: { kind: "odd", port: 22 } } } as unknown as Project;

  expect(fieldsOf(KINDS, "odd")).toEqual([]);
  expect(drafted(project, KINDS).locations).toEqual([{ name: "odd", kind: "odd", entries: [] }]);
});

test("no project read is a new project: one location of this machine, here, and no folder", () => {
  expect(drafted(null, KINDS)).toEqual({
    roots: [],
    locations: [{ name: "here", kind: "local", entries: [] }],
    defaults: {},
    aiDestructive: false,
  });
  expect(drafted(null, KINDS)).toBe(NEW);
});

test("a location given another kind keeps the settings the new kind also has", () => {
  const gpu = drafted(HOLIDAY, KINDS).locations[1]!;
  const boxed = drafted(HOLIDAY, KINDS).locations[3]!;

  expect(retyped(gpu, "pbs", KINDS)).toEqual({ ...gpu, kind: "pbs" });
  expect(retyped(gpu, "local", KINDS)).toEqual({ name: "gpu", kind: "local", entries: [] });
  expect(retyped(boxed, "ssh", KINDS).entries).toEqual([]);
});

test("a setting the new kind has under the same name is dropped where what is set does not fit it", () => {
  const far: LocationDraft = { name: "far", kind: "ssh", entries: [["host", { kind: "text", text: "gpu1" }]] };
  const engine: LocationDraft = { name: "x", kind: "custom", entries: [["engine", { kind: "text", text: "docker" }], ["image", { kind: "text", text: "a" }]] };

  expect(retyped(far, "container", KINDS).entries).toEqual([]);
  expect(retyped(engine, "container", KINDS).entries).toEqual([["image", { kind: "text", text: "a" }]]);
});

test("a new location has no name and the first kind the server lists", () => {
  expect(added(KINDS)).toEqual({ name: "", kind: "local", entries: [] });
  expect(added({ ssh: KINDS["ssh"]! })).toEqual({ name: "", kind: "ssh", entries: [] });
  expect(added({})).toEqual({ name: "", kind: "local", entries: [] });
});

test("Save sends the whole project, its format as read, each location its kind first and what is set", () => {
  const sent = written(drafted(HOLIDAY, KINDS), KINDS, 1);

  expect(sent.unsendable).toEqual([]);
  expect(JSON.parse(sent.text!)).toEqual({
    format: 1,
    roots: ["/home/ana/photos", "/data/lab"],
    locations: {
      here: { kind: "local" },
      gpu: { kind: "slurm", partition: "gpu", cpus: 8 },
      far: { kind: "ssh", host: "gpu1" },
      boxed: { kind: "container", engine: "podman", image: "ghcr.io/ana/imgtool:1.2" },
    },
    defaults: { "imgtool resize": { width: 1024 }, "imgtool wait": {} },
    ai_destructive: false,
  });
  expect(Object.keys(JSON.parse(sent.text!).locations)).toEqual(["here", "gpu", "far", "boxed"]);
});

test("a number box's text is sent as typed, and a format read is written back", () => {
  const draft: ProjectDraft = {
    roots: [],
    locations: [{ name: "gpu", kind: "slurm", entries: [["cpus", { kind: "choice", chosen: "a number", drafts: [["a number", { kind: "text", text: "8.0" }]] }]] }],
    defaults: {},
    aiDestructive: false,
  };

  expect(written(draft, KINDS, 2).text).toBe(
    '{"format":2,"roots":[],"locations":{"gpu":{"kind":"slurm","cpus":8.0}},"defaults":{},"ai_destructive":false}',
  );
  expect(written(draft, KINDS).text).toContain('{"format":1,');
});

test("what cannot be sent is named at its box, on its tab, and nothing is sent", () => {
  const draft: ProjectDraft = {
    roots: [{ kind: "text", text: "/data" }],
    locations: [
      { name: "gpu", kind: "slurm", entries: [["cpus", { kind: "choice", chosen: "a number", drafts: [["a number", { kind: "text", text: "0,5" }]] }]] },
      { name: "gpu", kind: "local", entries: [] },
      { name: "", kind: "local", entries: [] },
      { name: "", kind: "local", entries: [] },
    ],
    defaults: {},
    aiDestructive: false,
  };

  expect(written(draft, KINDS)).toEqual({
    text: null,
    unsendable: [
      { tab: "where", at: "l0-1-k", label: "Location 1, Cpus", said: ": 0,5 is not a number" },
      { tab: "where", at: "l1-name", label: "Location 2, Name", said: ": gpu is given twice" },
      { tab: "where", at: "l3-name", label: "Location 4, Name", said: ": the empty name is given twice" },
    ],
  });
});

test("a folder's line that holds a JSON box's text that is no JSON cannot be sent either", () => {
  const draft: ProjectDraft = { ...NEW, roots: [{ kind: "json", text: "{" }] };

  expect(written(draft, KINDS).unsendable).toEqual([{ tab: "folders", at: "roots-r0", label: "Folders, line 1", said: ": { is not JSON" }]);
});

test("Save sends no line of setup that is empty or only spaces; a draft that holds one is kept", () => {
  const line = (text: string): Draft => ({ kind: "text", text });
  const draft = drafted(HOLIDAY, KINDS);
  const lined = (at: number, ...texts: string[]): ProjectDraft => ({
    ...draft,
    locations: draft.locations.map((each, index) =>
      index === at ? { ...each, entries: [...each.entries, ["setup", { kind: "rows", rows: texts.map(line) }]] } : each,
    ),
  });

  expect(JSON.parse(written(lined(1, "", "module load cuda", "   "), KINDS).text!).locations.gpu).toEqual({
    kind: "slurm",
    partition: "gpu",
    cpus: 8,
    setup: ["module load cuda"],
  });
  expect(JSON.parse(written(lined(0, ""), KINDS).text!).locations.here).toEqual({ kind: "local" });
  expect(JSON.parse(written(lined(2, " ", ""), KINDS).text!).locations.far).toEqual({ kind: "ssh", host: "gpu1" });
  expect(differs(lined(0, ""), HOLIDAY, KINDS)).toBe(true);
  expect(differs(draft, HOLIDAY, KINDS)).toBe(false);
});

test("a draft differs from the project read where Save would write another, or could not send it", () => {
  const draft = drafted(HOLIDAY, KINDS);
  const renamed = { ...draft, locations: draft.locations.map((each, at) => (at === 0 ? { ...each, name: "home" } : each)) };
  const broken: ProjectDraft = { ...draft, roots: [{ kind: "json", text: "" }] };

  expect(differs(draft, HOLIDAY, KINDS)).toBe(false);
  expect(differs(renamed, HOLIDAY, KINDS)).toBe(true);
  expect(differs(broken, HOLIDAY, KINDS)).toBe(true);
  expect(differs(NEW, null, KINDS)).toBe(false);
  expect(differs({ ...NEW, roots: [{ kind: "text", text: "/data" }] }, null, KINDS)).toBe(true);
});

test("a project is unchanged where the server holds it as read, whatever the order of its keys, or holds none of either", () => {
  const reordered = {
    ai_destructive: false,
    defaults: HOLIDAY.defaults,
    locations: HOLIDAY.locations,
    roots: HOLIDAY.roots,
    format: 1,
  } as Project;

  expect(unchanged(reordered, HOLIDAY)).toBe(true);
  expect(unchanged(null, null)).toBe(true);
  expect(unchanged(HOLIDAY, null)).toBe(false);
  expect(unchanged(null, HOLIDAY)).toBe(false);
  expect(unchanged({ ...HOLIDAY, roots: [] }, HOLIDAY)).toBe(false);
  expect(unchanged({ ...HOLIDAY, ai_destructive: true }, HOLIDAY)).toBe(false);
});

test("the usual values are listed by command, a command that holds none left out, and Clear takes one out", () => {
  const draft = drafted(HOLIDAY, KINDS);

  expect(usual(draft)).toEqual([["imgtool resize", [["width", 1024]]]]);
  expect(withoutUsual(draft, "imgtool resize").defaults).toEqual({ "imgtool wait": {} });
  expect(draft.defaults).toEqual(HOLIDAY.defaults);
});

const UPLOAD = row(["upload"], {
  description: described(
    { folder: { type: "string" }, token: { type: "string", writeOnly: true }, retries: { type: "integer" }, label: { type: "string" } },
    { token: { secret: true }, label: { keys: [["meta", "label"]] } },
  ),
});

test("a usual value is written as Set: writes it, and one at a secret is not shown", () => {
  const tools = [tool({ commands: [row(["resize"], { description: RESIZE }), UPLOAD] })];
  const values: [string, unknown][] = [
    ["folder", "/data/in"],
    ["token", "made-up-word"],
    ["retries", 3],
    ["empty", ""],
    ["sizes", [1, "a"]],
  ];

  expect(listed(tools, "imgtool upload", values as [string, never][])).toEqual([
    ["folder", "/data/in"],
    ["token", null],
    ["retries", "3"],
    ["empty", '""'],
    ["sizes", '[1,"a"]'],
  ]);
});

test("a secret is not shown under any key its setting is read under, nor under its name where no setting reads that", () => {
  const secret = { type: "string", writeOnly: true };
  const hidden = row(["upload"], {
    description: described(
      { token: secret, pin: secret, key: secret, nested: secret, label: { type: "string" }, meta: { type: "string" } },
      {
        token: { keys: ["api-token", "token", ["vault", "token"]], secret: true },
        pin: { keys: ["code"], secret: true },
        key: { keys: ["passkey"], secret: true },
        nested: { keys: ["hidden"], secret: true },
        label: { keys: ["label", "key"] },
        meta: { keys: [["nested", "plain"]] },
      },
    ),
  });
  const tools = [tool({ commands: [hidden] })];
  const values: [string, string][] = [
    ["api-token", "made-up-word"],
    ["token", "made-up-word"],
    ["vault", "made-up-word"],
    ["code", "made-up-word"],
    ["pin", "made-up-word"],
    ["passkey", "made-up-word"],
    ["key", "a label"],
    ["nested", "a plain nested object"],
  ];

  expect(listed(tools, "imgtool upload", values)).toEqual([
    ["api-token", null],
    ["token", null],
    ["vault", null],
    ["code", null],
    ["pin", null],
    ["passkey", null],
    ["key", "a label"],
    ["nested", "a plain nested object"],
  ]);
});

test("no value is shown of a command the tools do not describe, or before the tools are in", () => {
  const tools = [tool({ commands: [row(["resize"], { error: "ModuleNotFoundError: No module named 'torch'" })] })];

  expect(listed(tools, "imgtool resize", [["width", 1024]])).toEqual([["width", null]]);
  expect(listed([tool()], "imgtool thumbs", [["width", 1024]])).toEqual([["width", null]]);
  expect(listed(null, "imgtool resize", [["width", 1024]])).toEqual([["width", null]]);
});

test("a command's line opens its form for the project: the tool, then the command's words", () => {
  expect(formOf("holiday", "imgtool resize")).toEqual({ project: "holiday", app: "imgtool", words: ["resize"] });
  expect(formOf("holiday", "imgtool clean up")).toEqual({ project: "holiday", app: "imgtool", words: ["clean", "up"] });
  expect(formOf("holiday", "imgtool")).toEqual({ project: "holiday", app: "imgtool", words: [] });
  expect(formOf("holiday", "")).toEqual({ project: "holiday", app: "", words: [] });
});

// The draft the problems below land on: a folder, three locations, the
// second with a line of extra, and one command's usual values.
const LANDING: ProjectDraft = {
  roots: [{ kind: "text", text: "photos" }],
  locations: [
    { name: "bad name", kind: "local", entries: [] },
    { name: "gpu", kind: "slurm", entries: [["extra", { kind: "rows", rows: [{ kind: "text", text: "a\nb" }] }]] },
    { name: "far", kind: "ssh", entries: [] },
  ],
  defaults: { "imgtool wait": {}, "imgtool resize": { widht: 1024 } },
  aiDestructive: false,
};

test.each([
  [["roots", 0], { tab: "folders", at: "roots-r0" }],
  [["roots", -1], { tab: "folders", at: "roots" }],
  [["roots", 0.5], { tab: "folders", at: "roots" }],
  [["roots", 3], { tab: "folders", at: "roots" }],
  [["roots"], { tab: "folders", at: "roots" }],
  [["locations"], { tab: "where", at: "locations" }],
  [["locations", "nowhere", "slurm", "cpus"], { tab: "where", at: "locations" }],
  [["locations", "bad name", "[key]"], { tab: "where", at: "l0-name" }],
  [["locations", "gpu"], { tab: "where", at: "l1-kind" }],
  [["locations", "gpu", "slurm", "cpus"], { tab: "where", at: "l1-1" }],
  [["locations", "gpu", "slurm", "extra", 0], { tab: "where", at: "l1-5-r0" }],
  [["locations", "gpu", "slurm", "setup", 0], { tab: "where", at: "l1-6" }],
  [["locations", "bad name", "local", "setup", 1], { tab: "where", at: "l0-0" }],
  [["locations", "gpu", "cpus"], { tab: "where", at: "l1-1" }],
  [["locations", "far", "ssh", "host"], { tab: "where", at: "l2-0" }],
  [["locations", "bad name", "local", "extra"], { tab: "where", at: "l0" }],
  [["locations", "bad name", "local"], { tab: "where", at: "l0" }],
])("a problem at %j lands on its tab and its box", (path, expected) => {
  expect(landing(LANDING, KINDS, problem(path))).toEqual({ ...expected, said: "Input should be greater than or equal to 1" });
});

test("a problem of a command's usual values lands at its line, the rest of its path named there", () => {
  const said = "no setting is read under this key";

  expect(landing(LANDING, KINDS, problem(["defaults", "imgtool resize", "widht"], said))).toEqual({
    tab: "values",
    at: "d0",
    said: "widht: no setting is read under this key",
  });
  expect(landing(LANDING, KINDS, problem(["defaults", "imgtool resize"], said))).toEqual({ tab: "values", at: "d0", said });
  expect(landing(LANDING, KINDS, problem(["defaults", "imgtool wait"], said))).toEqual({ tab: "values", at: "defaults", said });
  expect(landing(LANDING, KINDS, problem(["defaults"], said))).toEqual({ tab: "values", at: "defaults", said });
});

test("a problem whose path names no part of the editor lands nowhere", () => {
  expect(landing(LANDING, KINDS, problem(["format"]))).toBeNull();
  expect(landing(LANDING, KINDS, problem([]))).toBeNull();
});

test("the line above the tabs counts the problems and links each path that lands, once", () => {
  const found = [problem(["roots", 0]), problem(["format"]), problem(["roots", 0]), problem(["locations"]), problem(["defaults"])];
  const landed = found.map((each) => landing(LANDING, KINDS, each));

  const { count, links } = counting(found, landed);

  expect(count).toBe("5 problems");
  expect(links.map((link) => [link.before, link.label, link.landing.at])).toEqual([
    ["", "roots.0", "roots-r0"],
    [", ", "locations", "locations"],
    [" and ", "defaults", "defaults"],
  ]);
  expect(counting([problem(["format"])], [null])).toEqual({ count: "1 problem", links: [] });
});

test("a project saved is served as written, in the order of the names, and no longer refused", () => {
  const list = projects({ refused: { broken: "no JSON document", old: "no JSON document" } });

  const added = withSaved(list, "broken", HOLIDAY);
  const replaced = withSaved(added, "default", { ...HOLIDAY, roots: [] });

  expect(Object.keys(added.projects)).toEqual(["broken", "default"]);
  expect(added.refused).toEqual({ old: "no JSON document" });
  expect(added.kinds).toBe(KINDS);
  expect(replaced.projects["default"]!.roots).toEqual([]);
  expect(Object.keys(replaced.projects)).toEqual(["broken", "default"]);
});

test("a project deleted is gone from those served and those refused", () => {
  const list = projects({ refused: { broken: "no JSON document" } });

  expect(withoutProject(withSaved(list, "holiday", HOLIDAY), "holiday")).toEqual(list);
  expect(withoutProject(list, "broken").refused).toEqual({});
});

test("the tab keeps a project's draft with the project read, and lets it go", () => {
  const storage = window.sessionStorage;
  const draft = { ...drafted(HOLIDAY, KINDS), defaults: {} };

  keepEditing(storage, "holiday", { read: HOLIDAY, draft });
  keepEditing(storage, "new", { read: null, draft: NEW });
  const kept = [readEditing(storage, "holiday"), readEditing(storage, "new")];
  keepEditing(storage, "holiday", null);

  expect(kept).toEqual([{ read: HOLIDAY, draft }, { read: null, draft: NEW }]);
  expect(readEditing(storage, "holiday")).toBeNull();
  expect(readEditing(storage, "new")).toEqual({ read: null, draft: NEW });
  expect(entriesOf(draft.locations[1]!).get("cpus")).toEqual({ draft: draft.locations[1]!.entries[1]![1], origin: "typed" });
});

test("once a save is written, the draft sent is let go and one edited since is kept against the project written", () => {
  const sent: ProjectDraft = { ...drafted(HOLIDAY, KINDS), roots: [{ kind: "text", text: "/data/a" }] };
  const text = written(sent, KINDS).text!;
  const saved: Project = { ...HOLIDAY, roots: ["/data/a"] };
  const later: ProjectDraft = { ...sent, roots: [{ kind: "text", text: "/data/b" }] };
  const back: ProjectDraft = { ...sent, roots: drafted(saved, KINDS).roots };

  expect(afterSave(null, text, true, saved, KINDS)).toBeNull();
  expect(afterSave({ read: HOLIDAY, draft: sent }, text, false, saved, KINDS)).toBeNull();
  expect(afterSave({ read: HOLIDAY, draft: later }, text, false, saved, KINDS)).toEqual({ read: saved, draft: later });
  expect(afterSave({ read: HOLIDAY, draft: later }, text, true, saved, KINDS)).toEqual({ read: saved, draft: later });
  expect(afterSave({ read: HOLIDAY, draft: back }, text, true, saved, KINDS)).toBeNull();
});

const SHAPES: unknown[] = [
  "x",
  { read: null },
  { read: null, draft: "x" },
  { read: "x", draft: NEW },
  { read: { ...HOLIDAY, format: 2 }, draft: NEW },
  { read: { ...HOLIDAY, roots: [1] }, draft: NEW },
  { read: { ...HOLIDAY, roots: "x" }, draft: NEW },
  { read: { ...HOLIDAY, locations: [] }, draft: NEW },
  { read: { ...HOLIDAY, locations: { here: "x" } }, draft: NEW },
  { read: { ...HOLIDAY, locations: { here: {} } }, draft: NEW },
  { read: { ...HOLIDAY, defaults: { a: 1 } }, draft: NEW },
  { read: null, draft: { ...NEW, roots: "x" } },
  { read: null, draft: { ...NEW, roots: [{ kind: "x" }] } },
  { read: null, draft: { ...NEW, locations: "x" } },
  { read: null, draft: { ...NEW, locations: ["x"] } },
  { read: null, draft: { ...NEW, locations: [{ name: 1, kind: "local", entries: [] }] } },
  { read: null, draft: { ...NEW, locations: [{ name: "a", kind: 1, entries: [] }] } },
  { read: null, draft: { ...NEW, locations: [{ name: "a", kind: "local", entries: [["x", { kind: "x" }]] }] } },
  { read: null, draft: { ...NEW, defaults: "x" } },
  { read: { ...HOLIDAY, ai_destructive: "yes" }, draft: NEW },
  { read: null, draft: { ...NEW, aiDestructive: undefined } },
];

test.each(SHAPES)("a kept draft of another shape, %j, is left out", (shape) => {
  window.sessionStorage.setItem("projects", JSON.stringify({ holiday: shape }));

  expect(readEditing(window.sessionStorage, "holiday")).toBeNull();
});

test("the switch for AI programs is read from the project, sent with it, and off in a new one", () => {
  const allowed: Project = { ...HOLIDAY, ai_destructive: true };
  const draft = drafted(allowed, KINDS);
  const kept = { read: allowed, draft: { ...draft, aiDestructive: false } };

  keepEditing(window.sessionStorage, "holiday", kept);

  expect([draft.aiDestructive, NEW.aiDestructive]).toEqual([true, false]);
  expect(JSON.parse(written(draft, KINDS).text!).ai_destructive).toBe(true);
  expect(JSON.parse(written(NEW, KINDS).text!).ai_destructive).toBe(false);
  expect(differs(draft, HOLIDAY, KINDS)).toBe(true);
  expect(differs(draft, allowed, KINDS)).toBe(false);
  expect(readEditing(window.sessionStorage, "holiday")).toEqual(kept);
});

test("a tab whose storage is refused keeps no draft", () => {
  const refusing = {
    getItem: () => {
      throw new Error("refused");
    },
    setItem: () => {
      throw new Error("refused");
    },
  } as unknown as Storage;

  keepEditing(refusing, "holiday", { read: null, draft: NEW });
  keepEditing(null, "holiday", { read: null, draft: NEW });

  expect(readEditing(refusing, "holiday")).toBeNull();
  expect(readEditing(null, "holiday")).toBeNull();
});

test("a name a listed project has, served or refused, is refused by the page for a new project", () => {
  const list = projects({ refused: { broken: "no JSON document" } });

  expect([taken(list, "default"), taken(list, "broken"), taken(list, "holiday")]).toEqual([
    "There is already a project default.",
    "There is already a project broken.",
    null,
  ]);
});
