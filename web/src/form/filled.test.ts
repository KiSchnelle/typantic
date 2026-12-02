import { expect, test } from "vitest";
import { described, RESIZE, setting } from "../../test/described.ts";
import { given } from "./body.ts";
import { KINDS, projects } from "../../test/server.ts";
import {
  againBody,
  asBefore,
  carries,
  changedLine,
  changes,
  cloneFoot,
  filledFrom,
  goneChanges,
  goneKeys,
  jobEntries,
  jobValues,
  leftOut,
  moved,
  recorded,
  recordedAt,
  upgraded,
  type Again,
  type Change,
} from "./filled.ts";
import { changeable, changed } from "./launch.ts";
import { place } from "./problems.ts";
import { read, type Field } from "./read.ts";
import { EMPTY, reset, typed, type Draft, type Entry, type Kept } from "./state.ts";
import type { JobRecord, JsonValue } from "../types.ts";

const FORM = read(RESIZE);
const [, WIDTH, OUT] = FORM.fields as [Field, Field, Field];

const JOB = jobValues(FORM, { folder: "/data/in", width: 1024 });

function text(value: string): Draft {
  return { kind: "text", text: value };
}

// The form's entries with what was typed and reset over the job's values.
function edited(kept: Kept): Map<string, Entry> {
  return jobEntries(FORM, kept, "job", JOB);
}

test("a job's values are read under each setting's name, by the first key the setting reads that the settings hold", () => {
  const form = read(
    described(
      { size: { type: "integer" }, label: { type: "string" }, token: { type: "string", writeOnly: true }, view: { type: "string" } },
      {
        size: { keys: ["px", "size"] },
        token: { secret: true },
        view: { settable: false, why: "read only through an alias path" },
      },
    ),
  );

  expect(jobValues(form, { size: 3, px: 5, label: "a", token: "x", view: "v", gone: 1 })).toEqual(
    new Map<string, JsonValue>([
      ["size", 5],
      ["label", "a"],
    ]),
  );
  expect(jobValues(form, { size: 3 })).toEqual(new Map([["size", 3]]));
  expect(jobValues(form, null).size).toBe(0);
  expect(jobValues(form, [1, 2]).size).toBe(0);
});

test("a job's values of a command whose settings are one value are that value, null too", () => {
  const form = read({ version: 1, root: true, schema: { type: "integer" }, settings: { root: setting() } });

  expect(jobValues(form, 7)).toEqual(new Map([["root", 7]]));
  expect(jobValues(form, null)).toEqual(new Map([["root", null]]));
});

test("a setting named like an object's own property is read from a job as any other", () => {
  const form = read(described(JSON.parse('{"constructor": {"type": "integer"}, "toString": {"type": "string"}}')));

  expect(jobValues(form, JSON.parse('{"constructor": 2}') as JsonValue)).toEqual(new Map([["constructor", 2]]));
  expect(jobValues(form, {}).size).toBe(0);
});

test("a form filled from a job holds what was typed first, then the job's values, each in its box", () => {
  const values = jobValues(FORM, { folder: "/data/in", width: "wide", out: "big" });
  const kept = typed(EMPTY, "job", OUT, text("small"));

  expect([...jobEntries(FORM, kept, "job", values)]).toEqual([
    ["folder", { draft: text("/data/in"), origin: "job" }],
    ["width", { draft: { kind: "json", text: '"wide"' }, origin: "job" }],
    ["out", { draft: text("small"), origin: "typed" }],
  ]);
});

test("a job's value reset stays away, under the name the resets are kept under", () => {
  const kept = reset(EMPTY, "job", "width");

  expect([...jobEntries(FORM, kept, "job", JOB).keys()]).toEqual(["folder"]);
  expect([...jobEntries(FORM, kept, "elsewhere", JOB).keys()]).toEqual(["folder", "width"]);
});

test("a job's value at a setting the description marks as secret is never filled", () => {
  const form = read(
    described({ folder: { type: "string" }, token: { type: "string", writeOnly: true } }, { token: { secret: true } }),
  );
  const set = jobEntries(form, EMPTY, "job", new Map<string, JsonValue>([["folder", "/data"], ["token", "x"]]));

  expect([...set.keys()]).toEqual(["folder"]);
});

// A command whose store is a nested model with a secret inside, its plain
// part given a default.
const STORED = read(
  described(
    { width: { type: "integer", default: 800 }, store: { $ref: "#/$defs/Store", writeOnly: true } },
    {
      store: {
        secret: true,
        settings: { host: setting({ keys: ["host"] }), key: setting({ keys: ["key"], secret: true }) },
      },
    },
    {
      Store: {
        type: "object",
        title: "Store",
        properties: { host: { type: "string", default: "127.0.0.1" }, key: { type: "string", writeOnly: true } },
      },
    },
  ),
);

test("a setting that holds a secret is filled from the job with what it was given there, a value at the secret inside left out", () => {
  const values = jobValues(STORED, { width: 640, store: { host: "10.0.0.5", key: "x" } });
  const set = jobEntries(STORED, EMPTY, "job", values);

  expect(STORED.fields[1]!.secret).toBe(true);
  expect(values.get("store")).toEqual({ host: "10.0.0.5", key: "x" });
  expect(set.get("store")).toEqual({ draft: { kind: "object", entries: [["host", text("10.0.0.5")]] }, origin: "job" });
  expect(given(STORED, set).text).toBe('{"width":640,"store":{"host":"10.0.0.5"}}');
});

test("an edit of another setting keeps the job's value at a setting that holds a secret, and names that edit alone", () => {
  const values = jobValues(STORED, { width: 640, store: { host: "10.0.0.5" } });
  const set = jobEntries(STORED, typed(EMPTY, "job", STORED.fields[0]!, text("1024")), "job", values);
  const found = changes(STORED, values, set);

  expect(changes(STORED, values, jobEntries(STORED, EMPTY, "job", values))).toEqual([]);
  expect(changedLine(1, found)).toBe("Changed from run 1: width 640 → 1024");
  expect(JSON.parse(againBody({ key: "k1", version: "1.2", given: given(STORED, set).text, changed: found, whole: false, changes: null, overwrite: false })).given).toEqual({
    width: 1024,
    store: { host: "10.0.0.5" },
  });
});

test("nothing changed while the form sends what the job was given, each value compared as JSON", () => {
  const form = read(described({ size: { type: "object", additionalProperties: { type: "integer" } }, width: { type: "number" } }));
  const values = jobValues(form, { size: { w: 1, h: 2 }, width: 1.0 });
  const turned = typed(
    typed(EMPTY, "job", form.fields[0]!, { kind: "json", text: '{"h": 2, "w": 1}' }),
    "job",
    form.fields[1]!,
    text("1.0"),
  );

  expect(changes(FORM, JOB, edited(EMPTY))).toEqual([]);
  expect(changes(form, values, jobEntries(form, turned, "job", values))).toEqual([]);
});

test("a setting changed, reset or newly set is named with what the job was given and what is sent, in the form's order", () => {
  const kept = typed(reset(typed(EMPTY, "job", WIDTH, text("640")), "job", "folder"), "job", OUT, text("big"));
  const found = changes(FORM, JOB, edited(kept));

  expect(found).toEqual<Change[]>([
    { label: "folder", was: "/data/in", now: null },
    { label: "width", was: "1024", now: "640" },
    { label: "out", was: null, now: "big" },
  ]);
  expect(changedLine(2, found)).toBe("Changed from run 2: folder /data/in → (not given) · width 1024 → 640 · out (not given) → big");
});

test("a setting is named by the key it is sent under, its value written as Set: writes it", () => {
  const form = read({
    version: 1,
    root: false,
    schema: { type: "object", properties: { px: { type: "integer" }, label: { type: "string" } } },
    settings: { size: setting({ keys: ["px", "size"] }), label: setting({ keys: ["label"] }) },
  });
  const values = jobValues(form, { px: 5, label: "a b" });
  const kept = typed(typed(EMPTY, "job", form.fields[0]!, text("6")), "job", form.fields[1]!, { kind: "json", text: '"c"' });
  const set = jobEntries(form, kept, "job", values);

  expect(given(form, set).sent.map((each) => `${each.field.key} ${each.shown}`)).toEqual(["px 6", 'label "c"']);
  expect(changes(form, values, set)).toEqual<Change[]>([
    { label: "px", was: "5", now: "6" },
    { label: "label", was: "a b", now: '"c"' },
  ]);
});

test("a setting whose box holds what cannot be sent is not named as changed", () => {
  const kept = typed(EMPTY, "job", WIDTH, text("0,5"));

  expect(given(FORM, edited(kept)).unsendable).toHaveLength(1);
  expect(changes(FORM, JOB, edited(kept))).toEqual([]);
});

test("the value of a command whose settings are one value is named as itself", () => {
  const form = read({ version: 1, root: true, schema: { type: "integer" }, settings: { root: setting() } });
  const values = jobValues(form, 7);
  const set = jobEntries(form, typed(EMPTY, "job", form.fields[0]!, text("8")), "job", values);

  expect(changedLine(1, changes(form, values, set))).toBe("Changed from run 1: root 7 → 8");
});

test("a run again sends its key and version, the settings only where one changed, and the location's changes where any is set", () => {
  const width: Change = { label: "width", was: "1024", now: "640" };

  expect(againBody({ key: "k1", version: "1.2", given: '{"width":1024}', changed: [], whole: false, changes: null, overwrite: false })).toBe(
    '{"key":"k1","version":"1.2"}',
  );
  expect(againBody({ key: "k1", version: null, given: '{"width":640}', changed: [width], whole: false, changes: '{"cpus":16}', overwrite: false })).toBe(
    '{"key":"k1","version":null,"given":{"width":640},"location_changes":{"cpus":16}}',
  );
  expect(againBody({ key: "k1", version: "1.2", given: null, changed: [width], whole: false, changes: null, overwrite: false })).toBe(
    '{"key":"k1","version":"1.2"}',
  );
});

test("a run again whose key waits after one that sent the settings sends them whole, though nothing is named as changed", () => {
  const whole: Again = { key: "k1", version: "1.2", given: '{"width":640}', changed: [], whole: true, changes: null, overwrite: false };

  expect(carries(whole)).toBe(true);
  expect(againBody(whole)).toBe('{"key":"k1","version":"1.2","given":{"width":640}}');
  expect(carries({ ...whole, given: null })).toBe(false);
  expect(carries({ ...whole, whole: false })).toBe(false);
});

test("a run again that replaces what exists sends overwrite last", () => {
  expect(againBody({ key: "k1", version: "1.2", given: null, changed: [], whole: false, changes: '{"cpus":16}', overwrite: true })).toBe(
    '{"key":"k1","version":"1.2","location_changes":{"cpus":16},"overwrite":true}',
  );
});

test("the settings a job was given that no setting of the form reads are gone, each with the job's value", () => {
  const values = { folder: "/data/in", width: 1024, sharpen: 2, mode: "fast", empty: "", grid: [1, 2] };

  expect(goneKeys(FORM, values)).toEqual(["sharpen", "mode", "empty", "grid"]);
  expect(goneChanges(FORM, values)).toEqual<Change[]>([
    { label: "sharpen", was: "2", now: null, gone: true },
    { label: "mode", was: "fast", now: null, gone: true },
    { label: "empty", was: '""', now: null, gone: true },
    { label: "grid", was: "[1,2]", now: null, gone: true },
  ]);
  expect(changedLine(2, [{ label: "width", was: "1024", now: "640" }, ...goneChanges(FORM, { sharpen: 2 })])).toBe(
    "Changed from run 2: width 1024 → 640 · sharpen 2 → (gone)",
  );
  expect(goneKeys(FORM, { folder: "/data/in" })).toEqual([]);
  expect(goneKeys(FORM, null)).toEqual([]);
  expect(goneKeys(FORM, [1])).toEqual([]);
  expect(goneKeys(FORM, "x")).toEqual([]);
});

test("integers past MAX_SAFE_INTEGER are compared without losing precision", () => {
  const form = read(
    described({
      id: { type: "integer" },
      extra: {},
      ids: { type: "array", items: { type: "integer" } },
      nested: { type: "object", additionalProperties: { type: "integer" } },
    }),
  );
  const [id, extra, ids, nested] = form.fields as [Field, Field, Field, Field];
  const values = jobValues(form, {
    id: 9007199254740992,
    extra: 9007199254740992,
    ids: [9007199254740992],
    nested: { a: 9007199254740992, b: 1 },
  });
  let kept = typed(EMPTY, "job", id, text("9007199254740993"));
  kept = typed(kept, "job", extra, { kind: "json", text: "9007199254740993" });
  kept = typed(kept, "job", ids, { kind: "rows", rows: [text("9007199254740993")] });
  kept = typed(kept, "job", nested, {
    kind: "json",
    text: '{"b": 1.0, "a": 9007199254740993}',
  });

  expect(changes(form, values, jobEntries(form, kept, "job", values))).toEqual<Change[]>([
    { label: "id", was: "9007199254740992", now: "9007199254740993" },
    { label: "extra", was: "9007199254740992", now: "9007199254740993" },
    { label: "ids", was: "[9007199254740992]", now: "[9007199254740993]" },
    { label: "nested", was: '{"a":9007199254740992,"b":1}', now: '{"b": 1.0, "a": 9007199254740993}' },
  ]);

  let sameKept = typed(EMPTY, "job", id, text("9007199254740992"));
  sameKept = typed(sameKept, "job", nested, {
    kind: "json",
    text: '{"b": 1.0, "a": 9007199254740992}',
  });
  expect(changes(form, values, jobEntries(form, sameKept, "job", values))).toEqual([]);

  const empties = jobValues(form, { ids: [], nested: {}, extra: [1, 2] });
  let emptyKept = typed(EMPTY, "job", extra, { kind: "json", text: "[1, 2]" });
  emptyKept = typed(emptyKept, "job", ids, { kind: "json", text: "[]" });
  emptyKept = typed(emptyKept, "job", nested, { kind: "json", text: "{}" });
  expect(changes(form, empties, jobEntries(form, emptyKept, "job", empties))).toEqual([]);
});

test("a key read under another of a setting's keys is not gone, and a command whose settings are one value has none", () => {
  const form = read({
    version: 1,
    root: false,
    schema: { type: "object", properties: { px: { type: "integer" } } },
    settings: { size: setting({ keys: ["px", "size"] }) },
  });
  const root = read({ version: 1, root: true, schema: { type: "object" }, settings: { root: setting() } });

  expect(goneKeys(form, { size: 5, px: 6 })).toEqual([]);
  expect(goneKeys(root, { anything: 1 })).toEqual([]);
});

test("a key a setting reads only as the first step of an alias path is not gone", () => {
  const form = read({
    version: 1,
    root: false,
    schema: { type: "object", properties: { width: { type: "integer" } } },
    settings: { width: setting({ keys: [["meta", "width"]], settable: false, why: "it is read only through an alias path" }) },
  });

  expect(goneKeys(form, { meta: { width: 5 }, sharpen: 2 })).toEqual(["sharpen"]);
});

test("the line above a form names the settings left out: one, or several", () => {
  expect(leftOut(["sharpen"], "imgtool", "1.3")).toBe("The job was given sharpen. imgtool 1.3 no longer has it: it is left out.");
  expect(leftOut(["sharpen", "mode", "grid"], "imgtool", null)).toBe(
    "The job was given sharpen, mode and grid. imgtool no longer has them: they are left out.",
  );
});

const RECORD: JobRecord = {
  format: 1,
  id: "20261119-140212-8c97",
  run: 2,
  key: "k1",
  by: null,
  name: null,
  project: "holiday",
  app: "imgtool",
  words: ["resize"],
  version: "1.2",
  marks: [],
  location: { name: "gpu", kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: 120, extra: [] },
  outputs: {},
  launched: "2026-11-19T14:02:12Z",
  scheduler_id: "98765",
  state: null,
};

test("a job's location is its record's, its kind and its settings as used, without its name", () => {
  expect(recordedAt(RECORD)).toBe("gpu");
  expect(recorded(RECORD)).toEqual({ kind: "slurm", partition: "gpu", cpus: 8, gpus: null, mem: null, time_minutes: 120, extra: [] });
  expect(asBefore("gpu")).toBe("Runs at gpu, as before");
});

test("a tool installed at another version than the job ran with is said so, a tool without one too", () => {
  expect(upgraded("imgtool", "1.3", "1.2")).toBe("imgtool is 1.3 now; the job ran with 1.2.");
  expect(upgraded("imgtool", null, "1.2")).toBe("imgtool is without a version now; the job ran with 1.2.");
  expect(upgraded("imgtool", "1.3", null)).toBe("imgtool is 1.3 now; the job ran without a version.");
});

test("a clone says it makes a new job, and where its project no longer has the job's location, which is chosen instead", () => {
  expect(filledFrom("20261119-140212-8c97")).toBe(
    "Filled from job 20261119-140212-8c97: launching makes a new job, and that one stays as it is.",
  );
  expect(moved("holiday", "gpu", "here")).toBe("holiday no longer has the location gpu: here is chosen.");
});

test("a clone's foot starts with no name, at the job's location, its values that differ from a project's as that location's changes, none where the project saves it as another kind", () => {
  const slurm = (patch: { [key: string]: JsonValue }) =>
    ({ kind: "slurm", partition: "gpu", cpus: 4, gpus: null, mem: null, time_minutes: null, extra: [], ...patch }) as never;
  const list = projects({
    projects: {
      holiday: { format: 1, roots: [], locations: { gpu: slurm({}), here: { kind: "local" } }, defaults: {} },
      same: { format: 1, roots: [], locations: { gpu: slurm({ cpus: 8, time_minutes: 120 }) }, defaults: {} },
      other: { format: 1, roots: [], locations: { gpu: { kind: "ssh", host: "gpu1" } }, defaults: {} },
      // Another kind with the same setting names as the job's.
      queued: {
        format: 1,
        roots: [],
        locations: { gpu: { kind: "pbs", partition: "gpu", cpus: 4, gpus: null, mem: null, time_minutes: null, extra: [] } },
        defaults: {},
      },
      default: { format: 1, roots: [], locations: { here: { kind: "local" } }, defaults: {} },
      ["__proto__"]: { format: 1, roots: [], locations: { gpu: slurm({ cpus: 2 }) }, defaults: {} },
    } as never,
  });
  const foot = cloneFoot(RECORD, list);
  const sent = (project: string) =>
    changed("gpu", changeable(KINDS, list.projects[project]!.locations["gpu"]!), foot.changes[project]!["gpu"]!).text;

  expect(foot).toMatchObject({ name: "", location: "gpu", key: null, given: false });
  expect(Object.keys(foot.changes)).toEqual(["holiday", "__proto__"]);
  expect(Object.hasOwn(foot.changes, "__proto__")).toBe(true);
  expect(sent("holiday")).toBe('{"cpus":8,"time_minutes":120}');
  expect(sent("__proto__")).toBe('{"cpus":8,"time_minutes":120}');
});

test("a clone's foot takes no change at a location setting that has no box, nor one the job's record does not hold", () => {
  const kinds = {
    slurm: {
      type: "object",
      properties: {
        kind: { const: "slurm" },
        cpus: { type: "integer" },
        token: { type: "string", writeOnly: true },
        mem: { type: "string" },
      },
    },
  };
  const list = projects({
    kinds,
    projects: { holiday: { format: 1, roots: [], locations: { gpu: { kind: "slurm", cpus: 4 } as never }, defaults: {}, ai_destructive: false } },
  });
  const record = { ...RECORD, location: { name: "gpu", kind: "slurm", cpus: 4, token: "x" } };

  expect(cloneFoot(record, list).changes).toEqual({});
});

test("an alias matching another setting's Python name does not scramble values or problem placement", () => {
  const inner = {
    a: setting({ keys: ["x"] }),
    b: setting({ keys: ["a"] }),
  };
  const description = described(
    {
      x: { type: "integer", default: 1 },
      a: { type: "integer", default: 2 },
      sub: { $ref: "#/$defs/Sub" },
    },
    {},
    {
      Sub: {
        type: "object",
        properties: {
          x: { type: "integer", default: 1 },
          a: { type: "integer", default: 2 },
        },
      },
    },
  );
  description.settings = {
    a: setting({ keys: ["x"] }),
    b: setting({ keys: ["a"] }),
    sub: setting({ keys: ["sub"], settings: inner }),
  };
  const form = read(description);

  const values = jobValues(form, { a: 20, sub: { a: 30 } });
  expect(values).toEqual(
    new Map<string, JsonValue>([
      ["b", 20],
      ["sub", { a: 30 }],
    ]),
  );
  const set = jobEntries(form, EMPTY, "job", values);
  expect(JSON.parse(given(form, set).text!)).toEqual({ a: 20, sub: { a: 30 } });
  expect(goneKeys(form, { b: 5 })).toEqual(["b"]);
  expect(place(form, set, ["a"])).toEqual({ name: "b", at: "1" });
  expect(place(form, set, ["sub", "a"])).toEqual({ name: "sub", at: "2-f1" });
});

