// The path dialog, opened by Browse beside a path's box: one folder of the
// server's machine at a time, wherever its account reads, its folders then its
// files. At its top the folder's path, in a box where another is typed and
// Enter goes there; Up to the folder that holds it, none at `/`; New folder,
// whose name box makes a folder there on Enter or Make and opens it, or, where
// the dialog went elsewhere meanwhile, says it was made; Refresh; and Close. A
// folder's name opens it. What can be chosen follows the setting: one that
// takes a folder lists its files in grey and has Use this folder, one that
// takes a file chooses a file by its name, one that takes either does both.
// For a list's paths each choosable entry has a tick, the ticks kept across
// folders, and Use ticked chooses them; Use this folder still chooses the
// folder shown alone. It opens at the first of its starts the server lists, a
// file's at its folder; a folder opened is kept as the project's place. A
// folder typed, opened, gone up to or refreshed that the server refuses says
// so, and the folder shown stays. A read that a newer one replaced, or that
// comes once the dialog closed, changes nothing; a read that gets no answer
// says so and is asked again as the page's loop asks. Folders show 500 at
// first and 500 more at each press.
//
// It is the page's own dialog, drawn over the page: while it stands the rest
// of the page is inert and the focus is in its path's box, where it goes back
// once a folder is opened or made, when Up is switched off under it, and when
// a listing shown takes away the entry that held it;
// Escape, a press outside it and Close close it, and the caller gives the
// focus back to Browse. Under 640 px it fills the window.

import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { get, post, WAIT } from "../api.ts";
import { absolute, cut, paged, ROWS } from "../browse.ts";
import { BUTTON, FileIcon, FolderIcon, NAMED, type Said } from "../Files.tsx";
import type { Asking, Liveness } from "../live.ts";
import { fills } from "../narrow.ts";
import { browserStorage } from "../theme.ts";
import type { Entry, MachineListing } from "../types.ts";
import { Reading } from "../ui.tsx";
import { browseAt, choosable, keepPlace, keptPlace, MAKE, making, starts, takesFolder, titled, toggled } from "./pick.ts";
import type { Takes } from "./read.ts";

const PLAIN = "inline-flex min-w-0 items-start gap-2.5 font-mono text-small [overflow-wrap:anywhere]";

const BOX =
  "min-w-0 flex-1 basis-60 rounded-control border border-line-strong bg-field px-3 py-1.5 font-mono text-small leading-5 text-ink-strong outline-offset-1";

// The folder a dialog shows, once answered; what a read got where it got none;
// what its path's box holds; the folder made where the dialog had gone
// elsewhere since it was asked for, until the next folder is asked for. The
// reads begin at the first of `tried`, and go on to the next while the server
// refuses one; a folder opened later is read alone. Each folder answered is
// handed to `keep`. `name` names the reads to the page's loop.
function useFolder(asking: Asking, name: string, tried: (string | null)[], keep: (path: string) => void) {
  const [found, setFound] = useState<MachineListing | null>(null);
  const [said, setSaid] = useState<Said>(null);
  const [typed, setTyped] = useState(tried[0] ?? "");
  const [made, setMade] = useState<string | null>(null);
  const now = useRef<{ path: string | null; rest: (string | null)[] }>({ path: tried[0]!, rest: tried.slice(1) });
  const turn = useRef(0);
  const reading = useRef(false);
  const left = useRef(false);
  const given = useRef(asking);
  given.current = asking;
  const kept = useRef(keep);
  kept.current = keep;

  const shown = (listing: MachineListing) => {
    now.current = { path: listing.path, rest: [] };
    setSaid(null);
    setFound(listing);
    setTyped(listing.path);
    kept.current(listing.path);
  };

  const read = useRef(async (path: string | null, rest: (string | null)[]): Promise<void> => {
    if (given.current.shut()) {
      return;
    }
    now.current = { path, rest };
    turn.current += 1;
    const mine = turn.current;
    reading.current = true;
    const answer = await get<MachineListing>(browseAt(path));
    if (left.current || mine !== turn.current) {
      return;
    }
    reading.current = false;
    if (answer.kind === "out") {
      given.current.out();
      return;
    }
    if (answer.kind === "silent") {
      setSaid({ kind: "lost" });
      given.current.missed(name, () => {
        if (!reading.current) {
          void read.current(now.current.path, now.current.rest);
        }
      });
      return;
    }
    given.current.settled(name);
    if (answer.kind === "refused") {
      const [next, ...after] = rest;
      if (next !== undefined) {
        void read.current(next, after);
        return;
      }
      setSaid({ kind: "refused", error: answer.error });
      return;
    }
    shown(answer.value);
  });

  useEffect(() => {
    left.current = false;
    void read.current(now.current.path, now.current.rest);
    return () => {
      left.current = true;
      given.current.settled(name);
    };
  }, [name]);

  // Go to a folder, or to a file's folder: what is shown stays until the
  // server lists it.
  const go = (path: string) => {
    setTyped(path);
    setSaid(null);
    setMade(null);
    void read.current(path, []);
  };
  // Read the folder shown again; before one is shown, the read asked last.
  const refresh = () => {
    setSaid(null);
    setMade(null);
    void read.current(found === null ? now.current.path : found.path, []);
  };
  // Make a folder inside the one shown and show it, or, where another folder
  // was asked for meanwhile (including one already on its way), say it was
  // made and leave the dialog where it went.
  const make = async (
    folder: string,
    named: string,
  ): Promise<{ kind: "done" } | { kind: "failed"; error: string } | { kind: "ignored" }> => {
    const mine = turn.current;
    const navigating = reading.current;
    setMade(null);
    const answer = await post<MachineListing>(MAKE, making(folder, named), WAIT);
    if (left.current) {
      return { kind: "ignored" };
    }
    if (answer.kind === "out") {
      given.current.out();
      return { kind: "done" };
    }
    if (answer.kind === "silent") {
      return { kind: "failed", error: "The new folder got no answer: Refresh shows whether it was made." };
    }
    if (answer.kind === "refused") {
      return { kind: "failed", error: answer.error };
    }
    if (navigating || mine !== turn.current) {
      setMade(answer.value.path);
      return { kind: "done" };
    }
    turn.current += 1;
    reading.current = false;
    shown(answer.value);
    return { kind: "done" };
  };
  return { found, said, typed, made, setTyped, go, refresh, make };
}

// The entries of the folder shown, 500 at first and 500 more at each press:
// a folder's name opens it, a file's chooses it where it may be chosen, and
// for a list's paths each entry that may be chosen has its tick.
function Entries({
  found,
  takes,
  several,
  ticked,
  onOpen,
  onChoose,
  onTick,
}: {
  found: MachineListing;
  takes: Takes;
  several: boolean;
  ticked: string[];
  onOpen: (path: string) => void;
  onChoose: (path: string) => void;
  onTick: (path: string) => void;
}) {
  const [count, setCount] = useState(ROWS);
  const { shown, more } = paged(found.entries.length, count);
  if (found.entries.length === 0) {
    return <p className="m-0 border-t border-line-soft px-5 py-3.5 text-ink-muted">Empty folder</p>;
  }
  const name = (entry: Entry, path: string) => {
    if (entry.kind === "folder") {
      return (
        <button type="button" onClick={() => onOpen(path)} className={NAMED}>
          <FolderIcon />
          <span>{entry.name}/</span>
        </button>
      );
    }
    if (!several && choosable(takes, entry)) {
      return (
        <button type="button" onClick={() => onChoose(path)} className={NAMED}>
          <FileIcon />
          <span>{entry.name}</span>
        </button>
      );
    }
    return (
      <span className={`${PLAIN} ${choosable(takes, entry) ? "text-ink-strong" : "text-ink-muted"}`}>
        <FileIcon />
        <span>{entry.name}</span>
      </span>
    );
  };
  return (
    <>
      <ul aria-label={`In ${found.path}`} className="m-0 list-none border-t border-line-soft p-0">
        {found.entries.slice(0, shown).map((entry) => {
          const path = absolute(found.path, entry.name);
          return (
            <li key={entry.name} className="flex min-w-0 items-start gap-3 border-b border-line-soft px-5 py-2.5 max-sm:px-4">
              {several && choosable(takes, entry) && (
                <input
                  type="checkbox"
                  aria-label={`Tick ${entry.name}`}
                  checked={ticked.includes(path)}
                  onChange={() => onTick(path)}
                  className="mt-0.75 size-4 shrink-0 accent-accent"
                />
              )}
              {name(entry, path)}
            </li>
          );
        })}
      </ul>
      {more && (
        <div className="flex justify-end px-5 py-3">
          <button type="button" onClick={() => setCount(count + ROWS)} className={BUTTON}>
            Show 500 more
          </button>
        </div>
      )}
    </>
  );
}

export function PathDialog({
  id,
  takes,
  several,
  text,
  project,
  first,
  asking,
  liveness,
  onPick,
  onClose,
}: {
  id: string;
  takes: Takes;
  // Whether it chooses several paths, for a list's rows.
  several: boolean;
  // What the box held when it opened.
  text: string;
  // The project whose place it keeps, and the project's first folder.
  project: string;
  first: string | undefined;
  asking: Asking;
  liveness: Liveness | null;
  // The paths chosen, one where it chooses one.
  onPick: (paths: string[]) => void;
  onClose: () => void;
}) {
  const head = useId();
  const part = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLInputElement>(null);
  const naming = useRef<HTMLInputElement>(null);
  const up = useRef<HTMLButtonElement>(null);
  const [storage] = useState(browserStorage);
  const [tried] = useState(() => starts(text, keptPlace(storage, project), first));
  const { found, said, typed, made, setTyped, go, refresh, make } = useFolder(asking, `browse ${id}`, tried, (path) =>
    keepPlace(storage, project, path),
  );
  const [ticked, setTicked] = useState<string[]>([]);
  // The new folder's name while its box stands, and why the last was not made.
  const [named, setNamed] = useState<string | null>(null);
  const [unmade, setUnmade] = useState<string | null>(null);
  const [making, setMaking] = useState(false);
  const makingNow = useRef(false);
  // Advanced whenever the New-folder box is toggled or edited so a late
  // create() answer from an earlier box never closes or writes into a newer one.
  const boxTurn = useRef(0);
  // The rest of the page is inert while the dialog stands; it is given back
  // before the focus goes to Browse or to the box.
  const release = useRef(() => {});
  useEffect(() => {
    const done = fills(part.current!);
    release.current = done;
    box.current!.focus();
    return () => {
      done();
      release.current = () => {};
    };
  }, []);
  useEffect(() => {
    if (named === "") {
      naming.current!.focus();
    }
  }, [named]);
  // Up switched off while it has the focus gives the focus to the path's box,
  // in the commit that switches it off, before the browser takes the focus
  // from it; so does a listing shown whose rows replaced the one that held it.
  useLayoutEffect(() => {
    const held = document.activeElement;
    if ((found?.parent === null && held === up.current) || !part.current!.contains(held)) {
      box.current!.focus();
    }
  }, [found]);
  const close = () => {
    release.current();
    onClose();
  };
  const pick = (paths: string[]) => {
    release.current();
    onPick(paths);
  };
  const open = (path: string) => {
    go(path);
    box.current!.focus();
  };
  const create = () => {
    if (makingNow.current || found === null || named === null) {
      return;
    }
    makingNow.current = true;
    setMaking(true);
    const myBox = boxTurn.current;
    void make(found.path, named).then((outcome) => {
      makingNow.current = false;
      setMaking(false);
      if (outcome.kind === "ignored" || myBox !== boxTurn.current) {
        return;
      }
      if (outcome.kind === "failed") {
        setUnmade(outcome.error);
      } else {
        setUnmade(null);
        setNamed(null);
        box.current?.focus();
      }
    });
  };
  const line = found === null ? null : cut(found);
  return createPortal(
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/40 p-6 max-sm:p-0"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          close();
        }
      }}
    >
      <div
        ref={part}
        id={id}
        role="dialog"
        aria-modal="true"
        aria-labelledby={head}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.stopPropagation();
            close();
          }
        }}
        className="flex max-h-full w-full max-w-180 min-w-0 flex-col overflow-hidden rounded-card border border-line bg-surface max-sm:h-full max-sm:max-w-none max-sm:rounded-none max-sm:border-0"
      >
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b border-line-soft px-4 py-2.5">
          <p id={head} className="m-0 font-medium text-ink-strong">
            {titled(takes, several)}
          </p>
          <button type="button" onClick={close} className={BUTTON}>
            Close
          </button>
        </div>
        <div className="flex min-w-0 flex-wrap items-center gap-2 bg-sunk px-4 py-2.5">
          <input
            ref={box}
            type="text"
            aria-label="Path"
            value={typed}
            spellCheck={false}
            onChange={(event) => setTyped(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                go(typed);
              }
            }}
            className={BOX}
          />
          <div className="flex flex-wrap gap-2">
            <button
              ref={up}
              type="button"
              disabled={found?.parent == null}
              onClick={() => go(found!.parent!)}
              className={`${BUTTON} disabled:cursor-default disabled:opacity-50`}
            >
              Up
            </button>
            <button
              type="button"
              disabled={found === null}
              aria-expanded={named !== null}
              onClick={() => {
                boxTurn.current += 1;
                setUnmade(null);
                setNamed(named === null ? "" : null);
              }}
              className={`${BUTTON} disabled:cursor-default disabled:opacity-50`}
            >
              New folder
            </button>
            <button type="button" onClick={refresh} className={BUTTON}>
              Refresh
            </button>
          </div>
        </div>
        {named !== null && (
          <div className="flex min-w-0 flex-col gap-1.5 border-t border-line-soft px-4 py-2.5">
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <input
                ref={naming}
                type="text"
                aria-label="New folder's name"
                value={named}
                onChange={(event) => {
                  boxTurn.current += 1;
                  setNamed(event.target.value);
                }}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    create();
                  }
                }}
                className={BOX}
              />
              <button
                type="button"
                disabled={making}
                onClick={create}
                className={`${BUTTON} disabled:cursor-default disabled:opacity-50`}
              >
                Make
              </button>
            </div>
            {unmade !== null && (
              <p role="alert" className="m-0 text-small font-medium text-failed">
                {unmade}
              </p>
            )}
          </div>
        )}
        <div className="flex flex-col gap-1.5 px-5 py-3 empty:hidden">
          {said?.kind === "refused" && (
            <p role="alert" className="m-0 text-small font-medium text-failed">
              {said.error}
            </p>
          )}
          {said?.kind === "lost" && (
            <p role="status" className="m-0 text-small font-medium text-waiting">
              The folder got no answer.
            </p>
          )}
          {made !== null && (
            <p role="status" className="m-0 text-small font-medium text-done [overflow-wrap:anywhere]">
              The folder {made} was made.
            </p>
          )}
          {found === null && said === null && <Reading what="folder" liveness={liveness} />}
          {line !== null && <p className="m-0 text-small text-ink-muted">{line}</p>}
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          {found !== null && (
            <Entries
              key={found.path}
              found={found}
              takes={takes}
              several={several}
              ticked={ticked}
              onOpen={open}
              onChoose={(path) => pick([path])}
              onTick={(path) => setTicked(toggled(ticked, path))}
            />
          )}
        </div>
        {found !== null && (takesFolder(takes) || several) && (
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line-soft px-4 py-2.5">
            {takesFolder(takes) && (
              <button type="button" onClick={() => pick([found.path])} className={BUTTON}>
                Use this folder
              </button>
            )}
            {several && (
              <button type="button" disabled={ticked.length === 0} onClick={() => pick(ticked)} className={`${BUTTON} disabled:cursor-default disabled:opacity-50`}>
                Use ticked ({ticked.length})
              </button>
            )}
          </div>
        )}
      </div>
    </div>,
    document.body,
  );
}
