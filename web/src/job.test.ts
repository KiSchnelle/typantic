import { expect, test } from "vitest";
import { job } from "../test/server.ts";
import { deletes, empty, gone, NO_RESULT, NO_SETTING, NONE, pairs, runsAt, spaced, times } from "./job.ts";

const FOLDER = "/home/ana/.X/jobs/20261119-140212-8c97";

test("a JSON value is written on one line, a space after each colon and comma", () => {
  expect(spaced({ folder: "/data/in", width: 640, sizes: [1, 2], on: true, none: null })).toBe(
    '{"folder": "/data/in", "width": 640, "sizes": [1, 2], "on": true, "none": null}',
  );
  expect(spaced([])).toBe("[]");
  expect(spaced({})).toBe("{}");
  expect(spaced("a")).toBe('"a"');
});

test("where a job runs: its location, its kind and its id at a scheduler", () => {
  expect(runsAt(job({ location: "gpu", kind: "slurm", scheduler_id: "98765" }))).toBe("gpu (slurm, job 98765)");
  expect(runsAt(job())).toBe("here (local)");
  expect(runsAt(job({ location: { name: "odd" } }))).toBe('{"name": "odd"} (local)');
});

test("when a job ran: from its launch, to its end, the end's day left out where it is the launch's", () => {
  expect(times(job())).toBe("2026-11-19 14:02 UTC");
  expect(times(job({ ended: "2026-11-19T14:09:40Z" }))).toBe("2026-11-19 14:02 UTC to 14:09 UTC");
  expect(times(job({ ended: "2026-11-20T01:00:00Z" }))).toBe("2026-11-19 14:02 UTC to 2026-11-20 01:00 UTC");
});

test("a result is its key and value pairs, a text as it is and anything else as JSON; no object is none", () => {
  expect(pairs({ images: 3, note: "kept", counts: { warnings: 1 } })).toEqual([
    ["images", "3"],
    ["note", "kept"],
    ["counts", '{"warnings": 1}'],
  ]);
  expect([pairs(null), pairs(3), pairs([1])]).toEqual([null, null, null]);
});

test("settings given hold nothing where there are none or they are an empty object", () => {
  expect([empty(null), empty({}), empty({ width: 1 }), empty([]), empty(0)]).toEqual([true, true, false, false, false]);
});

test("a delete's line names what it deletes, the outputs inside the job's folder, those it keeps, and the stop first", () => {
  const job = { place: "job", path: FOLDER };
  const inside = (key: string) => ({ place: `output:${key}`, path: `${FOLDER}/${key}` });

  expect(deletes([job], true)).toBe(`Deletes ${FOLDER} and all in it.`);
  expect(deletes([job, inside("out"), { place: "output:out2", path: "/data/lab/resized" }], false)).toBe(
    `Deletes ${FOLDER} and all in it, out included. Keeps /data/lab/resized (out2, outside it). ` +
      "It is stopped first; this takes up to a minute.",
  );
  expect(
    deletes(
      [
        job,
        inside("a"),
        inside("b"),
        { place: "output:here", path: FOLDER },
        { place: "output:c", path: "/c" },
        { place: "output:d", path: `${FOLDER}x/d` },
      ],
      true,
    ),
  ).toBe(`Deletes ${FOLDER} and all in it, a, b and here included. Keeps /c (c, outside it) and ${FOLDER}x/d (d, outside it).`);
  expect(deletes([], true)).toBe("Deletes  and all in it.");
});

test("the sentences of what a job's page has not", () => {
  expect(gone("20261119-140212-8c97")).toBe("No job 20261119-140212-8c97 here: it was deleted, or never was.");
  expect([NONE, NO_RESULT, NO_SETTING]).toEqual([
    "none: the command returned nothing",
    "No result yet.",
    "No setting was given: the command ran with its defaults.",
  ]);
});
