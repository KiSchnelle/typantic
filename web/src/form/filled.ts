// A form filled from a job: the values the job was given, each under the
// setting that reads it; the form's entries, what was typed first, then the
// job's values; what differs between what the form sends and what the job was
// given, as the line that names it writes it, the settings the tool no longer
// has among them; and the body of a run again, which carries the settings only
// where the form changes one, so that a job run again unedited keeps what it
// was given exactly, or while its key waits after a run again that carried
// them, so that the server refuses a press that differs from it.

import { given, shown } from "./body.ts";
import { changeable, type Foot } from "./launch.ts";
import { before } from "./problems.ts";
import { same, type Form } from "./read.ts";
import { EMPTY, fill, filledIn, type Draft, type Entry, type Kept } from "./state.ts";
import type { JobRecord, JsonValue, Location, ProjectList } from "../types.ts";

// The name a form filled from a job keeps its resets under.
export const FILLED = "job";

// The sentence that heads the form that runs a job again.
export const RUNS_AGAIN = "Runs this job again in its folder: its log, status and result are replaced; files it wrote stay.";

const JSON_TOKEN = /"(?:\\.|[^"\\])*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null|[{}[\],:]/g;

// Parse valid JSON while keeping integers beyond MAX_SAFE_INTEGER as BigInt.
function parseExact(text: string): JsonValue {
  const tokens = text.match(JSON_TOKEN)!;
  let at = 0;
  const read = (): unknown => {
    const token = tokens[at++]!;
    if (token === "[") {
      const items: unknown[] = [];
      if (tokens[at] !== "]") {
        do {
          items.push(read());
        } while (tokens[at] === "," && ++at);
      }
      at += 1;
      return items;
    }
    if (token === "{") {
      const map: Record<string, unknown> = Object.create(null) as Record<string, unknown>;
      if (tokens[at] !== "}") {
        do {
          const key = JSON.parse(tokens[at++]!) as string;
          at += 1;
          map[key] = read();
        } while (tokens[at] === "," && ++at);
      }
      at += 1;
      return map;
    }
    if (/^-?\d+$/.test(token)) {
      const num = Number(token);
      return Number.isSafeInteger(num) ? num : BigInt(token);
    }
    return JSON.parse(token) as unknown;
  };
  return read() as JsonValue;
}

// The values a job was given, by the name of the setting that reads each: for
// a command whose settings are one value, that value; else, for each setting
// with a box, the value under the first of its keys the job's settings hold
// among their own names. A secret has no box and takes none, as no secret is
// given to a job; a setting with a box that holds one, a nested model with a
// secret inside, takes what the job was given there, which its box fills
// without the secret.
export function jobValues(form: Form, settings: JsonValue): Map<string, JsonValue> {
  const found = new Map<string, JsonValue>();
  const held: { [key: string]: JsonValue } =
    typeof settings === "object" && settings !== null && !Array.isArray(settings) ? settings : {};
  for (const field of form.fields) {
    if (field.control === null) {
      continue;
    }
    if (form.root) {
      found.set(field.name, settings);
      continue;
    }
    const key = field.keys.find((each) => Object.hasOwn(held, each));
    if (key !== undefined) {
      found.set(field.name, held[key]!);
    }
  }
  return found;
}

// Every entry of a form filled from a job: what was typed, else the job's
// value, unless it was reset; the resets are kept under `under`.
export function jobEntries(form: Form, kept: Kept, under: string, values: Map<string, JsonValue>): Map<string, Entry> {
  return filledIn(form, kept, under, "job", (field) => values.get(field.name));
}

// A top-level setting whose value the form sends otherwise than the job was
// given it: each value as Set: writes it, null where it is not given; `gone`
// where the tool no longer has the setting.
export type Change = { label: string; was: string | null; now: string | null; gone?: true };

// What differs, setting by setting in the form's order, between what the form
// sends and what the job was given, each value compared as JSON. A setting
// whose box holds what cannot be sent is not compared: the form names it, and
// nothing is sent while it does.
export function changes(form: Form, values: Map<string, JsonValue>, set: Map<string, Entry>): Change[] {
  const job = given(form, jobEntries(form, EMPTY, "", values));
  const now = given(form, set);
  const unsendable = new Set(now.unsendable.map((each) => each.field));
  return form.fields.flatMap((field) => {
    const was = job.sent.find((each) => each.field === field);
    const is = now.sent.find((each) => each.field === field);
    if (
      unsendable.has(field) ||
      (was === undefined && is === undefined) ||
      (was !== undefined && is !== undefined && same(parseExact(was.text), parseExact(is.text)))
    ) {
      return [];
    }
    return [{ label: field.key ?? field.name, was: was?.shown ?? null, now: is?.shown ?? null }];
  });
}

// Each top-level key of a job's settings that no setting of the form reads,
// under one of its keys or as the first step of an alias path, in the
// settings' order; none for a command whose settings are one value.
export function goneKeys(form: Form, settings: JsonValue): string[] {
  if (form.root || typeof settings !== "object" || settings === null || Array.isArray(settings)) {
    return [];
  }
  return Object.keys(settings).filter((key) => !form.fields.some((field) => field.reads.includes(key)));
}

// The changes a form makes by leaving out the settings the tool no longer
// has: each with the job's value, as JSON where it is empty or no text.
export function goneChanges(form: Form, settings: JsonValue): Change[] {
  const held = settings as { [key: string]: JsonValue };
  return goneKeys(form, settings).map((key) => ({ label: key, was: shown(held[key]!), now: null, gone: true }));
}

// The line above a form filled from a job that was given settings the tool,
// as installed now, no longer has.
export function leftOut(names: string[], app: string, version: string | null): string {
  const named = names.map((name, at) => `${before(at, names.length)}${name}`).join("");
  const tool = version === null ? app : `${app} ${version}`;
  return names.length === 1
    ? `The job was given ${named}. ${tool} no longer has it: it is left out.`
    : `The job was given ${named}. ${tool} no longer has them: they are left out.`;
}

// The line that names what changed: `Changed from run 2: width 1024 → 640 ·
// out (not given) → big · sharpen 2 → (gone)`.
export function changedLine(run: number, found: Change[]): string {
  const written = (value: string | null) => value ?? "(not given)";
  return `Changed from run ${run}: ${found
    .map((each) => `${each.label} ${written(each.was)} → ${each.gone === true ? "(gone)" : written(each.now)}`)
    .join(" · ")}`;
}

// What a run again sends: its key, the tool's version the form is made for,
// the settings the form gives, the location's changes for this run where any
// is set, and `overwrite` where it replaces what exists; `whole` where the key
// waits after a run again that sent the settings.
export type Again = {
  key: string;
  version: string | null;
  given: string | null;
  changed: Change[];
  whole: boolean;
  changes: string | null;
  overwrite: boolean;
};

// Whether a run again sends the settings: where the form gives them, and it
// changes one of the job's or the key waits after a run again that sent them,
// whatever the form changes.
export function carries(again: Again): boolean {
  return again.given !== null && (again.changed.length > 0 || again.whole);
}

export function againBody(again: Again): string {
  const parts = [
    `"key":${JSON.stringify(again.key)}`,
    `"version":${JSON.stringify(again.version)}`,
    ...(carries(again) ? [`"given":${again.given}`] : []),
    ...(again.changes === null ? [] : [`"location_changes":${again.changes}`]),
    ...(again.overwrite ? [`"overwrite":true`] : []),
  ];
  return `{${parts.join(",")}}`;
}

// The location a job ran at, as its record keeps it: its kind and its
// settings as used, without its name.
export function recorded(record: JobRecord): Location {
  return Object.fromEntries(Object.entries(record.location).filter(([key]) => key !== "name")) as Location;
}

// The name of the location a job ran at.
export function recordedAt(record: JobRecord): string {
  return String(record.location["name"]);
}

// The line in place of Runs at where a job runs again at its location.
export function asBefore(location: string): string {
  return `Runs at ${location}, as before`;
}

// The line above a form filled from a job whose tool is installed now at
// another version than the job ran with.
export function upgraded(app: string, installed: string | null, ran: string | null): string {
  return `${app} is ${installed ?? "without a version"} now; the job ran ${ran === null ? "without a version" : `with ${ran}`}.`;
}

// The line under the head of a form filled from a job, which launches a new
// job.
export function filledFrom(id: string): string {
  return `Filled from job ${id}: launching makes a new job, and that one stays as it is.`;
}

// What a form filled from a job starts its foot with: no name, the job's
// location, and for each project that saves a location of that name and kind,
// the values the job ran with that differ from those it saves, as that
// location's changes for one job.
export function cloneFoot(record: JobRecord, projects: ProjectList): Foot {
  const at = recordedAt(record);
  const used: { [key: string]: JsonValue } = recorded(record);
  const changes = Object.entries(projects.projects).flatMap(([name, project]) => {
    const saved = Object.hasOwn(project.locations, at) ? project.locations[at]! : null;
    if (saved === null || saved.kind !== used["kind"]) {
      return [];
    }
    const held: { [key: string]: JsonValue } = saved;
    const entries = changeable(projects.kinds, saved).flatMap((field): [string, Draft][] => {
      const value = Object.hasOwn(used, field.name) ? used[field.name] : undefined;
      if (field.control === null || value === undefined || (Object.hasOwn(held, field.name) && same(held[field.name]!, value))) {
        return [];
      }
      return [[field.name, fill(field.control, value, true)]];
    });
    return entries.length === 0 ? [] : [[name, Object.fromEntries([[at, entries]])] as const];
  });
  return { name: "", location: at, key: null, given: false, changes: Object.fromEntries(changes) };
}

// The line beside Runs at where the project a form filled from a job is for
// no longer has the job's location: its first is chosen.
export function moved(project: string, was: string, now: string): string {
  return `${project} no longer has the location ${was}: ${now} is chosen.`;
}
