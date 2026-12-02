import { expect, test } from "vitest";
import { row, tool } from "../test/server.ts";
import { found, listed, offered, paragraphs, served, summary } from "./commands.ts";

const TOOLS = [
  tool({
    commands: [
      row(["resize"], { help: "Resize every image in a folder." }),
      row(["wait"], { help: "Wait until the time is up.", marks: ["service"] }),
      row(["clean", "up"], { help: "Delete the resized images.", marks: ["destructive"] }),
      row(["secret"], { marks: ["hidden"] }),
      row(["train"], { error: "a setting cannot be described" }),
    ],
  }),
  tool({ name: "sorter", distribution: "sorter", commands: [row(["order"], { help: "Sort the files by date." })] }),
  tool({ name: "unusable", distribution: "unusable", commands: [row(["x"], { error: "no" })] }),
  tool({ name: "brokentool", distribution: "brokentool", error: "describe ended with status 1", commands: [] }),
];

// The commands a list keeps, as tool and words.
function names(lists: ReturnType<typeof offered>): string[] {
  return lists.flatMap(({ tool, rows }) => rows.map((each) => [tool.name, ...each.words].join(" ")));
}

test("a hidden command is listed nowhere", () => {
  expect(listed(row(["secret"], { marks: ["hidden"] }))).toBe(false);
  expect(listed(row(["wait"], { marks: ["service"] }))).toBe(true);
});

test("New job offers the commands that can be used, by tool, and no tool without one", () => {
  const all = offered(TOOLS);

  expect(all.map(({ tool }) => tool.name)).toEqual(["imgtool", "sorter"]);
  expect(names(all)).toEqual(["imgtool resize", "imgtool wait", "imgtool clean up", "sorter order"]);
});

test("a find keeps the commands whose tool's name, words or help hold its text, or the tool's name and words written together, whatever the case", () => {
  const all = offered(TOOLS);
  const kept = (text: string) => names(found(all, text));

  expect(kept("SORTER")).toEqual(["sorter order"]);
  expect(kept("clean up")).toEqual(["imgtool clean up"]);
  expect(kept("imgtool resize")).toEqual(["imgtool resize"]);
  expect(kept(" Imgtool Clean Up ")).toEqual(["imgtool clean up"]);
  expect(kept("tool clean")).toEqual(["imgtool clean up"]);
  expect(kept("imgtool order")).toEqual([]);
  expect(kept("imgtool  resize")).toEqual([]);
  expect(kept("image")).toEqual(["imgtool resize", "imgtool clean up"]);
  expect(kept("  Wait ")).toEqual(["imgtool wait"]);
  expect(kept("by date")).toEqual(["sorter order"]);
  expect(found(all, "date").map(({ tool }) => tool.name)).toEqual(["sorter"]);
  expect(kept("resizee")).toEqual([]);
  expect(found(all, "")).toBe(all);
  expect(found(all, "   ")).toBe(all);
});

// A command's docstring of several paragraphs, as the server serves its help.
const MONITOR = [
  "Read a sensor until stopped.",
  "",
  "The readings are printed once per interval,",
  "  each on its line.",
  "",
  "   ",
  "Attributes:",
  "    sensor: Which sensor.",
  "    interval_s: Seconds between reads.",
  "",
].join("\n");

test("a command's help as a list shows it is its first paragraph on one line, and its paragraphs keep their lines", () => {
  expect(summary(MONITOR)).toBe("Read a sensor until stopped.");
  expect(summary("Read a sensor\n  until  stopped.\n\nMore.")).toBe("Read a sensor until stopped.");
  expect(summary("")).toBe("");
  expect(paragraphs(MONITOR)).toEqual([
    "Read a sensor until stopped.",
    "The readings are printed once per interval,\n  each on its line.",
    "Attributes:\n    sensor: Which sensor.\n    interval_s: Seconds between reads.",
  ]);
  expect(paragraphs("")).toEqual([]);
});

test("a find looks in the first paragraph of a command's help, as the list shows it, and not in the rest", () => {
  const all = offered([tool({ name: "labtool", distribution: "labtool", commands: [row(["monitor"], { help: MONITOR })] })]);

  expect(names(found(all, "sensor until"))).toEqual(["labtool monitor"]);
  expect(names(found(all, "interval_s"))).toEqual([]);
});

test("Tools counts the commands of a tool New job offers, and names those a list would show that cannot be used", () => {
  const said = TOOLS.map((each) => {
    const { offered: count, unusable } = served(each);
    return [each.name, count, unusable.map((row) => row.words.join(" "))];
  });

  expect(said).toEqual([
    ["imgtool", 3, ["train"]],
    ["sorter", 1, []],
    ["unusable", 0, ["x"]],
    ["brokentool", 0, []],
  ]);
  expect(served(tool({ commands: [row(["y"], { error: "no", marks: ["hidden"] })] })).unusable).toEqual([]);
});
