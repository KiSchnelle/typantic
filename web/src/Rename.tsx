// A job's rename, on its page and in its row of Jobs: Rename opens a text box
// holding the name, with Save and Cancel; Enter saves, Escape cancels, and an
// empty box takes the name away. The server may wait for the job's lock as
// long as a launch holds it, so the rename is waited for as long as a stop.
// The name shown is the job's summary, which the stream tells: a rename made
// here or elsewhere shows where the stream brings it.

import { useEffect, useRef, useState, type RefObject } from "react";
import { LONG, put } from "./api.ts";
import { NAMED } from "./form/launch.ts";
import { IDLE, OFF, PencilIcon, Said, useLeft, type Asked } from "./ui.tsx";
import type { Summary } from "./types.ts";

export type Renaming = {
  open: boolean;
  draft: string;
  asked: Asked;
  opener: RefObject<HTMLButtonElement | null>;
  begin: () => void;
  type: (text: string) => void;
  cancel: () => void;
  save: () => Promise<void>;
};

// A job's rename: whether its box is open, the text in it, and what the
// rename was answered. An answer holds while the job keeps the name it had
// when the rename was sent, so that the line of one that got no answer goes
// once the name arrives; a rename on its way holds until it is answered. Not
// let in, the box stays open with its text; a refusal keeps it open too, and a
// rename that got no answer closes it. The focus goes back to Rename when the
// box closes.
export function useRename(id: string, name: string | null, out: () => void): Renaming {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState("");
  const [asked, setAsked] = useState<{ name: string | null; asked: Asked }>({ name: null, asked: IDLE });
  const left = useLeft();
  const opener = useRef<HTMLButtonElement>(null);
  const back = useRef(false);
  useEffect(() => {
    if (!open && back.current) {
      back.current = false;
      opener.current?.focus();
    }
  }, [open]);
  const close = () => {
    back.current = true;
    setOpen(false);
  };
  const sending = asked.asked.kind === "sending";
  return {
    open,
    draft,
    asked: sending || asked.name === name ? asked.asked : IDLE,
    opener,
    begin: () => {
      setDraft(name ?? "");
      setAsked({ name, asked: IDLE });
      setOpen(true);
    },
    type: setDraft,
    cancel: () => {
      if (!sending) {
        setAsked({ name, asked: IDLE });
        close();
      }
    },
    save: async () => {
      const sent = name;
      setAsked({ name: sent, asked: { kind: "sending" } });
      const answer = await put<Summary>(
        `/api/jobs/${encodeURIComponent(id)}/name`,
        JSON.stringify({ name: draft }),
        LONG,
      );
      if (left.current) {
        return;
      }
      if (answer.kind === "out") {
        out();
        setAsked({ name: sent, asked: IDLE });
      } else if (answer.kind === "ok") {
        setAsked({ name: sent, asked: IDLE });
        close();
      } else if (answer.kind === "refused") {
        setAsked({ name: sent, asked: { kind: "refused", error: answer.error } });
      } else {
        setAsked({ name: sent, asked: { kind: "lost" } });
        close();
      }
    },
  };
}

// The control that opens the box: in a row of Jobs a small pencil named
// Rename, which leaves the row's text as it is; beside the title on the job's
// page, a button that reads Rename.
export function Renamer({ rename, small }: { rename: Renaming; small: boolean }) {
  if (rename.open) {
    return null;
  }
  if (small) {
    return (
      <button
        ref={rename.opener}
        type="button"
        aria-label="Rename"
        title="Rename"
        onClick={rename.begin}
        className="inline-flex cursor-pointer items-center self-center rounded-control border-0 bg-transparent p-1.5 text-ink-muted hover:text-accent-strong"
      >
        <PencilIcon />
      </button>
    );
  }
  return (
    <button
      ref={rename.opener}
      type="button"
      onClick={rename.begin}
      className="cursor-pointer rounded-control border border-line-strong bg-button px-3 py-1.25 text-small font-medium text-ink"
    >
      Rename
    </button>
  );
}

// The box, its text selected as it opens, with Save and Cancel, and under it
// what the rename was answered. Save is switched off while the server does
// not answer. While the rename is on its way the box is read-only, Save and
// Cancel are marked off and take no press, as Escape takes none, and each
// stays in the Tab order, so that the focus stays where it was.
export function RenameBox({ rename, offline }: { rename: Renaming; offline: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    input.current?.focus();
    input.current?.select();
  }, []);
  const sending = rename.asked.kind === "sending";
  const button = `cursor-pointer rounded-control border px-3 py-1.25 text-small font-medium ${OFF}`;
  return (
    <form
      className="flex w-full max-w-120 flex-wrap items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!sending && !offline) {
          void rename.save();
        }
      }}
    >
      <input
        ref={input}
        type="text"
        aria-label="Job name"
        maxLength={NAMED}
        value={rename.draft}
        readOnly={sending}
        onChange={(event) => rename.type(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.preventDefault();
            rename.cancel();
          }
        }}
        className="min-w-0 flex-1 basis-48 rounded-control border border-line-strong bg-field px-3 py-1.5 font-sans text-base text-ink outline-offset-1"
      />
      <button
        type="submit"
        disabled={offline && !sending}
        aria-disabled={sending || undefined}
        className={`${button} border-accent bg-accent text-on-accent`}
      >
        {sending ? "Saving…" : "Save"}
      </button>
      <button
        type="button"
        aria-disabled={sending || undefined}
        onClick={rename.cancel}
        className={`${button} border-line-strong bg-button text-ink`}
      >
        Cancel
      </button>
    </form>
  );
}

// What the rename was answered, where it was not done.
export function RenameSaid({ rename }: { rename: Renaming }) {
  return <Said asked={rename.asked} what="rename" />;
}
