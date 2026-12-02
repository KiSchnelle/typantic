// A form's launch: the body it sends, where the job runs and how the foot
// names that, one job's changes to the location, what an answer means, and
// what the tab keeps of it beside the drafts: the job's name, the location
// chosen, the changes made to each project's locations and, while a launch
// waits for its answer or got none, its key, and whether a run again sent the
// settings with it. The same key sent again makes no second job, so a launch
// whose answer was lost can be sent again, after a reload too.

import { given } from "./body.ts";
import { isKeyed, isObject, store, stored } from "./kept.ts";
import { kindFields, savedAsDefaults, type Field } from "./read.ts";
import { fits, withoutEmptyLines, type Draft } from "./state.ts";
import type { Answer } from "../api.ts";
import type { JsonValue, Launched, Location, Problem, ProjectList, Replaced } from "../types.ts";

// The most characters of a job's name.
export const NAMED = 200;

// What the tab keeps of a command's launch: the job's name, the location
// chosen and the key; `given` where the run again that waits with that key
// sent the settings; and the changes made for one job to each location of
// each project, by the project's name and then the location's, each its set
// settings under their fields' names.
export type Foot = {
  name: string;
  location: string | null;
  key: string | null;
  given: boolean;
  changes: { [project: string]: { [location: string]: [string, Draft][] } };
};

export const BLANK: Foot = { name: "", location: null, key: null, given: false, changes: {} };

const KEPT = "launches";

function isFoot(value: unknown): value is Foot {
  return (
    isObject(value) &&
    typeof value["name"] === "string" &&
    (value["location"] === null || typeof value["location"] === "string") &&
    (value["key"] === null || typeof value["key"] === "string") &&
    typeof value["given"] === "boolean" &&
    isObject(value["changes"]) &&
    Object.values(value["changes"]).every((each) => isObject(each) && Object.values(each).every(isKeyed))
  );
}

// The foot the tab keeps for a form, null where it keeps none.
export function keptFoot(storage: Storage | null, name: string): Foot | null {
  const found = stored(storage, KEPT)[name];
  return isFoot(found) ? found : null;
}

export function readFoot(storage: Storage | null, name: string): Foot {
  return keptFoot(storage, name) ?? BLANK;
}

export function keepFoot(storage: Storage | null, name: string, foot: Foot): void {
  store(storage, KEPT, name, foot);
}

// A new key: 32 hex digits of the browser's random numbers.
export function newKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

// The location a form launches at: the one chosen where the project has it,
// else the project's first.
export function chosen(names: string[], kept: string | null): string | null {
  return kept !== null && names.includes(kept) ? kept : (names[0] ?? null);
}

function written(value: JsonValue): string {
  if (typeof value === "string") {
    return value;
  }
  return Array.isArray(value) ? value.map(written).join(" ") : JSON.stringify(value);
}

// Each setting a location sets, as the page names it (`partition gpu`); a
// setting that is null or an empty list sets nothing, and a record's name of
// the location is no setting.
function settingsOf(location: { [key: string]: JsonValue }): string[] {
  return Object.entries(location)
    .filter(
      ([key, value]) =>
        key !== "kind" && key !== "name" && value !== null && !(Array.isArray(value) && value.length === 0),
    )
    .map(([key, value]) => `${key} ${written(value)}`);
}

// What a location saves, as the page names it: its kind, then each setting
// it sets (`slurm · partition gpu · cpus 8`).
export function saves(location: { [key: string]: JsonValue }): string {
  return [String(location["kind"]), ...settingsOf(location)].join(" · ");
}

// The line beside Runs at: a local location runs on this machine, then each
// setting it sets, and while it is the project's only location the line says
// how to run elsewhere; another names what it saves.
export function located(location: Location, only: boolean): string {
  if (location.kind !== "local") {
    return saves(location);
  }
  const elsewhere = only ? ["add a location to the project to run elsewhere"] : [];
  return ["local", "this machine", ...settingsOf(location), ...elsewhere].join(" · ");
}

// One job's changes to a location: its kind's settings, each with what the
// project saves as its default; none for a kind the server does not list.
export function changeable(kinds: ProjectList["kinds"], location: Location): Field[] {
  return Object.hasOwn(kinds, location.kind)
    ? kindFields(savedAsDefaults(kinds[location.kind]!, location as { [key: string]: JsonValue }))
    : [];
}

// The changes a foot keeps for a project's locations; none for a project it
// keeps none for.
function heldBy(foot: Foot, project: string): { [location: string]: [string, Draft][] } {
  return Object.hasOwn(foot.changes, project) ? foot.changes[project]! : {};
}

// The changes kept for a project's location that still fit its settings.
export function changesFor(foot: Foot, project: string, location: string, fields: Field[]): [string, Draft][] {
  const held = heldBy(foot, project);
  const kept = Object.hasOwn(held, location) ? held[location]! : [];
  return kept.filter(([name, draft]) => fits(fields.find((field) => field.name === name)?.control ?? null, draft));
}

// The foot with a project's location's changes in place of those kept, none
// kept for none made.
export function withChanges(foot: Foot, project: string, location: string, entries: [string, Draft][]): Foot {
  const rest = Object.fromEntries(Object.entries(heldBy(foot, project)).filter(([name]) => name !== location));
  const own = entries.length === 0 ? rest : { ...rest, [location]: entries };
  const others = Object.fromEntries(Object.entries(foot.changes).filter(([name]) => name !== project));
  return { ...foot, changes: Object.keys(own).length === 0 ? others : { ...others, [project]: own } };
}

// What a launch sends as one job's changes to a location: the JSON text of
// what is set, each number box's text as typed and no empty line of setup,
// null where nothing is; and
// what cannot be sent, at its box, named after the location.
export type Changed = { text: string | null; unsendable: { at: string; label: string; said: string }[] };

export function changed(location: string, fields: Field[], entries: [string, Draft][]): Changed {
  const sent = withoutEmptyLines(fields, entries);
  const body = given({ root: false, fields }, new Map(sent.map(([name, draft]) => [name, { draft, origin: "typed" }])));
  return {
    text: body.text === "{}" ? null : body.text,
    unsendable: body.unsendable.map((each) => ({ at: `c-${each.at}`, label: `${location}, ${each.label}`, said: each.said })),
  };
}

// What a launch sends: `given` is the JSON text of the settings, null where
// there is none to send; `changes` the JSON text of the location's changes,
// null where there are none; an empty name is not sent, and `overwrite` only
// where it replaces what exists.
export type Launch = {
  key: string;
  project: string;
  location: string;
  changes: string | null;
  app: string;
  words: string[];
  version: string | null;
  given: string | null;
  name: string;
  overwrite: boolean;
};

export function launchBody(launch: Launch): string {
  const parts = [
    `"key":${JSON.stringify(launch.key)}`,
    `"project":${JSON.stringify(launch.project)}`,
    `"location":${JSON.stringify(launch.location)}`,
    ...(launch.changes === null ? [] : [`"location_changes":${launch.changes}`]),
    `"app":${JSON.stringify(launch.app)}`,
    `"words":${JSON.stringify(launch.words)}`,
    `"version":${JSON.stringify(launch.version)}`,
    ...(launch.given === null ? [] : [`"given":${launch.given}`]),
    ...(launch.name === "" ? [] : [`"name":${JSON.stringify(launch.name)}`]),
    ...(launch.overwrite ? [`"overwrite":true`] : []),
  ];
  return `{${parts.join(",")}}`;
}

// What a launch's answer says: a job started (201, or 200 for a key that
// made it), the tool's problems (422), what it would replace (409), another
// refusal, no answer, or a tab not let in.
export type Told =
  | { kind: "started"; launched: Launched }
  | { kind: "problems"; error: string; problems: Problem[] }
  | { kind: "replaces"; error: string; replaced: Replaced[] }
  | { kind: "refused"; status: number; error: string }
  | { kind: "lost" }
  | { kind: "out" };

// An answer that says the launch did not start a job.
export type Unlaunched = Extract<Told, { kind: "problems" | "replaces" | "refused" | "lost" }>;

export function told(answer: Answer<Launched>): Told {
  switch (answer.kind) {
    case "ok":
      return { kind: "started", launched: answer.value };
    case "out":
      return { kind: "out" };
    case "silent":
      return { kind: "lost" };
    default:
      if (answer.status === 422 && answer.problems !== undefined) {
        return { kind: "problems", error: answer.error, problems: answer.problems };
      }
      if (answer.status === 409 && answer.replaced !== undefined) {
        return { kind: "replaces", error: answer.error, replaced: answer.replaced };
      }
      return { kind: "refused", status: answer.status, error: answer.error };
  }
}

// What the band above the open place says of a launch, or a run again,
// answered after its form was left.
export function late(label: string, said: Unlaunched, again = false): string {
  if (said.kind === "lost") {
    return `${label} got no answer to its ${again ? "run again" : "launch"}.`;
  }
  return `${label} was not ${again ? "run again" : "launched"}: ${said.error}.`;
}

// What is typed to arm a destructive command: its words after the tool, or
// for a command of no words, the tool's name.
export function arming(app: string, words: string[]): string {
  return words.length > 0 ? words.join(" ") : app;
}

// The sentence above the form's buttons where its launch got no answer, and
// where a run again got none.
export const LOST = "The launch got no answer; launching again starts no second job.";
export const LOST_AGAIN = "The run again got no answer; running it again starts no second run.";
