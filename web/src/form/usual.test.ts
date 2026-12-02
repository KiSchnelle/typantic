import { expect, test } from "vitest";
import type { Kept } from "./state.ts";
import { asKept, keptAs, keptBody, keptElsewhere, keptLeft } from "./usual.ts";
import type { Project } from "../types.ts";

const HOLIDAY: Project = {
  format: 1,
  roots: ["/home/ana/photos"],
  locations: { here: { kind: "local", setup: [] } },
  defaults: { "imgtool thumbs": { size: 64 }, "imgtool resize": { width: 800, out: "small" }, "imgtool wait": { seconds: 5 } },
  ai_destructive: false,
};

test("the project is written whole, the command's usual values replaced in their place, each as typed", () => {
  const text = keptBody(HOLIDAY, "imgtool resize", [
    { key: "width", text: "1024.0" },
    { key: "folder", text: '"/data/in"' },
  ]);

  expect(text).toBe(
    '{"format":1,"roots":["/home/ana/photos"],"locations":{"here":{"kind":"local","setup":[]}},"defaults":' +
      '{"imgtool thumbs":{"size":64},"imgtool resize":{"width":1024.0,"folder":"/data/in"},"imgtool wait":{"seconds":5}},' +
      '"ai_destructive":false}',
  );
});

test("a command without usual values gets them after the others, and none kept take a command's out", () => {
  const added = JSON.parse(keptBody(HOLIDAY, "imgtool fail", [{ key: "code", text: "3" }]));
  const taken = JSON.parse(keptBody(HOLIDAY, "imgtool resize", []));

  expect(Object.keys(added.defaults)).toEqual(["imgtool thumbs", "imgtool resize", "imgtool wait", "imgtool fail"]);
  expect(added.defaults["imgtool fail"]).toEqual({ code: 3 });
  expect(taken.defaults).toEqual({ "imgtool thumbs": { size: 64 }, "imgtool wait": { seconds: 5 } });
  expect(JSON.parse(keptBody(HOLIDAY, "imgtool fail", [])).defaults).toEqual(HOLIDAY.defaults);
});

test("a problem at the command's usual values is placed as the form's own; any other keeps its path", () => {
  const problems = [
    { path: ["defaults", "imgtool resize", "width"], kind: "unknown_key", message: "no setting is read under this key" },
    { path: ["defaults", "imgtool thumbs", "size"], kind: "unknown_key", message: "no setting is read under this key" },
    { path: ["roots", 0], kind: "relative_root", message: "a root is an absolute path" },
  ];

  expect(asKept(problems, "imgtool resize").map((each) => each.path)).toEqual([
    ["width"],
    ["defaults", "imgtool thumbs", "size"],
    ["roots", 0],
  ]);
});

test("once kept, the values typed are let go and the project's usual values there are no longer reset", () => {
  const kept: Kept = {
    typed: { width: { kind: "text", text: "1024" }, out: { kind: "text", text: "big" } },
    cleared: { holiday: ["width", "folder"], default: ["width"] },
  };

  expect(keptAs(kept, "holiday", ["width"])).toEqual({
    typed: { out: { kind: "text", text: "big" } },
    cleared: { holiday: ["folder"], default: ["width"] },
  });
  expect(keptAs({ typed: {}, cleared: {} }, "holiday", ["width"])).toEqual({ typed: {}, cleared: { holiday: [] } });
});

test("kept after the form was left, a value typed again since stays typed, and the others are let go", () => {
  const sent: Kept = { typed: { width: { kind: "text", text: "1024" }, out: { kind: "text", text: "big" } }, cleared: {} };
  const stored: Kept = { typed: { width: { kind: "text", text: "640" }, out: { kind: "text", text: "big" } }, cleared: { holiday: ["folder"] } };

  expect(keptLeft(stored, sent, "holiday", ["width", "out", "folder"])).toEqual({
    typed: { width: { kind: "text", text: "640" } },
    cleared: { holiday: [] },
  });
});

test("values kept for a project the form does not show leave what is typed, and only that project's resets there go", () => {
  const typed: Kept["typed"] = { width: { kind: "text", text: "1024" }, out: { kind: "text", text: "big" } };
  const kept: Kept = { typed, cleared: { holiday: ["width", "folder"], default: ["width"] } };

  expect(keptElsewhere(kept, "holiday", ["width"])).toEqual({
    typed,
    cleared: { holiday: ["folder"], default: ["width"] },
  });
  expect(keptElsewhere({ typed, cleared: {} }, "holiday", ["width"])).toEqual({ typed, cleared: { holiday: [] } });
});

