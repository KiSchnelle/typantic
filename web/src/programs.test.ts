import { expect, test } from "vitest";
import { job } from "../test/server.ts";
import { boxed, differs, headLine, lastLaunch, replaced, sending, without, wrong } from "./programs.ts";
import type { AiProgram } from "./types.ts";

const HELPER: AiProgram = {
  name: "helper",
  per_minute: 6,
  at_once: 4,
  added: "2026-11-22",
  key: "Hq3vR8mWbT2nYx0sPq4Lc7Ja",
};
const OTHER: AiProgram = {
  name: "other",
  per_minute: 20,
  at_once: 20,
  added: "2026-11-20",
  key: "p0WdK5zNe9gUi3oLh6Vb1Ms_",
};

test("an AI program's last launch is the latest of its jobs the page holds: none yet while they are on their way, never where none is its", () => {
  const jobs = [
    job({ id: "20261122-091207-aaaa", by: "helper", launched: "2026-11-22T09:12:07Z" }),
    job({ id: "20261122-093000-bbbb", by: null, launched: "2026-11-22T09:30:00Z" }),
    job({ id: "20261122-080000-cccc", by: "helper", launched: "2026-11-22T08:00:00Z" }),
    job({ id: "20261122-095000-dddd", by: "other", launched: "2026-11-22T09:50:00Z" }),
  ];

  expect(lastLaunch(null, "helper")).toBeUndefined();
  expect(lastLaunch([], "helper")).toBeNull();
  expect(lastLaunch(jobs, "helper")).toBe("2026-11-22T09:12:07Z");
  expect(lastLaunch([...jobs].reverse(), "helper")).toBe("2026-11-22T09:12:07Z");
  expect(lastLaunch(jobs, "nobody")).toBeNull();
});

test("a row's grey line says when it was added and when it last launched a job, in UTC; the day alone while the jobs are on their way", () => {
  expect(headLine(HELPER, "2026-11-22T09:12:07Z")).toBe("added 2026-11-22 · last launched a job 2026-11-22 09:12 UTC");
  expect(headLine(OTHER, null)).toBe("added 2026-11-20 · never launched a job");
  expect(headLine(HELPER, undefined)).toBe("added 2026-11-22");
});

test("a box that cannot be sent says why, in this order: empty, no number, not whole, below 1, above 1,000,000", () => {
  expect(
    [
      "",
      "  ",
      "0,5",
      "x",
      "06",
      ".5",
      "2.5",
      "1e-1",
      "1000000.5",
      "0",
      "-3",
      "-0",
      "-2000000",
      "1000001",
      " 2000000 ",
      "1e19",
      "1000000000000000000000",
      "1.5e6",
    ].map(wrong),
  ).toEqual([
    " is empty",
    " is empty",
    ": 0,5 is not a number",
    ": x is not a number",
    ": 06 is not a number",
    ": .5 is not a number",
    ": 2.5 is not a whole number",
    ": 1e-1 is not a whole number",
    ": 1000000.5 is not a whole number",
    ": 0 is below 1",
    ": -3 is below 1",
    ": -0 is below 1",
    ": -2000000 is below 1",
    ": 1000001 is above 1,000,000",
    ": 2000000 is above 1,000,000",
    ": 1e19 is above 1,000,000",
    ": 1000000000000000000000 is above 1,000,000",
    ": 1.5e6 is above 1,000,000",
  ]);
  expect(["1", " 20 ", "1.0", "1e2", "1000000", "1e6"].map(wrong)).toEqual([null, null, null, null, null, null]);
});

test("a row's save sends both limits as typed, trimmed, or says which box cannot be sent, in its own label", () => {
  expect(sending({ per_minute: " 20", at_once: "20 " })).toEqual({ kind: "body", text: '{"per_minute":20,"at_once":20}' });
  expect(sending({ per_minute: "1e1", at_once: "4" })).toEqual({ kind: "body", text: '{"per_minute":1e1,"at_once":4}' });
  expect(sending({ per_minute: "", at_once: "4" })).toEqual({ kind: "wrong", said: { per_minute: "Launches a minute is empty" } });
  expect(sending({ per_minute: "0,5", at_once: "0" })).toEqual({
    kind: "wrong",
    said: { per_minute: "Launches a minute: 0,5 is not a number", at_once: "Jobs not yet ended: 0 is below 1" },
  });
  expect(sending({ per_minute: "6", at_once: "2.5" })).toEqual({
    kind: "wrong",
    said: { at_once: "Jobs not yet ended: 2.5 is not a whole number" },
  });
  expect(sending({ per_minute: "1e19", at_once: "1000000000000000000000" })).toEqual({
    kind: "wrong",
    said: {
      per_minute: "Launches a minute: 1e19 is above 1,000,000",
      at_once: "Jobs not yet ended: 1000000000000000000000 is above 1,000,000",
    },
  });
  expect(sending({ per_minute: "1000000", at_once: "4" })).toEqual({ kind: "body", text: '{"per_minute":1000000,"at_once":4}' });
});

test("a row differs from its saved limits where a box holds another number, or none", () => {
  expect(boxed(HELPER)).toEqual({ per_minute: "6", at_once: "4" });
  expect(differs(HELPER, boxed(HELPER))).toBe(false);
  expect(differs(HELPER, { per_minute: " 6.0 ", at_once: "4" })).toBe(false);
  expect(differs(HELPER, { per_minute: "7", at_once: "4" })).toBe(true);
  expect(differs(HELPER, { per_minute: "6", at_once: "5" })).toBe(true);
  expect(differs(HELPER, { per_minute: "", at_once: "4" })).toBe(true);
});

test("the list with an entry replaced in its place, and without one", () => {
  const changed = { ...HELPER, per_minute: 20 };

  expect(replaced([HELPER, OTHER], changed)).toEqual([changed, OTHER]);
  expect(replaced([OTHER], changed)).toEqual([OTHER]);
  expect(without([HELPER, OTHER], "helper")).toEqual([OTHER]);
  expect(without([HELPER, OTHER], "nobody")).toEqual([HELPER, OTHER]);
});
