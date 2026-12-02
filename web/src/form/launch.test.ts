import { afterEach, expect, test, vi } from "vitest";
import { job } from "../../test/server.ts";
import { KINDS } from "../../test/server.ts";
import {
  arming,
  BLANK,
  changeable,
  changed,
  changesFor,
  chosen,
  keepFoot,
  keptFoot,
  late,
  launchBody,
  located,
  LOST,
  LOST_AGAIN,
  newKey,
  readFoot,
  saves,
  told,
  withChanges,
  type Foot,
} from "./launch.ts";
import type { Draft } from "./state.ts";
import type { Replaced, Slurm } from "../types.ts";

afterEach(() => {
  window.sessionStorage.clear();
  vi.restoreAllMocks();
});

const GPU: Slurm = {
  kind: "slurm",
  partition: "gpu",
  cpus: 8,
  gpus: null,
  mem: null,
  time_minutes: null,
  extra: [],
  setup: [],
};

test("the tab keeps each command's foot and gives it back; another shape is none", () => {
  const storage = window.sessionStorage;
  const changes = { holiday: { gpu: [["cpus", { kind: "text", text: "16" }]] } } as Foot["changes"];
  keepFoot(storage, "resize", { name: "a long one", location: "gpu", key: "k1", given: true, changes });
  keepFoot(storage, "wait", { name: "", location: null, key: null, given: false, changes: {} });
  storage.setItem("launches", JSON.stringify({ ...JSON.parse(storage.getItem("launches")!), fail: { name: 3 } }));

  expect(readFoot(storage, "resize")).toEqual({ name: "a long one", location: "gpu", key: "k1", given: true, changes });
  expect(readFoot(storage, "wait")).toEqual(BLANK);
  expect(readFoot(storage, "fail")).toEqual(BLANK);
  expect(readFoot(storage, "upload")).toEqual(BLANK);
  for (const odd of [
    { name: "", location: 1, key: null, given: false, changes: {} },
    { name: "", location: null, key: 1, given: false, changes: {} },
    { name: "", location: null, key: null, changes: {} },
    { name: "", location: null, key: "k1", given: "yes", changes: {} },
    { name: "", location: null, key: null, given: false },
    { name: "", location: null, key: null, given: false, changes: { holiday: "x" } },
    { name: "", location: null, key: null, given: false, changes: { holiday: { gpu: "x" } } },
    "x",
  ]) {
    storage.setItem("launches", JSON.stringify({ odd }));
    expect(readFoot(storage, "odd")).toEqual(BLANK);
  }
});

test("a tab whose storage is refused keeps no foot, and reads none", () => {
  const refused = {
    getItem: () => {
      throw new DOMException("refused", "SecurityError");
    },
    setItem: () => {
      throw new DOMException("refused", "SecurityError");
    },
  } as unknown as Storage;

  expect(() => keepFoot(refused, "resize", BLANK)).not.toThrow();
  expect(readFoot(refused, "resize")).toEqual(BLANK);
  expect(readFoot(null, "resize")).toEqual(BLANK);
});

test("a foot the tab keeps is told from none", () => {
  const storage = window.sessionStorage;
  keepFoot(storage, "resize", BLANK);
  storage.setItem("launches", JSON.stringify({ ...JSON.parse(storage.getItem("launches")!), fail: { name: 3 } }));

  expect(keptFoot(storage, "resize")).toEqual(BLANK);
  expect(keptFoot(storage, "fail")).toBeNull();
  expect(keptFoot(storage, "wait")).toBeNull();
});

test("a key is 32 hex digits of the browser's random numbers, new each time", () => {
  const keys = [newKey(), newKey()];

  expect(keys.every((key) => /^[0-9a-f]{32}$/.test(key))).toBe(true);
  expect(keys[0]).not.toBe(keys[1]);
});

test("the location launched at is the one chosen where the project has it, else its first", () => {
  expect(chosen(["gpu", "here"], "here")).toBe("here");
  expect(chosen(["gpu", "here"], "gone")).toBe("gpu");
  expect(chosen(["gpu", "here"], null)).toBe("gpu");
  expect(chosen([], null)).toBeNull();
});

test("a location is named by its kind and what it sets", () => {
  expect(saves(GPU)).toBe("slurm · partition gpu · cpus 8");
  expect(saves({ ...GPU, extra: ["--qos=low", "--exclusive"], gpus: 0 })).toBe(
    "slurm · partition gpu · cpus 8 · gpus 0 · extra --qos=low --exclusive",
  );
  expect(saves({ ...GPU, setup: [". /etc/profile.d/modules.sh", "module load cuda"] })).toBe(
    "slurm · partition gpu · cpus 8 · setup . /etc/profile.d/modules.sh module load cuda",
  );
  expect(saves({ name: "here", kind: "local" })).toBe("local");
  expect(saves({ name: "here", kind: "local", setup: ["module load cuda"] })).toBe("local · setup module load cuda");
  expect(saves({ name: "box", kind: "container", engine: "podman", image: "example/x:1", on: true })).toBe(
    "container · engine podman · image example/x:1 · on true",
  );
});

test("the line beside Runs at: this machine and what it sets, how to run elsewhere while it is alone, or what is saved", () => {
  expect(located({ kind: "local", setup: [] }, false)).toBe("local · this machine");
  expect(located({ kind: "local", setup: [] }, true)).toBe(
    "local · this machine · add a location to the project to run elsewhere",
  );
  expect(located({ kind: "local", setup: ["module load cuda"] }, false)).toBe("local · this machine · setup module load cuda");
  expect(located({ kind: "local", setup: ["module load cuda"] }, true)).toBe(
    "local · this machine · setup module load cuda · add a location to the project to run elsewhere",
  );
  expect(located({ kind: "ssh", host: "node7", setup: [] }, true)).toBe("ssh · host node7");
  expect(located({ kind: "ssh", host: "node7", setup: ["module load cuda"] }, true)).toBe(
    "ssh · host node7 · setup module load cuda",
  );
});

test("a launch's body holds the key, where it runs, the command, the version, the settings and a name", () => {
  const launch = {
    key: "k1",
    project: "holiday",
    location: "gpu",
    changes: null,
    app: "imgtool",
    words: ["resize"],
    version: "1.2",
    given: '{"width":1024.0}',
    name: "a long one",
    overwrite: false,
  };

  expect(launchBody(launch)).toBe(
    '{"key":"k1","project":"holiday","location":"gpu","app":"imgtool","words":["resize"],' +
      '"version":"1.2","given":{"width":1024.0},"name":"a long one"}',
  );
  expect(JSON.parse(launchBody({ ...launch, version: null, given: null, name: "" }))).toEqual({
    key: "k1",
    project: "holiday",
    location: "gpu",
    app: "imgtool",
    words: ["resize"],
    version: null,
  });
  expect(JSON.parse(launchBody({ ...launch, overwrite: true })).overwrite).toBe(true);
  expect(launchBody({ ...launch, overwrite: true }).endsWith(',"name":"a long one","overwrite":true}')).toBe(true);
});

test("an answer says whether the launch started a job, what the tool refused, what the server refused, or none", () => {
  const launched = { job: job(), existing: false, notices: [] };
  const problems = [{ path: ["width"], kind: "k", message: "too narrow" }];

  expect(told({ kind: "ok", value: launched })).toEqual({ kind: "started", launched });
  expect(told({ kind: "out" })).toEqual({ kind: "out" });
  expect(told({ kind: "silent" })).toEqual({ kind: "lost" });
  expect(told({ kind: "refused", status: 422, error: "the tool refuses these settings", problems })).toEqual({
    kind: "problems",
    error: "the tool refuses these settings",
    problems,
  });
  expect(told({ kind: "refused", status: 422, error: "odd" })).toEqual({ kind: "refused", status: 422, error: "odd" });
  expect(told({ kind: "refused", status: 409, error: "imgtool is 1.3 now; the form was prepared for 1.2" })).toEqual({
    kind: "refused",
    status: 409,
    error: "imgtool is 1.3 now; the form was prepared for 1.2",
  });
  const replaced: Replaced[] = [{ kind: "file", setting: "out", path: "/data/out.png", said: "out: the file /data/out.png" }];
  const error = "the launch would replace what is there: out: the file /data/out.png";
  expect(told({ kind: "refused", status: 409, error, replaced })).toEqual({ kind: "replaces", error, replaced });
  expect(told({ kind: "refused", status: 403, error, replaced })).toEqual({ kind: "refused", status: 403, error });
});

test("the band says of a launch answered after its form was left why it was not launched, or that it got no answer", () => {
  expect(late("imgtool resize", { kind: "refused", status: 409, error: "the key k1 launched job x with other settings" })).toBe(
    "imgtool resize was not launched: the key k1 launched job x with other settings.",
  );
  expect(late("imgtool resize", { kind: "problems", error: "the tool refuses these settings", problems: [] })).toBe(
    "imgtool resize was not launched: the tool refuses these settings.",
  );
  expect(late("imgtool resize", { kind: "lost" })).toBe("imgtool resize got no answer to its launch.");
  expect(late("imgtool resize", { kind: "replaces", error: "the launch would replace what is there: out: the file /o", replaced: [] })).toBe(
    "imgtool resize was not launched: the launch would replace what is there: out: the file /o.",
  );
  expect(LOST).toBe("The launch got no answer; launching again starts no second job.");
});

test("the band says of a run again answered after its form was left why it did not run, or that it got no answer", () => {
  expect(late("imgtool resize", { kind: "refused", status: 409, error: "job x is running; only a job that has ended runs again" }, true)).toBe(
    "imgtool resize was not run again: job x is running; only a job that has ended runs again.",
  );
  expect(late("imgtool resize", { kind: "lost" }, true)).toBe("imgtool resize got no answer to its run again.");
  expect(LOST_AGAIN).toBe("The run again got no answer; running it again starts no second run.");
});

test("a destructive command is armed by its words after the tool, or by the tool's name where it has none", () => {
  expect(arming("formtool", ["clear", "out"])).toBe("clear out");
  expect(arming("wipe", [])).toBe("wipe");
});

test("a launch's body carries one job's changes to the location after it, as written", () => {
  const body = launchBody({
    key: "k1",
    project: "holiday",
    location: "gpu",
    changes: '{"time_minutes":120.0}',
    app: "imgtool",
    words: ["resize"],
    version: "1.2",
    given: null,
    name: "",
    overwrite: false,
  });

  expect(body).toBe(
    '{"key":"k1","project":"holiday","location":"gpu","location_changes":{"time_minutes":120.0},' +
      '"app":"imgtool","words":["resize"],"version":"1.2"}',
  );
});

test("one job's changes to a location are its kind's settings, what the project saves as their defaults", () => {
  const fields = changeable(KINDS, GPU);

  expect(fields.map((field) => [field.name, field.fallback])).toEqual([
    ["partition", { kind: "default", value: "gpu" }],
    ["cpus", { kind: "default", value: 8 }],
    ["gpus", { kind: "default", value: null }],
    ["mem", { kind: "default", value: null }],
    ["time_minutes", { kind: "default", value: null }],
    ["extra", { kind: "default", value: [] }],
    ["setup", { kind: "default", value: [] }],
  ]);
  const here = changeable(KINDS, { kind: "local", setup: ["module load cuda"] });
  expect(here.map((field) => [field.name, field.title, field.fallback])).toEqual([
    ["setup", "Before the tool", { kind: "default", value: ["module load cuda"] }],
  ]);
  expect(changeable({}, GPU)).toEqual([]);
});

test("the changes kept for a project's location are those that still fit its settings, and none are kept for none", () => {
  const fields = changeable(KINDS, GPU);
  const number: Draft = { kind: "choice", chosen: "a number", drafts: [["a number", { kind: "text", text: "120" }]] };
  const foot = withChanges(BLANK, "holiday", "gpu", [
    ["time_minutes", number],
    ["host", { kind: "text", text: "node7" }],
    ["cpus", { kind: "check", value: true }],
  ]);
  const two = withChanges(withChanges(foot, "holiday", "other", [["time_minutes", number]]), "work", "gpu", [["cpus", number]]);

  expect(changesFor(foot, "holiday", "gpu", fields)).toEqual([["time_minutes", number]]);
  expect(changesFor(foot, "holiday", "here", fields)).toEqual([]);
  expect(changesFor(foot, "work", "gpu", fields)).toEqual([]);
  expect(changesFor(foot, "constructor", "gpu", fields)).toEqual([]);
  expect(withChanges(two, "holiday", "gpu", []).changes).toEqual({
    holiday: { other: [["time_minutes", number]] },
    work: { gpu: [["cpus", number]] },
  });
  expect(withChanges(two, "work", "gpu", []).changes).toEqual({ holiday: two.changes["holiday"] });
});

test("what a launch sends as one job's changes: what is set, a number as typed, and nothing for nothing", () => {
  const fields = changeable(KINDS, GPU);
  const minutes: Draft = { kind: "choice", chosen: "a number", drafts: [["a number", { kind: "text", text: "120.0" }]] };

  expect(changed("gpu", fields, [["time_minutes", minutes]])).toEqual({ text: '{"time_minutes":120.0}', unsendable: [] });
  expect(changed("gpu", fields, [])).toEqual({ text: null, unsendable: [] });
});

test("a launch sends no line of setup that is empty or only spaces, and no setup that is then the one saved", () => {
  const line = (text: string): Draft => ({ kind: "text", text });
  const lines = (...texts: string[]): Draft => ({ kind: "rows", rows: texts.map(line) });
  const saved = changeable(KINDS, { kind: "local", setup: ["module load cuda"] });
  const none = changeable(KINDS, GPU);

  expect(changed("here", saved, [["setup", lines("", "module load cuda", "  ", "module load mpi")]]).text).toBe(
    '{"setup":["module load cuda","module load mpi"]}',
  );
  expect(changed("here", saved, [["setup", lines("module load cuda", " ")]]).text).toBeNull();
  expect(changed("here", saved, [["setup", lines("")]]).text).toBe('{"setup":[]}');
  expect(changed("gpu", none, [["setup", lines("", "\t")]]).text).toBeNull();
  expect(changed("gpu", none, [["setup", lines("", "  module load cuda ")]]).text).toBe('{"setup":["  module load cuda "]}');
  expect(changed("gpu", none, [["extra", lines("")]]).text).toBe('{"extra":[""]}');
});

test("a change that cannot be sent is named after its location, at its box", () => {
  const fields = changeable(KINDS, GPU);
  const cpus: Draft = { kind: "choice", chosen: "a number", drafts: [["a number", { kind: "text", text: "0,5" }]] };

  expect(changed("gpu", fields, [["cpus", cpus]])).toEqual({
    text: null,
    unsendable: [{ at: "c-1-k", label: "gpu, Cpus", said: ": 0,5 is not a number" }],
  });
});
