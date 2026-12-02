// The AI programs Tools lists: when each last launched a job of those the page
// holds, the grey line of its row, what a row's save sends or why a box
// cannot be sent, whether a row differs from its saved limits, and the list
// with an entry replaced or taken out.

import { NUMBER } from "./form/state.ts";
import type { AiProgram, Summary } from "./types.ts";
import { utc } from "./words.ts";

// An AI program's two limits, in the order of their boxes.
export type Limit = "per_minute" | "at_once";

export const LIMITS: readonly Limit[] = ["per_minute", "at_once"];

// Each box's label, the words `ai add` uses for the limit.
export const LABELS: Record<Limit, string> = {
  per_minute: "Launches a minute",
  at_once: "Jobs not yet ended",
};

// What a row's two boxes hold.
export type Boxes = Record<Limit, string>;

// When an AI program last launched a job of the jobs the page holds, as the
// server writes the time: undefined while the jobs are on their way, null
// where none of them is its. A job's `by` names who launched its current run.
export function lastLaunch(jobs: Summary[] | null, name: string): string | null | undefined {
  if (jobs === null) {
    return undefined;
  }
  let last: string | null = null;
  for (const job of jobs) {
    if (job.by === name && (last === null || job.launched > last)) {
      last = job.launched;
    }
  }
  return last;
}

// The grey line of a row's head: the day it was added, and when it last
// launched a job, in UTC; the day alone while the jobs are on their way.
export function headLine(program: AiProgram, last: string | null | undefined): string {
  const added = `added ${program.added}`;
  if (last === undefined) {
    return added;
  }
  return last === null ? `${added} · never launched a job` : `${added} · last launched a job ${utc(last)}`;
}

// The highest a limit may be, as the server takes it.
const HIGHEST = 1_000_000;

// Why a box's text cannot be sent, as the sentence under it says it after the
// box's label: empty, no number, not whole, below 1, above 1,000,000; null
// where it can. The text is read trimmed.
export function wrong(text: string): string | null {
  const number = text.trim();
  if (number === "") {
    return " is empty";
  }
  if (!NUMBER.test(number)) {
    return `: ${number} is not a number`;
  }
  const value = Number(number);
  if (!Number.isInteger(value)) {
    return `: ${number} is not a whole number`;
  }
  if (value < 1) {
    return `: ${number} is below 1`;
  }
  return value > HIGHEST ? `: ${number} is above 1,000,000` : null;
}

// What a row's save sends, each box's text trimmed; or, where a box cannot be
// sent, why, by box.
export type Sending = { kind: "body"; text: string } | { kind: "wrong"; said: Partial<Record<Limit, string>> };

export function sending(boxes: Boxes): Sending {
  const said: Partial<Record<Limit, string>> = {};
  for (const limit of LIMITS) {
    const why = wrong(boxes[limit]);
    if (why !== null) {
      said[limit] = `${LABELS[limit]}${why}`;
    }
  }
  if (Object.keys(said).length > 0) {
    return { kind: "wrong", said };
  }
  return {
    kind: "body",
    text: `{"per_minute":${boxes.per_minute.trim()},"at_once":${boxes.at_once.trim()}}`,
  };
}

// Whether a row's boxes hold other limits than those saved: a box whose
// number is another, or that holds no number.
export function differs(program: AiProgram, boxes: Boxes): boolean {
  return LIMITS.some((limit) => {
    const number = boxes[limit].trim();
    return !NUMBER.test(number) || Number(number) !== program[limit];
  });
}

// The saved limits as the boxes show them until they are edited.
export function boxed(program: AiProgram): Boxes {
  return { per_minute: String(program.per_minute), at_once: String(program.at_once) };
}

// The list with the entry of the same name in place of its earlier one.
export function replaced(programs: AiProgram[], entry: AiProgram): AiProgram[] {
  return programs.map((each) => (each.name === entry.name ? entry : each));
}

// The list without the entry of a name.
export function without(programs: AiProgram[], name: string): AiProgram[] {
  return programs.filter((each) => each.name !== name);
}
