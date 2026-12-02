// A form's values kept as its project's usual values: the project as the
// server holds it, its switch for AI programs included, written with this
// command's usual values replaced by what Set: lists, each as typed; the problems of that save placed as the form's
// own; and the form's drafts once the values are the project's.

import type { Kept } from "./state.ts";
import type { Problem, Project } from "../types.ts";

// A value kept: the key it is sent under, and its JSON text as typed.
export type Usual = { key: string; text: string };

// The whole project as the server holds it, with a command's usual values in
// the place they had, or after the others, as those given; none given take
// the command's out.
export function keptBody(project: Project, command: string, values: Usual[]): string {
  const own = `{${values.map((each) => `${JSON.stringify(each.key)}:${each.text}`).join(",")}}`;
  const commands = Object.hasOwn(project.defaults, command)
    ? Object.keys(project.defaults)
    : [...Object.keys(project.defaults), command];
  const defaults = commands.flatMap((each) => {
    if (each !== command) {
      return [`${JSON.stringify(each)}:${JSON.stringify(project.defaults[each])}`];
    }
    return values.length === 0 ? [] : [`${JSON.stringify(each)}:${own}`];
  });
  const parts = [
    `"format":${JSON.stringify(project.format)}`,
    `"roots":${JSON.stringify(project.roots)}`,
    `"locations":${JSON.stringify(project.locations)}`,
    `"defaults":{${defaults.join(",")}}`,
    `"ai_destructive":${JSON.stringify(project.ai_destructive)}`,
  ];
  return `{${parts.join(",")}}`;
}

// The problems of the save placed as the form places its own: one at this
// command's usual values without the two steps that lead there.
export function asKept(problems: Problem[], command: string): Problem[] {
  return problems.map((problem) =>
    problem.path[0] === "defaults" && problem.path[1] === command ? { ...problem, path: problem.path.slice(2) } : problem,
  );
}

// The form's drafts once values are a project's while the form shows another:
// what was typed stays, since the form shows it on every project, and only
// the kept project's usual value at each setting named is no longer reset.
export function keptElsewhere(kept: Kept, project: string, names: string[]): Kept {
  const before = Object.hasOwn(kept.cleared, project) ? kept.cleared[project]! : [];
  return { ...kept, cleared: { ...kept.cleared, [project]: before.filter((name) => !names.includes(name)) } };
}

// The form's drafts once values are the project's and the form shows it: as
// `keptElsewhere`, and what was typed at each setting named is let go, so
// that the form shows those values as the project's.
export function keptAs(kept: Kept, project: string, names: string[]): Kept {
  const typed = Object.fromEntries(Object.entries(kept.typed).filter(([name]) => !names.includes(name)));
  return { ...keptElsewhere(kept, project, names), typed };
}

// The drafts the tab keeps of a form left before its keep was answered, once
// the values are the project's: as `keptAs`, but a setting whose draft the
// tab keeps is no longer the one sent, typed since in the form opened again,
// stays as typed.
export function keptLeft(stored: Kept, sent: Kept, project: string, names: string[]): Kept {
  const at = (kept: Kept, name: string) => JSON.stringify(Object.hasOwn(kept.typed, name) ? kept.typed[name] : null);
  return keptAs(stored, project, names.filter((name) => at(stored, name) === at(sent, name)));
}
