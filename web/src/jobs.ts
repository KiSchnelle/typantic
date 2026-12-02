// The jobs the page holds, as the server's answers and the stream's events
// change them: newest first, of one project or of all, found by the words of
// their rows, counted by state, the newest 100 of a state shown.

import { STATES, type State, type Summary } from "./types.ts";
import { utc } from "./words.ts";

export const SHOWN = 100;

export const FINAL: ReadonlySet<State> = new Set<State>(["done", "stopped", "failed"]);

// Ids hold the time of the launch first, and no two jobs share one.
function newestFirst(jobs: Summary[]): Summary[] {
  return jobs.sort((a, b) => (a.id < b.id ? 1 : -1));
}

// The jobs with one job's summary in place of its earlier one, or added.
export function upsert(jobs: Summary[], job: Summary): Summary[] {
  return newestFirst([...jobs.filter((each) => each.id !== job.id), job]);
}

export function without(jobs: Summary[], id: string): Summary[] {
  return jobs.filter((each) => each.id !== id);
}

// A change the stream tells: a job's new summary, or a job deleted.
export type Change = { kind: "job"; job: Summary } | { kind: "deleted"; id: string };

export function changed(jobs: Summary[], change: Change): Summary[] {
  return change.kind === "job" ? upsert(jobs, change.job) : without(jobs, change.id);
}

// A job's command as its row shows it: the tool, then the command's words.
export function command(job: Summary): string {
  return [job.app, ...job.words].join(" ");
}

// The marks a row writes beside its command; it writes no other.
const WRITTEN: ReadonlySet<string> = new Set(["service", "destructive"]);

// What a job's row shows, each part as the row writes it: the state, the
// command, the name, the run from the second on, the marks, the state's
// sentence, the project, the location, the AI program that launched its run
// (`by helper`) and when the job was launched.
function shows(job: Summary): (string | null)[] {
  return [
    job.state,
    command(job),
    job.name,
    job.run > 1 ? `run ${job.run}` : null,
    ...job.marks.filter((mark) => WRITTEN.has(mark)),
    job.message,
    job.project,
    typeof job.location === "string" ? job.location : null,
    job.by === null ? null : `by ${job.by}`,
    utc(job.launched),
  ];
}

// The jobs whose row holds a text in one of its parts, or whose id holds it,
// whatever the case, the text trimmed. Every row holds an empty text.
export function matching(jobs: Summary[], text: string): Summary[] {
  const asked = text.trim().toLowerCase();
  if (asked === "") {
    return jobs;
  }
  return jobs.filter((job) =>
    [...shows(job), job.id].some((word) => word !== null && word.toLowerCase().includes(asked)),
  );
}

// The jobs of one project, or every job where none is chosen.
export function ofProject(jobs: Summary[], project: string | null): Summary[] {
  return project === null ? jobs : jobs.filter((job) => job.project === project);
}

// The projects Jobs offers to choose: the served ones in their order, then,
// by name, those only a job or the chosen one names.
export function choices(served: string[], jobs: Summary[], chosen: string | null): string[] {
  const known = new Set(served);
  const more = new Set(jobs.map((job) => job.project));
  if (chosen !== null) {
    more.add(chosen);
  }
  return [...served, ...[...more].filter((name) => !known.has(name)).sort()];
}

export function counts(jobs: Summary[]): Record<State, number> {
  const counted = Object.fromEntries(STATES.map((state) => [state, 0])) as Record<
    State,
    number
  >;
  for (const job of jobs) {
    counted[job.state] += 1;
  }
  return counted;
}

// The rows a state's chip shows, the newest 100 unless all are asked for, and
// how many there are in all.
export function shown(
  jobs: Summary[],
  state: State | null,
  all: boolean,
): { rows: Summary[]; total: number } {
  const chosen = state === null ? jobs : jobs.filter((job) => job.state === state);
  return { rows: all ? chosen : chosen.slice(0, SHOWN), total: chosen.length };
}

// How many jobs of `after` have ended that had not in `before`.
export function ended(before: Summary[], after: Summary[]): number {
  const earlier = new Map(before.map((job) => [job.id, job.state]));
  return after.filter((job) => {
    const was = earlier.get(job.id);
    return FINAL.has(job.state) && (was === undefined || !FINAL.has(was));
  }).length;
}
