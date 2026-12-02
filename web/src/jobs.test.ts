import { expect, test } from "vitest";
import { job } from "../test/server.ts";
import { changed, choices, command, counts, ended, matching, ofProject, SHOWN, shown, upsert, without } from "./jobs.ts";

const OLD = job({ id: "20261119-120000-aaaa", state: "done" });
const MID = job({ id: "20261119-130000-bbbb", state: "failed" });
const NEW = job({ id: "20261119-140000-cccc", state: "running" });

test("a job's summary is added in its place, newest first, or takes its old one's", () => {
  const added = upsert(upsert(upsert([], MID), NEW), OLD);
  const changed = upsert(added, { ...MID, state: "stopped" });

  expect(added.map((each) => each.id)).toEqual([NEW.id, MID.id, OLD.id]);
  expect(changed.map((each) => [each.id, each.state])).toEqual([
    [NEW.id, "running"],
    [MID.id, "stopped"],
    [OLD.id, "done"],
  ]);
  expect(upsert([NEW, OLD], NEW).map((each) => each.id)).toEqual([NEW.id, OLD.id]);
});

test("a deleted job goes", () => {
  expect(without([NEW, MID, OLD], MID.id)).toEqual([NEW, OLD]);
});

test("a change the stream tells takes a job's place or deletes it", () => {
  const ended = { ...NEW, state: "done" as const };

  expect(changed([NEW, OLD], { kind: "job", job: ended })).toEqual([ended, OLD]);
  expect(changed([NEW, OLD], { kind: "deleted", id: OLD.id })).toEqual([NEW]);
});

test("a job's command is its tool and its command's words", () => {
  expect(command(job({ app: "imgtool", words: ["clean", "up"] }))).toBe("imgtool clean up");
});

test("a find keeps the jobs whose row holds its text in one of its parts, as the row writes it, or whose id does", () => {
  const listed = [
    job({
      id: "20261119-140000-0001",
      name: "Holiday day 16",
      run: 2,
      marks: ["service", "file_only"],
      project: "holiday",
      location: "gpu",
      message: "on node12 since 14:00",
    }),
    job({
      id: "20261119-130000-0002",
      words: ["wait"],
      state: "failed",
      marks: ["destructive", "hidden"],
      location: null,
      message: "exit status 1",
      launched: "2026-11-19T13:58:00Z",
    }),
  ];
  const kept = (text: string) => matching(listed, text).map((each) => each.id.slice(-1));

  expect(
    [
      "RUNNING",
      "imgtool resize",
      "DAY 16",
      "run 2",
      "service",
      "node12",
      "holiday",
      "GPU",
      "2026-11-19 14:02 UTC",
      "140000",
    ].map(kept),
  ).toEqual([["1"], ["1"], ["1"], ["1"], ["1"], ["1"], ["1"], ["1"], ["1"], ["1"]]);
  expect(["failed", "imgtool wait", "Destructive", "Status", "default", "13:58", "-0002"].map(kept)).toEqual(
    [["2"], ["2"], ["2"], ["2"], ["2"], ["2"], ["2"]],
  );
  expect(kept("2026-11-19")).toEqual(["1", "2"]);
  expect(kept("  Wait  ")).toEqual(["2"]);
  expect(["run 1", "file_only", "hidden", "14:02:12", "T13:58", "here", "resize holiday"].map(kept)).toEqual(
    [[], [], [], [], [], [], []],
  );
  expect(kept("")).toEqual(["1", "2"]);
  expect(kept("   ")).toEqual(["1", "2"]);
});

test("a find takes the AI program that launched a job as the row writes it, its name alone too", () => {
  const listed = [
    job({ id: "20261119-140000-0001", by: "helper", message: "on login1 since 14:00" }),
    job({ id: "20261119-130000-0002", by: null, message: "on login1 since 13:00" }),
  ];
  const kept = (text: string) => matching(listed, text).map((each) => each.id.slice(-1));

  expect(["helper", "by helper", "BY HELPER", " by helper "].map(kept)).toEqual([["1"], ["1"], ["1"], ["1"]]);
  expect(["by other", "null", "by null", "helper ·"].map(kept)).toEqual([[], [], [], []]);
});

test("a project's jobs are exactly its own, and every job where none is chosen", () => {
  const listed = [
    job({ id: "3", project: "holiday" }),
    job({ id: "2", project: "holiday day" }),
    job({ id: "1", project: "Holiday" }),
  ];

  expect(ofProject(listed, "holiday").map((each) => each.id)).toEqual(["3"]);
  expect(ofProject(listed, null)).toEqual(listed);
  expect(ofProject(listed, "gone")).toEqual([]);
});

test("the projects to choose are the served ones in their order, then by name those a job or the choice names", () => {
  const listed = [job({ project: "zoo" }), job({ project: "default" }), job({ project: "attic" }), job({ project: "zoo" })];

  expect(choices(["default", "holiday"], listed, null)).toEqual(["default", "holiday", "attic", "zoo"]);
  expect(choices(["default", "holiday"], listed, "gone")).toEqual(["default", "holiday", "attic", "gone", "zoo"]);
  expect(choices(["default", "holiday"], [], "holiday")).toEqual(["default", "holiday"]);
  expect(choices([], [], null)).toEqual([]);
});

test("the jobs are counted by state, each state named", () => {
  expect(counts([NEW, MID, OLD, job({ id: "x", state: "done" })])).toEqual({
    queued: 0,
    running: 1,
    done: 2,
    stopped: 0,
    failed: 1,
  });
});

test("a state's chip shows the newest 100 of it, or all", () => {
  const many = Array.from({ length: SHOWN + 5 }, (_, index) =>
    job({ id: `${1000 + index}`, state: index % 2 ? "done" : "failed" }),
  );

  expect(shown(many, null, false)).toEqual({ rows: many.slice(0, SHOWN), total: 105 });
  expect(shown(many, null, true).rows).toEqual(many);
  expect(shown(many, "done", false).total).toBe(52);
  expect(shown(many, "done", false).rows.every((each) => each.state === "done")).toBe(true);
});

test("the jobs that ended between two readings are counted", () => {
  const before = [NEW, job({ id: "q", state: "queued" }), OLD];
  const after = [
    { ...NEW, state: "done" as const },
    job({ id: "q", state: "running" }),
    OLD,
    job({ id: "late", state: "failed" }),
    job({ id: "fresh", state: "queued" }),
  ];

  expect(ended(before, after)).toBe(2);
  expect(ended(after, after)).toBe(0);
});
