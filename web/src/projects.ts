// A project's editor: the draft of a project, read from the project as the
// server answers it, its switch for AI programs included; what Save sends; where a problem the server names lands,
// on which tab and at which box; the lines of its usual values; and what the
// tab keeps of a draft until it is saved or discarded. A location's settings
// are read from its kind's schema, as a tool's are from its description.

import { given, shown, written as writtenIn } from "./form/body.ts";
import { isDraft, isKeyed, isObject, store, stored } from "./form/kept.ts";
import { before, spelled, place, type Path } from "./form/problems.ts";
import { fill, fits, withoutEmptyLines, type Draft, type Entry } from "./form/state.ts";
import { kindFields, same, type Control, type Field } from "./form/read.ts";
import type { Opened, ProjectTab } from "./route.ts";
import type { JsonValue, Problem, Project, ProjectList, Tooled } from "./types.ts";

export type Kinds = ProjectList["kinds"];

// A location as the editor holds it: its name, its kind, and the settings set
// for it, each under its field's name.
export type LocationDraft = { name: string; kind: string; entries: [string, Draft][] };

export type ProjectDraft = {
  // The folders, each a line of the list that edits them.
  roots: Draft[];
  locations: LocationDraft[];
  // The usual values by command, as the project holds them.
  defaults: { [command: string]: { [key: string]: JsonValue } };
  // Whether AI programs may run commands marked destructive and replace what
  // exists in the project.
  aiDestructive: boolean;
};

// The kind of a location of this machine.
export const LOCAL = "local";

// The format a project is written in where none was read.
const FORMAT = 1;

// The folders are a list of text, edited as the form edits one.
export const ROOTS: Control = { kind: "list", items: { kind: "text", path: null, format: null } };

// A new project: one location of this machine, named here, no folder, and
// no destructive command for AI programs.
export const NEW: ProjectDraft = {
  roots: [],
  locations: [{ name: "here", kind: LOCAL, entries: [] }],
  defaults: {},
  aiDestructive: false,
};

// The settings of a kind; none for a kind the server does not list.
export function fieldsOf(kinds: Kinds, kind: string): Field[] {
  return Object.hasOwn(kinds, kind) ? kindFields(kinds[kind]!) : [];
}

// A location's settings as the form holds a framed box's: each set.
export function entriesOf(location: LocationDraft): Map<string, Entry> {
  return new Map(location.entries.map(([name, draft]) => [name, { draft, origin: "typed" }]));
}

// Whether a saved value is what its setting holds unset: its default, or for
// a list made when it runs, no line.
function unsetBy(field: Field, value: JsonValue): boolean {
  if (field.fallback.kind === "default") {
    return same(field.fallback.value, value);
  }
  return field.fallback.kind === "factory" && field.control?.kind === "list" && Array.isArray(value) && value.length === 0;
}

// The draft of a saved location: each setting it saves set, but where the
// value is what the setting holds unset, which the server writes for every
// setting.
function locationDraft(name: string, location: { [key: string]: JsonValue }, kinds: Kinds): LocationDraft {
  const kind = String(location["kind"]);
  const fields = fieldsOf(kinds, kind);
  const entries = Object.entries(location).flatMap(([key, value]): [string, Draft][] => {
    const field = fields.find((each) => each.keys.includes(key));
    return field?.control == null || unsetBy(field, value) ? [] : [[field.name, fill(field.control, value, true)]];
  });
  return { name, kind, entries };
}

// The draft of a project as the server answers it; a new project's where it
// has none.
export function drafted(project: Project | null, kinds: Kinds): ProjectDraft {
  if (project === null) {
    return NEW;
  }
  return {
    roots: project.roots.map((text): Draft => ({ kind: "text", text })),
    locations: Object.entries(project.locations).map(([name, location]) =>
      locationDraft(name, location as { [key: string]: JsonValue }, kinds),
    ),
    defaults: project.defaults,
    aiDestructive: project.ai_destructive,
  };
}

// A location given another kind: it keeps the settings the new kind also
// has, where what is set fits them.
export function retyped(location: LocationDraft, kind: string, kinds: Kinds): LocationDraft {
  const fields = fieldsOf(kinds, kind);
  const entries = location.entries.filter(([name, draft]) =>
    fits(fields.find((field) => field.name === name)?.control ?? null, draft),
  );
  return { ...location, kind, entries };
}

// A new location: no name, of the first kind the server lists.
export function added(kinds: Kinds): LocationDraft {
  return { name: "", kind: Object.keys(kinds)[0] ?? LOCAL, entries: [] };
}

// What the editor cannot send, at the box it names and on the tab it is on.
export type Unsent = { tab: ProjectTab; at: string; label: string; said: string };

// What Save sends: the JSON text of the whole project, while nothing is
// unsendable.
export type Written = { unsendable: Unsent[]; text: string | null };

// How a sentence names a location: by its place among them, since its name
// may be empty or another's.
function named(index: number): string {
  return `Location ${index + 1}`;
}

// The whole project as Save sends it, its format as read: its folders, its
// locations by name in their order, each its kind and what is set, no empty
// line of setup among it, its usual values, and its switch for AI programs. A
// number box's text is put in as typed. A name given to two locations cannot
// be sent, since the second would take the first's place.
export function written(draft: ProjectDraft, kinds: Kinds, format: number = FORMAT): Written {
  return writtenWith(draft, kinds, format, withoutEmptyLines);
}

// The whole project as `written` writes it, each location's settings as
// `settings` gives them.
function writtenWith(
  draft: ProjectDraft,
  kinds: Kinds,
  format: number,
  settings: (fields: Field[], entries: [string, Draft][]) => [string, Draft][],
): Written {
  const unsendable: Unsent[] = [];
  const out: { at: string; label: string; said: string }[] = [];
  const roots = writtenIn(ROOTS, { kind: "rows", rows: draft.roots }, { at: "roots", label: "Folders" }, out);
  unsendable.push(...out.map((each) => ({ tab: "folders" as const, ...each })));
  const names = new Set<string>();
  const locations = draft.locations.map((location, index) => {
    if (names.has(location.name)) {
      const said = location.name === "" ? ": the empty name is given twice" : `: ${location.name} is given twice`;
      unsendable.push({ tab: "where", at: `l${index}-name`, label: `${named(index)}, Name`, said });
    }
    names.add(location.name);
    const fields = fieldsOf(kinds, location.kind);
    const body = given({ root: false, fields }, entriesOf({ ...location, entries: settings(fields, location.entries) }));
    unsendable.push(
      ...body.unsendable.map((each) => ({
        tab: "where" as const,
        at: `l${index}-${each.at}`,
        label: `${named(index)}, ${each.label}`,
        said: each.said,
      })),
    );
    const kind = `"kind":${JSON.stringify(location.kind)}`;
    const set = body.text === null || body.text === "{}" ? "" : `,${body.text.slice(1, -1)}`;
    return `${JSON.stringify(location.name)}:{${kind}${set}}`;
  });
  if (unsendable.length > 0) {
    return { unsendable, text: null };
  }
  const parts = [
    `"format":${JSON.stringify(format)}`,
    `"roots":${roots!}`,
    `"locations":{${locations.join(",")}}`,
    `"defaults":${JSON.stringify(draft.defaults)}`,
    `"ai_destructive":${JSON.stringify(draft.aiDestructive)}`,
  ];
  return { unsendable, text: `{${parts.join(",")}}` };
}

// Whether a draft would write another project than the one read, or a new
// project's draft another than a new one's: what Save sends differs, or
// cannot be sent. A line of setup left empty counts, so that the draft that
// holds it is kept while the line is filled in.
export function differs(draft: ProjectDraft, read: Project | null, kinds: Kinds): boolean {
  const asDrafted = (each: ProjectDraft) => writtenWith(each, kinds, FORMAT, (_, entries) => entries).text;
  const now = asDrafted(draft);
  return now === null || now !== asDrafted(drafted(read, kinds));
}

// Whether the server holds the project as the editor read it: the same, or
// none where it read none.
export function unchanged(now: Project | null, read: Project | null): boolean {
  return now === null || read === null ? now === read : same(now as unknown as JsonValue, read as unknown as JsonValue);
}

// The commands whose usual values a project lists, in its order, each with
// its keys and values; a command that holds none is not listed.
export function usual(draft: ProjectDraft): [string, [string, JsonValue][]][] {
  return Object.entries(draft.defaults)
    .map(([command, values]): [string, [string, JsonValue][]] => [command, Object.entries(values)])
    .filter(([, values]) => values.length > 0);
}

// The draft without a command's usual values, as Clear leaves it.
export function withoutUsual(draft: ProjectDraft, command: string): ProjectDraft {
  return { ...draft, defaults: Object.fromEntries(Object.entries(draft.defaults).filter(([each]) => each !== command)) };
}

// The top-level keys a setting's keys read under: text keys and the first step
// of each alias path.
function heads(keys: (string | (string | number)[])[]): string[] {
  return keys.map((key) => (typeof key === "string" ? key : String(key[0])));
}

// The keys a value of a command's secret setting can head its usual values
// under, as the server looks for a secret: each key (or alias path's first
// step) the setting is read under, and its own name where no setting of the
// command reads that name; null where the tools describe no such command, so
// that none of its values can be told from a secret.
function secretsOf(tools: Tooled[] | null, command: string): Set<string> | null {
  for (const tool of tools ?? []) {
    for (const row of tool.commands) {
      if (row.description !== undefined && [tool.name, ...row.words].join(" ") === command) {
        const settings = Object.entries(row.description.settings);
        return new Set(
          settings.flatMap(([name, setting]) => {
            if (!setting.secret) {
              return [];
            }
            const keys = heads(setting.keys);
            return settings.some(([, each]) => heads(each.keys).includes(name)) ? keys : [...keys, name];
          }),
        );
      }
    }
  }
  return null;
}

// A command's usual values as its line lists them: each key and its value as
// the form's Set: writes it; null in place of the value where the setting is
// a secret, or the tools do not describe the command.
export function listed(tools: Tooled[] | null, command: string, values: [string, JsonValue][]): [string, string | null][] {
  const secrets = secretsOf(tools, command);
  return values.map(([key, value]) => [key, secrets === null || secrets.has(key) ? null : shown(value)]);
}

// The form a command's line opens, for the project: its tool and its words.
export function formOf(project: string, command: string): Opened {
  const [app = "", ...words] = command.split(" ");
  return { project, app, words };
}

// Where a problem of a save lands: its tab, the box its path reaches and what
// is said there. A folder's at its line; a location's at the box of its
// setting, its kind's tag passed over, or at its name where the name is
// refused; a command's usual value at the command's line, the rest of its
// path named. A path that reaches into a part of the editor but no box of it
// lands at that part; one that names no part of it, none.
export type Landing = { tab: ProjectTab; at: string; said: string };

export function landing(draft: ProjectDraft, kinds: Kinds, problem: Problem): Landing | null {
  const [part, step, ...rest] = problem.path;
  const said = problem.message;
  if (part === "roots") {
    const line = typeof step === "number" && Number.isInteger(step) && step >= 0 && step < draft.roots.length ? `-r${step}` : "";
    return { tab: "folders", at: `roots${line}`, said };
  }
  if (part === "locations") {
    const index = draft.locations.findIndex((location) => location.name === String(step));
    return step === undefined || index < 0
      ? { tab: "where", at: "locations", said }
      : { tab: "where", at: locatedAt(draft.locations[index]!, index, rest, kinds), said };
  }
  if (part === "defaults") {
    const index = usual(draft).findIndex(([command]) => command === String(step));
    return step === undefined || index < 0
      ? { tab: "values", at: "defaults", said }
      : { tab: "values", at: `d${index}`, said: rest.length === 0 ? said : `${spelled(rest)}: ${said}` };
  }
  return null;
}

// The box a path inside a location reaches: its name for its key, its kind for
// the location itself, else its settings walked as the form walks them, the
// kind's tag passed over; the location's part where they reach none.
function locatedAt(location: LocationDraft, index: number, path: Path, kinds: Kinds): string {
  if (path[0] === "[key]") {
    return `l${index}-name`;
  }
  if (path.length === 0) {
    return `l${index}-kind`;
  }
  const inside = path[0] === location.kind ? path.slice(1) : path;
  const spot = place({ root: false, fields: fieldsOf(kinds, location.kind) }, entriesOf(location), inside);
  return spot === null ? `l${index}` : `l${index}-${spot.at}`;
}

// The line above the tabs: how many problems, and a link for each path that
// lands, once each.
export function counting(problems: Problem[], landed: (Landing | null)[]): {
  count: string;
  links: { label: string; landing: Landing; before: string }[];
} {
  const count = problems.length === 1 ? "1 problem" : `${problems.length} problems`;
  const found = new Map<string, Landing>();
  problems.forEach((problem, at) => {
    const label = spelled(problem.path);
    const where = landed[at];
    if (where !== null && where !== undefined && !found.has(label)) {
      found.set(label, where);
    }
  });
  const links = [...found].map(([label, where], at, all) => ({ label, landing: where, before: before(at, all.length) }));
  return { count, links };
}

// The project a list serves under a name, among the list's own names only, so
// that a project named as a part of every object (`constructor`) is looked
// up as any other; null where none is served.
export function servedAs(list: ProjectList, name: string): Project | null {
  return Object.hasOwn(list.projects, name) ? list.projects[name]! : null;
}

// Why the page refuses a name for a new project: a project it lists, served
// or refused, has it; null where none does.
export function taken(list: ProjectList, name: string): string | null {
  return Object.hasOwn(list.projects, name) || Object.hasOwn(list.refused, name)
    ? `There is already a project ${name}.`
    : null;
}

// The projects with one as the server wrote it: served, where it was refused
// no longer, in the order of their names, as the server lists them.
export function withSaved(list: ProjectList, name: string, project: Project): ProjectList {
  const served = { ...list.projects, [name]: project };
  const projects = Object.fromEntries(Object.keys(served).sort().map((each) => [each, served[each]!]));
  const refused = Object.fromEntries(Object.entries(list.refused).filter(([each]) => each !== name));
  return { ...list, projects, refused };
}

// The projects without one the server deleted.
export function withoutProject(list: ProjectList, name: string): ProjectList {
  const keep = <T>(found: { [name: string]: T }) => Object.fromEntries(Object.entries(found).filter(([each]) => each !== name));
  return { ...list, projects: keep(list.projects), refused: keep(list.refused) };
}

// How a screen hands the page projects it read or wrote: the list, or a
// change to make to the projects the page holds when it is told.
export type Adopt = (list: ProjectList | ((held: ProjectList) => ProjectList)) => void;

// What the tab keeps of a project's editor: the project as it was read, none
// for a new one, and the draft made from it.
export type Editing = { read: Project | null; draft: ProjectDraft };

const KEPT = "projects";

function isStrings(value: unknown): boolean {
  return Array.isArray(value) && value.every((each) => typeof each === "string");
}

function isMaps(value: unknown): boolean {
  return isObject(value) && Object.values(value).every(isObject);
}

function isProject(value: unknown): value is Project {
  return (
    isObject(value) &&
    value["format"] === FORMAT &&
    isStrings(value["roots"]) &&
    isMaps(value["locations"]) &&
    Object.values(value["locations"] as object).every((location) => typeof (location as { kind?: unknown }).kind === "string") &&
    isMaps(value["defaults"]) &&
    typeof value["ai_destructive"] === "boolean"
  );
}

function isLocation(value: unknown): value is LocationDraft {
  return isObject(value) && typeof value["name"] === "string" && typeof value["kind"] === "string" && isKeyed(value["entries"]);
}

function isEditing(value: unknown): value is Editing {
  if (!isObject(value) || !isObject(value["draft"])) {
    return false;
  }
  const draft = value["draft"];
  return (
    (value["read"] === null || isProject(value["read"])) &&
    Array.isArray(draft["roots"]) &&
    draft["roots"].every(isDraft) &&
    Array.isArray(draft["locations"]) &&
    draft["locations"].every(isLocation) &&
    isMaps(draft["defaults"]) &&
    typeof draft["aiDestructive"] === "boolean"
  );
}

// The draft the tab keeps of a project; none where it keeps none, or another
// shape than this.
export function readEditing(storage: Storage | null, name: string): Editing | null {
  const found = stored(storage, KEPT)[name];
  return isEditing(found) ? found : null;
}

// Keep a project's draft, or for none let it go.
export function keepEditing(storage: Storage | null, name: string, editing: Editing | null): void {
  store(storage, KEPT, name, editing ?? undefined);
}

// A draft once a save of the text `sent` was written as `project`: let go
// where it is the draft that was sent and was not edited since; else kept,
// against the project as written, where it would write another.
export function afterSave(kept: Editing | null, sent: string, edited: boolean, project: Project, kinds: Kinds): Editing | null {
  if (kept === null || (!edited && written(kept.draft, kinds, kept.read?.format).text === sent)) {
    return null;
  }
  return differs(kept.draft, project, kinds) ? { read: project, draft: kept.draft } : null;
}
