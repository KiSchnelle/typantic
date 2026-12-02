// The page's addresses, after the #: each place has its own, the jobs' state
// chip and the project Jobs shows stay in Jobs' address,
// #/?state={state}&project={name}, a command's form has one in New job,
// #/run/{project}/{tool}/{word}/{word…}, and a form filled from a job the
// same with ?from={id}; a job's page one in Jobs for each of its tabs,
// #/job/{id} for Overview and #/job/{id}/log, /files, /settings and /result,
// and its screen that runs it again, #/job/{id}/again; and a project's editor
// one in Projects for each of its tabs, #/project/{name} for Folders and
// #/project/{name}/where and /values; each part is encoded. The tab keeps its last address, so that the page loaded
// with nothing after # (a reload of /, or the Open: line, which ends at /)
// comes back to it.

import { STATES, type State } from "./types.ts";

export const PLACES = ["jobs", "new", "projects", "tools"] as const;
export type Place = (typeof PLACES)[number];

// A command's form: the project it is for, the tool and the command's words,
// and the job it is filled from, where it is.
export type Opened = { project: string; app: string; words: string[]; from?: string };

// A job's page, and the tab of it shown, or the screen that runs it again.
export const TABS = ["overview", "log", "files", "settings", "result"] as const;
export type Tab = (typeof TABS)[number];
export const AGAIN = "again";
export type Viewed = { id: string; tab: Tab | typeof AGAIN };

// A project's editor, and the tab of it shown.
export const PROJECT_TABS = ["folders", "where", "values"] as const;
export type ProjectTab = (typeof PROJECT_TABS)[number];
export type Edited = { name: string; tab: ProjectTab };

// `of` is the project whose jobs Jobs shows, or none for every project's.
export type Route = {
  place: Place;
  state: State | null;
  of: string | null;
  form: Opened | null;
  job: Viewed | null;
  project: Edited | null;
};

const PATHS: Record<Place, string> = {
  jobs: "",
  new: "new",
  projects: "projects",
  tools: "tools",
};

const PROJECT_PATHS: Record<ProjectTab, string> = {
  folders: "",
  where: "where",
  values: "values",
};

const KEPT = "address";

function decoded(part: string): string {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
}

// An address names a place and, on Jobs, a state and a project, or a command's form, or a
// job's page and its tab, Overview where it names no other, or a project's
// editor and its tab, Folders where it names no other; any other address is
// Jobs.
export function parse(hash: string): Route {
  const raw = hash.replace(/^#\/?/, "");
  const mark = raw.indexOf("?");
  const path = mark < 0 ? raw : raw.slice(0, mark);
  const query = mark < 0 ? "" : raw.slice(mark + 1);
  const [first, project, app, ...words] = path.split("/");
  const none = { state: null, of: null, form: null, job: null, project: null };
  if (first === "run" && project !== "" && app !== undefined && app !== "" && words.every((word) => word !== "")) {
    const from = new URLSearchParams(query).get("from");
    const opened: Opened = { project: decoded(project!), app: decoded(app), words: words.map(decoded) };
    return { ...none, place: "new", form: from === null || from === "" ? opened : { ...opened, from } };
  }
  if (first === "job" && project !== undefined && project !== "") {
    const tab = app === AGAIN ? AGAIN : (TABS.find((each) => each === app) ?? "overview");
    return { ...none, place: "jobs", job: { id: decoded(project), tab } };
  }
  if (first === "project" && project !== undefined && project !== "") {
    const tab = PROJECT_TABS.find((each) => PROJECT_PATHS[each] === (app ?? "")) ?? "folders";
    return { ...none, place: "projects", project: { name: decoded(project), tab } };
  }
  const place = PLACES.find((each) => PATHS[each] === path) ?? "jobs";
  if (place !== "jobs") {
    return { ...none, place };
  }
  const params = new URLSearchParams(query);
  const asked = params.get("state");
  const of = params.get("project");
  return {
    ...none,
    place,
    state: STATES.find((each) => each === asked) ?? null,
    of: of === null || of === "" ? null : of,
  };
}

export function address(route: Route): string {
  if (route.form !== null) {
    return form(route.form);
  }
  if (route.job !== null) {
    return jobAddress(route.job);
  }
  if (route.project !== null) {
    return projectAddress(route.project);
  }
  const asked = [
    ...(route.state === null ? [] : [`state=${route.state}`]),
    ...(route.of === null ? [] : [`project=${encodeURIComponent(route.of)}`]),
  ];
  return `#/${PATHS[route.place]}${asked.length === 0 ? "" : `?${asked.join("&")}`}`;
}

// The address of a command's form, and of one filled from a job.
export function form(opened: Opened): string {
  const parts = [opened.project, opened.app, ...opened.words].map(encodeURIComponent);
  const from = opened.from === undefined ? "" : `?from=${encodeURIComponent(opened.from)}`;
  return `#/run/${parts.join("/")}${from}`;
}

// The address of a job's page at a tab, or of its screen that runs it again:
// Overview's names no tab.
export function jobAddress(viewed: Viewed): string {
  const tab = viewed.tab === "overview" ? "" : `/${viewed.tab}`;
  return `#/job/${encodeURIComponent(viewed.id)}${tab}`;
}

// The address of a project's editor at a tab: Folders' names no tab.
export function projectAddress(edited: Edited): string {
  const tab = PROJECT_PATHS[edited.tab];
  return `#/project/${encodeURIComponent(edited.name)}${tab === "" ? "" : `/${tab}`}`;
}

// The tab's own storage; none where the browser refuses it.
export function tabStorage(): Storage | null {
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

// Where a page loaded at `hash` goes: the tab's last address where nothing
// follows #, else nowhere.
export function opening(hash: string, storage: Storage | null): string | null {
  if (hash !== "" && hash !== "#") {
    return null;
  }
  try {
    return storage?.getItem(KEPT) ?? "#/";
  } catch {
    return "#/";
  }
}

export function keep(hash: string, storage: Storage | null): void {
  try {
    storage?.setItem(KEPT, hash);
  } catch {
    // A tab whose storage is refused keeps no address.
  }
}
