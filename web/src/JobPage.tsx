// A job's page: its head with the state, where and when it runs, which AI
// program launched its run where one did, and the
// buttons Stop, Run again, Clone and Delete, the delete's line under it, and the tabs
// Overview, Log, Files, Settings and Result, each an address, or under the head
// the screen that runs the job again, an address too. The page reads the job when it
// opens and again each time the stream tells a change of its state or its
// run, or where the first summary it is told differs from the job read; its
// state and sentence follow the stream. Its log is read from its tail and,
// while the job runs and the browser's tab is visible, read on as it grows.
// A read that gets no answer shows the band and is asked again as the
// loop asks; one that a newer read replaced, or that comes once the page was
// left, changes nothing, and a piece of another run is never appended. Once
// the tab is found not let in, the page asks nothing more.

import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { act, get, LONG } from "./api.ts";
import { deletes, empty, gone, NO_RESULT, NO_SETTING, NONE, pairs, runsAt, spaced, times } from "./job.ts";
import { FINAL, command } from "./jobs.ts";
import {
  appended,
  download,
  EVERY,
  last,
  LAST,
  opened,
  sized,
  tail,
  toned,
  why,
  type Shown,
  type Tone,
  type Toned,
} from "./log.ts";
import { FilesTab } from "./Files.tsx";
import type { Asking, Liveness } from "./live.ts";
import type { Launcher, Noticed } from "./launches.tsx";
import { AgainForm } from "./form/Form.tsx";
import { saves } from "./form/launch.ts";
import type { Adopt } from "./projects.ts";
import { Renamer, RenameBox, RenameSaid, useRename } from "./Rename.tsx";
import { AGAIN, form, jobAddress, TABS, type Tab } from "./route.ts";
import { Badge, Card, IDLE, MarkWords, Note, OFF, Reading, Said, useLeft, WarningIcon, type Asked } from "./ui.tsx";
import { utc } from "./words.ts";
import type {
  DeletedJob,
  JobPage as Page,
  JsonValue,
  LogPiece,
  Notice,
  ProjectList,
  Stopped,
  Summary,
  Tooled,
} from "./types.ts";

const TABBED: Record<Tab, string> = {
  overview: "Overview",
  log: "Log",
  files: "Files",
  settings: "Settings",
  result: "Result",
};

const BUTTON = `cursor-pointer rounded-control border px-4 py-2.25 leading-5 font-medium ${OFF}`;

const LINK = "font-medium text-accent no-underline hover:text-accent-strong";

// The job as the server answers it, read again on each change of its state
// or its run that the stream tells, and where the page opened before the
// stream told it the job, read again where the first summary told differs in
// state or run from the job read; gone where the server has it no more.
function useJob(id: string, summary: Summary | undefined, asking: Asking, deleting: () => boolean) {
  const [page, setPage] = useState<Page | null>(null);
  const [missing, setMissing] = useState(false);
  const turn = useRef(0);
  const reading = useRef(false);
  const left = useRef(false);
  const given = useRef(asking);
  given.current = asking;

  const read = useRef(async (again: boolean) => {
    if (given.current.shut() || (again && reading.current)) {
      return;
    }
    turn.current += 1;
    const mine = turn.current;
    reading.current = true;
    const answer = await get<Page>(`/api/jobs/${encodeURIComponent(id)}`);
    if (left.current || mine !== turn.current) {
      return;
    }
    reading.current = false;
    if (answer.kind === "out") {
      given.current.out();
    } else if (answer.kind === "ok") {
      setPage(answer.value);
      given.current.settled("job");
    } else if (answer.kind === "refused" && answer.status === 404) {
      setMissing(true);
      given.current.settled("job");
    } else {
      given.current.missed("job", () => void read.current(true));
    }
  });

  useEffect(() => {
    left.current = false;
    void read.current(false);
    return () => {
      left.current = true;
      given.current.settled("job");
    };
  }, []);

  // A change of state or run the stream tells reads the job again; a job the
  // stream deletes is gone, unless this page deletes it.
  const told = useRef<Summary | undefined>(summary);
  useEffect(() => {
    const before = told.current;
    told.current = summary;
    if (summary === undefined) {
      if (before !== undefined && !deleting()) {
        setMissing(true);
      }
    } else if (before !== undefined && (before.state !== summary.state || before.run !== summary.run)) {
      void read.current(false);
    }
  }, [summary, deleting]);

  // The first summary told to a page that opened without one is compared
  // with the job read, whichever comes second: the list it came in may hold a
  // change that no stream will tell.
  const unmatched = useRef(summary === undefined);
  useEffect(() => {
    if (unmatched.current && summary !== undefined && page !== null) {
      unmatched.current = false;
      if (summary.state !== page.job.state || summary.run !== page.job.run) {
        void read.current(false);
      }
    }
  }, [summary, page]);

  return { page, missing, reread: () => void read.current(false) };
}

// The log, read from its tail once the job is read and again where the job
// read is of another run than the log shown; while the job runs and the tab
// is visible, read on from where the last read ended, every 1.5 s, at once
// where a piece moved on and more is there, and once more after the job
// ended, also where its end is heard while a read is on its way. A piece that
// ends where it began holds back a character the log ends inside: the rest
// waits for the next read at the page's pace. A piece of another run, or one
// that does not go on from what is shown, reads the log again from its tail.
function useLog(id: string, page: Page | null, state: Summary["state"] | undefined, asking: Asking) {
  const [shown, setShown] = useState<Shown | null>(null);
  const now = useRef<Shown | null>(null);
  const turn = useRef(0);
  const reading = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const left = useRef(false);
  const running = useRef(false);
  // A read owed once the job ended while one was on its way.
  const owed = useRef(false);
  const given = useRef(asking);
  given.current = asking;

  // `from` is where a read from the tail starts; null reads on.
  const read = useRef(async (from: number | null): Promise<void> => {
    clearTimeout(timer.current);
    if (given.current.shut()) {
      return;
    }
    turn.current += 1;
    const mine = turn.current;
    reading.current = true;
    if (!running.current) {
      owed.current = false;
    }
    const before = now.current;
    const offset = from ?? before!.offset;
    const answer = await get<LogPiece>(`/api/jobs/${encodeURIComponent(id)}/log?offset=${offset}`);
    if (left.current || mine !== turn.current) {
      return;
    }
    reading.current = false;
    if (answer.kind === "out") {
      given.current.out();
      return;
    }
    if (answer.kind === "refused" && answer.status === 404) {
      given.current.settled("log");
      return;
    }
    if (answer.kind !== "ok") {
      given.current.missed("log", () => {
        if (!reading.current) {
          void read.current(from);
        }
      });
      return;
    }
    given.current.settled("log");
    const piece = answer.value;
    const next = from !== null || before === null ? opened(piece) : appended(before, piece);
    if (next === null) {
      void read.current(tail(piece.size));
      return;
    }
    now.current = next;
    setShown(next);
    if ((piece.offset > piece.from && piece.offset < piece.size) || owed.current) {
      void read.current(null);
      return;
    }
    if (running.current && document.visibilityState === "visible") {
      timer.current = setTimeout(() => void read.current(null), EVERY);
    }
  });

  useEffect(() => {
    left.current = false;
    const turned = () => {
      if (document.visibilityState === "visible" && running.current && now.current !== null && !reading.current) {
        void read.current(null);
      }
    };
    document.addEventListener("visibilitychange", turned);
    return () => {
      left.current = true;
      clearTimeout(timer.current);
      document.removeEventListener("visibilitychange", turned);
      given.current.settled("log");
    };
  }, []);
  useEffect(() => {
    if (page !== null && (now.current === null || now.current.run !== page.job.run)) {
      void read.current(tail(page.job.log_size));
    }
  }, [page]);
  useEffect(() => {
    const was = running.current;
    running.current = state !== undefined && !FINAL.has(state);
    if (!was || running.current) {
      return;
    }
    if (reading.current) {
      owed.current = true;
    } else if (now.current !== null) {
      void read.current(null);
    }
  }, [state]);

  return shown;
}

export function JobPage({
  id,
  tab,
  summary,
  liveness,
  asking,
  noticed,
  onDeleted,
  tools,
  projects,
  out,
  launcher,
  sending,
  adopt,
}: {
  id: string;
  tab: Tab | typeof AGAIN;
  // The job as the stream tells it, where the page holds it.
  summary: Summary | undefined;
  liveness: Liveness | null;
  asking: Asking;
  // The notices of the launch or the run again this tab made of the job, with
  // the run they were answered for.
  noticed: Noticed | null;
  onDeleted: (deleted: DeletedJob) => void;
  // What the screen that runs the job again needs of the page.
  tools: Tooled[] | null;
  projects: ProjectList | null;
  out: () => void;
  launcher: Launcher;
  sending: ReadonlySet<string>;
  adopt: Adopt;
}) {
  const deleting = useRef(false);
  const isDeleting = useRef(() => deleting.current).current;
  const { page, missing, reread } = useJob(id, summary, asking, isDeleting);
  const shown = useLog(id, page, (summary ?? page?.job)?.state, asking);
  const left = useLeft();
  // What the head's stop was answered, and the run it was asked of: a run
  // again starts with none.
  const [stopped, setStopped] = useState<{ run: number; asked: Asked }>({ run: 0, asked: IDLE });
  const [line, setLine] = useState(false);
  // Delete, which takes the focus back when Keep closes its line.
  const deleter = useRef<HTMLButtonElement>(null);
  const [removed, setRemoved] = useState<Asked>(IDLE);
  // The title's name is the job's summary, which the stream tells.
  const rename = useRename(id, (summary ?? page?.job)?.name ?? null, () => asking.out());

  // The crumbs: Jobs, the job, and on the screen that runs it again, that
  // screen, the job a link to its page.
  const crumbs = (
    <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1.5 text-small text-ink-muted [overflow-wrap:anywhere]">
      <a href="#/" className={LINK}>
        Jobs
      </a>
      <Chevron />
      {tab === AGAIN ? (
        <>
          <a href={jobAddress({ id, tab: "overview" })} className={`font-mono text-help ${LINK}`}>
            {id}
          </a>
          <Chevron />
          <span>Run again</span>
        </>
      ) : (
        <span className="font-mono text-help">{id}</span>
      )}
    </nav>
  );
  const job = summary ?? page?.job;
  if (missing) {
    return (
      <>
        {crumbs}
        <Note>{gone(id)}</Note>
      </>
    );
  }
  if (job === undefined || page === null) {
    return (
      <>
        {crumbs}
        <Reading what="job" liveness={liveness} />
      </>
    );
  }
  const offline = liveness === "silent" || liveness === "out";
  const ended = FINAL.has(job.state);
  const stopping = stopped.run === job.run ? stopped.asked : IDLE;
  // The notices show while the job is at the run they were answered for.
  const notices = noticed !== null && noticed.run === job.run ? noticed.notices : [];
  const asked = job.stop_asked || stopping.kind === "done";
  // A stop on its way, or asked, keeps Stop in the Tab order, marked off and
  // taking no press, so that it keeps the focus.
  const held = asked || stopping.kind === "sending";

  const stop = async () => {
    const run = job.run;
    setStopped({ run, asked: { kind: "sending" } });
    // The server may wait for the job's lock and then for its location to
    // take the signal, up to 30 s each: the stop is waited for as long as a
    // launch.
    const answer = await act<Stopped>("POST", `/api/jobs/${encodeURIComponent(id)}/stop`, LONG);
    if (left.current) {
      return;
    }
    if (answer.kind === "out") {
      asking.out();
      setStopped({ run, asked: IDLE });
    } else if (answer.kind === "ok") {
      setStopped({ run, asked: { kind: "done" } });
    } else if (answer.kind === "refused") {
      setStopped({ run, asked: { kind: "refused", error: answer.error } });
      if (answer.status === 409) {
        reread();
      }
    } else {
      setStopped({ run, asked: { kind: "lost" } });
    }
  };
  const remove = async () => {
    if (deleting.current) {
      return;
    }
    deleting.current = true;
    setRemoved({ kind: "sending" });
    const answer = await act<DeletedJob>("DELETE", `/api/jobs/${encodeURIComponent(id)}`, LONG);
    if (left.current) {
      return;
    }
    if (answer.kind === "ok") {
      onDeleted(answer.value);
      return;
    }
    deleting.current = false;
    if (answer.kind === "out") {
      asking.out();
      setRemoved(IDLE);
    } else if (answer.kind === "refused") {
      setRemoved({ kind: "refused", error: answer.error });
    } else {
      setRemoved({ kind: "lost" });
    }
  };

  return (
    <>
      <header className="flex min-w-0 flex-col gap-2.5">
        {crumbs}
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex min-w-0 flex-col gap-1.5 [overflow-wrap:anywhere]">
            <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2">
              <h1 className="m-0 font-display text-title font-semibold tracking-title text-ink-strong">
                {command(job)}
                {job.name !== null && <span className="font-medium text-ink-muted"> · {job.name}</span>}
              </h1>
              <Badge state={job.state} />
              <MarkWords marks={job.marks} />
              <Renamer rename={rename} small={false} />
            </div>
            {rename.open && <RenameBox rename={rename} offline={offline} />}
            <RenameSaid rename={rename} />
            <p className="m-0 text-ink-soft">
              {job.message}
              {asked && !ended && <span className="text-ink-muted"> · stop asked</span>}
            </p>
            <p className="m-0 text-small text-ink-muted">
              {job.run > 1 && `run ${job.run} · `}
              {job.project} · runs at {runsAt(job)} · {job.by !== null && `by ${job.by} · `}
              {times(job)}
            </p>
          </div>
          <div className="flex flex-wrap gap-2.5">
            {!ended && (
              <button
                type="button"
                disabled={offline && !held}
                aria-disabled={held || undefined}
                onClick={() => {
                  if (!held) {
                    void stop();
                  }
                }}
                className={`${BUTTON} border-line-strong bg-button text-ink`}
              >
                Stop
              </button>
            )}
            {ended && (
              <a
                href={jobAddress({ id, tab: AGAIN })}
                aria-current={tab === AGAIN ? "page" : undefined}
                className={`${BUTTON} border-line-strong bg-button text-ink no-underline`}
              >
                Run again
              </a>
            )}
            <a
              href={form({ project: job.project, app: job.app, words: job.words, from: id })}
              className={`${BUTTON} border-line-strong bg-button text-ink no-underline`}
            >
              Clone
            </a>
            <button
              ref={deleter}
              type="button"
              aria-expanded={line}
              disabled={removed.kind === "sending"}
              onClick={() => setLine(!line)}
              className={`${BUTTON} border-failed-border bg-button text-failed`}
            >
              Delete
            </button>
          </div>
        </div>
        <Said asked={stopping} what="stop" />
      </header>
      {line && (
        <div className="flex flex-col gap-3 rounded-box border border-failed-line bg-failed-wash px-4 py-3 text-failed-ink">
          <p className="m-0">{deletes(page.places, ended)}</p>
          <Said asked={removed} what="delete" />
          <div className="flex flex-wrap gap-2.5">
            <button
              type="button"
              disabled={offline || removed.kind === "sending"}
              onClick={() => void remove()}
              className={`${BUTTON} border-danger bg-danger font-semibold text-on-danger`}
            >
              {removed.kind === "sending" ? "Deleting…" : "Delete it"}
            </button>
            <button
              type="button"
              disabled={removed.kind === "sending"}
              onClick={() => {
                setLine(false);
                deleter.current?.focus();
              }}
              className={`${BUTTON} border-line-strong bg-button text-ink`}
            >
              Keep
            </button>
          </div>
        </div>
      )}
      {tab === AGAIN && (
        <AgainForm
          page={page}
          tools={tools}
          projects={projects}
          liveness={liveness}
          out={out}
          asking={asking}
          launcher={launcher}
          sending={sending}
          adopt={adopt}
        />
      )}
      {tab !== AGAIN && (
        <nav aria-label="Job" className="flex flex-wrap gap-x-7 border-b border-line">
          {TABS.map((each) => (
            <a
              key={each}
              href={jobAddress({ id, tab: each })}
              aria-current={each === tab ? "page" : undefined}
              className={`-mb-px border-b-2 px-0.5 py-2.5 no-underline ${
                each === tab
                  ? "border-accent font-semibold text-accent-strong"
                  : "border-transparent font-medium text-ink-soft"
              }`}
            >
              {TABBED[each]}
            </a>
          ))}
        </nav>
      )}
      {tab === "overview" && <Overview id={id} job={job} page={page} shown={shown} notices={notices} />}
      {tab === "log" && <LogCard id={id} job={job} shown={shown} whole />}
      {tab === "files" && <FilesTab key={page.job.run} id={id} places={page.places} asking={asking} liveness={liveness} />}
      {tab === "settings" && <SettingsGiven page={page} whole />}
      {tab === "result" && (
        <Card label="Result">
          <div className="px-5 py-4">
            <Result result={page.result} ended={FINAL.has(page.job.state)} />
          </div>
        </Card>
      )}
    </>
  );
}

function Chevron() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M9 6l6 6-6 6" />
    </svg>
  );
}

function Overview({
  id,
  job,
  page,
  shown,
  notices,
}: {
  id: string;
  job: Summary;
  page: Page;
  shown: Shown | null;
  notices: Notice[];
}) {
  const failed = job.state === "failed" && shown !== null ? why(shown.text) : null;
  return (
    <div className="flex flex-wrap items-start gap-6">
      <div className="flex min-w-0 grow-999 basis-130 flex-col gap-6">
        {failed !== null && (
          <section
            aria-label="Why it failed"
            className="flex flex-col gap-2 rounded-card border border-failed-line bg-failed-wash px-5 py-4.5"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
              <h2 className="m-0 font-display text-section font-semibold text-failed-ink">Why it failed</h2>
              <span className="text-small text-failed-ink">{job.message}</span>
            </div>
            <div className="flex items-start gap-2.5">
              <Refused />
              <code className="font-mono font-medium whitespace-pre-wrap text-failed">{failed.join("\n")}</code>
            </div>
            <span className="text-help text-ink-muted">from the log's end</span>
          </section>
        )}
        {notices.length > 0 && (
          <section aria-label="Notices" className="flex flex-col gap-1.5 rounded-box border border-waiting-line bg-waiting-soft px-4 py-3">
            {notices.map((notice, at) => (
              <p key={at} className="m-0 flex items-start gap-2 text-small font-medium text-waiting">
                <WarningIcon className="mt-1 flex-none" />
                {notice.message}
              </p>
            ))}
          </section>
        )}
        <LogCard id={id} job={job} shown={shown} whole={false} />
      </div>
      <div className="flex min-w-0 grow basis-70 flex-col gap-6">
        <Card label="Details">
          <div className="flex flex-col gap-3.5 px-5 pt-4.5 pb-5">
            <h2 className="m-0 font-display text-base font-semibold text-ink-strong">Details</h2>
            <dl className="m-0 grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-2.5 text-small">
              <Term name="Project">{job.project}</Term>
              <Term name="Runs at">{runsAt(job)}</Term>
              <Term name="Started">{utc(job.launched)}</Term>
              {job.ended !== null && <Term name="Ended">{utc(job.ended)}</Term>}
              <Term name="Run">{job.run}</Term>
              <Term name="Result">
                <Result result={page.result} ended={FINAL.has(page.job.state)} inline />
              </Term>
            </dl>
          </div>
        </Card>
        <SettingsGiven page={page} whole={false} />
      </div>
    </div>
  );
}

function Term({ name, children }: { name: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-muted [overflow-wrap:anywhere]">{name}</dt>
      <dd className="m-0 min-w-0 text-ink-strong tabular-nums">{children}</dd>
    </>
  );
}

// A job's result: its key and value pairs, JSON where it nests; a result that
// is no object as JSON; none, after the job ended, or not yet.
function Result({ result, ended, inline = false }: { result: JsonValue; ended: boolean; inline?: boolean }) {
  if (result === null) {
    return <span className="text-ink-muted">{ended ? NONE : NO_RESULT}</span>;
  }
  const found = pairs(result);
  if (found === null) {
    return <code className="font-mono">{spaced(result)}</code>;
  }
  if (inline) {
    return <span>{found.map(([key, value]) => `${key} ${value}`).join(" · ")}</span>;
  }
  // The names' column takes at most half the card, as Settings given's does,
  // so that a name of one long word leaves its value whole beside it.
  return (
    <dl className="m-0 grid grid-cols-[fit-content(50%)_minmax(0,1fr)] gap-x-4 gap-y-2 text-small">
      {found.map(([key, value]) => (
        <Term key={key} name={key}>
          <code className="font-mono">{value}</code>
        </Term>
      ))}
    </dl>
  );
}

// What was given to the job, exactly, the location as it was used and the
// version of the tool the settings were written for; under 640 px its JSON
// wraps, where wider it scrolls sideways.
function SettingsGiven({ page, whole }: { page: Page; whole: boolean }) {
  const record = page.record;
  const location = record.location;
  return (
    <Card label="Settings given">
      <div className="flex flex-col gap-3 px-5 pt-4.5 pb-5">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="m-0 font-display text-base font-semibold text-ink-strong">Settings given</h2>
          {!whole && (
            <a href={jobAddress({ id: record.id, tab: "settings" })} className={`text-small ${LINK}`}>
              Settings tab
            </a>
          )}
        </div>
        {empty(page.settings) ? (
          <Note>{NO_SETTING}</Note>
        ) : (
          <div className="overflow-x-auto rounded-control border border-line-soft bg-sunk px-3 py-2.5 font-mono text-help leading-5 whitespace-pre text-ink max-sm:whitespace-pre-wrap max-sm:[overflow-wrap:anywhere]">
            {whole ? JSON.stringify(page.settings, null, 2) : spaced(page.settings)}
          </div>
        )}
        <dl className="m-0 grid grid-cols-[fit-content(50%)_minmax(0,1fr)] gap-x-4 gap-y-2 text-small">
          <Term name={String(location["name"])}>
            <code className="font-mono text-help">{saves(location)}</code>
          </Term>
          <Term name="for">
            {record.app} {record.version ?? "without a version"}
          </Term>
        </dl>
      </div>
    </Card>
  );
}

// The log: on Overview its last lines and a link to the Log tab, on the Log
// tab what is in view, following its end while the person is at the bottom,
// and keeping the lines they read where they are while they are not; its
// size and a link that downloads it whole. The box keeps the place itself, so
// the browser's own scroll anchoring is off: both would move it. Under 640 px
// a long line wraps at the box's width; wider, it scrolls sideways.
function LogCard({ id, job, shown, whole }: { id: string; job: Summary; shown: Shown | null; whole: boolean }) {
  const size = shown?.size ?? job.log_size;
  // The lines drawn, each in the tone it has in the whole log.
  const drawing = useMemo(
    () => (shown === null ? [] : whole ? toned(shown.text) : last(shown.text, LAST)),
    [shown, whole],
  );
  const box = useRef<HTMLDivElement>(null);
  const bottom = useRef(true);
  // The run drawn last, and the line breaks dropped from its top then.
  const drawn = useRef<{ run: number; dropped: number } | null>(null);
  useLayoutEffect(() => {
    const held = box.current;
    const before = drawn.current;
    drawn.current = shown === null ? null : { run: shown.run, dropped: shown.dropped };
    if (held === null) {
      return;
    }
    if (bottom.current) {
      held.scrollTop = held.scrollHeight;
    } else if (whole && shown !== null && before !== null && before.run === shown.run && shown.dropped > before.dropped) {
      // Each line dropped from the top took one row of the box away above the
      // person's place: the box moves up by as many rows.
      const rows = shown.dropped - before.dropped;
      held.scrollTop -= rows * parseFloat(getComputedStyle(held).lineHeight);
    }
  }, [drawing]);
  return (
    <Card label="Log">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line-soft px-5 py-3.5">
        <h2 className="m-0 font-display text-base font-semibold text-ink-strong">Log</h2>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-small text-ink-muted">
          {size > 0 && (
            <>
              <span>
                <code className="font-mono text-help">job.log</code> {sized(size)}
              </span>
              <a href={download(id)} className={LINK}>
                download
              </a>
            </>
          )}
          {!whole && (
            <a href={jobAddress({ id, tab: "log" })} className={LINK}>
              Log tab
            </a>
          )}
        </div>
      </div>
      {size === 0 ? (
        <p className="m-0 px-5 py-3.5 text-ink-muted">No log yet.</p>
      ) : (
        <>
          {whole && shown !== null && shown.start > 0 && (
            <p className="m-0 border-b border-line-soft bg-sunk px-5 py-2.25 text-small text-ink-muted">
              The first {sized(shown.start)} are not shown;{" "}
              <a href={download(id)} className={LINK}>
                download the log
              </a>
              .
            </p>
          )}
          <div
            ref={box}
            onScroll={(event) => {
              const held = event.currentTarget;
              bottom.current = held.scrollHeight - held.scrollTop - held.clientHeight < 8;
            }}
            className={`overflow-auto [overflow-anchor:none] py-2.5 font-mono text-help leading-5.5 whitespace-pre text-ink max-sm:whitespace-pre-wrap max-sm:[overflow-wrap:anywhere] ${
              whole ? "max-h-[60vh]" : ""
            }`}
          >
            <LogLines lines={drawing} />
          </div>
        </>
      )}
    </Card>
  );
}

const TONED: Record<Exclude<Tone, "plain">, string> = {
  warned: "bg-log-warned-wash text-log-warned",
  failed: "bg-failed-wash text-log-failed",
};

// A log's lines in their tones: the plain lines that follow each other as one
// text, a rose or amber line on its own, its sign where the line names its
// tone itself.
function LogLines({ lines }: { lines: Toned[] }) {
  const runs = useMemo(() => {
    const found: ({ tone: "plain"; text: string } | { tone: Exclude<Tone, "plain">; text: string; own: boolean })[] = [];
    for (const line of lines) {
      const before = found.at(-1);
      if (line.tone !== "plain") {
        found.push({ tone: line.tone, text: line.text, own: line.own });
      } else if (before?.tone === "plain") {
        before.text += `\n${line.text}`;
      } else {
        found.push({ tone: "plain", text: line.text });
      }
    }
    return found;
  }, [lines]);
  return runs.map((run, at) =>
    run.tone === "plain" ? (
      <div key={at} className="pr-5 pl-11.5">
        {run.text}
      </div>
    ) : (
      <div key={at} className={`flex gap-3 px-5 ${TONED[run.tone]} ${run.own && run.tone === "failed" ? "font-medium" : ""}`}>
        {run.own ? <Sign tone={run.tone} /> : <span className="w-3.5 flex-none" />}
        <span className="max-sm:min-w-0">{run.text}</span>
      </div>
    ),
  );
}

function Sign({ tone }: { tone: Exclude<Tone, "plain"> }) {
  return tone === "warned" ? (
    <svg width="14" height="22" viewBox="0 0 12 22" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="flex-none">
      <path d="M6 6.5l4.8 8.5H1.2z" />
      <path d="M6 10v1.8M6 13.4h.01" />
    </svg>
  ) : (
    <svg width="14" height="22" viewBox="0 0 12 22" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" aria-hidden="true" className="flex-none">
      <circle cx="6" cy="11" r="4.8" />
      <path d="M4.2 9.2l3.6 3.6M7.8 9.2l-3.6 3.6" />
    </svg>
  );
}

function Refused() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true" className="mt-0.75 flex-none text-failed">
      <circle cx="12" cy="12" r="9" />
      <path d="M9 9l6 6M15 9l-6 6" />
    </svg>
  );
}
