// The commands New job lists, by tool, and those its find keeps; what Tools
// says of a tool's commands; a command's help as New job's list shows it, and
// as its form's head shows it.

import type { Row, Tooled } from "./types.ts";

// A tool and the commands of it a list shows.
export type Listed = { tool: Tooled; rows: Row[] };

// A command marked hidden is in no list; its address opens it.
export function listed(row: Row): boolean {
  return !row.marks.includes("hidden");
}

// The commands New job offers: by tool, those that can be used, of the tools
// that could be described; a tool with none is left out.
export function offered(tools: Tooled[]): Listed[] {
  return tools
    .filter((tool) => tool.error === null)
    .map((tool) => ({ tool, rows: tool.commands.filter((row) => listed(row) && row.error === undefined) }))
    .filter(({ rows }) => rows.length > 0);
}

// What Tools says of a tool's commands: how many of them New job offers, and
// those a list would show that cannot be used, which Tools names with why.
export function served(tool: Tooled): { offered: number; unusable: Row[] } {
  const rows = tool.commands.filter(listed);
  return {
    offered: rows.filter((row) => row.error === undefined).length,
    unusable: rows.filter((row) => row.error !== undefined),
  };
}

// A command's help in paragraphs, as a blank line parts them, each with its
// lines and with no blank line at its ends.
export function paragraphs(help: string): string[] {
  return help
    .split(/\n\s*\n/)
    .map((part) => part.trim())
    .filter((part) => part !== "");
}

// A command's help as a list shows it, as the command line's list of commands
// does: its first paragraph, on one line.
export function summary(help: string): string {
  return (paragraphs(help)[0] ?? "").split(/\s+/).join(" ");
}

// The commands whose help as a list shows it holds a text, whatever the
// case, the text trimmed, or whose tool's name and words do, written together
// with a space as Jobs and a command line write them, which holds the name and
// the words each alone too; a tool none of whose commands does is left out.
// An empty text keeps every command.
export function found(lists: Listed[], text: string): Listed[] {
  const asked = text.trim().toLowerCase();
  if (asked === "") {
    return lists;
  }
  const holds = (said: string) => said.toLowerCase().includes(asked);
  return lists
    .map(({ tool, rows }) => ({
      tool,
      rows: rows.filter((row) => holds([tool.name, ...row.words].join(" ")) || holds(summary(row.help))),
    }))
    .filter(({ rows }) => rows.length > 0);
}
