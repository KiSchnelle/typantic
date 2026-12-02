// The tab's project: the one New job's and Tools' commands open their forms
// for. The side bar's Project chooses it, and a form that opens, by its
// address or a link, sets it to its own. The tab keeps it with its last
// address, so that a reload comes back to it; a fresh tab's is default, and
// so is a kept one the server no longer serves, once the projects are in.

import type { ProjectList } from "./types.ts";

const KEPT = "project";

export const DEFAULT = "default";

// The project the tab keeps; default where it keeps none, or its storage is
// refused.
export function keptProject(storage: Storage | null): string {
  try {
    return storage?.getItem(KEPT) ?? DEFAULT;
  } catch {
    return DEFAULT;
  }
}

export function keepProject(storage: Storage | null, name: string): void {
  try {
    storage?.setItem(KEPT, name);
  } catch {
    // A tab whose storage is refused keeps no project.
  }
}

// The tab's project as the page reads it: the kept one while the projects
// are on their way or where the server serves it, else default.
export function served(kept: string, projects: ProjectList | null): string {
  return projects === null || Object.hasOwn(projects.projects, kept) ? kept : DEFAULT;
}
