// How the page writes the server's facts: times in UTC, the name it shows,
// the browser tab's title.

import type { PageData } from "./types.ts";

const TIME = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}):\d{2}Z$/;

// A time the server writes (2026-11-19T14:07:51Z) as the page shows it
// (2026-11-19 14:07 UTC); another text as it is.
export function utc(time: string): string {
  const found = TIME.exec(time);
  return found === null ? time : `${found[1]} ${found[2]} UTC`;
}

// The name the page goes by: the brand's, else the package's.
export function named(page: PageData): string {
  return page.brand?.name ?? page.name;
}

// The tab's title; a hidden tab counts the jobs that ended since it was hidden.
export function title(page: PageData, ended: number): string {
  const base = `${named(page)} · ${page.machine}`;
  return ended > 0 ? `(${ended}) ${base}` : base;
}
