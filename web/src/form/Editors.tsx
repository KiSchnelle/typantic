// The boxes of a command's form, one for each kind of control: a text, path
// or number box, a checkbox, a select, a list's rows, a tuple's slots side by
// side, a mapping's rows of a key and a value, a choice's select of kinds and
// the chosen kind's box, a framed box of a model's settings, and a JSON box. A
// path's box has Browse beside it, which opens the path dialog over the page;
// in a list whose items are paths, the dialog opened from a line chooses
// several, the first into that line and the others into lines after it, and a
// list with no line has a Browse of its own beside Add a line, which adds a
// line for each path chosen. Under a path's box, where the job runs in a
// container, a line says when the box holds an absolute path outside the
// project's folders. Each box holds a draft and hands its edits on; what the
// last check said at its place stands under it and describes it. A box inside
// another is named by its place, as `Sizes, line 2`, and a setting's `reset`,
// a path's Browse and a line's Remove are named with what they act on for a
// screen reader, as `reset Width`, `Browse Folder` and `Remove Sizes, line 2`;
// a choice's chosen box is described by its setting's description. A setting,
// at the top or in a framed box, is its title, grey words, its box and its
// description; a secret and a setting that cannot be set say what they are in
// place of a box. Where a form's boxes are a project's folders, each text box
// that takes no path has Browse too, which chooses one folder.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { shown, written } from "./body.ts";
import { found } from "./sections.ts";
import { counts } from "./conditions.ts";
import { PathDialog } from "./PathDialog.tsx";
import { spread, unseen } from "./pick.ts";
import { same, type Control, type Field, type Takes } from "./read.ts";
import { blank, emptiable, emptyText, fresh, freshKind, put, replaced, setIn, start, under, type Draft, type Entry } from "./state.ts";
import type { Asking, Liveness } from "../live.ts";
import type { JsonValue } from "../types.ts";
import { PlusIcon, WarningIcon } from "../ui.tsx";

export const BOX =
  "w-full min-w-0 rounded-control border px-3 py-2 font-mono text-small leading-5 outline-offset-1";

const BUTTON =
  "cursor-pointer rounded-control border border-line-strong bg-button px-3 py-1 text-small font-medium text-ink";

// What the last check said at a place, and whether its setting or the project
// changed after it was sent.
export type Told = { problems: string[]; notices: string[]; stale: boolean };

// What the path dialog of a form needs: the project, whose place it keeps;
// the project's folders, the first of which it may open at; whether the job
// runs in a container, which sees only the job's folder and those folders;
// and how its reads join the page's loop.
export type Browsing = {
  project: string;
  roots: string[];
  container: boolean;
  asking: Asking;
  liveness: Liveness | null;
};

// What every box of a form shares: the id of a place's box, what the last
// check said there, whether the command reads environment variables, as a
// file-only command does not, what a path's dialog needs, and whether a
// text setting whose default is not empty offers `set empty`, as a
// command's settings do and a location's do not. Where `folders` is set, as
// for a project's folders, each text box that takes no path chooses a folder
// with Browse.
export type Places = {
  id: (at: string) => string;
  told: (at: string) => Told;
  variables: boolean;
  browse: Browsing;
  empties: boolean;
  folders?: boolean;
};

// What a path's box chooses with Browse: the kind of path its setting takes,
// or a folder for a box of a project's folders; null for a box without Browse.
function chooses(control: Control, places: Places): Takes | null {
  if (control.kind !== "text") {
    return null;
  }
  return control.path ?? (places.folders === true ? "directory-path" : null);
}

// The ids of what describes the box at a place: what the last check said there.
export function saidIds(places: Places, at: string): string[] {
  const told = places.told(at);
  return [
    ...told.problems.map((_, index) => `${places.id(at)}-problem-${index}`),
    ...told.notices.map((_, index) => `${places.id(at)}-notice-${index}`),
  ];
}

// A problem in rose, or a notice in amber, under its box; dimmed once the
// setting or the project changes.
function Said({
  id,
  tone,
  stale,
  children,
}: {
  id: string;
  tone: "problem" | "notice";
  stale: boolean;
  children: ReactNode;
}) {
  return (
    <span
      id={id}
      className={`flex items-start gap-1.5 text-small font-medium ${
        tone === "problem" ? "text-failed" : "text-waiting"
      } ${stale ? "opacity-60" : ""}`}
    >
      {tone === "problem" ? <RefusedIcon /> : <WarningIcon className="mt-1 flex-none" />}
      <span>
        {children}
        {stale && <span className="font-normal text-ink-muted"> · from before your change</span>}
      </span>
    </span>
  );
}

// What the last check said at a place, under its box.
export function Messages({ places, at }: { places: Places; at: string }) {
  const told = places.told(at);
  const id = places.id(at);
  return (
    <>
      {told.problems.map((message, index) => (
        <Said key={`p${index}`} id={`${id}-problem-${index}`} tone="problem" stale={told.stale}>
          {message}
        </Said>
      ))}
      {told.notices.map((message, index) => (
        <Said key={`n${index}`} id={`${id}-notice-${index}`} tone="notice" stale={told.stale}>
          {message}
        </Said>
      ))}
    </>
  );
}

export function RefusedIcon() {
  return (
    <svg
      width="14"
      height="14"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      aria-hidden="true"
      className="mt-0.75 flex-none"
    >
      <circle cx="12" cy="12" r="9" />
      <path d="M9 9l6 6M15 9l-6 6" />
    </svg>
  );
}

type Box = {
  control: Control;
  // What the box shows; null for a select with nothing chosen.
  draft: Draft | null;
  // The setting is unset, and the box shows its default, grey.
  unset: boolean;
  // The box's place, and how a sentence names it.
  at: string;
  label: string;
  places: Places;
  // The ids of what else describes the box, as the setting's description.
  described: string[];
  // A label element names the box; else the box is named by its label.
  labelled: boolean;
  // A setting's default, grey in an empty text or number box.
  placeholder?: string | undefined;
  // For a line of a list of paths: what takes the several paths its dialog
  // chooses.
  several?: ((paths: string[]) => void) | undefined;
  // What a search over the form's settings holds: a framed box shows only
  // its settings it finds; empty where it shows all of them.
  find?: string | undefined;
  onChange: (draft: Draft) => void;
};

function tone(unset: boolean, invalid: boolean): string {
  if (invalid) {
    return "border-failed bg-failed-field text-ink-strong";
  }
  return unset ? "border-line-strong bg-sunk text-ink-muted" : "border-line-strong bg-field text-ink-strong";
}

// The box of a control, or of each of its parts; a JSON box wherever the draft
// is one.
export function Editor(box: Box) {
  const { control, draft, unset, at, label, places, labelled, onChange } = box;
  // Whether a path's dialog is open, and the Browse that opens it, which takes
  // the focus back when it is closed.
  const [picking, setPicking] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const told = places.told(at);
  const invalid = told.problems.length > 0 && !told.stale;
  const id = places.id(at);
  const describedBy = [...box.described, ...saidIds(places, at)].join(" ") || undefined;
  const named = labelled ? {} : { "aria-label": label };
  if (draft?.kind === "json" || control.kind === "json") {
    const text = draft?.kind === "json" ? draft.text : "";
    return (
      <textarea
        id={id}
        {...named}
        value={text}
        rows={Math.min(Math.max(text.split("\n").length, 2), 12)}
        spellCheck={false}
        placeholder={box.placeholder}
        aria-describedby={describedBy}
        aria-invalid={invalid || undefined}
        onChange={(event) => onChange({ kind: "json", text: event.target.value })}
        className={`${BOX} ${tone(unset, invalid)} resize-y placeholder:text-ink-muted`}
      />
    );
  }
  switch (control.kind) {
    case "text":
    case "number": {
      const text = draft?.kind === "text" ? draft.text : "";
      const path = control.kind === "text" ? control.path : null;
      const takes = chooses(control, places);
      const browse = places.browse;
      const picked = (paths: string[]) => {
        setPicking(false);
        if (box.several === undefined) {
          onChange({ kind: "text", text: paths[0]! });
        } else {
          box.several(paths);
        }
        document.getElementById(id)?.focus();
      };
      const closed = () => {
        setPicking(false);
        opener.current?.focus();
      };
      return (
        <>
          <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
            <input
              id={id}
              type="text"
              {...named}
              inputMode={control.kind === "number" ? "decimal" : undefined}
              value={text}
              placeholder={box.placeholder}
              aria-describedby={describedBy}
              aria-invalid={invalid || undefined}
              onChange={(event) => onChange({ kind: "text", text: event.target.value })}
              className={`${BOX} ${tone(unset, invalid)} ${control.kind === "number" ? "max-w-55 max-sm:max-w-none" : "flex-1 basis-60"} placeholder:text-ink-muted`}
            />
            {control.kind === "text" && control.format !== null && (
              <span className="font-mono text-label text-ink-muted">{control.format}</span>
            )}
            {takes !== null && (
              <button
                ref={opener}
                type="button"
                aria-label={`Browse ${label}`}
                aria-haspopup="dialog"
                aria-expanded={picking}
                aria-controls={picking ? `${id}-pick` : undefined}
                onClick={() => setPicking(true)}
                className={`${BUTTON} py-2`}
              >
                Browse
              </button>
            )}
          </div>
          {path !== null && !unset && text !== "" && !text.startsWith("/") && (
            <span className="text-help text-ink-muted">
              ~ is not expanded; a relative path lies inside the job's folder
            </span>
          )}
          {path !== null && browse.container && unseen(browse.roots, text) && (
            <span className="text-help text-ink-muted">
              A container location sees only the job's folder and the project's folders.
            </span>
          )}
          {takes !== null && picking && (
            <PathDialog
              id={`${id}-pick`}
              takes={takes}
              several={box.several !== undefined}
              text={text}
              project={browse.project}
              first={browse.roots[0]}
              asking={browse.asking}
              liveness={browse.liveness}
              onPick={picked}
              onClose={closed}
            />
          )}
        </>
      );
    }
    case "check": {
      const checked = draft?.kind === "check" && draft.value;
      return (
        <input
          id={id}
          type="checkbox"
          {...named}
          checked={checked}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          onChange={() => onChange({ kind: "check", value: !checked })}
          className={`size-4 accent-accent ${unset ? "opacity-60" : ""}`}
        />
      );
    }
    case "select": {
      const index = draft?.kind === "select" ? control.values.findIndex((value) => same(value, draft.value)) : -1;
      return (
        <select
          id={id}
          {...named}
          value={index < 0 ? "" : String(index)}
          aria-describedby={describedBy}
          aria-invalid={invalid || undefined}
          onChange={(event) => onChange({ kind: "select", value: control.values[Number(event.target.value)]! })}
          className={`${BOX} ${tone(unset, invalid)} max-w-90 font-sans text-base max-sm:max-w-none`}
        >
          {index < 0 && <option value="" />}
          {control.values.map((value, each) => (
            <option key={each} value={String(each)}>
              {shown(value)}
            </option>
          ))}
        </select>
      );
    }
    case "list":
    case "map":
      return <Rows {...box} />;
    case "tuple":
      return <Slots {...box} />;
    case "choice":
      return <Choice {...box} />;
    case "object":
      return <Frame {...box} />;
    default:
      return null;
  }
}

// A choice: a select of its kinds, and under it the chosen kind's box. Each
// kind keeps what was typed in it; only the chosen one is sent.
function Choice(box: Box) {
  const { control, draft, unset, at, label, places, labelled, onChange } = box;
  if (control.kind !== "choice") {
    return null;
  }
  const told = places.told(at);
  const invalid = told.problems.length > 0 && !told.stale;
  const chosen = draft?.kind === "choice" ? draft : null;
  const drafts = chosen?.drafts ?? [];
  const kind = control.kinds.find((each) => each.label === chosen?.chosen);
  const inner = chosen === null ? undefined : under(drafts, chosen.chosen);
  const describedBy = [...box.described, ...saidIds(places, at)].join(" ") || undefined;
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <select
        id={places.id(at)}
        {...(labelled ? {} : { "aria-label": label })}
        value={kind?.label ?? ""}
        aria-describedby={describedBy}
        aria-invalid={invalid || undefined}
        onChange={(event) => {
          const next = control.kinds.find((each) => each.label === event.target.value)!;
          onChange({
            kind: "choice",
            chosen: next.label,
            drafts: put(drafts, next.label, under(drafts, next.label) ?? freshKind(next)),
          });
        }}
        className={`${BOX} ${tone(unset, invalid)} max-w-90 font-sans text-base max-sm:max-w-none`}
      >
        {kind === undefined && <option value="" />}
        {control.kinds.map((each) => (
          <option key={each.label} value={each.label}>
            {each.label}
          </option>
        ))}
      </select>
      {kind !== undefined && inner !== undefined && kind.control.kind !== "nothing" && (
        <div className="flex min-w-0 flex-col gap-1">
          <Editor
            control={kind.control}
            draft={inner}
            unset={unset}
            at={`${at}-k`}
            label={label}
            places={places}
            described={box.described}
            labelled={false}
            find={box.find}
            onChange={(next) => onChange({ kind: "choice", chosen: kind.label, drafts: put(drafts, kind.label, next) })}
          />
          <Messages places={places} at={`${at}-k`} />
        </div>
      )}
    </div>
  );
}

// A framed box: a model's settings inside it, without sections, each that
// counts with what the box holds; it sends only what is set in it. Drawn from
// an unset setting's default, its settings read as that default.
function Frame(box: Box) {
  const { control, draft, unset, at, label, places, onChange } = box;
  if (control.kind !== "object") {
    return null;
  }
  const entries = draft?.kind === "object" ? draft.entries : [];
  const asked = box.find ?? "";
  const shown = control.fields.filter(
    (field) =>
      field.drawn &&
      counts(field, control.fields, (name) => under(entries, name)) &&
      (asked === "" || found(field, asked) !== "none"),
  );
  return (
    <div
      id={places.id(at)}
      tabIndex={-1}
      role="group"
      aria-label={label}
      aria-describedby={[...box.described, ...saidIds(places, at)].join(" ") || undefined}
      className={`flex min-w-0 flex-col gap-4 rounded-box border border-line px-4 py-3.5 ${unset ? "bg-sunk" : "bg-surface"}`}
    >
      {shown.map((field) => {
        const index = control.fields.indexOf(field);
        return (
          <SettingView
            key={field.name}
            field={field}
            draft={under(entries, field.name)}
            origin={under(entries, field.name) === undefined ? null : "typed"}
            defaulted={unset}
            at={`${at}-f${index}`}
            places={places}
            project=""
            find={asked === "" || found(field, asked) === "all" ? "" : asked}
            onChange={(next) => onChange({ kind: "object", entries: setIn(entries, field, next) })}
          />
        );
      })}
    </div>
  );
}

// The controls whose one box a label names; any other is a group of boxes,
// each named by its place.
const SINGLE: ReadonlySet<string> = new Set(["text", "number", "check", "select", "choice", "json"]);

// The value a draft sends in its control; undefined where it cannot be sent.
function valued(control: Control, draft: Draft): JsonValue | undefined {
  const text = written(control, draft, { at: "", label: "" }, []);
  return text === null ? undefined : (JSON.parse(text) as JsonValue);
}

// The grey words at a setting's head: where its value came from with
// `reset`, the value an unset setting around it gives it by its default, or
// what it takes unset, with `set empty` where `onEmpty` sets the empty text.
// A nested model gone into says nothing while it is unset, as its settings
// show their defaults.
function Words({
  field,
  origin,
  drawn,
  project,
  onReset,
  onEmpty,
}: {
  field: Field;
  origin: Entry["origin"] | null;
  drawn: Draft | undefined;
  project: string;
  onReset: () => void;
  onEmpty: (() => void) | null;
}) {
  const resetting = (
    <button
      type="button"
      aria-label={`reset ${field.title}`}
      onClick={onReset}
      className="cursor-pointer border-0 bg-transparent p-0 text-label text-accent underline"
    >
      reset
    </button>
  );
  const nothing = field.control?.kind === "choice" && field.control.kinds.some((kind) => kind.control.kind === "nothing");
  const defaulted = (value: JsonValue) => `default ${nothing && value === null ? "nothing" : shown(value)}`;
  const value = drawn === undefined || field.control === null ? undefined : valued(field.control, drawn);
  let words;
  if (origin === "typed" || origin === "job") {
    words = <>set · {resetting}</>;
  } else if (origin === "project") {
    words = <>usual value of {project} · {resetting}</>;
  } else if (value !== undefined) {
    words = defaulted(value);
  } else if (field.fallback.kind === "required") {
    words = "required";
  } else if (field.control?.kind === "object" && field.control.into) {
    words = null;
  } else if (field.fallback.kind === "default" && onEmpty !== null) {
    words = (
      <>
        {defaulted(field.fallback.value)} ·{" "}
        <button
          type="button"
          aria-label={`set empty ${field.title}`}
          onClick={onEmpty}
          className="cursor-pointer border-0 bg-transparent p-0 text-label text-accent underline"
        >
          set empty
        </button>
      </>
    );
  } else if (field.fallback.kind === "default") {
    words = defaulted(field.fallback.value);
  } else {
    words = "set when it runs";
  }
  return <span className="text-right text-label text-ink-muted [overflow-wrap:anywhere]">{words}</span>;
}

// What the form says in place of a secret's box: where the job reads it, or
// that it cannot be given through the server.
export function secretSaid(variable: string | null, variables: boolean): string {
  return variable !== null && variables
    ? `Secret: read from ${variable} where the job runs.`
    : "Secret: cannot be given through the server.";
}

// A setting: its title, at its right grey words, its box, or for a nested
// model taken as one value while it is unset Replace, which gives its framed
// box empty; then its description, and what the last check said of it. A
// secret has no box, no words and no `*`, but the sentence that says where
// the job reads it; a setting that cannot be set its title and its reason in
// grey. Inside a box drawn from an unset setting's default, a setting reads as
// that default: grey, with no `reset`.
export function SettingView({
  field,
  draft: held,
  origin,
  defaulted = false,
  at,
  places,
  project,
  find,
  onChange,
}: {
  field: Field;
  // What is set at the setting; undefined while it is unset.
  draft: Draft | undefined;
  origin: Entry["origin"] | null;
  // The setting around it is unset: what it holds is that setting's default.
  defaulted?: boolean;
  at: string;
  places: Places;
  project: string;
  find: string;
  onChange: (draft: Draft | null) => void;
}) {
  const control = field.control;
  const id = places.id(at);
  const helpId = `${id}-help`;
  // A choice whose chosen kind's box was emptied unsets its setting; until the
  // setting is set again, it shows that kind with its box empty, so that the
  // kind chosen stays and the person types on where they were.
  const [emptied, setEmptied] = useState<Draft | null>(null);
  if (held !== undefined && emptied !== null) {
    setEmptied(null);
  }
  const edit = (next: Draft) => {
    setEmptied(next.kind === "choice" && blank(field, next) ? next : null);
    onChange(next);
  };
  if (control === null) {
    const named = field.named!;
    return (
      <div id={id} tabIndex={-1} className="flex min-w-0 flex-col gap-1.5">
        <span className={`font-medium ${named.kind === "secret" ? "text-ink-strong" : "text-ink-muted"}`}>
          {field.title}
        </span>
        <span className="text-small text-ink-muted">
          {named.kind === "secret" ? secretSaid(named.variable, places.variables) : named.why}
        </span>
        {field.description !== null && (
          <span id={helpId} className="text-help text-ink-muted">
            {field.description}
          </span>
        )}
        <Messages places={places} at={at} />
      </div>
    );
  }
  // An unset setting's box shows its default.
  const draft = held ?? emptied ?? start(control, field.fallback);
  const replacing = field.whole && held === undefined;
  const fallback = field.fallback.kind === "default" ? field.fallback.value : undefined;
  const single = (SINGLE.has(control.kind) || draft?.kind === "json") && !replacing;
  const star = field.required && (
    <span aria-hidden="true" className="text-failed">
      {" "}
      *
    </span>
  );
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
        {single ? (
          <label htmlFor={id} className="font-medium text-ink-strong">
            {field.title}
            {star}
          </label>
        ) : (
          <span className="font-medium text-ink-strong">
            {field.title}
            {star}
          </span>
        )}
        <Words
          field={field}
          origin={defaulted ? null : origin}
          drawn={defaulted ? held : undefined}
          project={project}
          onReset={() => onChange(null)}
          onEmpty={places.empties && !defaulted && emptiable(field) ? () => edit(emptyText(control)) : null}
        />
      </div>
      {replacing && (
        <div>
          <button
            type="button"
            id={id}
            aria-describedby={[...(field.description === null ? [] : [helpId]), ...saidIds(places, at)].join(" ") || undefined}
            onClick={() => onChange(replaced(control))}
            className={BUTTON}
          >
            Replace
          </button>
        </div>
      )}
      {!replacing && (
        <Editor
          control={control}
          draft={draft}
          unset={held === undefined || defaulted}
          at={at}
          label={field.title}
          places={places}
          described={field.description === null ? [] : [helpId]}
          labelled={single}
          placeholder={
            fallback === undefined || fallback === "" ? undefined : control.kind === "json" ? JSON.stringify(fallback) : shown(fallback)
          }
          find={find}
          onChange={edit}
        />
      )}
      {field.description !== null && (
        <span id={helpId} className="text-help text-ink-muted">
          {field.description}
        </span>
      )}
      <Messages places={places} at={at} />
    </div>
  );
}

// A tuple: one box for each slot, side by side where they fit.
function Slots(box: Box) {
  const { control, draft, unset, at, label, places, onChange } = box;
  if (control.kind !== "tuple") {
    return null;
  }
  const slots = draft?.kind === "rows" ? draft.rows : control.slots.map(fresh);
  return (
    <div
      id={places.id(at)}
      tabIndex={-1}
      role="group"
      aria-label={label}
      aria-describedby={[...box.described, ...saidIds(places, at)].join(" ") || undefined}
      className="flex min-w-0 flex-wrap gap-2"
    >
      {control.slots.map((slot, index) => {
        const inner = `${at}-s${index}`;
        return (
          <div key={index} className="flex min-w-0 flex-1 basis-30 flex-col gap-1">
            <Editor
              control={slot}
              draft={slots[index]!}
              unset={unset}
              at={inner}
              label={`${label}, slot ${index + 1}`}
              places={places}
              described={[]}
              labelled={false}
              onChange={(next) => onChange({ kind: "rows", rows: slots.map((each, where) => (where === index ? next : each)) })}
            />
            <Messages places={places} at={inner} />
          </div>
        );
      })}
    </div>
  );
}

// A list's or a mapping's rows, each with Remove, `No lines.` while there are
// none, and a button that adds an empty row under them. A mapping's row is a
// key and a value. A list of paths with no row has Browse beside that button,
// whose dialog adds a row for each path chosen, and a row's Browse chooses
// several, from that row on. A row's box is drawn anew at each Remove, so
// that nothing a box holds of its own passes to the line that takes its place.
function Rows(box: Box) {
  const { control, draft, unset, at, label, places, onChange } = box;
  const [removed, setRemoved] = useState(0);
  const [picking, setPicking] = useState(false);
  // The box the focus goes to once the rows a dialog added are drawn.
  const [landing, setLanding] = useState<string | null>(null);
  const opener = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (landing !== null) {
      document.getElementById(landing)?.focus();
      setLanding(null);
    }
  }, [landing]);
  const mapping = control.kind === "map";
  const inner = control.kind === "map" ? control.values : control.kind === "list" ? control.items : control;
  const paths = control.kind === "list" && inner.kind === "text" && inner.path !== null ? inner.path : null;
  const pairs = draft?.kind === "pairs" ? draft.pairs : [];
  const rows = draft?.kind === "rows" ? draft.rows : pairs.map((pair) => pair.value);
  const sent = (next: Draft[], keys: string[]): Draft =>
    mapping ? { kind: "pairs", pairs: next.map((value, index) => ({ key: keys[index]!, value })) } : { kind: "rows", rows: next };
  const keys = pairs.map((pair) => pair.key);
  return (
    <div
      id={places.id(at)}
      tabIndex={-1}
      role="group"
      aria-label={label}
      aria-describedby={[...box.described, ...saidIds(places, at)].join(" ") || undefined}
      className="flex min-w-0 flex-col gap-2.5 rounded-box border border-dashed border-line-strong px-3.5 py-3"
    >
      {rows.map((row, index) => {
        const step = `${at}-${mapping ? "p" : "r"}${index}`;
        const line = `${label}, line ${index + 1}`;
        return (
          <div key={index} className="flex min-w-0 flex-col gap-1">
            <div className="flex min-w-0 flex-wrap items-start gap-2">
              {mapping && (
                <input
                  id={`${places.id(step)}-key`}
                  type="text"
                  aria-label={`${line}, key`}
                  value={keys[index]}
                  onChange={(event) => onChange(sent(rows, keys.map((key, where) => (where === index ? event.target.value : key))))}
                  className={`${BOX} ${tone(unset, false)} max-w-55 flex-1 basis-30`}
                />
              )}
              <div className="flex min-w-0 flex-1 basis-40 flex-col gap-1">
                <Editor
                  key={removed}
                  control={inner}
                  draft={row}
                  unset={unset}
                  at={step}
                  label={line}
                  places={places}
                  described={[]}
                  labelled={false}
                  several={paths === null ? undefined : (chosen) => onChange(sent(spread(rows, index, chosen), keys))}
                  onChange={(next) => onChange(sent(rows.map((each, where) => (where === index ? next : each)), keys))}
                />
              </div>
              <button
                type="button"
                aria-label={`Remove ${line}`}
                onClick={() => {
                  setRemoved(removed + 1);
                  onChange(sent(rows.filter((_, where) => where !== index), keys.filter((_, where) => where !== index)));
                }}
                className={`${BUTTON} py-2`}
              >
                Remove
              </button>
            </div>
            <Messages places={places} at={step} />
          </div>
        );
      })}
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        {rows.length === 0 && <span className="text-help text-ink-muted">No lines.</span>}
        <div className="flex flex-wrap gap-2">
          {paths !== null && rows.length === 0 && (
            <button
              ref={opener}
              type="button"
              aria-label={`Browse ${label}`}
              aria-haspopup="dialog"
              aria-expanded={picking}
              aria-controls={picking ? `${places.id(at)}-pick` : undefined}
              onClick={() => setPicking(true)}
              className={BUTTON}
            >
              Browse
            </button>
          )}
          <button
            type="button"
            onClick={() => onChange(sent([...rows, fresh(inner)], [...keys, ""]))}
            className={`${BUTTON} inline-flex items-center gap-1.5`}
          >
            <PlusIcon className="size-3.5" />
            Add a line
          </button>
        </div>
      </div>
      {paths !== null && picking && (
        <PathDialog
          id={`${places.id(at)}-pick`}
          takes={paths}
          several
          text=""
          project={places.browse.project}
          first={places.browse.roots[0]}
          asking={places.browse.asking}
          liveness={places.browse.liveness}
          onPick={(chosen) => {
            setPicking(false);
            onChange(sent(spread(rows, null, chosen), keys));
            setLanding(places.id(`${at}-r0`));
          }}
          onClose={() => {
            setPicking(false);
            opener.current?.focus();
          }}
        />
      )}
    </div>
  );
}
