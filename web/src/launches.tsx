// The tab's launches, and its runs again of a job, held above the forms.
// While a form is open the answer to what it sent goes to it, and the
// notices of a launch or a run again that started a job are kept, with the
// run they were answered for, for the job's Overview of that run until the
// tab leaves the job; an answer that comes after the form was left opens
// nothing: a job that started shows in Jobs, and one that did not start is a
// band above whichever place is open, until the person is back at the form,
// which then shows what the answer said, or another is answered. A run again
// that started lets go of its form's drafts, also where its form was left. An
// answer that comes once the tab is found not let in changes nothing.

import { useCallback, useMemo, useRef, useState } from "react";
import { post } from "./api.ts";
import { keepForm } from "./form/kept.ts";
import { BLANK, keepFoot, late, readFoot, told, type Told, type Unlaunched } from "./form/launch.ts";
import { EMPTY } from "./form/state.ts";
import { tabStorage } from "./route.ts";
import { Band } from "./ui.tsx";
import type { Launched, Notice } from "./types.ts";

// A launch, or a run again, as its form sent it.
export type Sent = {
  // The name the form's drafts are kept under.
  command: string;
  label: string;
  // The address of the form.
  address: string;
  project: string;
  // The route it is sent to, and whether it runs a job again.
  path: string;
  again: boolean;
  body: string;
};

// An answer, as a form hears it: `late` where the form was left before it
// came and is open again.
export type Heard = { told: Exclude<Told, { kind: "out" }>; sent: Sent; late: boolean };

export type Hear = (heard: Heard) => void;

export type Launcher = {
  send(sent: Sent): void;
  // The form of a command is open: the answers to its launches go to `hear`
  // until the returned function is called; one held since it was left is
  // handed over at once.
  open(command: string, hear: Hear): () => void;
};

type Held = { told: Unlaunched; sent: Sent };

// The notices of a launch or a run again that started a job, with the job and
// the run they were answered for.
export type Noticed = { id: string; run: number; notices: Notice[] };

export function useLaunches({
  out,
  shut,
  tools,
}: {
  // The tab was found not let in by the launch.
  out: () => void;
  // Whether the tab was found not let in.
  shut: () => boolean;
  // Read the tools again: a launch refused 409 may be for a tool changed
  // since its form was prepared.
  tools: () => void;
}) {
  const [sending, setSending] = useState<ReadonlySet<string>>(new Set());
  const [held, setHeld] = useState<Held | null>(null);
  const [noticed, setNoticed] = useState<Noticed | null>(null);
  const holding = useRef<Held | null>(null);
  const hearers = useRef(new Map<string, Hear>());
  const given = useRef({ out, shut, tools });
  given.current = { out, shut, tools };

  const launcher = useMemo<Launcher>(() => {
    const hold = (next: Held | null) => {
      holding.current = next;
      setHeld(next);
    };
    return {
      send(sent) {
        setSending((was) => new Set(was).add(sent.command));
        void post<Launched>(sent.path, sent.body).then((answer) => {
          setSending((was) => {
            const next = new Set(was);
            next.delete(sent.command);
            return next;
          });
          const said = told(answer);
          if (given.current.shut()) {
            return;
          }
          if (said.kind === "out") {
            given.current.out();
            return;
          }
          if (said.kind === "refused" && said.status === 409) {
            given.current.tools();
          }
          // An answer ends the key's wait, whether or not its form is open:
          // the form may be gone before it could keep its new key.
          if (said.kind !== "lost") {
            const storage = tabStorage();
            keepFoot(storage, sent.command, { ...readFoot(storage, sent.command), key: null, given: false });
          }
          if (said.kind === "started" && sent.again) {
            const storage = tabStorage();
            keepForm(storage, sent.command, EMPTY);
            keepFoot(storage, sent.command, BLANK);
          }
          const hear = hearers.current.get(sent.command);
          if (hear !== undefined) {
            hold(null);
            if (said.kind === "started") {
              const { job, notices } = said.launched;
              setNoticed({ id: job.id, run: job.run, notices });
            }
            hear({ told: said, sent, late: false });
            return;
          }
          hold(said.kind === "started" ? null : { told: said, sent });
        });
      },
      open(command, hear) {
        hearers.current.set(command, hear);
        const waiting = holding.current;
        if (waiting !== null && waiting.sent.command === command) {
          hold(null);
          hear({ ...waiting, late: true });
        }
        return () => {
          if (hearers.current.get(command) === hear) {
            hearers.current.delete(command);
          }
        };
      },
    };
  }, []);

  // The tab shows the job of `id`, or none: the notices of another go.
  const leave = useCallback((id: string | null) => {
    setNoticed((was) => (was !== null && was.id === id ? was : null));
  }, []);

  return { launcher, sending, held, noticed, leave };
}

// The band of a launch answered after its form was left, with the way back.
export function LateBand({ held }: { held: Held }) {
  return (
    <Band tone={held.told.kind === "lost" ? "waiting" : "refused"}>
      <span>{late(held.sent.label, held.told, held.sent.again)}</span>
      <button
        type="button"
        onClick={() => {
          window.location.hash = held.sent.address;
        }}
        className="cursor-pointer rounded-control border border-line-strong bg-button px-3 py-1 text-small font-medium text-ink"
      >
        Back to the form
      </button>
    </Band>
  );
}
