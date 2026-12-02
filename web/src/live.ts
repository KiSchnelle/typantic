// The page's hold on the server. A visible tab follows the stream of changes
// and reads the jobs each time a stream says it is open: the server listens
// for the stream's changes before it says so, so a list read then misses
// none, and the changes heard while the list is on its way are applied on top
// of it. When the stream breaks or ends, the page closes it and asks for the
// jobs every 2 s until it is answered. A stream the page has heard nothing
// from for 35 s, or that has not said it is open within 15 s, is closed the
// same way: the server pings every 15 s without a change, and a tunnel that
// dies without either end being told sends nothing more, not even a break. A
// hidden tab lets go of the stream and asks every 15 s. An answer brings the
// stream back and the tools and the projects are read again; where the server
// did not answer since they were last read, the page is told it is back, so
// that what a screen read before is read again. A read of the jobs, the tools
// or the projects that is not answered (given up, refused, or no JSON) shows
// that the server does not answer, and the loop asks it again until it is
// answered, as it asks a read of the open screen that a screen says was not
// answered; a 401 shows that the tab is not let in, and nothing more is asked.
// An answer to an ask that a newer one has replaced changes nothing. The
// browser's own reconnecting is not used, so one loop serves both.

import { get, LONG, WAIT } from "./api.ts";
import { changed, type Change } from "./jobs.ts";
import type { JobDeleted, JobList, ProjectList, Summary, Tooled, ToolList } from "./types.ts";

export const AGAIN = 2_000;
export const HIDDEN = 15_000;
// How long a stream may take to say it is open, and then to say anything.
export const OPENING = 15_000;
export const SILENCE = 35_000;

export type Liveness = "live" | "reconnecting" | "silent" | "out";

// What a screen asks of the loop: that a read not answered shows the band and
// is asked again, that the tab was found not let in, and whether it was.
export type Asking = {
  out(): void;
  missed(name: string, again: () => void): void;
  settled(name: string): void;
  shut(): boolean;
};

export type Listener = {
  liveness(state: Liveness): void;
  // The jobs as they are now; nothing is told before the first list is in.
  jobs(list: Summary[]): void;
  tools(list: Tooled[]): void;
  projects(list: ProjectList): void;
  // The server answers again after it did not, and the tools and the projects
  // are read again: what a screen read before may be of the server's last
  // start.
  back(): void;
};

export type Following = {
  // The tab is not let in: nothing more is asked.
  out(): void;
  stop(): void;
  // Ask for the tools again, unless they are on their way: a tool may have
  // changed since a form was prepared from them.
  tools(): void;
  // Projects the page read or wrote itself: they are the projects now, and a
  // read of them on its way, which may have been answered before, changes
  // nothing.
  projects(list: ProjectList): void;
  // A read of the open screen was not answered: the server is said not to
  // answer, and the loop calls `again` at its pace until `settled` names it.
  missed(name: string, again: () => void): void;
  // That read was answered, or the screen that asked it was left.
  settled(name: string): void;
};

type Read = "jobs" | "tools" | "projects";

export function follow(listener: Listener, page: Document = document): Following {
  let source: EventSource | null = null;
  // Whether the stream that is open has said so.
  let listening = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  // The bound of the stream held: on its open, then on its silence.
  let bound: ReturnType<typeof setTimeout> | undefined;
  let ended = false;
  // Whether the server did not answer something since the tools and the
  // projects were last read: a stream broke, or a read was not answered.
  let lost = false;
  // The jobs told to the listener, and the stream's changes heard since the
  // jobs were last asked for while it was open, until they are answered.
  let shown: Summary[] | null = null;
  let kept: Change[] | null = null;
  const turns: Record<Read, number> = { jobs: 0, tools: 0, projects: 0 };
  // The reads on their way, and those not answered, which the loop asks again.
  const asking = new Set<Read>();
  const missing = new Set<Read>();
  // The reads of the open screen not answered, each with what asks it again.
  const others = new Map<string, () => void>();

  const hidden = () => page.visibilityState === "hidden";

  // An ask of one kind begins; what it is told counts while no newer ask of
  // that kind has begun and the page still follows. It is checked where the
  // answer is used, after the last wait.
  function begun(kind: Read): () => boolean {
    turns[kind] += 1;
    const turn = turns[kind];
    asking.add(kind);
    return () => {
      if (ended || turn !== turns[kind]) {
        return false;
      }
      asking.delete(kind);
      return true;
    };
  }

  function close(): void {
    source?.close();
    source = null;
    listening = false;
    clearTimeout(timer);
    clearTimeout(bound);
    // The jobs asked for while the stream was open are let go with it.
    turns.jobs += 1;
    asking.delete("jobs");
    kept = null;
  }

  function later(wait: number): void {
    clearTimeout(timer);
    timer = setTimeout(again, hidden() ? HIDDEN : wait);
  }

  // The loop: while no stream is open the jobs are asked for, and each read
  // not answered is asked again, unless it is on its way.
  function again(): void {
    const due: Read[] = source === null ? ["jobs", ...missing] : [...missing];
    for (const kind of new Set(due)) {
      if (!asking.has(kind)) {
        void READS[kind]();
      }
    }
    for (const again of others.values()) {
      again();
    }
  }

  // Whether every read is answered.
  function settles(): boolean {
    return missing.size === 0 && others.size === 0;
  }

  function unanswered(kind: Read): void {
    lost = true;
    missing.add(kind);
    listener.liveness("silent");
    later(AGAIN);
  }

  // Once every read is answered again, the dot says how the page hears from
  // the server: live where the stream is open or a hidden tab asks, else the
  // stream is on its way back.
  function calm(): void {
    listener.liveness(listening || (source === null && hidden()) ? "live" : "reconnecting");
  }

  function answered(kind: Read): void {
    if (missing.delete(kind) && settles()) {
      calm();
    }
  }

  function told(change: Change): void {
    kept?.push(change);
    if (shown !== null) {
      shown = changed(shown, change);
      listener.jobs(shown);
    }
  }

  // A stream that broke, ended or said nothing in time is closed, and the
  // loop asks again.
  function broken(): void {
    lost = true;
    close();
    listener.liveness(settles() ? "reconnecting" : "silent");
    later(AGAIN);
  }

  // The stream held is closed as a broken one is unless it says something
  // within `wait`.
  function bounded(wait: number): void {
    clearTimeout(bound);
    bound = setTimeout(broken, wait);
  }

  function open(): void {
    close();
    const opened = new EventSource("/api/events");
    const on = (event: string, run: (each: Event) => void) =>
      opened.addEventListener(event, (each) => {
        if (!ended && source === opened) {
          run(each);
        }
      });
    on("open", () => {
      bounded(SILENCE);
      listening = true;
      listener.liveness(settles() ? "live" : "silent");
      void askJobs();
      // A read still not answered is asked again at the loop's pace, since
      // the loop's timer is let go when a stream is opened.
      if (!settles()) {
        later(AGAIN);
      }
    });
    on("job", (event) => {
      bounded(SILENCE);
      told({ kind: "job", job: JSON.parse((event as MessageEvent<string>).data) as Summary });
    });
    on("deleted", (event) => {
      bounded(SILENCE);
      const { id } = JSON.parse((event as MessageEvent<string>).data) as JobDeleted;
      told({ kind: "deleted", id });
    });
    on("ping", () => bounded(SILENCE));
    on("error", broken);
    source = opened;
    bounded(OPENING);
  }

  // The jobs, asked for when a stream says it is open, and by the loop while
  // none is: there an answer opens the stream again, or, hidden, asks again
  // in 15 s.
  async function askJobs(): Promise<void> {
    const current = begun("jobs");
    kept = listening ? [] : null;
    const answer = await get<JobList>("/api/jobs");
    if (!current()) {
      return;
    }
    if (answer.kind === "out") {
      out();
      return;
    }
    if (answer.kind !== "ok") {
      kept = null;
      unanswered("jobs");
      return;
    }
    shown = (kept ?? []).reduce(changed, answer.value.jobs);
    kept = null;
    listener.jobs(shown);
    answered("jobs");
    if (source !== null) {
      return;
    }
    if (hidden()) {
      later(HIDDEN);
    } else {
      open();
      askRest();
    }
  }

  async function ask<T>(kind: Read, path: string, wait: number, take: (value: T) => void): Promise<void> {
    const current = begun(kind);
    const answer = await get<T>(path, wait);
    if (!current()) {
      return;
    }
    if (answer.kind === "out") {
      out();
      return;
    }
    if (answer.kind !== "ok") {
      unanswered(kind);
      return;
    }
    take(answer.value);
    answered(kind);
  }

  // The tools are waited for as long as a check: a tool installed while the
  // server runs is described when they are asked for.
  const READS: Record<Read, () => Promise<void>> = {
    jobs: askJobs,
    tools: () => ask<ToolList>("tools", "/api/tools", LONG, (value) => listener.tools(value.tools)),
    projects: () => ask<ProjectList>("projects", "/api/projects", WAIT, (value) => listener.projects(value)),
  };

  // The tools and the projects read again; where the server did not answer
  // since they were last read, the page is told it is back.
  function askRest(): void {
    void READS.tools();
    void READS.projects();
    if (lost) {
      lost = false;
      listener.back();
    }
  }

  function turned(): void {
    if (hidden()) {
      close();
      later(HIDDEN);
    } else {
      clearTimeout(timer);
      void askJobs();
    }
  }

  function stop(): void {
    ended = true;
    close();
    page.removeEventListener("visibilitychange", turned);
  }

  function out(): void {
    stop();
    listener.liveness("out");
  }

  function tools(): void {
    if (!ended && !asking.has("tools")) {
      void READS.tools();
    }
  }

  function taken(list: ProjectList): void {
    if (ended) {
      return;
    }
    turns.projects += 1;
    asking.delete("projects");
    listener.projects(list);
    answered("projects");
  }

  function missed(name: string, again: () => void): void {
    if (ended) {
      return;
    }
    lost = true;
    others.set(name, again);
    listener.liveness("silent");
    later(AGAIN);
  }

  function settled(name: string): void {
    if (!ended && others.delete(name) && settles()) {
      calm();
    }
  }

  page.addEventListener("visibilitychange", turned);
  if (hidden()) {
    void askJobs();
  } else {
    open();
  }
  askRest();
  return { out, stop, tools, projects: taken, missed, settled };
}
