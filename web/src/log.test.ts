import { expect, test } from "vitest";
import { appended, download, EVERY, kept, last, LAST, lines, opened, sized, tail, TAIL, toned, VIEW, why } from "./log.ts";

test("a log is read from its last 256 KiB", () => {
  expect(TAIL).toBe(256 * 1024);
  expect([tail(0), tail(TAIL), tail(TAIL + 10)]).toEqual([0, 0, 10]);
});

test("a piece read from inside a line shows from the next whole line, its bytes counted", () => {
  expect(opened({ run: 2, from: 10, offset: 40, size: 40, text: "ße end\nnext line\n" })).toEqual({
    run: 2,
    start: 18,
    text: "next line\n",
    offset: 40,
    size: 40,
    dropped: 0,
  });
  expect(opened({ run: 1, from: 0, offset: 9, size: 9, text: "whole\nmore" })).toMatchObject({ start: 0, text: "whole\nmore" });
  expect(opened({ run: 1, from: 5, offset: 9, size: 9, text: "no end" })).toMatchObject({ start: 5, text: "no end" });
});

test("a text's lines leave out the empty one after its last line break", () => {
  expect(lines("a\nb\n")).toEqual(["a", "b"]);
  expect(lines("a\nb")).toEqual(["a", "b"]);
  expect(lines("")).toEqual([]);
});

test("why a job failed is the last line that names an error, with the indented lines under it", () => {
  const traceback = 'Traceback (most recent call last):\n  File "run.py", line 1\nRuntimeError: the disk is full\n';

  expect(why(traceback)).toEqual(["RuntimeError: the disk is full"]);
  expect(why("ERROR first\nERROR: a value\n  it is left out\n\tand this\nafter\n")).toEqual([
    "ERROR: a value",
    "  it is left out",
    "\tand this",
  ]);
  expect(why("CRITICAL stop\n  under\n")).toEqual(["CRITICAL stop", "  under"]);
  expect(why("ValueException: odd\n")).toEqual(["ValueException: odd"]);
  expect(why("all is well\nERRORS are words\n")).toBeNull();
});

test("a size is written in bytes, KB or MB of 1,024", () => {
  expect([sized(0), sized(1023), sized(1024), sized(45_056), sized(14_889_779)]).toEqual([
    "0 B",
    "1023 B",
    "1.0 KB",
    "44.0 KB",
    "14.2 MB",
  ]);
});

test("the log downloads whole from the job's place", () => {
  expect(download("20261119-140212-8c97")).toBe(
    "/api/file?job=20261119-140212-8c97&place=job&path=job.log&download=1",
  );
});

test("the log keeps its last 2 MB in view, from a whole line, the bytes and the line breaks it drops counted", () => {
  const line = "x".repeat(1023) + "\n";
  const text = line.repeat(2048 + 3);
  const shown = kept({ run: 1, start: 100, text, offset: 7, size: 9, dropped: 4 });
  const unbroken = "y".repeat(VIEW + 5);

  expect(VIEW).toBe(2 * 1024 * 1024);
  expect([shown.text.length, shown.start, shown.offset, shown.size, shown.dropped]).toEqual([
    2048 * 1024,
    100 + 3 * 1024,
    7,
    9,
    4 + 3,
  ]);
  expect(kept({ run: 1, start: 0, text: "a\n", offset: 0, size: 0, dropped: 0 }).text).toBe("a\n");
  expect(kept({ run: 1, start: 0, text: unbroken, offset: 0, size: 0, dropped: 0 })).toMatchObject({
    text: "",
    start: VIEW + 5,
    dropped: 0,
  });
});

test("a piece that goes on from what is shown is appended; one of another run, or that does not go on, is not", () => {
  const shown = { run: 1, start: 0, text: "a\n", offset: 2, size: 2, dropped: 1 };

  expect(appended(shown, { run: 1, from: 2, offset: 4, size: 4, text: "b\n" })).toEqual({
    run: 1,
    start: 0,
    text: "a\nb\n",
    offset: 4,
    size: 4,
    dropped: 1,
  });
  expect(appended(shown, { run: 2, from: 2, offset: 4, size: 4, text: "b\n" })).toBeNull();
  expect(appended(shown, { run: 1, from: 0, offset: 4, size: 4, text: "a\nb\n" })).toBeNull();
});

test("a line is rose where it holds ERROR, CRITICAL, Traceback or …Error:, amber where it holds WARNING, and one that starts with a space keeps the tone above", () => {
  const text =
    "plain\nWARNING: x\n  under the warning\nTraceback (most recent call last):\n  File \"run.py\"\n" +
    "RuntimeError: y\nERROR z\nCRITICAL w\nafter\n\tafter, tabbed\nError: bare\n";

  expect(toned(text).map(({ tone, own }) => [tone, own])).toEqual([
    ["plain", false],
    ["warned", true],
    ["warned", false],
    ["failed", true],
    ["failed", false],
    ["failed", true],
    ["failed", true],
    ["failed", true],
    ["plain", false],
    ["plain", false],
    ["failed", true],
  ]);
  expect(EVERY).toBe(1_500);
});

test("a carriage return inside a line starts it again, so the line shows what was written last; one that nothing follows only ends it", () => {
  expect(lines("epoch 1\n 10%|#  |\r 20%|## |\r 30%|###|\nsaved\n")).toEqual(["epoch 1", " 30%|###|", "saved"]);
  expect(lines("one\r\ntwo\r\n")).toEqual(["one", "two"]);
  expect(lines("10%\r20%\r")).toEqual(["20%"]);
  expect(lines("kept\r\r\nall\r\r\rgone\n\r\n")).toEqual(["kept", "gone", ""]);
});

test("the tail's first line is cut at its line break or at a carriage return inside it, a carriage return before a line break being the line's end", () => {
  expect(opened({ run: 1, from: 10, offset: 60, size: 60, text: "ße\r 10%\r 20%\nnext\n" })).toMatchObject({
    start: 14,
    text: " 10%\r 20%\nnext\n",
  });
  expect(opened({ run: 1, from: 10, offset: 30, size: 30, text: "end\r\nnext\n" })).toMatchObject({ start: 15, text: "next\n" });
});

test("a last line of more than 2 MB that a progress bar rewrote keeps its last state in view", () => {
  const bar = "\r 10%|#   |".repeat(200_000);
  const shown = kept({ run: 1, start: 0, text: `epoch 1\n${bar}`, offset: 0, size: 0, dropped: 0 });

  expect(lines(shown.text)).toEqual([" 10%|#   |"]);
  expect([shown.dropped, shown.start + shown.text.length, shown.text.length <= VIEW]).toEqual([1, 8 + bar.length, true]);
});

test("why a job failed and the tones are judged on the lines as they show", () => {
  expect(why("RuntimeError: gone\rall is well\n")).toBeNull();
  expect(why("working\rRuntimeError: the disk is full\n")).toEqual(["RuntimeError: the disk is full"]);
  expect(toned("WARNING: 1\rdone\n").map(({ text, tone }) => [text, tone])).toEqual([["done", "plain"]]);
});

test("the last lines of a text are each in the tone they have in the whole text", () => {
  const frames = Array.from({ length: 6 }, (_, at) => `  File "m${at}.py", line ${at}\n    g()\n`).join("");
  const trace = `resizing\nTraceback (most recent call last):\n${frames}RuntimeError: the disk is full\n`;

  expect(last(trace, LAST)).toEqual(toned(trace).slice(-LAST));
  expect(last(trace, LAST).map(({ tone }) => tone)).toEqual(Array(LAST).fill("failed"));
  expect(last("one\n  two\n", LAST)).toEqual(toned("one\n  two\n"));
  expect(last("a\nb\nc\n", 2).map(({ text }) => text)).toEqual(["b", "c"]);
});
