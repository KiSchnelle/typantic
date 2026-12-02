// A job's log as the page shows it: read from its last 256 KiB, from where a
// line starts there, and appended to as it grows, its last 2 MB kept in view;
// each line as it was written last, where a carriage return started it again;
// what of it is not shown, why a failed job failed as its tail says, its last
// lines, the tone of each line, and its size.

import type { LogPiece } from "./types.ts";

// How much of a log's end is read when its page opens.
export const TAIL = 256 * 1024;

// The lines of the log's end Overview shows.
export const LAST = 12;

// The log shown: of which run, the byte its text starts at, its text, where
// the next read starts, the log's size when it was read, and how many line
// breaks were dropped from its top since it was opened.
export type Shown = { run: number; start: number; text: string; offset: number; size: number; dropped: number };

const encoder = new TextEncoder();

function bytes(text: string): number {
  return encoder.encode(text).length;
}

// Where a log of `size` bytes is read from: its last 256 KiB.
export function tail(size: number): number {
  return Math.max(0, size - TAIL);
}

// Where a text may be cut: just after a line break, or after a carriage
// return inside a line, which starts the line again.
const CUT = /\n|\r(?!\n)/g;

// The first place from `at` on where a text may be cut; -1 where there is
// none.
function cutFrom(text: string, at: number): number {
  CUT.lastIndex = at;
  const found = CUT.exec(text);
  return found === null ? -1 : found.index + 1;
}

// The log as a piece read from its tail shows it: a piece that starts after
// the log's first byte, from the first place a line starts or starts again.
export function opened(piece: LogPiece): Shown {
  let { text } = piece;
  let start = piece.from;
  const cut = cutFrom(text, 0);
  if (start > 0 && cut >= 0) {
    start += bytes(text.slice(0, cut));
    text = text.slice(cut);
  }
  return kept({ run: piece.run, start, text, offset: piece.offset, size: piece.size, dropped: 0 });
}

// A line as it shows: a carriage return inside it starts it again, so what was
// written after the last one shows; a carriage return that nothing follows on
// the line, before its line break or at the end, only ends it.
function rewritten(line: string): string {
  let end = line.length;
  while (end > 0 && line[end - 1] === "\r") {
    end -= 1;
  }
  return line.slice(line.lastIndexOf("\r", end - 1) + 1, end);
}

// The lines of a text as they show, without the empty one after its last line
// break.
export function lines(text: string): string[] {
  const all = text.split("\n");
  const found = all.at(-1) === "" ? all.slice(0, -1) : all;
  return text.includes("\r") ? found.map(rewritten) : found;
}

const NAMES_ERROR = /\w*(?:Error|Exception):|\bERROR\b|\bCRITICAL\b/;

// Why a failed job failed, as its log's end says: the last line that names an
// error, with the indented lines under it; null where no line names one.
export function why(text: string): string[] | null {
  const all = lines(text);
  for (let at = all.length - 1; at >= 0; at -= 1) {
    if (NAMES_ERROR.test(all[at]!)) {
      const under = all.slice(at + 1);
      const indented = under.findIndex((line) => !/^[ \t]/.test(line));
      return [all[at]!, ...(indented < 0 ? under : under.slice(0, indented))];
    }
  }
  return null;
}

// A size as the page writes it: in bytes, KB or MB of 1,024.
export function sized(size: number): string {
  if (size < 1024) {
    return `${size} B`;
  }
  return size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB` : `${(size / 1024 / 1024).toFixed(1)} MB`;
}

// The address that downloads a job's whole log.
export function download(id: string): string {
  return `/api/file?job=${encodeURIComponent(id)}&place=job&path=job.log&download=1`;
}

// How much of a log's text stays in view as it grows.
export const VIEW = 2 * 1024 * 1024;

// How often the log of a job that runs is read on, while the tab is visible.
export const EVERY = 1_500;

// The log with its first lines dropped to keep its last 2 MB in view, from
// where a line starts or starts again, the bytes and the line breaks it drops
// counted.
export function kept(shown: Shown): Shown {
  let over = bytes(shown.text) - VIEW;
  if (over <= 0) {
    return shown;
  }
  let at = 0;
  let { start, dropped } = shown;
  while (over > 0) {
    const next = cutFrom(shown.text, at);
    const end = next < 0 ? shown.text.length : next;
    const cut = bytes(shown.text.slice(at, end));
    over -= cut;
    start += cut;
    dropped += shown.text[end - 1] === "\n" ? 1 : 0;
    at = end;
  }
  return { ...shown, start, dropped, text: shown.text.slice(at) };
}

// The log with the next piece read appended, the last 2 MB kept in view; null
// where the piece is of another run, or does not go on from what is shown:
// the log is then read again from its tail.
export function appended(shown: Shown, piece: LogPiece): Shown | null {
  if (piece.run !== shown.run || piece.from !== shown.offset) {
    return null;
  }
  return kept({ ...shown, text: shown.text + piece.text, offset: piece.offset, size: piece.size });
}

export type Tone = "plain" | "warned" | "failed";

// A line of the log in its tone, and whether the line itself names the tone,
// or keeps that of the line above.
export type Toned = { text: string; tone: Tone; own: boolean };

const FAILS = /ERROR|CRITICAL|Traceback|\w*Error:/;

const INDENTED = /^[ \t]/;

// The tone a line names itself: rose where it holds ERROR, CRITICAL,
// Traceback or …Error:, amber where it holds WARNING, else plain.
function named(line: string): Tone {
  return FAILS.test(line) ? "failed" : line.includes("WARNING") ? "warned" : "plain";
}

// Each line in its tone: the one it names, and a line that starts with a
// space and names none keeps the tone of the line above.
function tones(all: string[]): Toned[] {
  let above: Tone = "plain";
  return all.map((line) => {
    const itself = named(line);
    const tone = itself === "plain" && INDENTED.test(line) ? above : itself;
    above = tone;
    return { text: line, tone, own: itself !== "plain" };
  });
}

// The tone of each line of a text as it shows.
export function toned(text: string): Toned[] {
  return tones(lines(text));
}

// The last `count` lines of a text as they show, each in the tone it has in
// the whole text: toned from the nearest line above them whose tone the lines
// above it do not decide.
export function last(text: string, count: number): Toned[] {
  const all = lines(text);
  let from = Math.max(0, all.length - count);
  while (from > 0 && named(all[from]!) === "plain" && INDENTED.test(all[from]!)) {
    from -= 1;
  }
  return tones(all.slice(from)).slice(-count);
}
