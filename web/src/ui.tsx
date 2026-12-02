// The look's small parts: icons, a state's badge, a command's mark words, a
// card, a place's title with its sentence, a find box, the bar fixed to the
// bottom of a narrow window, how a button that is off looks, the bands above
// a place, the grey line of a read on its way, and what a stop, a delete or
// a remove was answered.

import { useEffect, useId, useRef, type ReactNode, type RefObject } from "react";
import type { Liveness } from "./live.ts";
import type { State } from "./types.ts";

type Icon = { className?: string };

const LINE = {
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 2,
  strokeLinecap: "round",
  strokeLinejoin: "round",
} as const;

export function JobsIcon({ className }: Icon) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" {...LINE} aria-hidden="true">
      <path d="M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01" />
    </svg>
  );
}

export function NewJobIcon({ className }: Icon) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" {...LINE} aria-hidden="true">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 8v8M8 12h8" />
    </svg>
  );
}

export function ProjectsIcon({ className }: Icon) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" {...LINE} aria-hidden="true">
      <path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2.5h7.5A2.5 2.5 0 0 1 21 10v7.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z" />
    </svg>
  );
}

export function ToolsIcon({ className }: Icon) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" {...LINE} aria-hidden="true">
      <path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z" />
      <path d="M4 7.5l8 4.5 8-4.5M12 12v9" />
    </svg>
  );
}

export function PencilIcon({ className }: Icon) {
  return (
    <svg className={className} width="14" height="14" viewBox="0 0 24 24" {...LINE} aria-hidden="true">
      <path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16z" />
      <path d="M13.5 6.5l4 4" />
    </svg>
  );
}

export function PlusIcon({ className }: Icon) {
  return (
    <svg className={className} width="16" height="16" viewBox="0 0 24 24" {...LINE} strokeWidth={2.2} aria-hidden="true">
      <path d="M12 5v14M5 12h14" />
    </svg>
  );
}

function FindIcon() {
  return (
    <svg width="15" height="15" viewBox="0 0 24 24" {...LINE} aria-hidden="true">
      <circle cx="11" cy="11" r="6.5" />
      <path d="M20 20l-4.2-4.2" />
    </svg>
  );
}

function WarningIcon({ className }: Icon) {
  return (
    <svg className={className} width="12" height="12" viewBox="0 0 12 12" {...LINE} strokeWidth={1.4} aria-hidden="true">
      <path d="M6 1.5l4.8 8.5H1.2z" />
      <path d="M6 5v1.8M6 8.4h.01" />
    </svg>
  );
}

const STATE_ICONS: Record<State, ReactNode> = {
  queued: (
    <svg width="12" height="12" viewBox="0 0 12 12" {...LINE} strokeWidth={1.5} aria-hidden="true">
      <circle cx="6" cy="6" r="4.6" />
      <path d="M6 3.6V6l1.7 1.1" />
    </svg>
  ),
  running: (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
      <path d="M3.5 2.2v7.6L9.8 6z" fill="currentColor" />
    </svg>
  ),
  done: (
    <svg width="12" height="12" viewBox="0 0 12 12" {...LINE} strokeWidth={1.8} aria-hidden="true">
      <path d="M2.4 6.4l2.4 2.4 4.8-5.2" />
    </svg>
  ),
  stopped: (
    <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden="true">
      <rect x="2.5" y="2.5" width="7" height="7" rx="1.5" fill="currentColor" />
    </svg>
  ),
  failed: (
    <svg width="12" height="12" viewBox="0 0 12 12" {...LINE} strokeWidth={1.8} aria-hidden="true">
      <path d="M3 3l6 6M9 3l-6 6" />
    </svg>
  ),
};

// The five state tones: queued slate, running sky, done emerald, stopped
// amber, failed rose.
const TONES: Record<State, string> = {
  queued: "bg-queued-soft text-queued",
  running: "bg-running-soft text-running",
  done: "bg-done-soft text-done",
  stopped: "bg-stopped-soft text-stopped",
  failed: "bg-failed-soft text-failed",
};

export function StateIcon({ state }: { state: State }) {
  return STATE_ICONS[state];
}

export function Badge({ state }: { state: State }) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full py-0.5 pr-2.5 pl-2 text-badge font-medium ${TONES[state]}`}
    >
      {STATE_ICONS[state]}
      {state}
    </span>
  );
}

// The words a command's marks show beside it: service, and destructive in rose,
// each whole on one line, a long name beside them wrapping instead; nothing
// where it has neither.
export function MarkWords({ marks }: { marks: string[] }) {
  if (!marks.includes("service") && !marks.includes("destructive")) {
    return null;
  }
  return (
    <span className="flex flex-wrap gap-1.5">
      {marks.includes("service") && (
        <span className="rounded-full border border-line-chip px-2 text-word whitespace-nowrap text-queued">
          service
        </span>
      )}
      {marks.includes("destructive") && (
        <span className="inline-flex items-center gap-1 rounded-full border border-failed-line bg-failed-wash px-2 text-word font-medium whitespace-nowrap text-failed">
          <WarningIcon />
          destructive
        </span>
      )}
    </span>
  );
}

export function Card({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section
      aria-label={label}
      className="overflow-hidden rounded-card border border-line bg-surface"
    >
      {children}
    </section>
  );
}

// A place's title, the grey sentence under it that says what the place lists,
// and what stands at its right.
export function Heading({
  children,
  said,
  aside,
}: {
  children: ReactNode;
  said: string;
  aside?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="flex min-w-0 flex-col gap-1">
        <h1 className="m-0 font-display text-title font-semibold tracking-title text-ink-strong">
          {children}
        </h1>
        <p className="m-0 text-ink-muted">{said}</p>
      </div>
      {aside}
    </header>
  );
}

// Under 640 px, a bar fixed to the bottom of the window over the page, which
// `barred` keeps clear of it; at most 60% of the window high, and scrolled
// inside beyond that.
export const BAR =
  "max-sm:fixed max-sm:inset-x-0 max-sm:bottom-0 max-sm:z-20 max-sm:max-h-[60vh] max-sm:overflow-y-auto max-sm:overscroll-contain max-sm:border-t max-sm:border-line max-sm:bg-sunk max-sm:px-4 max-sm:pt-3 max-sm:pb-[max(0.75rem,env(safe-area-inset-bottom))] max-sm:shadow-[0_-6px_16px_rgb(0_0_0/0.08)]";

// How a button that is off looks: switched off, or marked off with
// aria-disabled and kept in the Tab order, so that it keeps the focus and a
// screen reader hears that it waits while its own request is on its way, or
// so that another button can give it the focus.
export const OFF =
  "disabled:cursor-not-allowed disabled:opacity-50 aria-disabled:cursor-not-allowed aria-disabled:opacity-50";

// A sentence in a box above a place: amber where the page waits, rose where
// it is refused, grey where it tells what was done. `held` holds a band the
// focus is put on.
export function Band({
  tone,
  children,
  held,
}: {
  tone: "waiting" | "refused" | "plain";
  children: ReactNode;
  held?: RefObject<HTMLDivElement | null>;
}) {
  const toned = {
    waiting: "border-waiting-line bg-waiting-soft text-waiting",
    refused: "border-failed-line bg-failed-wash text-failed",
    plain: "border-line bg-sunk text-ink-soft",
  }[tone];
  return (
    <div
      ref={held}
      role="status"
      tabIndex={held === undefined ? undefined : -1}
      className={`flex flex-wrap items-center justify-between gap-3 rounded-box border px-4 py-3 [overflow-wrap:anywhere] ${toned}`}
    >
      {children}
    </div>
  );
}

// A search box with its label inside its border, a magnifier and a word. Esc
// empties it, as the browser's own clear button does where it has one; what
// `described` names, a sentence about what it finds, is its description.
export function FindBox({
  label,
  value,
  onChange,
  described,
  className = "",
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  described?: string | undefined;
  className?: string;
}) {
  const id = useId();
  return (
    <div
      className={`flex items-center gap-2 rounded-control border border-line-strong bg-field px-3 focus-within:outline-2 focus-within:outline-offset-1 focus-within:outline-accent ${className}`}
    >
      <label
        htmlFor={id}
        className="flex items-center gap-1.5 text-small whitespace-nowrap text-ink-muted"
      >
        <FindIcon />
        {label}
      </label>
      <input
        id={id}
        type="search"
        value={value}
        aria-describedby={described}
        onChange={(event) => onChange(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            onChange("");
          }
        }}
        className="min-w-0 flex-1 border-0 bg-transparent py-2 text-base text-ink focus:outline-hidden"
      />
    </div>
  );
}

export function Note({ id, children }: { id?: string; children: ReactNode }) {
  return (
    <p id={id} className="m-0 text-ink-muted">
      {children}
    </p>
  );
}

// The grey line that stands where a place's list will while its first read
// is on its way; none while the band or the tab's sentence says why nothing
// is listed.
export function Reading({ what, liveness }: { what: string; liveness: Liveness | null }) {
  if (liveness === "silent" || liveness === "out") {
    return null;
  }
  return <Note>{`Reading the ${what} from the server…`}</Note>;
}

// What a request that changes a job got: nothing yet, its answer on its way,
// done, a refusal, or no answer.
export type Asked =
  | { kind: "idle" }
  | { kind: "sending" }
  | { kind: "done" }
  | { kind: "refused"; error: string }
  | { kind: "lost" };

export const IDLE: Asked = { kind: "idle" };

// What a stop, a delete, a remove or a rename was answered, where it was not
// done: the server's sentence, or that it got no answer; a rename's may still
// arrive, and then shows where the name does. `held` holds a sentence the
// focus is put on.
export function Said({
  asked,
  what,
  held,
}: {
  asked: Asked;
  what: "stop" | "delete" | "remove" | "rename";
  held?: RefObject<HTMLParagraphElement | null>;
}) {
  const focused = held === undefined ? undefined : -1;
  if (asked.kind === "refused") {
    return (
      <p ref={held} role="alert" tabIndex={focused} className="m-0 text-small font-medium text-failed">
        {asked.error}
      </p>
    );
  }
  if (asked.kind === "lost") {
    return (
      <p ref={held} role="status" tabIndex={focused} className="m-0 text-small font-medium text-waiting">
        {what === "rename" ? "The rename got no answer; the name shows here if it still arrives." : `The ${what} got no answer.`}
      </p>
    );
  }
  return null;
}

// Whether the part that asks this has been left: an answer that comes after
// changes nothing.
export function useLeft(): { readonly current: boolean } {
  const left = useRef(false);
  useEffect(() => {
    left.current = false;
    return () => {
      left.current = true;
    };
  }, []);
  return left;
}

export { WarningIcon };
