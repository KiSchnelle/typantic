// Tools' AI programs: a title and its sentence, what an AI program does and
// may not as the server tells the page, then a row per AI program, in
// the order of their names, each with the day it was added, when it last
// launched a job of those the page holds, its address with Copy (two where the
// browser's port is not the server's), its two limits in boxes, Save and
// Remove. The list is read each time Tools opens, and again while it is open
// each time the server answers after it did not, the list shown kept until the
// new one is in; a read that gets no answer shows the band and is asked again
// as the loop asks. A box the page cannot send says why under it and turns
// Save off; a save's answer stands for what was sent, and is grey once a box
// was edited after it. Remove opens a line under the row; a removal takes the
// row out and says ai remove's sentence in a band above the card. What is
// typed is not kept once Tools is left, and
// neither is what a copy was answered: one copy's outcome stands at a time in
// the whole list, and the key shows whole only in the box of a copy the
// browser refused. A list read anew takes a copy's outcome and its box away:
// they belong to the keys before it.

import { useEffect, useId, useRef, useState, type RefObject } from "react";
import { addresses, copy, type Address } from "./addresses.ts";
import { act, get, put } from "./api.ts";
import type { Asking, Liveness } from "./live.ts";
import {
  boxed,
  differs,
  headLine,
  LABELS,
  lastLaunch,
  LIMITS,
  replaced,
  sending,
  without,
  type Boxes,
  type Limit,
} from "./programs.ts";
import { Band, Card, IDLE, Note, OFF, Reading, Said, useLeft, type Asked } from "./ui.tsx";
import type { AiProgram, AiProgramList, AiProgramRemoved, PageData, Summary } from "./types.ts";

const SAID =
  "The AI programs that may use this server, each held to its two limits. A limit changed here holds from the AI program's next launch. Copy here the address of an AI program that takes one; each address is valid until this server stops.";

const REFUSED = "The browser did not copy it: copy it from the box. It shows the key: share no picture of it.";

const BUTTON = `cursor-pointer rounded-control border px-4 py-2 leading-5 font-medium ${OFF}`;

// What the list's read got: on its way, the programs, or the server's refusal.
type Read = { kind: "reading" } | { kind: "read"; programs: AiProgram[] } | { kind: "refused"; error: string };

// What a row's last save was answered, and when it was sent.
type Saving = { sent: number } & (
  | { kind: "sending" }
  | { kind: "saved" }
  | { kind: "refused"; error: string }
  | { kind: "lost" }
);

// What the last Copy was answered: which address of which row, and whether
// the browser took it.
type Copied = { at: string; took: boolean };

// The tick `Saved.` and `Copied.` draw.
function Tick() {
  return (
    <svg width="14" height="14" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M2.4 6.4l2.4 2.4 4.8-5.2" />
    </svg>
  );
}

// The focus goes to what a press was answered where the press left it on the
// page's body or on its button, which a browser takes it from while it is off.
function unmoved(button: HTMLElement | null): boolean {
  const focused = document.activeElement;
  return focused === null || focused === document.body || focused === button;
}

export function AiPrograms({
  page,
  jobs,
  liveness,
  returns,
  out,
  asking,
}: {
  page: PageData;
  jobs: Summary[] | null;
  liveness: Liveness | null;
  // How many times the server answered again after it did not: each time,
  // the list is read again.
  returns: number;
  out: () => void;
  asking: Asking;
}) {
  const [read, setRead] = useState<Read>({ kind: "reading" });
  // What the last removal taken said, a new object at each, so that the band
  // takes the focus at each.
  const [removed, setRemoved] = useState<{ said: string } | null>(null);
  const [copied, setCopied] = useState<Copied | null>(null);
  const band = useRef<HTMLDivElement>(null);
  const given = useRef(asking);
  given.current = asking;
  // Each Copy pressed is counted, so that only the last one's outcome shows.
  const presses = useRef(0);
  // Each read and mutation advances a turn so a late pre-mutation GET /api/ai
  // response never overwrites saved limits or resurrects a removed program.
  const turn = useRef(0);
  const gone = useLeft();

  useEffect(() => {
    let left = false;
    let reading = false;
    const ask = async () => {
      if (reading) {
        return;
      }
      reading = true;
      turn.current += 1;
      const mine = turn.current;
      const answer = await get<AiProgramList>("/api/ai");
      reading = false;
      if (left) {
        return;
      }
      if (answer.kind === "out") {
        given.current.out();
        return;
      }
      if (mine !== turn.current) {
        if (answer.kind !== "silent") {
          given.current.settled("ai programs");
        }
        return;
      }
      if (answer.kind === "silent") {
        given.current.missed("ai programs", () => void ask());
      } else {
        presses.current += 1;
        setCopied(null);
        setRead(
          answer.kind === "ok"
            ? { kind: "read", programs: answer.value.programs }
            : { kind: "refused", error: answer.error },
        );
        given.current.settled("ai programs");
      }
    };
    setRead((was) => (was.kind === "read" ? was : { kind: "reading" }));
    void ask();
    return () => {
      left = true;
      given.current.settled("ai programs");
    };
  }, [returns]);
  useEffect(() => {
    if (removed !== null && unmoved(null)) {
      band.current?.focus();
    }
  }, [removed]);

  const offline = liveness === "silent" || liveness === "out";
  const copying = async (at: string, text: string) => {
    presses.current += 1;
    const press = presses.current;
    setCopied(null);
    const took = await copy(text);
    if (!gone.current && press === presses.current) {
      setCopied({ at, took });
    }
  };
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <h2 className="m-0 font-display text-brand font-semibold text-ink-strong">AI programs</h2>
        <p className="m-0 text-ink-muted">{SAID}</p>
        {page.ai_able.map((said) => (
          <p key={said} className="m-0 text-ink-muted">
            {said}
          </p>
        ))}
      </div>
      {removed !== null && (
        <Band tone="plain" held={band}>
          {removed.said}
        </Band>
      )}
      {read.kind === "reading" && <Reading what="AI programs" liveness={liveness} />}
      {read.kind === "refused" && <p className="m-0 font-medium text-failed">{read.error}</p>}
      {read.kind === "read" && read.programs.length === 0 && (
        <Note>
          No AI program yet: add one in a terminal with <code className="font-mono">{page.name} ai add NAME</code>,
          which prints the line to give it; then open Tools again for its address.
        </Note>
      )}
      {read.kind === "read" && read.programs.length > 0 && (
        <Card label="AI programs">
          <div className="flex flex-col divide-y divide-line-soft">
            {read.programs.map((program) => (
              <ProgramRow
                key={program.name}
                page={page}
                program={program}
                copied={copied}
                onCopy={(at, text) => void copying(at, text)}
                last={lastLaunch(jobs, program.name)}
                offline={offline}
                out={out}
                onSaved={(entry) => {
                  turn.current += 1;
                  setRead((was) => (was.kind === "read" ? { kind: "read", programs: replaced(was.programs, entry) } : was));
                }}
                onRemoved={(answer) => {
                  turn.current += 1;
                  setRead((was) =>
                    was.kind === "read" ? { kind: "read", programs: without(was.programs, answer.removed) } : was,
                  );
                  setRemoved({ said: answer.said });
                }}
                onRemoveAnswered={() => setRemoved(null)}
              />
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}

// An AI program's row: its name and grey line, its two boxes, Save, what the
// save was answered, Remove, and the line Remove opens.
function ProgramRow({
  page,
  program,
  copied,
  onCopy,
  last,
  offline,
  out,
  onSaved,
  onRemoved,
  onRemoveAnswered,
}: {
  page: PageData;
  program: AiProgram;
  copied: Copied | null;
  onCopy: (at: string, text: string) => void;
  last: string | null | undefined;
  offline: boolean;
  out: () => void;
  onSaved: (entry: AiProgram) => void;
  onRemoved: (answer: AiProgramRemoved) => void;
  onRemoveAnswered: () => void;
}) {
  const name = program.name;
  // What a box holds once edited; a box not edited shows the saved limit.
  const [typed, setTyped] = useState<Partial<Boxes>>({});
  const [saving, setSaving] = useState<Saving | null>(null);
  const [line, setLine] = useState(false);
  const [removing, setRemoving] = useState<Asked>(IDLE);
  // The row's edits and saves are counted on one clock: an answer stands for
  // what was sent, so a box edited after a save was sent marks its answer.
  const clock = useRef(0);
  const edited = useRef<Record<Limit, number>>({ per_minute: 0, at_once: 0 });
  const left = useLeft();
  const id = useId();
  const saveButton = useRef<HTMLButtonElement>(null);
  const savedSaid = useRef<HTMLSpanElement>(null);
  const answeredSaid = useRef<HTMLParagraphElement>(null);
  const remover = useRef<HTMLButtonElement>(null);
  const removeIt = useRef<HTMLButtonElement>(null);
  const removeSaid = useRef<HTMLParagraphElement>(null);

  // What a save or a remove was answered takes the focus, as the editor's
  // save does.
  useEffect(() => {
    if (saving === null || saving.kind === "sending" || !unmoved(saveButton.current)) {
      return;
    }
    (saving.kind === "saved" ? savedSaid : answeredSaid).current?.focus();
  }, [saving]);
  useEffect(() => {
    if ((removing.kind === "refused" || removing.kind === "lost") && unmoved(removeIt.current)) {
      removeSaid.current?.focus();
    }
  }, [removing]);

  const boxes: Boxes = { ...boxed(program), ...typed };
  const sent = sending(boxes);
  const busy = saving?.kind === "sending" || removing.kind === "sending";
  const stale = saving !== null && Math.max(edited.current.per_minute, edited.current.at_once) > saving.sent;

  const type = (limit: Limit, text: string) => {
    clock.current += 1;
    edited.current = { ...edited.current, [limit]: clock.current };
    setTyped((was) => ({ ...was, [limit]: text }));
  };
  const save = async () => {
    if (sent.kind !== "body") {
      return;
    }
    clock.current += 1;
    const at = clock.current;
    setSaving({ kind: "sending", sent: at });
    const answer = await put<AiProgram>(`/api/ai/${encodeURIComponent(name)}`, sent.text);
    if (left.current) {
      return;
    }
    if (answer.kind === "out") {
      out();
      setSaving(null);
    } else if (answer.kind === "ok") {
      // A box edited after the save was sent keeps what it holds; the others
      // show the limits written.
      setTyped((was) => {
        const kept: Partial<Boxes> = {};
        for (const limit of LIMITS) {
          if (edited.current[limit] > at && was[limit] !== undefined) {
            kept[limit] = was[limit];
          }
        }
        return kept;
      });
      onSaved(answer.value);
      setSaving({ kind: "saved", sent: at });
    } else if (answer.kind === "refused") {
      setSaving({ kind: "refused", error: answer.error, sent: at });
    } else {
      setSaving({ kind: "lost", sent: at });
    }
  };
  const remove = async () => {
    setRemoving({ kind: "sending" });
    const answer = await act<AiProgramRemoved>("DELETE", `/api/ai/${encodeURIComponent(name)}`);
    if (left.current) {
      return;
    }
    if (answer.kind === "out") {
      out();
      setRemoving(IDLE);
    } else if (answer.kind === "ok") {
      onRemoved(answer.value);
    } else {
      onRemoveAnswered();
      setRemoving(answer.kind === "refused" ? { kind: "refused", error: answer.error } : { kind: "lost" });
    }
  };

  const off = offline || busy || sent.kind !== "body" || !differs(program, boxes);
  // While the server does not answer, Remove is marked off and takes no press
  // but stays in the Tab order, so that Keep can give the focus back to it.
  return (
    <section aria-label={`AI program ${name}`} className="flex flex-col gap-3 px-5 py-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="m-0 min-w-0 font-semibold text-ink-strong [overflow-wrap:anywhere]">{name}</h3>
        <span className="text-small text-ink-muted">{headLine(program, last)}</span>
      </div>
      {addresses(window.location.port, page, name, program.key).map((address, index) => {
        const at = `${name}\n${index}`;
        return (
          <AddressLine
            key={at}
            address={address}
            offline={offline}
            copied={copied?.at === at ? copied.took : null}
            onCopy={() => onCopy(at, address.text)}
          />
        );
      })}
      <form
        onSubmit={(event) => {
          event.preventDefault();
          if (!off) {
            void save();
          }
        }}
        className="flex flex-wrap items-start gap-x-3 gap-y-3"
      >
        {LIMITS.map((limit) => {
          const why = sent.kind === "wrong" ? sent.said[limit] : undefined;
          return (
            <div key={limit} className="flex w-32 flex-col gap-1.5 max-sm:w-full">
              <label htmlFor={`${id}-${limit}`} className="text-small font-medium text-ink-soft">
                {LABELS[limit]}
              </label>
              <input
                id={`${id}-${limit}`}
                type="text"
                inputMode="numeric"
                value={boxes[limit]}
                spellCheck={false}
                aria-invalid={why === undefined ? undefined : true}
                aria-describedby={why === undefined ? undefined : `${id}-${limit}-said`}
                onChange={(event) => type(limit, event.target.value)}
                className={`w-full min-w-0 rounded-control border px-3 py-2 text-base leading-5 text-ink-strong outline-offset-1 ${
                  why === undefined ? "border-line-strong bg-field" : "border-failed bg-failed-field"
                }`}
              />
              {why !== undefined && (
                <p id={`${id}-${limit}-said`} className="m-0 text-small font-medium text-failed">
                  {why}
                </p>
              )}
            </div>
          );
        })}
        <div className="flex flex-1 flex-wrap items-center gap-x-3 gap-y-2 sm:mt-6.5">
          <button
            ref={saveButton}
            type="submit"
            aria-label={`Save ${name}`}
            disabled={off}
            className={`${BUTTON} border-accent bg-accent font-semibold text-on-accent`}
          >
            {saving?.kind === "sending" ? "Saving…" : "Save"}
          </button>
          {saving?.kind === "saved" && (
            <span
              ref={savedSaid}
              role="status"
              tabIndex={-1}
              className={`inline-flex items-center gap-1.5 text-small font-medium ${stale ? "text-ink-muted" : "text-done"}`}
            >
              <Tick />
              Saved.
              {stale && <span className="font-normal"> · from before your change</span>}
            </span>
          )}
          <button
            ref={remover}
            type="button"
            aria-label={`Remove ${name}`}
            aria-expanded={line}
            disabled={removing.kind === "sending"}
            aria-disabled={offline || undefined}
            onClick={() => {
              if (!offline) {
                setLine(!line);
              }
            }}
            className={`${BUTTON} border-failed-border bg-button text-failed sm:ml-auto`}
          >
            Remove
          </button>
        </div>
      </form>
      {saving?.kind === "refused" && (
        <p ref={answeredSaid} role="alert" tabIndex={-1} className={`m-0 text-small font-medium ${stale ? "text-ink-muted" : "text-failed"}`}>
          {saving.error}
          {stale && <span className="font-normal"> · from before your change</span>}
        </p>
      )}
      {saving?.kind === "lost" && (
        <p ref={answeredSaid} role="status" tabIndex={-1} className="m-0 text-small font-medium text-waiting">
          The save got no answer.
        </p>
      )}
      {line && (
        <RemoveLine
          name={name}
          offline={offline}
          removing={removing}
          said={removeSaid}
          removeIt={removeIt}
          onRemove={() => void remove()}
          onKeep={() => {
            setLine(false);
            remover.current?.focus();
          }}
        />
      )}
    </section>
  );
}

// One address of a row: its label, the address with its key hidden, Copy and
// the status line that says a copy was taken; where the browser refused the
// copy, a sentence and a box that shows the address whole, selected and
// focused. While the server does not answer, Copy is marked off and takes no
// press but stays in the Tab order, as Remove does.
function AddressLine({
  address,
  offline,
  copied,
  onCopy,
}: {
  address: Address;
  offline: boolean;
  copied: boolean | null;
  onCopy: () => void;
}) {
  const id = useId();
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (copied === false) {
      box.current?.focus();
      box.current?.select();
    }
  }, [copied]);
  return (
    <div className="flex flex-col gap-1">
      <p className="m-0 text-small font-medium text-ink-soft">{address.label}</p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="min-w-0 font-mono text-small text-ink-strong max-sm:basis-full">
          <span className="whitespace-nowrap">{address.shown.origin}</span>
          <wbr />
          mcp/
          <wbr />
          <span className="[overflow-wrap:anywhere]">{address.shown.name}</span>{" "}
          <span className="whitespace-nowrap text-ink-muted select-none">key hidden</span>
        </span>
        <span className="flex items-center gap-3">
          <button
            type="button"
            aria-label={address.copy}
            aria-disabled={offline || undefined}
            onClick={() => {
              if (!offline) {
                onCopy();
              }
            }}
            className={`${BUTTON} border-line-strong bg-button text-ink`}
          >
            Copy
          </button>
          <span role="status" className="inline-flex items-center gap-1.5 text-small font-medium text-done">
            {copied === true && (
              <>
                <Tick />
                Copied.
              </>
            )}
          </span>
        </span>
      </div>
      {copied === false && (
        <>
          <p id={`${id}-said`} className="m-0 text-small font-medium text-waiting">
            {REFUSED}
          </p>
          <textarea
            ref={box}
            readOnly
            rows={2}
            value={address.text}
            aria-label={address.box}
            aria-describedby={`${id}-said`}
            spellCheck={false}
            className="min-h-[calc(2lh+1rem+2px)] w-full resize-none rounded-control border border-line-strong bg-field px-3 py-2 font-mono text-small text-ink-strong [field-sizing:content] [overflow-wrap:anywhere]"
          />
        </>
      )}
    </div>
  );
}

// The line Remove opens: what a removal does, what it was answered where it
// was not taken, Remove it and Keep.
function RemoveLine({
  name,
  offline,
  removing,
  said,
  removeIt,
  onRemove,
  onKeep,
}: {
  name: string;
  offline: boolean;
  removing: Asked;
  said: RefObject<HTMLParagraphElement | null>;
  removeIt: RefObject<HTMLButtonElement | null>;
  onRemove: () => void;
  onKeep: () => void;
}) {
  const sending = removing.kind === "sending";
  return (
    <div className="flex flex-col gap-3 rounded-box border border-failed-line bg-failed-wash px-4 py-3 text-failed-ink [overflow-wrap:anywhere]">
      <p className="m-0">
        Removes the AI program {name}: the server refuses its calls from then on. Its jobs go on, and keep its name.
      </p>
      <Said asked={removing} what="remove" held={said} />
      <div className="flex flex-wrap gap-2.5">
        <button
          ref={removeIt}
          type="button"
          disabled={offline || sending}
          onClick={onRemove}
          className={`${BUTTON} border-danger bg-danger font-semibold text-on-danger`}
        >
          {sending ? "Removing…" : "Remove it"}
        </button>
        <button type="button" disabled={sending} onClick={onKeep} className={`${BUTTON} border-line-strong bg-button text-ink`}>
          Keep
        </button>
      </div>
    </div>
  );
}
