// A command's form: its head with the project it is for, its settings in
// their sections, the required ones still to set, a search over a large
// command's settings, and at its foot what is set, what cannot be sent, where
// the job runs and its name, Check, which asks the tool and puts its problems
// on their settings, and Launch, which sends the job; a destructive command
// launches only once its words are typed into its arm box; and Keep as the
// project's usual values, which writes what Set: lists into the project. The
// form keeps the description it was prepared with: a launch refused for a tool
// changed since offers to prepare it again. The same form, filled from a job,
// runs that job again: its project and location fixed, the line of what
// changed from the job's settings, and Run again in place of Launch. A launch
// or a run again that would replace what exists lists it under the button,
// which then replaces it. Under 640 px what cannot be sent, the arm box and
// the buttons stand in a bar fixed to the bottom of the window.

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { checkBody, given, type Given } from "./body.ts";
import { paragraphs } from "../commands.ts";
import {
  againBody,
  asBefore,
  carries,
  changedLine,
  changes as differences,
  cloneFoot,
  FILLED,
  filledFrom,
  goneChanges,
  goneKeys,
  jobEntries,
  jobValues,
  leftOut,
  moved as movedFrom,
  recorded,
  recordedAt,
  RUNS_AGAIN,
  upgraded,
  type Again,
} from "./filled.ts";
import { againName, cloneName, command, keepForm, readKept } from "./kept.ts";
import {
  arming,
  BLANK,
  changeable,
  changed as changesOf,
  changesFor,
  chosen,
  keepFoot,
  keptFoot,
  launchBody,
  located,
  LOST,
  LOST_AGAIN,
  NAMED,
  newKey,
  readFoot,
  withChanges,
  type Foot,
} from "./launch.ts";
import { BOX, RefusedIcon, SettingView, type Places, type Told } from "./Editors.tsx";
import { read, type Field, type Form } from "./read.ts";
import { counted, countsIn, found as findsIn, needed, opens, sections, SEARCHED, type Section } from "./sections.ts";
import { current, EMPTY, entries, reset, setIn, typed, type Draft, type Entry, type Kept } from "./state.ts";
import { before, counting, placed, spelled, type Placed, type Spot } from "./problems.ts";
import { asKept, keptAs, keptBody, keptElsewhere, keptLeft } from "./usual.ts";
import { get, LONG, post, put, type Answer } from "../api.ts";
import type { Heard, Launcher } from "../launches.tsx";
import type { Asking, Liveness } from "../live.ts";
import { barred, useNarrow } from "../narrow.ts";
import { gone } from "../job.ts";
import { servedAs, withSaved, type Adopt } from "../projects.ts";
import { form as address, AGAIN, jobAddress, tabStorage, type Opened } from "../route.ts";
import { BAR, Card, MarkWords, Note, OFF, Reading, useLeft, WarningIcon } from "../ui.tsx";
import type {
  Description,
  JobPage,
  JsonValue,
  Location,
  Notice,
  Passed,
  Problem,
  Problems,
  ProjectList,
  Replaced,
  Row,
  Saved,
  Tooled,
} from "../types.ts";

// The answer to the last check, launch or keep answered: what the tool found,
// the problems of the project the keep wrote, what a launch would replace and
// the request it answered, or the server's refusal, and when it was sent;
// `of` says whether a keep's project was refused. Each problem and notice is
// placed on the form as it stands when it is drawn.
type Checked = { sent: number } & (
  | { kind: "passed"; notices: Notice[] }
  | { kind: "problems"; problems: Problem[]; of: "tool" | "project" }
  | { kind: "replaces"; replaced: Replaced[]; request: string }
  | { kind: "refused"; status: number; error: string; of: "tool" | "project" }
);

// What the last keep of the form's values was answered, and when it was sent.
type Keeping = { sent: number; kind: "sending" | "saved" | "lost" };

// The description a form was prepared with, and the tool's version then.
type Prepared = { row: Row; description: Description; version: string | null };

// The foot's job name and location as chosen, the changes made for one job to
// each project's locations, and the launch's key; `waiting` while a launch with that key
// waits for its answer, or got none, so that the tab keeps the key, and with
// it whether a run again sent the settings with it.
type Footing = Foot & { key: string; waiting: boolean };

// The job a form is filled from, as the server answers it: for the screen
// that runs the job again, or for a clone, which launches a new job.
export type Filling = { kind: "again" | "clone"; page: JobPage };

const LINK = "font-medium text-accent underline-offset-2 hover:text-accent-strong";

// The project a form is for: `Project` on screen, and for a screen reader
// `Project of this job`, apart from the side bar's and from a setting of
// that title.
export function ProjectSelect({
  opened,
  projects,
}: {
  opened: Opened;
  projects: ProjectList;
}) {
  const id = useId();
  const names = Object.keys(projects.projects);
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-label font-medium text-ink-soft">
        Project
      </label>
      <select
        id={id}
        aria-label="Project of this job"
        value={names.includes(opened.project) ? opened.project : ""}
        onChange={(event) => {
          window.location.hash = address({ ...opened, project: event.target.value });
        }}
        className="w-full rounded-control border border-line-strong bg-field px-3 py-2 font-medium text-ink-strong"
      >
        {!names.includes(opened.project) && <option value="" />}
        {names.map((name) => (
          <option key={name} value={name}>
            {name}
          </option>
        ))}
      </select>
    </div>
  );
}

// The job a form is filled from, read when the form opens: null while it is
// on its way, "gone" where the server has no job of that id. A read that gets
// no answer shows the band and is asked again as the loop asks; one that
// comes once the form was left changes nothing.
function useFilledFrom(id: string | undefined, asking: Asking): JobPage | "gone" | null {
  const [read, setRead] = useState<{ id: string; page: JobPage | "gone" } | null>(null);
  useEffect(() => {
    if (id === undefined) {
      return;
    }
    let left = false;
    let reading = false;
    const ask = async () => {
      if (asking.shut() || reading) {
        return;
      }
      reading = true;
      const answer = await get<JobPage>(`/api/jobs/${encodeURIComponent(id)}`);
      reading = false;
      if (left) {
        return;
      }
      if (answer.kind === "out") {
        asking.out();
      } else if (answer.kind === "ok" || (answer.kind === "refused" && answer.status === 404)) {
        setRead({ id, page: answer.kind === "ok" ? answer.value : "gone" });
        asking.settled("from");
      } else {
        asking.missed("from", () => void ask());
      }
    };
    void ask();
    return () => {
      left = true;
      asking.settled("from");
    };
  }, [id, asking]);
  return read !== null && read.id === id ? read.page : null;
}

// What an address of a form opens: the command's form, or in its place the
// sentence that says why there is none. While the projects are on their way
// it says so in grey; while the tools are, it shows nothing, since New job
// says so above it. A form filled from a job waits for the job, and says so
// in grey; a job the server does not have is said in place of the form, and
// the settings it was given that the tool no longer has, above it.
export function Opening({
  opened,
  tools,
  projects,
  liveness,
  out,
  asking,
  launcher,
  sending,
  adopt,
}: {
  opened: Opened;
  tools: Tooled[] | null;
  projects: ProjectList | null;
  liveness: Liveness | null;
  out: () => void;
  asking: Asking;
  launcher: Launcher;
  sending: ReadonlySet<string>;
  // Projects the form read, or the project it wrote put into those the page
  // holds: they are the page's projects now.
  adopt: Adopt;
}) {
  const from = useFilledFrom(opened.from, asking);
  if (projects === null) {
    return <Reading what="projects" liveness={liveness} />;
  }
  if (tools === null) {
    return null;
  }
  const label = [opened.app, ...opened.words].join(" ");
  const found = described(tools, opened.app, opened.words);
  if (found.kind === "none") {
    return <Unserved label={label} why={found.why} />;
  }
  if (!Object.hasOwn(projects.projects, opened.project)) {
    return (
      <Card label={`Form of ${label}`}>
        <div className="flex flex-wrap items-end justify-between gap-4 px-4 py-5 sm:px-6">
          <p className="m-0 text-ink-muted">There is no project {opened.project}.</p>
          <div className="min-w-0 grow basis-45 sm:max-w-55">
            <ProjectSelect opened={opened} projects={projects} />
          </div>
        </div>
      </Card>
    );
  }
  if (opened.from === undefined) {
    const name = command(opened.app, opened.words);
    return (
      <CommandForm
        key={name}
        opened={opened}
        row={found.row}
        description={found.description}
        version={found.tool.version}
        projects={projects}
        liveness={liveness}
        out={out}
        asking={asking}
        launcher={launcher}
        sending={sending.has(name)}
        adopt={adopt}
      />
    );
  }
  if (from === null) {
    return <Reading what="job" liveness={liveness} />;
  }
  if (from === "gone") {
    return <Unserved label={label} why={gone(opened.from)} />;
  }
  const name = cloneName(from.record.id, opened.app, opened.words);
  return (
    <div className="flex flex-col gap-4">
      {found.tool.version !== from.record.version && (
        <Note>{upgraded(opened.app, found.tool.version, from.record.version)}</Note>
      )}
      <LeftOut description={found.description} settings={from.settings} app={opened.app} version={found.tool.version} />
      <CommandForm
        key={name}
        opened={opened}
        row={found.row}
        description={found.description}
        version={found.tool.version}
        projects={projects}
        liveness={liveness}
        out={out}
        asking={asking}
        launcher={launcher}
        sending={sending.has(name)}
        adopt={adopt}
        filling={{ kind: "clone", page: from }}
      />
    </div>
  );
}

// The line above a form filled from a job that names the settings the job was
// given and the tool, as installed now, no longer has; none where it has them
// all.
function LeftOut({
  description,
  settings,
  app,
  version,
}: {
  description: Description;
  settings: JsonValue;
  app: string;
  version: string | null;
}) {
  const names = goneKeys(read(description), settings);
  return names.length === 0 ? null : <Note>{leftOut(names, app, version)}</Note>;
}

// The command a form is for as the tools hold it, or why it has none: a tool
// that cannot be described, a command the server does not serve, or one that
// cannot be used.
function described(
  tools: Tooled[],
  app: string,
  words: string[],
): { kind: "form"; tool: Tooled; row: Row; description: Description } | { kind: "none"; why: string } {
  const tool = tools.find((each) => each.name === app);
  const row = tool?.commands.find((each) => each.words.join(" ") === words.join(" "));
  if (tool?.error !== undefined && tool.error !== null) {
    return { kind: "none", why: `not described: ${tool.error}` };
  }
  if (row === undefined) {
    return { kind: "none", why: `${[app, ...words].join(" ")} is not a command the server serves.` };
  }
  if (row.error !== undefined || row.description === undefined) {
    return { kind: "none", why: `cannot be used: ${row.error ?? ""}` };
  }
  return { kind: "form", tool: tool!, row, description: row.description };
}

// The sentence in place of a form whose command the tools do not hold.
function Unserved({ label, why }: { label: string; why: string }) {
  return (
    <Card label={`Form of ${label}`}>
      <p className="m-0 px-4 py-5 text-ink-muted sm:px-6">{why}</p>
    </Card>
  );
}

// The screen that runs a job again: the form of its command, made from the
// tool installed now and filled from the job's settings; while the tools or
// the projects are on their way it says so in grey, and where the command is
// gone, New job's sentence for it stands in place of the form. A tool
// installed since at another version than the job ran with is said above the
// form, and so are the settings the job was given that the tool no longer
// has.
export function AgainForm({
  page,
  tools,
  projects,
  liveness,
  out,
  asking,
  launcher,
  sending,
  adopt,
}: {
  page: JobPage;
  tools: Tooled[] | null;
  projects: ProjectList | null;
  liveness: Liveness | null;
  out: () => void;
  asking: Asking;
  launcher: Launcher;
  sending: ReadonlySet<string>;
  adopt: Adopt;
}) {
  const record = page.record;
  if (tools === null || projects === null) {
    return (
      <>
        {tools === null && <Reading what="tools" liveness={liveness} />}
        {projects === null && <Reading what="projects" liveness={liveness} />}
      </>
    );
  }
  const found = described(tools, record.app, record.words);
  if (found.kind === "none") {
    return <Unserved label={[record.app, ...record.words].join(" ")} why={found.why} />;
  }
  const name = againName(record.id);
  return (
    <div className="flex flex-col gap-4">
      {found.tool.version !== record.version && <Note>{upgraded(record.app, found.tool.version, record.version)}</Note>}
      <LeftOut description={found.description} settings={page.settings} app={record.app} version={found.tool.version} />
      <CommandForm
        key={name}
        opened={{ project: record.project, app: record.app, words: record.words }}
        row={found.row}
        description={found.description}
        version={found.tool.version}
        projects={projects}
        liveness={liveness}
        out={out}
        asking={asking}
        launcher={launcher}
        sending={sending.has(name)}
        adopt={adopt}
        filling={{ kind: "again", page }}
      />
    </div>
  );
}

export function CommandForm({
  opened,
  row: offered,
  description: described,
  version: installed,
  projects,
  liveness,
  out,
  asking,
  launcher,
  sending,
  adopt,
  filling,
}: {
  opened: Opened;
  row: Row;
  description: Description;
  version: string | null;
  projects: ProjectList;
  liveness: Liveness | null;
  out: () => void;
  // What a path's dialog asks of the page's loop.
  asking: Asking;
  launcher: Launcher;
  sending: boolean;
  adopt: Adopt;
  // The job the form is filled from, where it is.
  filling?: Filling;
}) {
  const label = [opened.app, ...opened.words].join(" ");
  const job = filling?.page ?? null;
  // The form that runs its job again: its project and location are the
  // job's, and it sends a run again in place of a launch. A clone's drafts
  // are kept apart from the command's own.
  const again = filling?.kind === "again";
  const name =
    job === null
      ? command(opened.app, opened.words)
      : again
        ? againName(job.record.id)
        : cloneName(job.record.id, opened.app, opened.words);
  const [prepared, setPrepared] = useState<Prepared>(() => ({
    row: offered,
    description: described,
    version: installed,
  }));
  const { row, description } = prepared;
  const form = useMemo(() => read(description), [description]);
  const [kept, setKept] = useState<Kept>(() => current(form, readKept(tabStorage(), name)));
  const served = servedAs(projects, opened.project);
  const usual = served !== null && Object.hasOwn(served.defaults, label) ? served.defaults[label] : undefined;
  // A form filled from a job takes the job's values where nothing was typed,
  // and no usual values; its resets are its own.
  const values = useMemo(() => (job === null ? null : jobValues(form, job.settings)), [form, job]);
  const under = values === null ? opened.project : FILLED;
  const set = values === null ? entries(form, kept, opened.project, usual) : jobEntries(form, kept, FILLED, values);
  // What the form sends otherwise than the job was given it, the settings the
  // tool no longer has among it.
  const found = values === null ? [] : [...differences(form, values, set), ...goneChanges(form, job!.settings)];
  const parts = sections(form);
  const [find, setFind] = useState("");
  // Whether each section is open: as what it holds when the form opens decides,
  // then as its head, a link to one of its settings or a problem in it leaves
  // it. An edit in it never folds it.
  const [folded, setFolded] = useState<Map<string, boolean>>(
    () =>
      new Map(
        parts.flatMap((section): [string, boolean][] =>
          section.group === null ? [] : [[section.group, opens(section, set)]],
        ),
      ),
  );
  const [going, setGoing] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [checked, setChecked] = useState<Checked | null>(null);
  // The form's changes and checks are counted on one clock: when each setting
  // was last edited, and when the project last changed. An answer stands for
  // what was sent, so a change made after its check was sent dims it.
  const clock = useRef(0);
  const [edited, setEdited] = useState<ReadonlyMap<string, number>>(new Map());
  // The edits as they stand, for an answer that comes after a later render.
  const editedNow = useRef(edited);
  editedNow.current = edited;
  const [moved, setMoved] = useState(0);
  const project = useRef(opened.project);
  const prefix = useId();

  useEffect(() => keepForm(tabStorage(), name, kept), [name, kept]);
  useEffect(() => {
    if (project.current !== opened.project) {
      project.current = opened.project;
      clock.current += 1;
      setMoved(clock.current);
    }
  }, [opened.project]);

  const body = given(form, set);
  // The id of the box at a place: its setting's index, then each step down.
  const id = (at: string) => `${prefix}-${at}`;

  useEffect(() => {
    if (going !== null) {
      const target = document.getElementById(id(going));
      target?.scrollIntoView({ block: "center" });
      target?.focus();
      setGoing(null);
    }
  });

  // Go to a box: the search emptied, its setting's section open.
  const goTo = (spot: Spot) => {
    const field = form.fields.find((each) => each.name === spot.name)!;
    setFind("");
    if (field.group !== null) {
      setFolded((before) => new Map(before).set(field.group!, true));
    }
    setGoing(spot.at);
  };
  const top = (field: Field): Spot => ({ name: field.name, at: String(form.fields.indexOf(field)) });
  const change = (field: Field, draft: Draft | null) => {
    setKept((was) => (draft === null ? reset(was, under, field.name) : typed(was, under, field, draft)));
    clock.current += 1;
    const at = clock.current;
    setEdited((was) => new Map(was).set(field.name, at));
  };
  // Each section that holds a setting a problem or a notice is placed on, open.
  const unfold = (found: Placed<Problem | Notice>[]) => {
    const named = new Set(found.map((each) => each.at?.name));
    setFolded((was) => {
      const next = new Map(was);
      for (const field of form.fields) {
        if (field.group !== null && named.has(field.name)) {
          next.set(field.group, true);
        }
      }
      return next;
    });
  };
  // The tool's problems on their settings, or those of the project a keep
  // wrote, each section that holds one open.
  const refuse = (found: Problem[], sent: number, of: "tool" | "project" = "tool") => {
    setChecked({ kind: "problems", problems: found, of, sent });
    unfold(placed(form, set, found));
  };
  const check = async () => {
    clock.current += 1;
    const sent = clock.current;
    setChecking(true);
    const answer = await post<Passed | Problems>(
      "/api/check",
      checkBody(opened.app, opened.words, body.text),
    );
    setChecking(false);
    if (answer.kind === "out") {
      out();
      return;
    }
    if (answer.kind === "silent") {
      return;
    }
    if (answer.kind === "refused") {
      setChecked({ kind: "refused", status: answer.status, error: answer.error, of: "tool", sent });
    } else if (answer.value.ok) {
      setChecked({ kind: "passed", notices: answer.value.notices, sent });
      unfold(placed(form, set, answer.value.notices));
    } else {
      refuse(answer.value.problems, sent);
    }
  };

  // The foot: the job's name and where it runs, as the tab keeps them, and the
  // launch's key, kept by the tab while it waits for its answer or got none.
  const [footing, setFooting] = useState<Footing>(() => {
    // A clone starts at the job's location, with the values the job ran
    // with that differ from the project's as changes for one job.
    const kept = job !== null && !again ? (keptFoot(tabStorage(), name) ?? cloneFoot(job.record, projects)) : readFoot(tabStorage(), name);
    return { ...kept, key: kept.key ?? newKey(), waiting: kept.key !== null };
  });
  const launchSent = useRef(0);
  // What the last launch asked, as `request` spells it.
  const launchAsked = useRef<string | null>(null);
  // Launch, which takes the focus once a launch is asked about what it would
  // replace, so that the next press replaces it; `asked` counts those answers.
  const launchButton = useRef<HTMLButtonElement>(null);
  const [asked, setAsked] = useState(0);
  useEffect(() => {
    if (asked > 0) {
      launchButton.current?.focus();
    }
  }, [asked]);
  // A destructive command launches only once its words are typed, exactly.
  // The box is the form's own: leaving the form, or a reload, empties it.
  const destructive = row.marks.includes("destructive");
  const word = arming(opened.app, opened.words);
  const [armWith, setArmWith] = useState("");
  const armed = !destructive || armWith === word;
  useEffect(
    () =>
      keepFoot(tabStorage(), name, {
        name: footing.name,
        location: footing.location,
        key: footing.waiting ? footing.key : null,
        given: footing.waiting && footing.given,
        changes: footing.changes,
      }),
    [name, footing],
  );
  // The project's saved locations; for a run again, the location the job ran
  // at, as its record keeps it, whatever the project saves now.
  const locations: { [name: string]: Location } = served?.locations ?? {};
  const at = again ? recordedAt(job!.record) : chosen(Object.keys(locations), footing.location)!;
  // One job's changes to the location chosen, its saved values their
  // defaults, kept for the project's location; they go with the launch and
  // nowhere else. A run again's are changes to the location as the job used
  // it.
  const changeFields = changeable(projects.kinds, again ? recorded(job!.record) : locations[at]!);
  const changing = changesFor(footing, opened.project, at, changeFields);
  const changes = changesOf(at, changeFields, changing);
  // When the changes were last edited, on the form's clock.
  const [rechanged, setRechanged] = useState(0);
  // What a launch or a run again would ask now, whatever its key: the project,
  // the location with its changes, and the settings as the form sends them,
  // the usual values or the job's among them.
  const request = JSON.stringify([opened.project, at, changes.text, body.text]);
  // A launch, or one that replaces what its last answer listed.
  const launch = (overwrite = false) => {
    clock.current += 1;
    launchSent.current = clock.current;
    launchAsked.current = request;
    // A run again whose key waits after one that sent the settings sends them
    // whole again, whatever the line of what changed names, so that the
    // server refuses a press that differs from the one its key made.
    const rerun: Again = {
      key: footing.key,
      version: prepared.version,
      given: body.text,
      changed: found,
      whole: footing.waiting && footing.given,
      changes: changes.text,
      overwrite,
    };
    const waiting = { ...footing, location: at, waiting: true, given: again && carries(rerun) };
    keepFoot(tabStorage(), name, {
      name: waiting.name,
      location: waiting.location,
      key: waiting.key,
      given: waiting.given,
      changes: waiting.changes,
    });
    setFooting(waiting);
    if (again) {
      const id = job!.record.id;
      launcher.send({
        command: name,
        label,
        address: jobAddress({ id, tab: AGAIN }),
        project: opened.project,
        path: `/api/jobs/${encodeURIComponent(id)}/restart`,
        again: true,
        body: againBody(rerun),
      });
      return;
    }
    launcher.send({
      command: name,
      label,
      address: address(opened),
      project: opened.project,
      path: "/api/jobs",
      again: false,
      body: launchBody({
        key: footing.key,
        project: opened.project,
        location: at,
        changes: changes.text,
        app: opened.app,
        words: opened.words,
        version: prepared.version,
        given: body.text,
        name: footing.name,
        overwrite,
      }),
    });
  };
  // What a launch's answer says, on the form: a job that started opens its
  // page, and a run again that started lets go of the form's drafts; the
  // tool's problems stand on their settings and a refusal above the buttons,
  // as a check's do; what it would replace is listed under the button, and
  // after the form was left is a refusal like another. Every answer but none
  // makes a new key. An answer handed over after the form was left stands for
  // the project it was sent for. One that got none keeps the key, and the foot
  // says so.
  const hearing = useRef<(heard: Heard) => void>(() => {});
  hearing.current = (heard) => {
    let sent = launchSent.current;
    if (heard.late) {
      clock.current += 1;
      sent = clock.current;
      if (heard.sent.project !== opened.project) {
        clock.current += 1;
        setMoved(clock.current);
      }
    }
    const said = heard.told;
    if (said.kind === "lost") {
      return;
    }
    setFooting((was) => ({ ...was, key: newKey(), waiting: false, given: false }));
    if (said.kind === "started") {
      setArmWith("");
      if (again) {
        setKept(EMPTY);
        setFooting({ ...BLANK, key: newKey(), waiting: false });
      }
      window.location.hash = jobAddress({ id: said.launched.job.id, tab: "overview" });
    } else if (said.kind === "problems") {
      refuse(said.problems, sent);
    } else if (said.kind === "replaces" && !heard.late) {
      setChecked({ kind: "replaces", replaced: said.replaced, request: launchAsked.current!, sent });
      setAsked((was) => was + 1);
    } else if (said.kind === "replaces") {
      setChecked({ kind: "refused", status: 409, error: said.error, of: "tool", sent });
    } else {
      setChecked({ kind: "refused", status: said.status, error: said.error, of: "tool", sent });
    }
  };
  useEffect(() => launcher.open(name, (heard) => hearing.current(heard)), [launcher, name]);
  // A conflict refused while the tools, read again since, hold the tool at
  // another version than the form was prepared for.
  const outgrown =
    checked?.kind === "refused" && checked.status === 409 && installed !== prepared.version;
  // Keep as the project's usual values: the projects read first, the project
  // then written whole with this command's usual values replaced by what Set:
  // lists, each as typed, so that only this command's change. A setting the
  // tool marks as secret, which Set: lists where it holds a secret, is left
  // out: the server keeps no usual value there. Saved, what was kept and not
  // edited since stands as the project's. A keep goes on when the form is
  // left: its answer is taken into the page's projects and into the drafts
  // the tab keeps, and only what the form would show of it is not.
  const keepable = body.sent.filter((each) => !each.field.secret);
  const [keeping, setKeeping] = useState<Keeping | null>(null);
  const left = useLeft();
  const keep = async () => {
    clock.current += 1;
    const sent = clock.current;
    const values = keepable.map((each) => ({ name: each.field.name, key: each.field.key!, text: each.text }));
    const at = opened.project;
    const before = kept;
    setKeeping({ kind: "sending", sent });
    const listing = await get<ProjectList>("/api/projects");
    if (listing.kind === "ok") {
      adopt(listing.value);
    }
    const held = listing.kind === "ok" ? servedAs(listing.value, at) : null;
    if (listing.kind !== "ok" || held === null) {
      unkept(listing, sent, at);
      return;
    }
    const answer = await put<Saved>(`/api/projects/${encodeURIComponent(at)}`, keptBody(held, label, values), LONG);
    if (answer.kind !== "ok") {
      unkept(answer, sent, at);
      return;
    }
    // The project kept is put into the projects the page holds now, which a
    // delete or a save of another project may have changed meanwhile.
    const saved = answer.value.project;
    adopt((held) => withSaved(held, at, saved));
    if (!left.current) {
      setKeeping(project.current === at ? { kind: "saved", sent } : null);
      // What a keep refused before it said is over.
      if (project.current === at) {
        setChecked((was) => (was === null || was.kind === "passed" || was.kind === "replaces" || was.of !== "project" ? was : null));
      }
    }
    // A form filled from a job shows no usual values, so its drafts stay as
    // they are. Otherwise the kept project's resets of the values kept go,
    // and what was typed goes only while the form shows the project kept: the
    // form shows what is typed on every project.
    if (job === null) {
      const names = values.flatMap((each) => ((editedNow.current.get(each.name) ?? 0) > sent ? [] : [each.name]));
      const shown = project.current === at;
      if (left.current) {
        const stored = readKept(tabStorage(), name);
        keepForm(tabStorage(), name, shown ? keptLeft(stored, before, at, names) : keptElsewhere(stored, at, names));
      } else {
        setKept((was) => (shown ? keptAs(was, at, names) : keptElsewhere(was, at, names)));
      }
    }
  };
  // What a keep was answered where it saved nothing: not let in, no answer,
  // the problems of the project, or the server's refusal; the projects read
  // without the form's project, which then shows that it is not served. Once
  // the form was left, or another project was chosen, it changes nothing on
  // the active project.
  const unkept = (answer: Answer<unknown>, sent: number, at: string) => {
    if (left.current) {
      return;
    }
    if (answer.kind === "out") {
      out();
      setKeeping(null);
    } else if (project.current !== at) {
      setKeeping(null);
    } else if (answer.kind === "silent") {
      setKeeping({ kind: "lost", sent });
    } else if (answer.kind === "ok") {
      setKeeping(null);
    } else {
      setKeeping(null);
      if (answer.status === 422 && answer.problems !== undefined) {
        refuse(asKept(answer.problems, label), sent, "project");
      } else {
        setChecked({ kind: "refused", status: answer.status, error: answer.error, of: "project", sent });
      }
    }
  };
  const prepare = () => {
    const next = read(described);
    setPrepared({ row: offered, description: described, version: installed });
    setKept((was) => current(next, was));
    setChecked(null);
  };
  const problems = checked?.kind === "problems" ? placed(form, set, checked.problems) : [];
  const notices = checked?.kind === "passed" ? placed(form, set, checked.notices) : [];
  // Whether a setting, or any, changed after the last answered check or launch
  // was sent; a change of project counts for every setting.
  const sent = checked?.sent ?? 0;
  const since = (name: string) => moved > sent || (edited.get(name) ?? 0) > sent;
  const changed = moved > sent || rechanged > sent || [...edited.values()].some((at) => at > sent);
  // What the last launch would replace, while the form would ask what it was
  // asked for and no setting, project or location changed since.
  const replacing = checked?.kind === "replaces" && !changed && checked.request === request ? checked.replaced : null;
  // What the last answer said at a place, dimmed once its setting changed.
  const told = (at: string): Told => ({
    problems: problems.filter((each) => each.at?.at === at).map((each) => each.found.message),
    notices: notices.filter((each) => each.at?.at === at).map((each) => each.found.message),
    stale: since(form.fields[Number(at.split("-")[0])]!.name),
  });
  const places: Places = {
    id,
    told,
    variables: !row.marks.includes("file_only"),
    browse: {
      project: opened.project,
      roots: served?.roots ?? [],
      container: (again ? recorded(job!.record) : locations[at]!).kind === "container",
      asking,
      liveness,
    },
    empties: true,
  };
  const offline = liveness === "silent" || liveness === "out";
  // While a check or a keep is on its way, its button stays in the Tab
  // order, marked off and taking no press, so that it keeps the focus.
  const keepSending = keeping?.kind === "sending";
  const busy = checking || sending || keepSending;
  // The tab keeps a launch of this command that got no answer, after the form
  // was left or a reload too, and none is on its way.
  const lost = footing.waiting && !sending;
  // A root model's value not set gives the server nothing to check.
  const unset = form.root && body.text === null;
  const off = busy || offline || body.unsendable.length > 0 || unset;

  const missing = needed(form, set);
  const drawn = form.fields.filter((field) => field.drawn).length;
  const narrow = useNarrow();
  return (
    <Card label={`Form of ${label}`}>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-4 border-b border-line-soft px-4 py-5 sm:px-6">
        <div className="flex min-w-0 flex-col gap-1">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h2 className="m-0 font-display text-form font-semibold tracking-title text-ink-strong">
              {label}
            </h2>
            <MarkWords marks={row.marks} />
          </div>
          {paragraphs(row.help).map((each, at) => (
            <p key={at} className="m-0 whitespace-pre-line text-ink-muted">
              {each}
            </p>
          ))}
        </div>
        {!again && (
          <div className="flex min-w-0 grow basis-45 flex-col gap-1 sm:max-w-55">
            <ProjectSelect opened={opened} projects={projects} />
            {body.sent.some((each) => each.origin === "project") && (
              <span className="text-label text-ink-muted">its usual values are filled in</span>
            )}
          </div>
        )}
      </div>
      <div className="flex flex-col gap-5.5 px-4 pt-5 pb-6 sm:px-6">
        {job !== null && !again && <p className="m-0 text-ink-soft">{filledFrom(job.record.id)}</p>}
        {again && (
          <div className="flex flex-col gap-1">
            <p className="m-0 text-ink-soft">{RUNS_AGAIN}</p>
            {found.length > 0 && <p className="m-0 text-small text-ink-strong">{changedLine(job!.job.run, found)}</p>}
          </div>
        )}
        {row.marks.includes("file_only") && (
          <p className="m-0 text-ink-muted">
            Settings from a file: on the command line it reads <code className="font-mono text-small">--config</code>{" "}
            only; here the form is that file.
          </p>
        )}
        {checked?.kind === "problems" && (
          <Refusals problems={problems} of={checked.of} id={id} onGo={goTo} />
        )}
        {checked?.kind === "passed" && <Accepted notices={notices} stale={changed} />}
        {missing.length > 0 && (
          <p className="m-0 text-small text-ink-soft">
            <span className="font-semibold text-ink-strong">Needed:</span>{" "}
            {missing.map((field, at) => (
              <span key={field.name}>
                {at > 0 && ", "}
                <a
                  href={`#${id(top(field).at)}`}
                  onClick={(event) => {
                    event.preventDefault();
                    goTo(top(field));
                  }}
                  className={LINK}
                >
                  {field.key ?? field.name}
                </a>
              </span>
            ))}
          </p>
        )}
        {drawn > SEARCHED && (
          <input
            type="search"
            aria-label="Find a setting"
            placeholder="find a setting"
            value={find}
            onChange={(event) => setFind(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                setFind("");
              }
            }}
            className={`${BOX} max-w-90 border-line-strong bg-field font-sans text-base text-ink max-sm:max-w-none`}
          />
        )}
        {parts.map((section, at) => (
          <SectionView
            key={section.group ?? ""}
            section={section}
            first={at === 0}
            form={form}
            set={set}
            find={find}
            open={
              section.group === null ||
              (find.trim() !== ""
                ? true
                : (folded.get(section.group) ?? opens(section, set)))
            }
            onFold={(open) => setFolded((before) => new Map(before).set(section.group!, open))}
            places={places}
            project={opened.project}
            onChange={change}
          />
        ))}
      </div>
      <Foot
        body={body}
        id={id}
        origin={(origin) =>
          origin === "typed" ? "typed" : origin === "project" ? `usual value of ${opened.project}` : again ? `run ${job!.job.run}` : "job"
        }
        onGo={goTo}
        changes={changes.unsendable}
        onGoTo={setGoing}
        lead={
          destructive && (
            <div className="flex items-start gap-2.5 rounded-box border border-failed-line bg-failed-wash px-3.5 py-2.5 text-failed-ink">
              <WarningIcon className="mt-0.5 size-4 flex-none text-failed" />
              <span>This command can delete or overwrite what it is given.</span>
            </div>
          )
        }
        narrow={narrow}
        actions={
          <>
            {destructive && <ArmBox word={word} value={armWith} onChange={setArmWith} />}
            {checked?.kind === "refused" && (
              <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                <p
                  role="alert"
                  className={`m-0 text-small font-medium [overflow-wrap:anywhere] ${changed ? "text-ink-muted" : "text-failed"}`}
                >
                  {checked.error}
                  {changed && <span className="font-normal"> · from before your change</span>}
                </p>
                {outgrown && (
                  <button
                    type="button"
                    onClick={prepare}
                    className="cursor-pointer rounded-control border border-line-strong bg-button px-3 py-1 text-small font-medium text-ink"
                  >
                    Prepare the form for {installed ?? "the tool as installed"}
                  </button>
                )}
              </div>
            )}
            {lost && (
              <p role="status" className="m-0 text-small font-medium text-waiting">
                {again ? LOST_AGAIN : LOST}
              </p>
            )}
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-3">
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  disabled={off && !checking}
                  aria-disabled={checking || undefined}
                  onClick={() => {
                    if (!checking) {
                      void check();
                    }
                  }}
                  className={`cursor-pointer rounded-control border border-line-strong bg-button px-4 py-2 font-medium text-ink ${OFF}`}
                >
                  {checking ? "Checking…" : "Check"}
                </button>
                <button
                  ref={launchButton}
                  type="button"
                  disabled={off || !armed || changes.unsendable.length > 0}
                  onClick={() => launch(replacing !== null)}
                  className={`cursor-pointer rounded-control border px-4.5 py-2 font-semibold [overflow-wrap:anywhere] disabled:cursor-not-allowed disabled:border-line disabled:bg-queued-soft disabled:text-ink-muted ${
                    destructive ? "border-danger bg-danger text-on-danger" : "border-accent bg-accent text-on-accent"
                  }`}
                >
                  {again
                    ? sending
                      ? "Running again…"
                      : replacing !== null
                        ? "Replace and run again"
                        : "Run again"
                    : sending
                      ? "Launching…"
                      : replacing !== null
                        ? "Replace and launch"
                        : `Launch at ${at}`}
                </button>
              </div>
              {!form.root && !again && (keepable.length > 0 || (usual !== undefined && Object.keys(usual).length > 0) || keeping !== null) && (
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <button
                    type="button"
                    disabled={(busy || offline || body.unsendable.length > 0) && !keepSending}
                    aria-disabled={keepSending || undefined}
                    onClick={() => {
                      if (!keepSending) {
                        void keep();
                      }
                    }}
                    className={`cursor-pointer border-0 bg-transparent p-0 text-small font-medium text-accent [overflow-wrap:anywhere] hover:text-accent-strong ${OFF}`}
                  >
                    Keep as {opened.project}'s usual values
                  </button>
                  <KeepSaid keeping={keeping} stale={keeping !== null && (moved > keeping.sent || [...edited.values()].some((at) => at > keeping.sent))} />
                </div>
              )}
            </div>
            {replacing !== null && <Replacing replaced={replacing} again={again} />}
          </>
        }
      >
        <RunsAt
          key={opened.project}
          locations={locations}
          chosen={at}
          onChoose={(location) => {
            clock.current += 1;
            setRechanged(clock.current);
            setFooting((was) => ({ ...was, location }));
          }}
          fields={changeFields}
          changes={changing}
          again={again}
          places={{ ...places, told: () => ({ problems: [], notices: [], stale: false }), empties: false }}
          onChange={(entries) => {
            clock.current += 1;
            setRechanged(clock.current);
            setFooting((was) => ({ ...was, changes: withChanges(was, opened.project, at, entries).changes }));
          }}
        />
        {job !== null &&
          !again &&
          opened.project === job.record.project &&
          footing.location === recordedAt(job.record) &&
          !Object.hasOwn(locations, recordedAt(job.record)) && (
            <p className="m-0 text-small text-ink-muted">{movedFrom(opened.project, recordedAt(job.record), at)}</p>
          )}
        {!again && <JobName value={footing.name} onChange={(text) => setFooting((was) => ({ ...was, name: text }))} />}
      </Foot>
    </Card>
  );
}

function SectionView({
  section,
  first,
  form,
  set,
  find,
  open,
  onFold,
  places,
  project,
  onChange,
}: {
  section: Section;
  first: boolean;
  form: Form;
  set: Map<string, Entry>;
  find: string;
  open: boolean;
  onFold: (open: boolean) => void;
  places: Places;
  project: string;
  onChange: (field: Field, draft: Draft | null) => void;
}) {
  const searching = find.trim() !== "";
  // A setting that does not count with what the form holds now is not drawn.
  const shown = section.fields.filter(countsIn(form, set));
  const found = searching ? shown.filter((field) => findsIn(field, find) !== "none") : shown;
  if (found.length === 0) {
    return null;
  }
  const head = (
    <>
      <span className="font-display text-section font-semibold">{section.group}</span>
      <span className="text-small text-ink-muted">{counted(section, set, form)}</span>
    </>
  );
  // While a search is on, every section with a match is open, so its head
  // folds nothing and is no button.
  return (
    <section
      aria-label={section.group ?? undefined}
      className={`flex flex-col gap-4 ${first ? "" : "border-t border-line-soft pt-5"}`}
    >
      {section.group !== null &&
        (searching ? (
          <div className="flex flex-wrap items-center gap-2 text-ink-strong">{head}</div>
        ) : (
          <button
            type="button"
            aria-expanded={open}
            onClick={() => onFold(!open)}
            className="flex cursor-pointer flex-wrap items-center gap-2 border-0 bg-transparent p-0 text-left text-ink-strong"
          >
            <Chevron open={open} />
            {head}
          </button>
        ))}
      {open &&
        found.map((field) => (
          <SettingView
            key={field.name}
            field={field}
            draft={set.get(field.name)?.draft}
            origin={set.get(field.name)?.origin ?? null}
            at={String(form.fields.indexOf(field))}
            places={places}
            project={project}
            find={searching && findsIn(field, find) === "some" ? find : ""}
            onChange={(draft) => onChange(field, draft)}
          />
        ))}
    </section>
  );
}

function Chevron({ open }: { open: boolean }) {
  return (
    <svg
      width="16"
      height="16"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={`flex-none text-ink-muted ${open ? "" : "-rotate-90"}`}
    >
      <path d="M6 9l6 6 6-6" />
    </svg>
  );
}

// What a problem or a notice whose path names no setting says above the form.
function unplaced(found: Problem | Notice): string {
  return found.path.length === 0 ? found.message : `${spelled(found.path)}: ${found.message}`;
}

// What the last keep of the form's values said beside it: on its way, saved,
// grey once a setting or the project changed after it was sent, or no answer.
function KeepSaid({ keeping, stale }: { keeping: Keeping | null; stale: boolean }) {
  if (keeping?.kind === "sending") {
    return <span className="text-small text-ink-muted">Saving…</span>;
  }
  if (keeping?.kind === "lost") {
    return (
      <span role="status" className="text-small font-medium text-waiting">
        The save got no answer.
      </span>
    );
  }
  if (keeping?.kind === "saved") {
    return (
      <span role="status" className={`text-small font-medium ${stale ? "text-ink-muted" : "text-done"}`}>
        Saved.
        {stale && <span className="font-normal"> · from before your change</span>}
      </span>
    );
  }
  return null;
}

// The line above the form that counts the problems of the tool, or of the
// project a keep wrote, a link to each setting they are on, and the problems
// that are on none.
function Refusals({
  problems,
  of,
  id,
  onGo,
}: {
  problems: Placed<Problem>[];
  of: "tool" | "project";
  id: (at: string) => string;
  onGo: (spot: Spot) => void;
}) {
  const { count, paths } = counting(problems);
  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded-box border border-failed-line bg-failed-wash px-3.5 py-2.5 text-failed-ink"
    >
      <RefusedIcon />
      <div className="flex min-w-0 flex-col gap-1">
        <p className="m-0">
          {of === "tool" ? "The tool refuses these settings" : "The project is refused"}: {count}
          {paths.length > 0 && ", at "}
          {paths.map((path, at) => (
            <span key={path.label}>
              {before(at, paths.length)}
              <a
                href={`#${id(path.at.at)}`}
                onClick={(event) => {
                  event.preventDefault();
                  onGo(path.at);
                }}
                className="font-semibold text-failed"
              >
                {path.label}
              </a>
            </span>
          ))}
          .
        </p>
        {problems
          .filter((each) => each.at === null)
          .map((each, at) => (
            <p key={at} className="m-0 text-small">
              {unplaced(each.found)}
            </p>
          ))}
      </div>
    </div>
  );
}

// The green sentence of settings the tool accepts, and the notices on none;
// grey once a setting or the project changes, until the next check is answered.
function Accepted({ notices, stale }: { notices: Placed<Notice>[]; stale: boolean }) {
  return (
    <div role="status" className="flex flex-col gap-1">
      <p className={`m-0 font-medium ${stale ? "text-ink-muted" : "text-done"}`}>
        The tool accepts these settings.
        {stale && <span className="font-normal"> · from before your change</span>}
      </p>
      {notices
        .filter((each) => each.at === null)
        .map((each, at) => (
          <p key={at} className="m-0 text-small text-waiting">
            {unplaced(each.found)}
          </p>
        ))}
    </div>
  );
}

// Where the job runs: the project's locations, in its order, and beside the
// select what the one chosen saves, which describes it; then, for a location
// with settings, the fold that changes them for this job, its settings each
// showing what the project saves as its default. While a change is set the
// fold stays open and its head is no button. A run again has no select: it
// runs at the job's location, and its fold changes that for this run, its
// settings showing what the job used.
function RunsAt({
  locations,
  chosen,
  onChoose,
  fields,
  changes,
  again,
  places,
  onChange,
}: {
  locations: { [name: string]: Location };
  chosen: string;
  onChoose: (name: string) => void;
  fields: Field[];
  changes: [string, Draft][];
  again: boolean;
  places: Places;
  onChange: (entries: [string, Draft][]) => void;
}) {
  const id = useId();
  const names = Object.keys(locations);
  const [folding, setFolding] = useState(false);
  const open = folding || changes.length > 0;
  const changing = `Change ${chosen} for this ${again ? "run" : "job"}`;
  const head = (
    <>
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
        className={open ? "rotate-90" : ""}
      >
        <path d="M9 6l6 6-6 6" />
      </svg>
      {changing}
    </>
  );
  const fold =
    fields.length > 0 &&
    (changes.length > 0 ? (
      <span className="inline-flex items-center gap-1 text-small font-medium text-ink-soft [overflow-wrap:anywhere]">{head}</span>
    ) : (
      <button
        type="button"
        aria-expanded={open}
        aria-controls={open ? `${id}-changes` : undefined}
        onClick={() => setFolding(!open)}
        className="inline-flex cursor-pointer items-center gap-1 border-0 bg-transparent p-0 text-small font-medium text-accent [overflow-wrap:anywhere] hover:text-accent-strong"
      >
        {head}
      </button>
    ));
  return (
    <div className="flex flex-col gap-1.5">
      {again ? (
        <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2">
          <span className="font-medium text-ink-strong [overflow-wrap:anywhere]">{asBefore(chosen)}</span>
          {fold}
        </div>
      ) : (
        <>
          <label htmlFor={id} className="font-medium text-ink-strong">
            Runs at
          </label>
          <div className="flex flex-wrap items-center gap-x-3.5 gap-y-2">
            <div className="relative min-w-0 shrink grow-0 basis-50 max-sm:grow max-sm:basis-full">
              <select
                id={id}
                value={chosen}
                aria-describedby={`${id}-line`}
                onChange={(event) => onChoose(event.target.value)}
                className="w-full appearance-none rounded-control border border-line-strong bg-field py-2 pr-8 pl-3 font-medium text-ink-strong"
              >
                {names.map((each) => (
                  <option key={each} value={each}>
                    {each}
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
            <span id={`${id}-line`} className="text-small text-ink-muted [overflow-wrap:anywhere]">
              {located(locations[chosen]!, names.length === 1)}
            </span>
            {fold}
          </div>
        </>
      )}
      {fields.length > 0 && open && (
        <div
          id={`${id}-changes`}
          role="group"
          aria-label={changing}
          className="grid grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))] gap-4 rounded-box border border-line bg-surface px-4 py-3.5"
        >
          {fields
            .filter((field) => field.drawn)
            .map((field) => {
              const set = changes.find(([name]) => name === field.name)?.[1];
              // Each location's boxes are their own, so that one emptied at
              // a location shows at it alone.
              return (
                <SettingView
                  key={JSON.stringify([chosen, field.name])}
                  field={field}
                  draft={set}
                  origin={set === undefined ? null : "typed"}
                  at={`c-${fields.indexOf(field)}`}
                  places={places}
                  project=""
                  find=""
                  onChange={(next) => onChange(setIn(changes, field, next))}
                />
              );
            })}
        </div>
      )}
    </div>
  );
}

// The box a destructive command is armed in, and beside it whether it is.
function ArmBox({
  word,
  value,
  onChange,
}: {
  word: string;
  value: string;
  onChange: (text: string) => void;
}) {
  const id = useId();
  const armed = value === word;
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="font-medium text-ink-strong">
        Type <code className="font-mono text-small">{word}</code> to arm this destructive command.
      </label>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <input
          id={id}
          type="text"
          value={value}
          autoComplete="off"
          spellCheck={false}
          onChange={(event) => onChange(event.target.value)}
          className={`${BOX} max-w-90 flex-1 basis-55 bg-field text-ink-strong max-sm:max-w-none ${
            armed ? "border-failed" : "border-line-strong"
          }`}
        />
        <span
          role="status"
          className={`inline-flex items-center gap-1.5 rounded-full py-0.5 pr-2.5 pl-2 text-badge ${
            armed ? "bg-failed-soft font-semibold text-failed" : "bg-queued-soft font-medium text-queued"
          }`}
        >
          <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <rect x="2.5" y="5.5" width="7" height="5" rx="1" />
            <path d={armed ? "M4 5.5V4a2 2 0 0 1 3.9-.6" : "M4 5.5V4a2 2 0 0 1 4 0v1.5"} />
          </svg>
          {armed ? "armed" : "not armed"}
        </span>
      </div>
    </div>
  );
}

// The job's name: optional, at most 200 characters; empty, none is sent.
// Labelled `Job name`, apart from a setting titled `Name`.
function JobName({ value, onChange }: { value: string; onChange: (text: string) => void }) {
  const id = useId();
  return (
    <div className="flex max-w-90 flex-col gap-1.5 max-sm:max-w-none">
      <div className="flex items-baseline justify-between gap-3">
        <label htmlFor={id} className="font-medium text-ink-strong">
          Job name
        </label>
        <span className="text-label text-ink-muted">optional</span>
      </div>
      <input
        id={id}
        type="text"
        maxLength={NAMED}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className={`${BOX} border-line-strong bg-field font-sans text-base text-ink`}
      />
    </div>
  );
}

// What a launch, or a run again, would replace, under its button: a line,
// then each thing, one to a line.
function Replacing({ replaced, again }: { replaced: Replaced[]; again: boolean }) {
  return (
    <div role="alert" className="flex flex-col gap-2 rounded-box border border-failed-line bg-failed-wash px-4 py-3 text-failed-ink">
      <p className="m-0 font-medium">
        {again ? "Running again replaces what is there:" : "Launching replaces what is there:"}
      </p>
      <ul aria-label="Replaced" className="m-0 flex list-disc flex-col gap-1 pl-5 text-small [overflow-wrap:anywhere]">
        {replaced.map((each, at) => (
          <li key={at}>{each.said}</li>
        ))}
      </ul>
    </div>
  );
}

// The foot: what leads it, what is set, what cannot be sent, among the
// settings and among one job's changes to its location, then where the job
// runs and its name, then what sends it. Under 640 px what cannot be sent
// and what sends it stand in a bar fixed to the bottom of the window, the
// rest of the form scrolling above it. What sends it is held by the same
// element at every width, so that the arm box or a button keeps the focus
// as the window crosses 640 px.
function Foot({
  body,
  id,
  origin,
  onGo,
  changes,
  onGoTo,
  lead,
  narrow,
  actions,
  children,
}: {
  body: Given;
  id: (at: string) => string;
  // Where Set: says a value came from.
  origin: (origin: Entry["origin"]) => string;
  onGo: (spot: Spot) => void;
  changes: { at: string; label: string; said: string }[];
  onGoTo: (at: string) => void;
  lead: ReactNode;
  narrow: boolean;
  // The arm box, what the last answer refused, and the buttons.
  actions: ReactNode;
  children: ReactNode;
}) {
  const unsendable = (
    <Unsendable body={body} id={id} onGo={onGo} changes={changes} onGoTo={onGoTo} />
  );
  return (
    <div className="flex flex-col gap-3 border-t border-line bg-sunk px-4 py-5 sm:px-6">
      {lead}
      {body.sent.length > 0 && (
        <p className="m-0 text-small text-ink-soft">
          <span className="font-semibold text-ink-strong">Set:</span>{" "}
          {body.sent.map((each, at) => (
            <span key={each.field.name}>
              {at > 0 && " · "}
              {each.field.key ?? each.field.name}{" "}
              <code className="font-mono text-help">{each.shown}</code> ({origin(each.origin)})
            </span>
          ))}
        </p>
      )}
      {!narrow && unsendable}
      {children}
      <div ref={narrow ? barred : undefined} className={`flex flex-col gap-3 ${BAR}`}>
        {narrow && unsendable}
        {actions}
      </div>
    </div>
  );
}

// What cannot be sent, each a link to its box: among the settings, and among
// one job's changes to its location.
function Unsendable({
  body,
  id,
  onGo,
  changes,
  onGoTo,
}: {
  body: Given;
  id: (at: string) => string;
  onGo: (spot: Spot) => void;
  changes: { at: string; label: string; said: string }[];
  onGoTo: (at: string) => void;
}) {
  return (
    <>
      {body.unsendable.map((each) => (
        <p key={each.at} className="m-0 text-small text-failed">
          <a
            href={`#${id(each.at)}`}
            onClick={(event) => {
              event.preventDefault();
              onGo({ name: each.field.name, at: each.at });
            }}
            className="font-semibold text-failed"
          >
            {each.label}
          </a>
          {each.said}
        </p>
      ))}
      {changes.map((each) => (
        <p key={each.at} className="m-0 text-small text-failed">
          <a
            href={`#${id(each.at)}`}
            onClick={(event) => {
              event.preventDefault();
              onGoTo(each.at);
            }}
            className="font-semibold text-failed"
          >
            {each.label}
          </a>
          {each.said}
        </p>
      ))}
    </>
  );
}
