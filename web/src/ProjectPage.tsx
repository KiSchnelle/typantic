// A project's editor, at #/project/{name}, the side bar marking Projects: its
// head with its folders and the locations it runs at, and the tabs Folders,
// Where it runs and Usual values, each an address, over one draft and one
// Save. The draft is kept in the tab until it is saved or discarded. Save
// reads the projects first: where the project changed since the editor read
// it, it sends nothing and offers to read it again, which replaces the draft;
// else it sends the whole project. A refused save counts its problems above
// the tabs, each a link to its tab and its box, and each stands under the box
// it names; both grey once the draft is edited. Under the tabs and above Save,
// on every tab, stands the project's switch for AI programs, part of the
// draft. A location's settings are a tool's settings' boxes, read from its
// kind's schema. A project the server does not serve opens as a new one, and
// a project file it refuses as a new one under the file's reason, which Save
// replaces. Delete project sends at once; deleted, the person is on Projects.
// A save or a delete answered after the editor was left is taken in. Under
// 640 px what cannot be sent, what the save was answered and Save stand in a
// bar fixed to the bottom of the window. A folder is typed, or chosen with
// Browse anywhere on the server's machine.

import { useEffect, useId, useRef, useState, type ReactNode, type RefObject } from "react";
import { act, get, LONG, put, type Answer } from "./api.ts";
import { Editor, Messages, RefusedIcon, saidIds, SettingView, type Places, type Told } from "./form/Editors.tsx";
import { setIn } from "./form/state.ts";
import { spelled } from "./form/problems.ts";
import type { Asking, Liveness } from "./live.ts";
import { barred, useNarrow } from "./narrow.ts";
import {
  added,
  afterSave,
  counting,
  differs,
  drafted,
  entriesOf,
  fieldsOf,
  formOf,
  keepEditing,
  landing,
  listed,
  readEditing,
  retyped,
  ROOTS,
  servedAs,
  unchanged,
  usual,
  withoutUsual,
  withoutProject,
  withSaved,
  written,
  type Adopt,
  type Editing,
  type Kinds,
  type Landing,
  type LocationDraft,
  type ProjectDraft,
} from "./projects.ts";
import { form, projectAddress, PROJECT_TABS, tabStorage, type ProjectTab } from "./route.ts";
import { BAR, Card, IDLE, Note, PlusIcon, Reading, Said, useLeft, type Asked } from "./ui.tsx";
import type { Problem, ProjectDeleted, ProjectList, Saved, Tooled } from "./types.ts";

const TABBED: Record<ProjectTab, string> = {
  folders: "Folders",
  where: "Where it runs",
  values: "Usual values",
};

const BUTTON =
  "cursor-pointer rounded-control border px-4 py-2.25 leading-5 font-medium disabled:cursor-not-allowed disabled:opacity-50";

const SMALL =
  "cursor-pointer rounded-control border border-line-strong bg-button px-3 py-1.25 text-small font-medium text-ink no-underline disabled:cursor-not-allowed disabled:opacity-50";

const LINK = "font-medium text-accent no-underline hover:text-accent-strong";

const FIELD =
  "w-full min-w-0 rounded-control border px-3 py-2 text-base leading-5 text-ink-strong outline-offset-1";

// What the last save was answered, and when it was sent: on its way, saved,
// the server's problems, its refusal, no answer, or a project changed since
// the editor read it.
type Saving = { sent: number } & (
  | { kind: "sending" }
  | { kind: "saved" }
  | { kind: "problems"; problems: Problem[] }
  | { kind: "refused"; error: string }
  | { kind: "lost" }
  | { kind: "elsewhere" }
);

function Chevron() {
  return (
    <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M9 6l6 6-6 6" />
    </svg>
  );
}

function Crumbs({ name }: { name: string }) {
  return (
    <nav aria-label="Breadcrumb" className="flex flex-wrap items-center gap-1.5 text-small text-ink-muted [overflow-wrap:anywhere]">
      <a href="#/projects" className={LINK}>
        Projects
      </a>
      <Chevron />
      <span>{name}</span>
    </nav>
  );
}

export function ProjectPage({
  name,
  tab,
  projects,
  tools,
  liveness,
  out,
  adopt,
  asking,
}: {
  name: string;
  tab: ProjectTab;
  projects: ProjectList | null;
  tools: Tooled[] | null;
  liveness: Liveness | null;
  out: () => void;
  // Projects the editor read or wrote: they are the page's projects now.
  adopt: Adopt;
  asking: Asking;
}) {
  if (projects === null) {
    return (
      <>
        <Crumbs name={name} />
        <Reading what="projects" liveness={liveness} />
      </>
    );
  }
  return (
    <ProjectEditor
      name={name}
      tab={tab}
      projects={projects}
      tools={tools}
      liveness={liveness}
      out={out}
      adopt={adopt}
      asking={asking}
    />
  );
}

function ProjectEditor({
  name,
  tab,
  projects,
  tools,
  liveness,
  out,
  adopt,
  asking,
}: {
  name: string;
  tab: ProjectTab;
  projects: ProjectList;
  tools: Tooled[] | null;
  liveness: Liveness | null;
  out: () => void;
  adopt: Adopt;
  asking: Asking;
}) {
  const kinds = projects.kinds;
  const current = servedAs(projects, name);
  // The draft the tab keeps, with the project as it was read; while there is
  // none, or it writes what was read, the editor shows the project as the
  // page holds it.
  const [editing, setEditing] = useState<Editing | null>(() => {
    const kept = readEditing(tabStorage(), name);
    return kept !== null && differs(kept.draft, kept.read, kinds) ? kept : null;
  });
  const read = editing === null ? current : editing.read;
  const draft = editing?.draft ?? drafted(current, kinds);
  const [saving, setSaving] = useState<Saving | null>(null);
  const [deleting, setDeleting] = useState<Asked>(IDLE);
  // The editor's edits and saves are counted on one clock: an answer stands
  // for what was sent, so an edit made after a save was sent marks its answer.
  const clock = useRef(0);
  const edited = useRef(0);
  const [going, setGoing] = useState<{ tab: ProjectTab; at: string } | null>(null);
  const prefix = useId();
  const left = useLeft();
  const id = (at: string) => `${prefix}-${at}`;

  useEffect(() => keepEditing(tabStorage(), name, editing), [name, editing]);
  // A save's answer puts the focus on the line that says it, where the press
  // left it on the page or on Save, which a browser takes the focus from while
  // it is off: `Saved.`; for a refusal with problems the line above the tabs
  // that counts them, whose links the next Tab reaches; and for a refusal
  // without problems, no answer, or a project changed elsewhere, its sentence
  // above Save, from which the next Tab reaches Save (Discard changes while
  // the server does not answer, since Save is off then), or `Read it again`
  // inside it. A keyboard goes on from there, and a screen reader reads it.
  const saveButton = useRef<HTMLButtonElement>(null);
  const savedSaid = useRef<HTMLSpanElement>(null);
  const refusedSaid = useRef<HTMLParagraphElement>(null);
  const answeredSaid = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    const focused = document.activeElement;
    if (saving === null || saving.kind === "sending") {
      return;
    }
    if (focused !== null && focused !== document.body && focused !== saveButton.current) {
      return;
    }
    if (saving.kind === "saved") {
      savedSaid.current?.focus();
    } else if (saving.kind === "problems") {
      refusedSaid.current?.focus();
    } else {
      answeredSaid.current?.focus();
    }
  }, [saving]);
  useEffect(() => {
    if (going !== null && going.tab === tab) {
      const target = document.getElementById(id(going.at));
      target?.scrollIntoView({ block: "center" });
      target?.focus();
      setGoing(null);
    }
  });

  // A draft that writes what was read is no draft: the editor shows the
  // project again as the page holds it. While a save is on its way it is the
  // person's draft all the same, since the save may write another project
  // than the one read.
  const change = (next: ProjectDraft) => {
    clock.current += 1;
    edited.current = clock.current;
    setEditing(saving?.kind === "sending" || differs(next, read, kinds) ? { read, draft: next } : null);
  };
  // A save that wrote nothing leaves a draft that writes what was read as no
  // draft.
  const unsaved = () => setEditing((was) => (was !== null && differs(was.draft, was.read, kinds) ? was : null));
  const goTo = (where: Landing | { tab: ProjectTab; at: string }) => {
    window.location.hash = projectAddress({ name, tab: where.tab });
    setGoing({ tab: where.tab, at: where.at });
  };

  const body = written(draft, kinds, read?.format);
  const offline = liveness === "silent" || liveness === "out";
  const sending = saving?.kind === "sending";
  // A save and a delete are never on their way together.
  const busy = sending || deleting.kind === "sending";
  const changed = differs(draft, read, kinds);
  const stale = saving !== null && edited.current > saving.sent;

  // An answer that is not the project: the tab not let in, no answer, or a
  // refusal with or without its problems. Once the editor was left, one that
  // wrote nothing changes nothing.
  const settle = (answer: Exclude<Answer<unknown>, { kind: "ok" }>, sent: number) => {
    if (left.current) {
      return;
    }
    unsaved();
    if (answer.kind === "out") {
      out();
      setSaving(null);
    } else if (answer.kind === "silent") {
      setSaving({ kind: "lost", sent });
    } else if (answer.status === 422 && answer.problems !== undefined) {
      setSaving({ kind: "problems", problems: answer.problems, sent });
    } else {
      setSaving({ kind: "refused", error: answer.error, sent });
    }
  };
  // A save goes on when the editor is left: its answer is taken into the
  // page's projects and into the draft the tab keeps, and only what the
  // editor would show of it is not.
  const save = async () => {
    clock.current += 1;
    const sent = clock.current;
    const text = body.text!;
    const base = read;
    // What is sent stays shown while its answer is on its way.
    setEditing({ read: base, draft });
    setSaving({ kind: "sending", sent });
    const listing = await get<ProjectList>("/api/projects");
    if (listing.kind !== "ok") {
      settle(listing, sent);
      return;
    }
    adopt(listing.value);
    if (!unchanged(servedAs(listing.value, name), base)) {
      unsaved();
      setSaving({ kind: "elsewhere", sent });
      return;
    }
    // A save of usual values has them checked against the tools, which the
    // server may describe first: it is waited for as long as the tools are.
    const answer = await put<Saved>(`/api/projects/${encodeURIComponent(name)}`, text, LONG);
    if (answer.kind !== "ok") {
      settle(answer, sent);
      return;
    }
    // The project saved is put into the projects the page holds now, which a
    // delete or a save of another project may have changed meanwhile.
    const project = answer.value.project;
    adopt((held) => withSaved(held, name, project));
    setSaving({ kind: "saved", sent });
    if (left.current) {
      const kept = afterSave(readEditing(tabStorage(), name), text, edited.current > sent, project, kinds);
      keepEditing(tabStorage(), name, kept);
    } else {
      setEditing((was) => afterSave(was, text, edited.current > sent, project, kinds));
    }
  };
  const [resetCount, setResetCount] = useState(0);
  const narrow = useNarrow();
  const discard = () => {
    setEditing(null);
    setSaving(null);
    setResetCount((n) => n + 1);
  };
  // The server refuses the default project and a project with jobs; it
  // removes the project's file and touches no folder. A delete answered after
  // the editor was left is taken into the page's projects and moves no one.
  const remove = async () => {
    setDeleting({ kind: "sending" });
    const answer = await act<ProjectDeleted>("DELETE", `/api/projects/${encodeURIComponent(name)}`);
    if (answer.kind === "ok") {
      keepEditing(tabStorage(), name, null);
      adopt((held) => withoutProject(held, name));
      if (!left.current) {
        window.location.hash = "#/projects";
      }
      return;
    }
    if (left.current) {
      return;
    }
    if (answer.kind === "out") {
      out();
      setDeleting(IDLE);
    } else if (answer.kind === "refused") {
      setDeleting({ kind: "refused", error: answer.error });
    } else {
      setDeleting({ kind: "lost" });
    }
  };

  const problems = saving?.kind === "problems" ? saving.problems : [];
  const landed = problems.map((each) => landing(draft, kinds, each));
  const told = (at: string): Told => ({
    problems: landed.flatMap((each) => (each !== null && each.at === at ? [each.said] : [])),
    notices: [],
    stale,
  });
  const roots = draft.roots.flatMap((row) => (row.kind === "text" && row.text !== "" ? [row.text] : []));
  const places: Places = {
    id,
    told,
    variables: true,
    browse: { project: name, roots, container: false, asking, liveness },
    empties: false,
  };
  const names = draft.locations.flatMap((location) => (location.name === "" ? [] : [location.name]));

  return (
    <>
      <header className="flex min-w-0 flex-col gap-2.5">
        <Crumbs name={name} />
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex min-w-0 flex-col gap-1.5 [overflow-wrap:anywhere]">
            <h1 className="m-0 font-display text-title font-semibold tracking-title text-ink-strong">
              Project {name}
            </h1>
            {(roots.length > 0 || names.length > 0) && (
              <p className="m-0 text-small text-ink-muted">
                {roots.length > 0 && (
                  <>
                    roots <code className="font-mono">{roots.join(", ")}</code>
                    {names.length > 0 && " · "}
                  </>
                )}
                {names.length > 0 && `runs at ${names.join(", ")}`}
              </p>
            )}
          </div>
          {(current !== null || Object.hasOwn(projects.refused, name)) && (
            <button
              type="button"
              disabled={offline || busy}
              onClick={() => void remove()}
              className={`${BUTTON} border-failed-border bg-button text-failed`}
            >
              {deleting.kind === "sending" ? "Deleting…" : "Delete project"}
            </button>
          )}
        </div>
        <Said asked={deleting} what="delete" />
      </header>
      {current === null && Object.hasOwn(projects.refused, name) && (
        <p className="m-0 text-small text-failed">refused: {projects.refused[name]}</p>
      )}
      {problems.length > 0 && (
        <Refusals problems={problems} landed={landed} stale={stale} onGo={goTo} id={id} said={refusedSaid} />
      )}
      <nav aria-label="Project" className="flex flex-wrap gap-x-7 border-b border-line">
        {PROJECT_TABS.map((each) => (
          <a
            key={each}
            href={projectAddress({ name, tab: each })}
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
      <div className="flex max-w-3xl flex-col gap-4">
        {tab === "folders" && <FoldersTab draft={draft} places={places} onChange={change} />}
        {tab === "where" && <WhereTab key={resetCount} draft={draft} kinds={kinds} places={places} onChange={change} />}
        {tab === "values" && (
          <ValuesTab name={name} draft={draft} tools={tools} places={places} onChange={change} />
        )}
        <Destructive draft={draft} onChange={change} />
        <div ref={narrow ? barred : undefined} className={`flex flex-col gap-3 border-t border-line pt-4.5 ${BAR}`}>
          {body.unsendable.map((each) => (
            <p key={each.at} className="m-0 text-small text-failed">
              <a
                href={`#${id(each.at)}`}
                onClick={(event) => {
                  event.preventDefault();
                  goTo(each);
                }}
                className="font-semibold text-failed"
              >
                {each.label}
              </a>
              {each.said}
            </p>
          ))}
          {saving?.kind === "refused" && (
            <p
              ref={answeredSaid}
              role="alert"
              tabIndex={-1}
              className={`m-0 text-small font-medium ${stale ? "text-ink-muted" : "text-failed"}`}
            >
              {saving.error}
              {stale && <span className="font-normal"> · from before your change</span>}
            </p>
          )}
          {saving?.kind === "lost" && (
            <p ref={answeredSaid} role="status" tabIndex={-1} className="m-0 text-small font-medium text-waiting">
              The save got no answer.
            </p>
          )}
          {saving?.kind === "elsewhere" && (
            <p
              ref={answeredSaid}
              role="alert"
              tabIndex={-1}
              className="m-0 flex flex-wrap items-center gap-x-3 gap-y-2 text-small font-medium text-failed"
            >
              {name} was changed elsewhere:
              <button type="button" onClick={discard} className={SMALL}>
                Read it again
              </button>
            </p>
          )}
          <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
            <button
              ref={saveButton}
              type="button"
              disabled={offline || busy || body.text === null || (read !== null && !changed)}
              onClick={() => void save()}
              className={`${BUTTON} border-accent bg-accent px-5.5 font-semibold text-on-accent`}
            >
              {sending ? "Saving…" : "Save"}
            </button>
            {changed && (
              <button type="button" disabled={busy} onClick={discard} className={`${BUTTON} border-line-strong bg-button text-ink`}>
                Discard changes
              </button>
            )}
            {saving?.kind === "saved" && (
              <span
                ref={savedSaid}
                role="status"
                tabIndex={-1}
                className={`inline-flex items-center gap-1.5 text-small font-medium ${stale ? "text-ink-muted" : "text-done"}`}
              >
                <svg width="14" height="14" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M2.4 6.4l2.4 2.4 4.8-5.2" />
                </svg>
                Saved.
                {stale && <span className="font-normal"> · from before your change</span>}
              </span>
            )}
          </div>
        </div>
      </div>
    </>
  );
}

// What a problem whose path lands on no box of the editor says above the tabs.
function unplaced(problem: Problem): string {
  return problem.path.length === 0 ? problem.message : `${spelled(problem.path)}: ${problem.message}`;
}

// The line above the tabs after a refused save: how many problems, a link to
// the tab and the box of each, and those that land on none; grey, marked as
// from before the change, once the draft was edited after the save was sent.
// `said` holds the line that counts them, which the focus is put on.
function Refusals({
  problems,
  landed,
  stale,
  onGo,
  id,
  said,
}: {
  problems: Problem[];
  landed: (Landing | null)[];
  stale: boolean;
  onGo: (where: Landing) => void;
  id: (at: string) => string;
  said: RefObject<HTMLParagraphElement | null>;
}) {
  const { count, links } = counting(problems, landed);
  return (
    <div
      role="alert"
      className={`flex items-start gap-2.5 rounded-box border px-3.5 py-2.5 ${
        stale ? "border-line bg-sunk text-ink-muted" : "border-failed-line bg-failed-wash text-failed-ink"
      }`}
    >
      <RefusedIcon />
      <div className="flex min-w-0 flex-col gap-1">
        <p ref={said} tabIndex={-1} className="m-0">
          The project is refused: {count}
          {links.length > 0 && ", at "}
          {links.map((link) => (
            <span key={link.label}>
              {link.before}
              <a
                href={`#${id(link.landing.at)}`}
                onClick={(event) => {
                  event.preventDefault();
                  onGo(link.landing);
                }}
                className={`font-semibold ${stale ? "text-ink-soft" : "text-failed"}`}
              >
                {link.label}
              </a>
            </span>
          ))}
          .{stale && <span className="font-normal"> · from before your change</span>}
        </p>
        {problems
          .filter((_, at) => landed[at] === null)
          .map((each, at) => (
            <p key={at} className="m-0 text-small">
              {unplaced(each)}
            </p>
          ))}
      </div>
    </div>
  );
}

// The project's switch for AI programs, on every tab: off unless switched on,
// part of the draft as a folder or a location is.
function Destructive({ draft, onChange }: { draft: ProjectDraft; onChange: (next: ProjectDraft) => void }) {
  return (
    <label className="flex items-start gap-2.5 text-ink">
      <input
        type="checkbox"
        checked={draft.aiDestructive}
        onChange={() => onChange({ ...draft, aiDestructive: !draft.aiDestructive })}
        className="mt-0.75 size-4 shrink-0 accent-accent"
      />
      <span>AI programs may run commands marked destructive and replace what exists when they launch or run a job again in this project</span>
    </label>
  );
}

// The project's folders, each a line whose Browse chooses a folder of the
// server's machine.
function FoldersTab({
  draft,
  places,
  onChange,
}: {
  draft: ProjectDraft;
  places: Places;
  onChange: (next: ProjectDraft) => void;
}) {
  return (
    <>
      <Card label="Folders">
        <div className="flex flex-col gap-1.5 px-5 py-4.5">
          <Editor
            control={ROOTS}
            draft={{ kind: "rows", rows: draft.roots }}
            unset={false}
            at="roots"
            label="Folders"
            places={{ ...places, folders: true }}
            described={[]}
            labelled={false}
            onChange={(next) => onChange({ ...draft, roots: next.kind === "rows" ? next.rows : [] })}
          />
          <Messages places={places} at="roots" />
        </div>
      </Card>
    </>
  );
}

function WhereTab({
  draft,
  kinds,
  places,
  onChange,
}: {
  draft: ProjectDraft;
  kinds: Kinds;
  places: Places;
  onChange: (next: ProjectDraft) => void;
}) {
  // Stable identities for each location card so removing an earlier location
  // does not leak a SettingView's local emptied state onto the next one.
  const nextKey = useRef(0);
  const keys = useRef<number[]>([]);
  while (keys.current.length < draft.locations.length) {
    keys.current.push(nextKey.current++);
  }
  if (keys.current.length > draft.locations.length) {
    keys.current.length = draft.locations.length;
  }
  const replace = (index: number, next: LocationDraft | null) => {
    if (next === null) {
      keys.current.splice(index, 1);
    }
    onChange({
      ...draft,
      locations: draft.locations.flatMap((each, at) => (at !== index ? [each] : next === null ? [] : [next])),
    });
  };
  return (
    <>
      <Note>A command's form offers these locations, the first one preselected.</Note>
      <div
        id={places.id("locations")}
        tabIndex={-1}
        role="group"
        aria-label="Locations"
        aria-describedby={saidIds(places, "locations").join(" ") || undefined}
        className="flex flex-col gap-4"
      >
        <Messages places={places} at="locations" />
        {draft.locations.map((location, index) => (
          <LocationCard
            key={keys.current[index]}
            location={location}
            index={index}
            kinds={kinds}
            places={places}
            onChange={(next) => replace(index, next)}
          />
        ))}
      </div>
      <div>
        <button
          type="button"
          onClick={() => {
            keys.current.push(nextKey.current++);
            onChange({ ...draft, locations: [...draft.locations, added(kinds)] });
          }}
          className="inline-flex cursor-pointer items-center gap-2 rounded-control border border-dashed border-line-strong bg-transparent px-4 py-2.25 leading-5 font-medium text-ink"
        >
          <PlusIcon />
          Add a location
        </button>
      </div>
    </>
  );
}

// A box of a location's own, its name or its kind: its label, the box, and
// what the last save said of it, which describes it.
function Own({
  label,
  at,
  places,
  children,
}: {
  label: string;
  at: string;
  places: Places;
  children: (box: { id: string; describedBy: string | undefined; invalid: boolean }) => ReactNode;
}) {
  const told = places.told(at);
  return (
    <div className="flex min-w-0 flex-1 basis-45 flex-col gap-1.5">
      <label htmlFor={places.id(at)} className="text-small font-medium text-ink-soft">
        {label}
      </label>
      {children({
        id: places.id(at),
        describedBy: saidIds(places, at).join(" ") || undefined,
        invalid: told.problems.length > 0 && !told.stale,
      })}
      <Messages places={places} at={at} />
    </div>
  );
}

// A location: its name, its kind, Remove, what its kind's schema says of it,
// and its kind's settings, each a tool's setting's box; the first is the one a
// form preselects.
function LocationCard({
  location,
  index,
  kinds,
  places,
  onChange,
}: {
  location: LocationDraft;
  index: number;
  kinds: Kinds;
  places: Places;
  onChange: (next: LocationDraft | null) => void;
}) {
  const fields = fieldsOf(kinds, location.kind);
  const set = entriesOf(location);
  const said = kinds[location.kind]?.["description"];
  const tone = (invalid: boolean) => (invalid ? "border-failed bg-failed-field" : "border-line-strong bg-field");
  return (
    <section
      id={places.id(`l${index}`)}
      tabIndex={-1}
      aria-label={location.name === "" ? `Location ${index + 1}` : `Location ${location.name}`}
      aria-describedby={saidIds(places, `l${index}`).join(" ") || undefined}
      className="flex flex-col gap-3.5 rounded-card border border-line bg-surface px-5 pt-4.5 pb-5"
    >
      <div className="flex flex-wrap items-start gap-x-4 gap-y-3">
        <Own label="Name" at={`l${index}-name`} places={places}>
          {(box) => (
            <input
              id={box.id}
              type="text"
              value={location.name}
              aria-describedby={box.describedBy}
              aria-invalid={box.invalid || undefined}
              spellCheck={false}
              onChange={(event) => onChange({ ...location, name: event.target.value })}
              className={`${FIELD} ${tone(box.invalid)}`}
            />
          )}
        </Own>
        <Own label="Kind" at={`l${index}-kind`} places={places}>
          {(box) => (
            <select
              id={box.id}
              value={location.kind}
              aria-describedby={box.describedBy}
              aria-invalid={box.invalid || undefined}
              onChange={(event) => onChange(retyped(location, event.target.value, kinds))}
              className={`${FIELD} ${tone(box.invalid)}`}
            >
              {!Object.hasOwn(kinds, location.kind) && <option value={location.kind}>{location.kind}</option>}
              {Object.keys(kinds).map((kind) => (
                <option key={kind} value={kind}>
                  {kind}
                </option>
              ))}
            </select>
          )}
        </Own>
        <button
          type="button"
          aria-label={location.name === "" ? `Remove Location ${index + 1}` : `Remove ${location.name}`}
          onClick={() => onChange(null)}
          className={`${SMALL} mt-6.5 py-2`}
        >
          Remove
        </button>
      </div>
      {(typeof said === "string" || index === 0) && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          {typeof said === "string" && <p className="m-0 text-small text-ink-muted">{said}</p>}
          {index === 0 && (
            <span className="inline-flex items-center gap-1.25 rounded-full bg-accent-soft py-px pr-2.5 pl-2 text-label leading-5 font-medium text-accent-strong">
              <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M2.4 6.4l2.4 2.4 4.8-5.2" />
              </svg>
              first: preselected
            </span>
          )}
        </div>
      )}
      <Messages places={places} at={`l${index}`} />
      {fields.length > 0 && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))] gap-4 border-t border-line-soft pt-4.5">
          {fields
            .filter((field) => field.drawn)
            .map((field) => (
              <SettingView
                key={field.name}
                field={field}
                draft={set.get(field.name)?.draft}
                origin={set.has(field.name) ? "typed" : null}
                at={`l${index}-${fields.indexOf(field)}`}
                places={places}
                project=""
                find=""
                onChange={(next) => onChange({ ...location, entries: setIn(location.entries, field, next) })}
              />
            ))}
        </div>
      )}
    </section>
  );
}

function ValuesTab({
  name,
  draft,
  tools,
  places,
  onChange,
}: {
  name: string;
  draft: ProjectDraft;
  tools: Tooled[] | null;
  places: Places;
  onChange: (next: ProjectDraft) => void;
}) {
  const lines = usual(draft);
  return (
    <Card label="Usual values">
      <div
        id={places.id("defaults")}
        tabIndex={-1}
        aria-describedby={saidIds(places, "defaults").join(" ") || undefined}
        className="flex flex-col gap-3 px-5 pt-4.5 pb-5"
      >
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="m-0 font-display text-base font-semibold text-ink-strong">Usual values</h2>
          {lines.length > 0 && (
            <span className="text-help text-ink-muted">{lines.length === 1 ? "1 command" : `${lines.length} commands`}</span>
          )}
        </div>
        <Messages places={places} at="defaults" />
        {lines.length === 0 && <Note>No command has usual values in this project.</Note>}
        {lines.map(([command, values], index) => (
          <div
            key={command}
            id={places.id(`d${index}`)}
            tabIndex={-1}
            role="group"
            aria-label={command}
            aria-describedby={saidIds(places, `d${index}`).join(" ") || undefined}
            className="flex flex-col gap-2.5 rounded-control border border-line-soft bg-sunk p-3"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
              <span className="font-semibold text-ink-strong">{command}</span>
              <code className="font-mono text-help text-ink-soft">
                {listed(tools, command, values)
                  .map(([key, value]) => (value === null ? `${key} (not shown)` : `${key} ${value}`))
                  .join(" · ")}
              </code>
            </div>
            <div className="flex flex-wrap gap-2">
              <a href={form(formOf(name, command))} className={SMALL}>
                Open the form
              </a>
              <button type="button" onClick={() => onChange(withoutUsual(draft, command))} className={SMALL}>
                Clear
              </button>
            </div>
            <Messages places={places} at={`d${index}`} />
          </div>
        ))}
      </div>
    </Card>
  );
}
