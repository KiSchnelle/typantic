// The four places of the side bar: Jobs, New job, Projects and Tools, with
// Tools' AI programs.

import { useEffect, useId, useRef, useState } from "react";
import { AiPrograms } from "./AiPrograms.tsx";
import { act, LONG } from "./api.ts";
import { found, offered, served, summary } from "./commands.ts";
import { Opening } from "./form/Form.tsx";
import { choices, command, counts, FINAL, matching, ofProject, shown, SHOWN } from "./jobs.ts";
import type { Asking, Liveness } from "./live.ts";
import type { Launcher } from "./launches.tsx";
import { unseen } from "./narrow.ts";
import { taken, type Adopt } from "./projects.ts";
import { Renamer, RenameBox, RenameSaid, useRename } from "./Rename.tsx";
import { address, form, jobAddress, projectAddress, type Opened, type Place } from "./route.ts";
import {
  Badge,
  Card,
  FindBox,
  Heading,
  IDLE,
  MarkWords,
  Note,
  OFF,
  PlusIcon,
  Reading,
  Said,
  StateIcon,
  useLeft,
  WarningIcon,
  type Asked,
} from "./ui.tsx";
import { utc } from "./words.ts";
import type {
  PageData,
  ProjectList,
  Row,
  State,
  Stopped,
  Summary,
  Tooled,
} from "./types.ts";

// The sentence under each place's title: what it lists.
const SAID: Record<Place, string> = {
  jobs: "Every project's jobs, newest first. Rows change by themselves as the server learns of them.",
  new: "Pick a command. Its form is made from the tool's own settings; the tool decides what is valid.",
  projects:
    "A project holds the folders a form may browse, where its jobs run, and its usual values.",
  tools:
    "Every tool installed beside the server, with its version and how many commands New job offers of it. A tool or a command that cannot be used says why.",
};

const HERE_ONLY =
  "Jobs run on this machine. To run at Slurm or over ssh, add a location to a project.";

function noTool(page: PageData): string {
  return (
    "No tool is served yet. A tool is served once its pyproject.toml names it in " +
    `the entry-point group ${page.group}; reload this page after installing it.`
  );
}

// Whether every saved location runs jobs on this machine.
function hereOnly(projects: ProjectList | null): boolean {
  return (
    projects !== null &&
    Object.values(projects.projects).every((project) =>
      Object.values(project.locations).every((location) => location.kind === "local"),
    )
  );
}

// Jobs: the chips, Find and, where more than one project could be chosen or
// the address names one, the choice of the project whose jobs are shown, held
// in the address as the chip is; then the table.
export function JobsPlace({
  jobs,
  state,
  of,
  projects,
  liveness,
  out,
}: {
  jobs: Summary[] | null;
  state: State | null;
  of: string | null;
  projects: ProjectList | null;
  liveness: Liveness | null;
  out: () => void;
}) {
  // What Find holds: kept while the place is open, across its chips, and
  // neither in the address nor in the tab.
  const [find, setFind] = useState("");
  const none = useId();
  // New job, at the right of the title whatever the jobs are, the first day
  // too.
  const newJob = (
    <a
      href={address({ place: "new", state: null, of: null, form: null, job: null, project: null })}
      className="inline-flex items-center gap-2 rounded-control border border-accent bg-accent px-4 py-2.25 leading-5 font-semibold text-on-accent no-underline"
    >
      <PlusIcon />
      New job
    </a>
  );
  return (
    <>
      <Heading said={SAID.jobs} aside={newJob}>
        Jobs
      </Heading>
      {jobs === null ? (
        <Reading what="jobs" liveness={liveness} />
      ) : jobs.length === 0 && of === null ? (
        <Note>No jobs yet: choose a command in New job.</Note>
      ) : (
        <Found
          jobs={jobs}
          state={state}
          of={of}
          names={choices(projects === null ? [] : Object.keys(projects.projects), jobs, of)}
          find={find}
          onFind={setFind}
          none={none}
          offline={liveness === "silent" || liveness === "out"}
          out={out}
        />
      )}
    </>
  );
}

// The chips, Find, the project's choice, and the table of the chosen
// project's jobs whose row holds what Find holds, all counted from them; where
// the chosen project has no job, a sentence that says so in place of the
// table, which describes the choice; else where a text is typed and no job of
// the chosen chip holds it, one that says that, which describes the box. The
// table stays under it, drawing nothing, so that its Show all holds whatever
// is typed.
function Found({
  jobs,
  state,
  of,
  names,
  find,
  onFind,
  none,
  offline,
  out,
}: {
  jobs: Summary[];
  state: State | null;
  of: string | null;
  names: string[];
  find: string;
  onFind: (find: string) => void;
  none: string;
  offline: boolean;
  out: () => void;
}) {
  const own = ofProject(jobs, of);
  const found = matching(own, find);
  const asked = find.trim();
  const empty = of !== null && own.length === 0;
  const missing = !empty && asked !== "" && shown(found, state, false).total === 0;
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <Chips jobs={found} state={state} of={of} />
        <div className="flex min-w-0 items-center gap-3 max-sm:grow max-sm:basis-full max-sm:flex-wrap">
          {(names.length > 1 || of !== null) && (
            <ProjectChoice names={names} state={state} of={of} described={empty ? none : undefined} />
          )}
          <FindBox
            label="Find"
            value={find}
            onChange={onFind}
            described={missing ? none : undefined}
            className="min-w-55 shrink grow-0 basis-75 max-sm:grow max-sm:basis-full"
          />
        </div>
      </div>
      {empty && <Note id={none}>{`Project ${of} has no job.`}</Note>}
      {missing && <Note id={none}>{`No job matches ${asked}.`}</Note>}
      <JobTable
        key={JSON.stringify([state, of])}
        jobs={found}
        state={state}
        offline={offline}
        out={out}
      />
    </>
  );
}

// The choice of the project whose jobs Jobs shows: All projects, then each
// project by its name; choosing one changes Jobs' address, the chip kept.
function ProjectChoice({
  names,
  state,
  of,
  described,
}: {
  names: string[];
  state: State | null;
  of: string | null;
  described: string | undefined;
}) {
  const id = useId();
  return (
    <div className="relative flex flex-none items-center gap-2 rounded-control border border-line-strong bg-field pl-3 focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-accent max-sm:grow">
      <label htmlFor={id} className="text-small whitespace-nowrap text-ink-muted">
        Project
      </label>
      <select
        id={id}
        value={of ?? ""}
        aria-describedby={described}
        onChange={(event) => {
          const chosen = event.target.value;
          window.location.hash = address({
            place: "jobs",
            state,
            of: chosen === "" ? null : chosen,
            form: null,
            job: null,
            project: null,
          });
        }}
        className="min-w-0 max-w-60 flex-1 cursor-pointer appearance-none border-0 bg-transparent py-2 pr-8.5 text-base text-ink-strong focus:outline-hidden"
      >
        <option value="">All projects</option>
        {names.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </select>
      <svg
        width="14"
        height="14"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
        className="pointer-events-none absolute top-1/2 right-3 -mt-1.75 text-ink-muted"
      >
        <path d="M6 9l6 6 6-6" />
      </svg>
    </div>
  );
}

function Chips({ jobs, state, of }: { jobs: Summary[]; state: State | null; of: string | null }) {
  const counted = counts(jobs);
  const chips: [State | null, number][] = [
    [null, jobs.length],
    ["running", counted.running],
    ["queued", counted.queued],
    ["failed", counted.failed],
    ["stopped", counted.stopped],
    ["done", counted.done],
  ];
  return (
    <div role="group" aria-label="Filter by state" className="flex flex-wrap gap-2">
      {chips.map(([chip, count]) => {
        const chosen = chip === state;
        return (
          <button
            key={chip ?? "all"}
            type="button"
            aria-pressed={chosen}
            onClick={() => {
              window.location.hash = address({ place: "jobs", state: chip, of, form: null, job: null, project: null });
            }}
            className={
              "inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1.5 text-chip " +
              (chosen
                ? "border-accent bg-accent-soft font-semibold text-accent-strong"
                : "border-line-chip bg-button font-medium text-ink-soft")
            }
          >
            {chip !== null && <StateIcon state={chip} />}
            {chip ?? "all"}
            <span className={`tabular-nums ${chosen ? "" : "text-ink-muted"}`}>{count}</span>
          </button>
        );
      })}
    </div>
  );
}

function JobTable({
  jobs,
  state,
  offline,
  out,
}: {
  jobs: Summary[];
  state: State | null;
  offline: boolean;
  out: () => void;
}) {
  // Show all, held for the table's chip and project, its key, until either
  // changes or Jobs is left.
  const [all, setAll] = useState(false);
  const { rows, total } = shown(jobs, state, all);
  if (rows.length === 0) {
    return null;
  }
  const head = "border-b border-line px-3 py-2.5 text-left text-label font-medium text-ink-muted";
  // Under 640 px each row is a card and the head is read, not shown: the
  // table's elements keep their roles, so a card is read as its row.
  return (
    <Card label="Jobs, newest first">
      <div className="overflow-x-auto">
        <table className="w-full min-w-160 border-collapse max-sm:block max-sm:min-w-0">
          <thead className="max-sm:sr-only">
            <tr className="bg-sunk">
              <th scope="col" className={`${head} pl-5 whitespace-nowrap`}>
                State
              </th>
              <th scope="col" className={head}>
                Job
              </th>
              <th scope="col" className={`${head} whitespace-nowrap`}>
                Where it runs
              </th>
              <th scope="col" className={`${head} whitespace-nowrap`}>
                Started
              </th>
              <th scope="col" className={`${head} pr-5 text-right`}>
                Action
              </th>
            </tr>
          </thead>
          <tbody className="max-sm:block">
            {rows.map((job) => (
              <JobRow key={job.id} job={job} offline={offline} out={out} />
            ))}
          </tbody>
        </table>
      </div>
      {total > rows.length && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-5 py-3 text-small text-ink-muted">
          <span>… the newest {SHOWN}</span>
          <button
            type="button"
            onClick={() => setAll(true)}
            className="cursor-pointer rounded-control border border-line-strong bg-button px-3 py-1 text-small font-medium text-ink"
          >
            Show all {total}
          </button>
        </div>
      )}
    </Card>
  );
}

// A job's row: its state, command, name, run and marks, a small pencil at the
// end of that line, Rename, which opens the name's box under it, the sentence
// of its state, where it runs and, where an AI program launched its run, which
// (`by helper`), when it was launched, and Stop on a queued or running row.
// Stop is off while its answer is on its way and once the stop
// was asked, marked so and keeping the focus, and the sentence then adds
// `stop asked`; a refusal, or no answer, is said under it. What the row's
// stop was answered holds while the job is at the run and in the state the
// stop was asked in. Under 640 px the row is a card: the state's badge and
// the time at its top, then the command, the state's sentence, where it runs
// and Stop, each on its line.
function JobRow({ job, offline, out }: { job: Summary; offline: boolean; out: () => void }) {
  const [stopped, setStopped] = useState<{ state: State; run: number; asked: Asked }>({
    state: job.state,
    run: job.run,
    asked: IDLE,
  });
  const left = useLeft();
  const rename = useRename(job.id, job.name, out);
  const ended = FINAL.has(job.state);
  const sending = stopped.asked.kind === "sending";
  const asked = stopped.state === job.state && stopped.run === job.run ? stopped.asked : IDLE;
  const stopAsked = !ended && (job.stop_asked || asked.kind === "done");
  const held = stopAsked || sending;
  const stop = async () => {
    const { state, run } = job;
    setStopped({ state, run, asked: { kind: "sending" } });
    const answer = await act<Stopped>("POST", `/api/jobs/${encodeURIComponent(job.id)}/stop`, LONG);
    if (left.current) {
      return;
    }
    if (answer.kind === "out") {
      out();
      setStopped({ state, run, asked: IDLE });
    } else if (answer.kind === "ok") {
      setStopped({ state, run, asked: { kind: "done" } });
    } else if (answer.kind === "refused") {
      setStopped({ state, run, asked: { kind: "refused", error: answer.error } });
    } else {
      setStopped({ state, run, asked: { kind: "lost" } });
    }
  };
  const cell = "border-b border-line-soft px-3 py-4 align-top max-sm:block max-sm:border-0 max-sm:p-0";
  return (
    <tr className="max-sm:grid max-sm:grid-cols-[auto_minmax(0,1fr)] max-sm:items-center max-sm:gap-x-3 max-sm:gap-y-1.5 max-sm:border-b max-sm:border-line-soft max-sm:px-4 max-sm:py-3.5">
      <td className={`${cell} pl-5 whitespace-nowrap max-sm:row-start-1`}>
        <Badge state={job.state} />
      </td>
      <td className={`${cell} max-sm:col-span-2 max-sm:row-start-2`}>
        <div className="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5">
          <a
            href={jobAddress({ id: job.id, tab: "overview" })}
            className="font-semibold text-ink-strong no-underline hover:text-accent-strong"
          >
            {command(job)}
          </a>
          {job.name !== null && <span className="text-ink-soft [overflow-wrap:anywhere]">· {job.name}</span>}
          {job.run > 1 && <span className="text-small text-ink-muted">run {job.run}</span>}
          <MarkWords marks={job.marks} />
          <Renamer rename={rename} small />
        </div>
        {rename.open && (
          <div className="mt-1.5">
            <RenameBox rename={rename} offline={offline} />
          </div>
        )}
        <div className="mt-0.5 text-small text-ink-muted">
          {job.message}
          {stopAsked && " · stop asked"}
        </div>
        <RenameSaid rename={rename} />
      </td>
      <td className={`${cell} whitespace-nowrap max-sm:col-span-2 max-sm:row-start-3 max-sm:whitespace-normal`}>
        {job.project}
        {typeof job.location === "string" && <span className="text-ink-muted"> · {job.location}</span>}
        {job.by !== null && <span className="text-ink-muted [overflow-wrap:anywhere]"> · by {job.by}</span>}
      </td>
      <td
        className={`${cell} whitespace-nowrap text-ink-soft tabular-nums max-sm:col-start-2 max-sm:row-start-1 max-sm:justify-self-end max-sm:text-small`}
      >
        {utc(job.launched)}
      </td>
      <td className="border-b border-line-soft py-3 pr-5 pl-3 text-right align-top max-sm:col-span-2 max-sm:row-start-4 max-sm:block max-sm:border-0 max-sm:p-0 max-sm:pt-1 max-sm:text-left max-sm:empty:sr-only">
        {!ended && (
          <div className="flex flex-col items-end gap-1 max-sm:items-start">
            <button
              type="button"
              disabled={offline && !held}
              aria-disabled={held || undefined}
              onClick={() => {
                if (!held) {
                  void stop();
                }
              }}
              className={`cursor-pointer rounded-control border border-line-strong bg-button px-3 py-1.25 text-small font-medium text-ink ${OFF}`}
            >
              Stop
            </button>
            <Said asked={asked} what="stop" />
          </div>
        )}
      </td>
    </tr>
  );
}

// A tool's commands, as New job lists them, each with the first paragraph of
// its help, as the command line's list has it, and a link to its form for
// `project`; the open one is marked.
function Commands({
  tool,
  rows,
  project,
  open,
}: {
  tool: Tooled;
  rows: Row[];
  project: string;
  open: Opened | null;
}) {
  return (
    <div className="flex flex-col gap-1 [overflow-wrap:anywhere]">
      <ToolHead tool={tool} />
      {rows.map((row) => {
        const words = row.words.join(" ");
        const marked = open !== null && open.app === tool.name && open.words.join(" ") === words;
        return (
          <a
            key={words}
            href={form({ project, app: tool.name, words: row.words })}
            aria-current={marked ? "page" : undefined}
            className={`flex flex-col gap-0.5 rounded-control px-2.5 py-2 no-underline ${
              marked ? "bg-accent-soft" : "hover:bg-sunk"
            }`}
          >
            <span className="flex items-center justify-between gap-2">
              <span className={`font-semibold ${marked ? "text-accent-strong" : "text-ink"}`}>
                {words}
              </span>
              <MarkWords marks={row.marks} />
            </span>
            <span className={`text-help ${marked ? "text-ink-soft" : "text-ink-muted"}`}>
              {summary(row.help)}
            </span>
          </a>
        );
      })}
    </div>
  );
}

// A tool's name as it is called, and its version where it has one.
function ToolHead({ tool }: { tool: Tooled }) {
  return (
    <div className="flex items-baseline justify-between gap-2 px-2.5 pb-0.5">
      <h2 className="m-0 font-display text-base font-semibold text-ink-strong">{tool.name}</h2>
      {tool.version !== null && (
        <span className="font-mono text-label text-ink-muted">{tool.version}</span>
      )}
    </div>
  );
}

// A tool on Tools: its name and version, and how many commands New job offers
// of it, a link to New job; or, where it could not be described, why. Under
// that, each command of it that a list would show but that cannot be used,
// with why; a hidden one is in no list.
function ToolEntry({ tool }: { tool: Tooled }) {
  const { offered: count, unusable } = served(tool);
  const commands = count === 1 ? "1 command" : `${count} commands`;
  return (
    <div className="flex flex-col gap-1 [overflow-wrap:anywhere]">
      <ToolHead tool={tool} />
      {tool.error === null ? (
        <p className="m-0 px-2.5 text-help text-ink-muted">
          {count > 0 ? (
            <a
              href="#/new"
              aria-label={`${commands} of ${tool.name}, in New job`}
              className="font-medium text-accent-strong no-underline hover:underline"
            >
              {commands}
            </a>
          ) : (
            commands
          )}
        </p>
      ) : (
        <p className="m-0 flex items-start gap-2 px-2.5 py-1.5 text-help text-ink-muted">
          <WarningIcon className="mt-0.5 flex-none text-stopped" />
          <span>not described: {tool.error}</span>
        </p>
      )}
      {unusable.map((row) => (
        <p key={row.words.join(" ")} className="m-0 flex flex-col gap-0.5 px-2.5 py-1.5">
          <span className="font-semibold text-ink-muted">{row.words.join(" ")}</span>
          <span className="text-help text-ink-muted">cannot be used: {row.error}</span>
        </p>
      ))}
    </div>
  );
}

// New job: the commands that can be used, each a link to its form for the
// tab's project, and the form an address opens. A form that opens, from the
// list or as a clone, whose top stands out of what the window shows once the
// tools are in, as under the list where the two do not fit side by side, is
// brought to the window's top; one that opens in view stays where it is.
// Another project for the same form moves nothing.
export function NewJobPlace({
  page,
  tools,
  projects,
  project,
  opened,
  liveness,
  out,
  asking,
  launcher,
  sending,
  adopt,
}: {
  page: PageData;
  tools: Tooled[] | null;
  projects: ProjectList | null;
  project: string;
  opened: Opened | null;
  liveness: Liveness | null;
  out: () => void;
  asking: Asking;
  launcher: Launcher;
  sending: ReadonlySet<string>;
  adopt: Adopt;
}) {
  // What Find a command holds: kept while New job is open, a form opened
  // from it and another command chosen included.
  const [find, setFind] = useState("");
  const none = useId();
  const shown = useRef<HTMLDivElement>(null);
  const opening = opened === null ? null : JSON.stringify([opened.app, opened.words, opened.from ?? null]);
  const brought = useRef<string | null>(null);
  useEffect(() => {
    if (opening === null) {
      brought.current = null;
      return;
    }
    if (tools === null || brought.current === opening) {
      return;
    }
    brought.current = opening;
    const form = shown.current!;
    if (unseen(form.getBoundingClientRect().top)) {
      form.scrollIntoView({ block: "start" });
    }
  }, [opening, tools]);
  const all = offered(tools ?? []);
  const kept = found(all, find);
  const missing = kept.length === 0;
  const list = all.length > 0 && (
    <Card label="Commands">
      <div className="flex flex-col gap-4.5 p-4">
        <FindBox
          label="Find a command"
          value={find}
          onChange={setFind}
          described={missing ? none : undefined}
        />
        {kept.map(({ tool, rows }) => (
          <Commands
            key={`${tool.name} ${tool.distribution}`}
            tool={tool}
            rows={rows}
            project={project}
            open={opened}
          />
        ))}
        {missing && <Note id={none}>{`No command matches ${find.trim()}.`}</Note>}
      </div>
    </Card>
  );
  return (
    <>
      <Heading said={SAID.new}>New job</Heading>
      {hereOnly(projects) && <Note>{HERE_ONLY}</Note>}
      {tools === null && <Reading what="tools" liveness={liveness} />}
      {tools !== null && tools.length === 0 && <Note>{noTool(page)}</Note>}
      {(list || opened !== null) && (
        <div className="flex flex-wrap items-start gap-6">
          {list && (
            <div className={opened === null ? "w-full max-w-xl" : "min-w-0 grow basis-65"}>
              {list}
            </div>
          )}
          {opened !== null && (
            <div ref={shown} className="min-w-0 grow-999 basis-130">
              <Opening
                opened={opened}
                tools={tools}
                projects={projects}
                liveness={liveness}
                out={out}
                asking={asking}
                launcher={launcher}
                sending={sending}
                adopt={adopt}
              />
            </div>
          )}
        </div>
      )}
    </>
  );
}

// Tools: every tool, each with its version and how many commands New job
// offers of it, and why a tool or a command of it cannot be used; under them,
// in the same column, the AI programs, whether or not tools are served.
export function ToolsPlace({
  page,
  tools,
  liveness,
  returns,
  jobs,
  out,
  asking,
}: {
  page: PageData;
  tools: Tooled[] | null;
  liveness: Liveness | null;
  returns: number;
  jobs: Summary[] | null;
  out: () => void;
  asking: Asking;
}) {
  return (
    <>
      <Heading said={SAID.tools}>Tools</Heading>
      {tools === null && <Reading what="tools" liveness={liveness} />}
      {tools !== null && tools.length === 0 && <Note>{noTool(page)}</Note>}
      <div className="flex max-w-xl flex-col gap-8">
        {tools !== null && tools.length > 0 && (
          <Card label="Tools">
            <div className="flex flex-col gap-4.5 p-4">
              {tools.map((tool) => (
                <ToolEntry key={`${tool.name} ${tool.distribution}`} tool={tool} />
              ))}
            </div>
          </Card>
        )}
        <AiPrograms page={page} jobs={jobs} liveness={liveness} returns={returns} out={out} asking={asking} />
      </div>
    </>
  );
}

// Projects: each project with its folders and where it runs, and each project
// file the server refuses with its reason; a name opens the project's editor.
// Under them a new project is named: a name a listed project has is refused
// by the page, any other opens the editor of a project made by its Save.
export function ProjectsPlace({
  projects,
  liveness,
}: {
  projects: ProjectList | null;
  liveness: Liveness | null;
}) {
  const [named, setNamed] = useState("");
  const [refused, setRefused] = useState<string | null>(null);
  const said = useId();
  const open = (name: string) => (
    <a
      href={projectAddress({ name, tab: "folders" })}
      className="text-ink-strong no-underline hover:text-accent-strong"
    >
      {name}
    </a>
  );
  return (
    <>
      <Heading said={SAID.projects}>Projects</Heading>
      {hereOnly(projects) && <Note>{HERE_ONLY}</Note>}
      {projects === null && <Reading what="projects" liveness={liveness} />}
      {projects !== null && (
        <div className="flex max-w-3xl flex-col gap-3">
          {Object.entries(projects.projects).map(([name, project]) => (
            <Card key={name} label={`Project ${name}`}>
              <div className="flex flex-col gap-1 px-5 py-4">
                <h2 className="m-0 font-display text-brand font-semibold">{open(name)}</h2>
                <p className="m-0 text-small text-ink-muted">
                  {project.roots.length > 0 && (
                    <>
                      roots <code className="font-mono">{project.roots.join(", ")}</code> ·{" "}
                    </>
                  )}
                  runs at {Object.keys(project.locations).join(", ")}
                </p>
              </div>
            </Card>
          ))}
          {Object.entries(projects.refused).map(([name, why]) => (
            <Card key={name} label={`Project ${name}`}>
              <div className="flex flex-col gap-1 px-5 py-4">
                <h2 className="m-0 font-display text-brand font-semibold">{open(name)}</h2>
                <p className="m-0 text-small text-failed">refused: {why}</p>
              </div>
            </Card>
          ))}
          <form
            onSubmit={(event) => {
              event.preventDefault();
              const why = taken(projects, named);
              setRefused(why);
              if (why === null) {
                window.location.hash = projectAddress({ name: named, tab: "folders" });
              }
            }}
            className="flex flex-col gap-1.5 pt-2"
          >
            <div className="flex flex-wrap items-center gap-2.5">
              <input
                type="text"
                aria-label="Name of a new project"
                placeholder="name of a new project"
                value={named}
                spellCheck={false}
                aria-describedby={refused === null ? undefined : said}
                aria-invalid={refused === null ? undefined : true}
                onChange={(event) => {
                  setNamed(event.target.value);
                  setRefused(null);
                }}
                className="min-w-0 flex-1 basis-60 rounded-control border border-line-strong bg-field px-3 py-2 text-base leading-5 text-ink-strong sm:max-w-90"
              />
              <button
                type="submit"
                disabled={named === ""}
                className="cursor-pointer rounded-control border border-accent bg-accent px-4 py-2 leading-5 font-semibold text-on-accent disabled:cursor-not-allowed disabled:border-line disabled:bg-queued-soft disabled:text-ink-muted"
              >
                New project
              </button>
            </div>
            {refused !== null && (
              <p id={said} role="alert" className="m-0 text-small font-medium text-failed">
                {refused}
              </p>
            )}
          </form>
        </div>
      )}
    </>
  );
}
