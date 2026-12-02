// A job's page as the page writes it: where the job runs and when, its result
// and its settings, and what a delete removes and keeps.

import { before } from "./form/problems.ts";
import { utc } from "./words.ts";
import type { JsonValue, Place, Summary } from "./types.ts";

export const NONE = "none: the command returned nothing";
export const NO_RESULT = "No result yet.";
export const NO_SETTING = "No setting was given: the command ran with its defaults.";

// The sentence of a job the server has not, or no longer has.
export function gone(id: string): string {
  return `No job ${id} here: it was deleted, or never was.`;
}

// A JSON value on one line, a space after each colon and comma between its
// parts: {"folder": "/data/in", "width": 640}.
export function spaced(value: JsonValue): string {
  if (Array.isArray(value)) {
    return `[${value.map(spaced).join(", ")}]`;
  }
  if (value !== null && typeof value === "object") {
    return `{${Object.entries(value)
      .map(([key, each]) => `${JSON.stringify(key)}: ${spaced(each)}`)
      .join(", ")}}`;
  }
  return JSON.stringify(value);
}

// Where a job runs: its location, its kind and its id at a scheduler,
// `gpu (slurm, job 98765)`.
export function runsAt(job: Summary): string {
  const at = typeof job.location === "string" ? job.location : spaced(job.location);
  const scheduled = job.scheduler_id === null ? "" : `, job ${job.scheduler_id}`;
  return `${at} (${job.kind}${scheduled})`;
}

// When a job ran: from its launch, to its end where it ended, the end's day
// left out where it is the launch's.
export function times(job: Summary): string {
  const started = utc(job.launched);
  if (job.ended === null) {
    return started;
  }
  const ended = utc(job.ended);
  const day = started.slice(0, 11);
  return `${started} to ${ended.startsWith(day) ? ended.slice(11) : ended}`;
}

// A result as key and value pairs, a text as it is and anything else as JSON;
// null where the result is no object.
export function pairs(result: JsonValue): [string, string][] | null {
  if (result === null || typeof result !== "object" || Array.isArray(result)) {
    return null;
  }
  return Object.entries(result).map(([key, value]) => [key, typeof value === "string" ? value : spaced(value)]);
}

// Whether settings given hold nothing to show: none, or an empty object.
export function empty(settings: JsonValue): boolean {
  return (
    settings === null ||
    (typeof settings === "object" && !Array.isArray(settings) && Object.keys(settings).length === 0)
  );
}

function listed(items: string[]): string {
  return items.map((item, at) => `${before(at, items.length)}${item}`).join("");
}

// The line a delete shows before it is done: what it deletes, the outputs
// inside the job's folder with it, the outputs outside it that it keeps, and
// for a job that has not ended, that it is stopped first.
export function deletes(places: Place[], ended: boolean): string {
  const folder = places.find((place) => place.place === "job")?.path ?? "";
  const inside: string[] = [];
  const outside: string[] = [];
  for (const { place, path } of places) {
    if (!place.startsWith("output:")) {
      continue;
    }
    const key = place.slice("output:".length);
    if (path === folder || path.startsWith(`${folder}/`)) {
      inside.push(key);
    } else {
      outside.push(`${path} (${key}, outside it)`);
    }
  }
  const with_ = inside.length === 0 ? "" : `, ${listed(inside)} included`;
  const kept = outside.length === 0 ? "" : ` Keeps ${listed(outside)}.`;
  const stopped = ended ? "" : " It is stopped first; this takes up to a minute.";
  return `Deletes ${folder} and all in it${with_}.${kept}${stopped}`;
}
