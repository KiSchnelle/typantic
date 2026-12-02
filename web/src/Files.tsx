// The folder browser: a job's Files tab, its places, its crumbs and a
// listing's rows, and the icons and buttons the path dialog shares with it.
// A listing is read when a place or a folder is opened, and again on Reload;
// it stands for what it was asked for, so an answer to a read that a newer
// one replaced, or that comes once the browser was left, changes nothing. A
// read that gets no answer says so where the listing stands and is asked
// again as the page's loop asks; a refusal is the server's sentence, and what
// was shown of that folder stays.
// Names and paths are text: nothing a job wrote is drawn as markup. A file's
// name previews it below the list: a picture up to 2 MB as an <img> at its
// address with a part that changes at each press and with the file listed, a
// text up to 1 MiB read and shown as text, its read stopped where it holds
// more, anything else not; a file opened alone is a link to its address in a
// new tab, and a download the same address with download=1. Pictures show in
// a grid, 60 at a time, each loaded when it is scrolled to and again once a
// listing names it with another time or size; one over 2 MB is a tile of its
// name, size and a link that opens it alone.
// Under 640 px a preview fills the window, with Close at its top, which
// brings the list back where it was.

import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { get, text } from "./api.ts";
import {
  beyond,
  crumbs,
  cut,
  fileAt,
  first,
  inside,
  jobPlaces,
  last,
  listingAt,
  modified,
  others,
  paged,
  pathOf,
  pictureAt,
  pictures,
  preview,
  ROWS,
  TEXT,
  TILES,
  type Shown,
  type Source,
  type Spot,
} from "./browse.ts";
import type { Asking, Liveness } from "./live.ts";
import { sized } from "./log.ts";
import { fills, useNarrow } from "./narrow.ts";
import { Card, Note, Reading } from "./ui.tsx";
import type { Entry, Listing, Place } from "./types.ts";

// What a read of a listing got where it did not get the listing: the server's
// refusal, or no answer.
export type Said = { kind: "refused"; error: string } | { kind: "lost" } | null;

export const BUTTON =
  "cursor-pointer rounded-control border border-line-strong bg-button px-3 py-1.25 text-small leading-4.5 font-medium text-ink";

// A name in a listing that opens or does something: the mono type, wrapped
// where it is long.
export const NAMED =
  "inline-flex min-w-0 cursor-pointer items-start gap-2.5 border-0 bg-transparent p-0 text-left font-mono text-small font-medium text-ink-strong [overflow-wrap:anywhere] hover:text-accent-strong";

// A name that previews its file, once it is the one previewed.
const MARKED = "aria-pressed:text-accent-strong";

const PLAIN = "inline-flex min-w-0 items-start gap-2.5 font-mono text-small [overflow-wrap:anywhere]";

const LINK = "font-medium text-accent no-underline hover:text-accent-strong";

// The listing a browser shows: the spot asked, its listing once answered, and
// what a read got where it got none. `name` names the read to the page's loop.
export function useListing(source: Source, asking: Asking, name: string, start: Spot | null) {
  const [asked, setAsked] = useState<Spot | null>(start);
  const [found, setFound] = useState<Listing | null>(null);
  const [said, setSaid] = useState<Said>(null);
  const now = useRef(start);
  const turn = useRef(0);
  const reading = useRef(false);
  const left = useRef(false);
  const given = useRef(asking);
  given.current = asking;

  const read = useRef(async (spot: Spot): Promise<void> => {
    if (given.current.shut()) {
      return;
    }
    turn.current += 1;
    const mine = turn.current;
    reading.current = true;
    const answer = await get<Listing>(listingAt(source, spot));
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
        if (!reading.current && now.current !== null) {
          void read.current(now.current);
        }
      });
      return;
    }
    given.current.settled(name);
    if (answer.kind === "refused") {
      setSaid({ kind: "refused", error: answer.error });
    } else {
      setSaid(null);
      setFound(answer.value);
    }
  });

  useEffect(() => {
    left.current = false;
    if (now.current !== null) {
      void read.current(now.current);
    }
    return () => {
      left.current = true;
      given.current.settled(name);
    };
  }, [name]);

  // Open a spot: what was shown of another goes.
  const open = (spot: Spot) => {
    now.current = spot;
    setAsked(spot);
    setFound(null);
    setSaid(null);
    void read.current(spot);
  };
  // Read the spot shown again: what was shown of it stays until the answer.
  const reload = () => {
    if (now.current !== null) {
      setSaid(null);
      void read.current(now.current);
    }
  };
  return { asked, found, said, open, reload };
}

export function FolderIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="mt-px flex-none text-ink-muted">
      <path d="M3 7.5A2.5 2.5 0 0 1 5.5 5H9l2 2.5h7.5A2.5 2.5 0 0 1 21 10v7.5a2.5 2.5 0 0 1-2.5 2.5h-13A2.5 2.5 0 0 1 3 17.5z" />
    </svg>
  );
}

export function FileIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" className="mt-px flex-none text-ink-muted">
      <path d="M6 3h8l5 5v13H6z" />
      <path d="M14 3v5h5" />
    </svg>
  );
}

// The places a browser shows, each by its name and its path, the one shown
// marked; each opens at its top.
export function PlaceList({
  places,
  shown,
  onOpen,
}: {
  places: Shown[];
  shown: string | null;
  onOpen: (place: string) => void;
}) {
  return (
    <div className="flex flex-col gap-1">
      {places.map((each) => {
        const marked = each.place === shown;
        return (
          <button
            key={each.place}
            type="button"
            aria-pressed={marked}
            onClick={() => onOpen(each.place)}
            className={`flex cursor-pointer flex-wrap items-center gap-x-3 gap-y-1 rounded-control px-3 py-2.25 text-left ${
              marked ? "bg-accent-soft text-accent-strong" : "bg-transparent text-ink hover:bg-sunk"
            }`}
          >
            <FolderIcon />
            {each.label !== each.path && (
              <span className={`flex-none basis-24 ${marked ? "font-semibold" : "font-medium"}`}>{each.label}</span>
            )}
            <code className={`min-w-0 flex-1 basis-50 font-mono text-help ${marked ? "text-ink-soft" : "text-ink-muted"}`}>
              {each.path}
            </code>
            {marked && (
              <span className="inline-flex items-center gap-1 text-label font-medium">
                <svg width="12" height="12" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <path d="M2.4 6.4l2.4 2.4 4.8-5.2" />
                </svg>
                shown
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

// The crumbs of the folder shown: its place, then each folder down to it, each
// above it a button that goes back there.
export function Crumbs({ label, path, onOpen }: { label: string; path: string; onOpen: (path: string) => void }) {
  const all = crumbs(label, path);
  return (
    <nav aria-label="Folder" className="flex min-w-0 flex-wrap items-center gap-1.5 font-mono text-small text-ink-muted">
      {all.map((crumb, at) => (
        <Fragment key={crumb.path}>
          {at === all.length - 1 ? (
            <span aria-current="location" className="font-medium text-ink-strong [overflow-wrap:anywhere]">
              {crumb.label}
            </span>
          ) : (
            <button
              type="button"
              onClick={() => onOpen(crumb.path)}
              className="cursor-pointer border-0 bg-transparent p-0 font-mono text-small font-medium text-accent [overflow-wrap:anywhere] hover:text-accent-strong"
            >
              {crumb.label}
            </button>
          )}
          <span aria-hidden="true">/</span>
        </Fragment>
      ))}
    </nav>
  );
}

// Where a listing stands: what its read got where it got none, the line of a
// listing the server cut, and the listing as `shown` draws it; while the first
// read of a spot is on its way, the grey line that says so.
export function Outcome({
  found,
  said,
  liveness,
  shown,
}: {
  found: Listing | null;
  said: Said;
  liveness: Liveness | null;
  shown: (found: Listing) => ReactNode;
}) {
  const line = found === null ? null : cut(found);
  return (
    <>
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
        {found === null && said === null && <Reading what="files" liveness={liveness} />}
        {line !== null && <p className="m-0 text-small text-ink-muted">{line}</p>}
      </div>
      {found !== null && shown(found)}
    </>
  );
}

// A listing's rows in the server's order, 500 at first and 500 more at each
// press: each entry's name as `name` draws it, a file's size, when it changed,
// and what `end` draws at its end. Under 640 px each row is a card, its name
// on a line of its own and the rest under it, and the head is read, not
// shown: the table's elements keep their roles, so a card is read as its row.
export function Rows({
  found,
  name,
  end,
}: {
  found: Listing;
  name: (entry: Entry) => ReactNode;
  end?: (entry: Entry) => ReactNode;
}) {
  const [count, setCount] = useState(ROWS);
  const { shown, more } = paged(found.entries.length, count);
  if (found.entries.length === 0) {
    return <p className="m-0 border-t border-line-soft px-5 py-3.5 text-ink-muted">The folder is empty.</p>;
  }
  const head = "border-b border-line-soft px-2.5 py-2.25 text-left text-label font-medium text-ink-muted";
  const cell = "border-b border-line-soft px-2.5 py-2.75 align-top max-sm:block max-sm:border-0 max-sm:p-0";
  return (
    <>
      <table className="w-full border-collapse border-t border-line-soft max-sm:block">
        <thead className="max-sm:sr-only">
          <tr>
            <th scope="col" className={`${head} pl-5`}>
              Name
            </th>
            <th scope="col" className={head}>
              Size
            </th>
            <th scope="col" className={`${head} ${end === undefined ? "pr-5" : ""}`}>
              Modified
            </th>
            {end !== undefined && <td className={`${head} pr-5`} />}
          </tr>
        </thead>
        <tbody className="max-sm:block">
          {found.entries.slice(0, shown).map((entry) => (
            <tr
              key={entry.name}
              className="max-sm:flex max-sm:flex-wrap max-sm:items-baseline max-sm:gap-x-3 max-sm:gap-y-1 max-sm:border-b max-sm:border-line-soft max-sm:px-4 max-sm:py-2.75"
            >
              <td className={`${cell} pl-5 max-sm:basis-full`}>{name(entry)}</td>
              <td className={`${cell} text-small whitespace-nowrap text-ink-muted tabular-nums max-sm:empty:sr-only`}>
                {entry.size === null ? "" : sized(entry.size)}
              </td>
              <td className={`${cell} text-small text-ink-muted tabular-nums ${end === undefined ? "pr-5" : ""}`}>
                {modified(entry)}
              </td>
              {end !== undefined && (
                <td className={`${cell} pr-5 text-right text-small max-sm:ml-auto max-sm:empty:sr-only`}>{end(entry)}</td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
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

// An entry's name as a listing draws it where it does nothing: a folder's with
// its icon and a slash, any other's with a file's icon.
export function Plain({ entry, grey = false }: { entry: Entry; grey?: boolean }) {
  return (
    <span className={`${PLAIN} ${grey ? "text-ink-muted" : "text-ink-strong"}`}>
      {entry.kind === "folder" ? <FolderIcon /> : <FileIcon />}
      <span>
        {entry.name}
        {entry.kind === "folder" && "/"}
      </span>
    </span>
  );
}

// A folder's name, a button that opens it.
export function FolderName({ entry, onOpen }: { entry: Entry; onOpen: () => void }) {
  return (
    <button type="button" onClick={onOpen} className={NAMED}>
      <FolderIcon />
      <span>{entry.name}/</span>
    </button>
  );
}

const NO_PREVIEW = "No preview; download it.";

// A file's preview below the list: its name with links that open it alone and
// download it, then the picture, the text, or that it has none. Opened where
// its top is out of the window, it is scrolled to the window's top. Under
// 640 px it fills the window, its name and Close at its top, the focus in it
// and the rest of the page inert until Close, which `onClose` hands on.
function Preview({
  job,
  spot,
  entry,
  press,
  asking,
  onClose,
}: {
  job: string;
  spot: Spot;
  entry: Entry;
  // The press that opened it, which a picture's address carries.
  press: number;
  asking: Asking;
  onClose: () => void;
}) {
  const address = fileAt(job, spot);
  const how = preview(entry);
  const at = useRef<HTMLElement>(null);
  const narrow = useNarrow();
  const release = useRef(() => {});
  useEffect(() => {
    const section = at.current!;
    if (beyond(section.getBoundingClientRect().top, window.innerHeight)) {
      section.scrollIntoView({ block: "start" });
    }
  }, []);
  useEffect(() => {
    if (!narrow) {
      return;
    }
    const done = fills(at.current!);
    release.current = done;
    at.current!.focus();
    return () => {
      done();
      release.current = () => {};
    };
  }, [narrow]);
  const line = (
    <p className="m-0 flex flex-wrap items-center gap-x-2 gap-y-1 text-small text-ink-muted max-sm:min-w-0 max-sm:flex-1">
      <span aria-hidden="true">──</span>
      <code className="font-mono font-medium text-ink-strong">{entry.name}</code>
      <span aria-hidden="true">──</span>
      <a href={address} target="_blank" rel="noopener" className={LINK}>
        open alone
      </a>
      <span aria-hidden="true">·</span>
      <a href={fileAt(job, spot, true)} className={LINK}>
        download
      </a>
    </p>
  );
  return (
    <section
      ref={at}
      aria-label={entry.name}
      tabIndex={narrow ? -1 : undefined}
      className="flex min-w-0 flex-col gap-3 border-t border-line px-5 pt-4 pb-5 max-sm:fixed max-sm:inset-0 max-sm:z-30 max-sm:overflow-y-auto max-sm:overscroll-contain max-sm:border-0 max-sm:bg-surface max-sm:px-4 max-sm:pt-0"
    >
      {narrow ? (
        <div className="sticky top-0 z-10 -mx-4 flex items-center justify-between gap-4 border-b border-line-soft bg-surface px-4 py-2.5">
          {line}
          <button
            type="button"
            onClick={() => {
              release.current();
              onClose();
            }}
            className={BUTTON}
          >
            Close
          </button>
        </div>
      ) : (
        line
      )}
      {how === "picture" && <Picture address={pictureAt(address, entry, press)} name={entry.name} />}
      {how === "text" && <Text address={address} asking={asking} />}
      {how === "other" && <Note>{NO_PREVIEW}</Note>}
    </section>
  );
}

// A picture fitted to the width; one that fails to load says it has no
// preview.
function Picture({ address, name }: { address: string; name: string }) {
  const [failed, setFailed] = useState(false);
  if (failed) {
    return <Note>{NO_PREVIEW}</Note>;
  }
  return (
    <img
      src={address}
      alt={name}
      onError={() => setFailed(true)}
      className="h-auto max-w-full self-start rounded-control border border-line-soft"
    />
  );
}

// A text read by the page and shown as text: the server's sentence where it
// refuses it; where it holds more than 1 MiB when it is read, which the size
// its folder listed may not tell, that it has no preview, its read stopped
// there; where it gets no answer, that it has no preview, and the page's loop
// asks again.
function Text({ address, asking }: { address: string; asking: Asking }) {
  const [shown, setShown] = useState<
    { kind: "text"; text: string } | { kind: "refused"; error: string } | { kind: "long" } | { kind: "lost" } | null
  >(null);
  const left = useRef(false);
  const reading = useRef(false);
  const given = useRef(asking);
  given.current = asking;

  const read = useRef(async (): Promise<void> => {
    if (given.current.shut()) {
      return;
    }
    reading.current = true;
    const answer = await text(address, TEXT);
    if (left.current) {
      return;
    }
    reading.current = false;
    if (answer.kind === "out") {
      given.current.out();
    } else if (answer.kind === "silent") {
      setShown({ kind: "lost" });
      given.current.missed("preview", () => {
        if (!reading.current) {
          void read.current();
        }
      });
    } else {
      given.current.settled("preview");
      if (answer.kind === "refused") {
        setShown({ kind: "refused", error: answer.error });
      } else {
        setShown(answer.value === null ? { kind: "long" } : { kind: "text", text: answer.value });
      }
    }
  });

  useEffect(() => {
    left.current = false;
    void read.current();
    return () => {
      left.current = true;
      given.current.settled("preview");
    };
  }, []);

  if (shown?.kind === "text") {
    return (
      <pre className="m-0 max-h-[60vh] overflow-y-auto rounded-control border border-line-soft bg-sunk px-3.5 py-2.5 font-mono text-help leading-5 whitespace-pre-wrap text-ink [overflow-wrap:anywhere]">
        {shown.text}
      </pre>
    );
  }
  if (shown?.kind === "refused") {
    return (
      <p role="alert" className="m-0 text-small font-medium text-failed">
        {shown.error}
      </p>
    );
  }
  return shown === null ? null : <Note>{NO_PREVIEW}</Note>;
}

// A picture of the grid: up to 2 MB, a button that shows it small and
// previews it, its picture loaded when it is scrolled to; over 2 MB, its name,
// a button that previews it, its size and a link that opens it alone, nothing
// loaded. The button of the picture previewed is pressed.
function Tile({
  entry,
  address,
  reloaded,
  pressed,
  onPreview,
}: {
  entry: Entry;
  address: string;
  reloaded: number;
  pressed: boolean;
  onPreview: (pressed: HTMLElement) => void;
}) {
  const src = pictureAt(address, entry);
  const token = `${src}\n${reloaded}`;
  const [failedAt, setFailedAt] = useState<string | null>(null);
  const failed = failedAt === token;
  const size = sized(entry.size ?? 0);
  if (preview(entry) !== "picture") {
    return (
      <div className="flex aspect-square min-w-0 flex-col items-center justify-center gap-1.5 rounded-control border border-dashed border-line-strong bg-sunk px-3 py-3 text-center">
        <button
          type="button"
          aria-pressed={pressed}
          onClick={(event) => onPreview(event.currentTarget)}
          className={`${NAMED} ${MARKED} justify-center text-center`}
        >
          {entry.name}
        </button>
        <span className="text-help text-ink-muted">
          {size} ·{" "}
          <a href={address} target="_blank" rel="noopener" className={LINK}>
            open alone
          </a>
        </span>
      </div>
    );
  }
  return (
    <button
      type="button"
      title={entry.name}
      aria-pressed={pressed}
      onClick={(event) => onPreview(event.currentTarget)}
      className="flex min-w-0 cursor-pointer flex-col gap-1.5 border-0 bg-transparent p-0 text-left"
    >
      <span
        className={`block aspect-square w-full overflow-hidden rounded-control border bg-sunk ${pressed ? "border-accent" : "border-line"}`}
      >
        {!failed && (
          <img
            src={src}
            alt=""
            loading="lazy"
            decoding="async"
            onError={() => setFailedAt(token)}
            className="size-full object-contain"
          />
        )}
      </span>
      <span className="flex w-full justify-between gap-1.5 text-word">
        <span className="min-w-0 truncate font-mono text-ink">{entry.name}</span>
        <span className="whitespace-nowrap text-ink-muted">{size}</span>
      </span>
    </button>
  );
}

// The pictures of the folder shown, 60 at first and 60 more at each press,
// headed by how many it holds.
function Grid({
  found,
  folder,
  reloaded,
  address,
  pressed,
  onPreview,
}: {
  found: Listing;
  folder: string;
  reloaded: number;
  address: (entry: Entry) => string;
  pressed: (entry: Entry) => boolean;
  onPreview: (entry: Entry, pressed: HTMLElement) => void;
}) {
  const [count, setCount] = useState(TILES);
  const all = pictures(found.entries);
  const { shown, more } = paged(all.length, count);
  return (
    <>
      <div className="flex flex-col gap-4 border-t border-line-soft px-5 pt-4.5 pb-5">
        <div className="flex flex-wrap items-baseline gap-x-2.5">
          <h2 className="m-0 font-display text-base font-semibold text-ink-strong">Pictures</h2>
          <span className="text-small text-ink-muted [overflow-wrap:anywhere]">
            {all.length} in {folder}
          </span>
        </div>
        <div className="grid grid-cols-[repeat(auto-fill,minmax(min(120px,100%),1fr))] gap-3.5">
          {all.slice(0, shown).map((entry) => (
            <Tile
              key={entry.name}
              entry={entry}
              address={address(entry)}
              reloaded={reloaded}
              pressed={pressed(entry)}
              onPreview={(button) => onPreview(entry, button)}
            />
          ))}
        </div>
      </div>
      {paged(all.length, TILES).more && (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-line-soft px-5 py-3 text-small text-ink-muted">
          <span>60 at a time, each loaded when scrolled to.</span>
          {more && (
            <button type="button" onClick={() => setCount(count + TILES)} className={BUTTON}>
              Show 60 more
            </button>
          )}
        </div>
      )}
    </>
  );
}

// List and Pictures, where the folder shown holds a picture: which of the two
// shows it.
function Views({ view, count, onView }: { view: "list" | "pictures"; count: number; onView: (view: "list" | "pictures") => void }) {
  const each = (which: "list" | "pictures", label: string) => (
    <button
      type="button"
      aria-pressed={view === which}
      onClick={() => onView(which)}
      className={`cursor-pointer rounded-[7px] border-0 px-3 py-1 text-small leading-4.5 ${
        view === which ? "bg-accent-soft font-semibold text-accent-strong" : "bg-transparent font-medium text-ink-soft"
      }`}
    >
      {label}
    </button>
  );
  return (
    <div role="group" aria-label="View" className="inline-flex rounded-box border border-line bg-surface p-0.75">
      {each("list", "List")}
      {each("pictures", `Pictures (${count})`)}
    </div>
  );
}

// A job's Files tab: the job's places with Reload, the folder shown as crumbs
// with List and Pictures where it holds a picture, its rows, or the rows of
// what is no picture above its pictures, and the preview of the file chosen,
// whose name or tile is pressed. It opens
// on the job's first Output() place, else its folder. Each press of a name or
// a tile reads its file again.
export function FilesTab({
  id,
  places,
  asking,
  liveness,
}: {
  id: string;
  places: Place[];
  asking: Asking;
  liveness: Liveness | null;
}) {
  const shown = jobPlaces(places);
  const start = first(shown);
  const { asked, found, said, open, reload } = useListing(
    { job: id },
    asking,
    "files",
    start === undefined ? null : { place: start.place, path: "" },
  );
  const [view, setView] = useState<"list" | "pictures">("list");
  const [reloaded, setReloaded] = useState(0);
  const [previewed, setPreviewed] = useState<{ entry: Entry; path: string; turn: number } | null>(null);
  const turn = useRef(0);
  // The name or tile pressed to open the preview, which takes the focus back
  // when a preview that fills the window is closed: a browser that does not
  // focus a button it presses leaves the focus elsewhere.
  const opener = useRef<HTMLElement | null>(null);
  const place = shown.find((each) => each.place === asked?.place);
  // Another place or folder: the preview of a file of this one goes.
  const go = (spot: Spot) => {
    setPreviewed(null);
    open(spot);
  };
  const count = found === null ? 0 : pictures(found.entries).length;
  const showing = count > 0 ? view : "list";
  return (
    <Card label="Files of the job">
      <div className="flex flex-col gap-2.5 border-b border-line px-5 pt-4 pb-4.5">
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <h2 className="m-0 font-display text-base font-semibold text-ink-strong">Places</h2>
          <button
            type="button"
            onClick={() => {
              setReloaded((n) => n + 1);
              reload();
            }}
            className={BUTTON}
          >
            Reload
          </button>
        </div>
        <PlaceList places={shown} shown={asked?.place ?? null} onOpen={(each) => go({ place: each, path: "" })} />
      </div>
      {asked !== null && place !== undefined && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2.5 bg-sunk px-5 py-3">
            <Crumbs label={place.label} path={asked.path} onOpen={(path) => go({ place: asked.place, path })} />
            {count > 0 && <Views view={showing} count={count} onView={setView} />}
          </div>
          <Outcome
            found={found}
            said={said}
            liveness={liveness}
            shown={(listed) => {
              const spot = (entry: Entry): Spot => ({ place: asked.place, path: pathOf(listed, entry) });
              const choose = (entry: Entry, pressed: HTMLElement) => {
                opener.current = pressed;
                turn.current += 1;
                setPreviewed({ entry, path: spot(entry).path, turn: turn.current });
              };
              const pressed = (entry: Entry) => previewed?.path === spot(entry).path;
              const folder = asked.path === "" ? place.label : last(asked.path);
              const rows = (entries: Entry[]) => (
                <Rows
                  key={`${asked.place}/${asked.path}`}
                  found={{ ...listed, entries }}
                  name={(entry) =>
                    entry.kind === "folder" ? (
                      <FolderName entry={entry} onOpen={() => go({ place: asked.place, path: inside(listed.path, entry.name) })} />
                    ) : entry.kind === "file" ? (
                      <button
                        type="button"
                        aria-pressed={pressed(entry)}
                        onClick={(event) => choose(entry, event.currentTarget)}
                        className={`${NAMED} ${MARKED}`}
                      >
                        <FileIcon />
                        <span>{entry.name}</span>
                      </button>
                    ) : (
                      <Plain entry={entry} />
                    )
                  }
                  end={(entry) =>
                    entry.kind === "file" && (
                      <a href={fileAt(id, spot(entry), true)} className={LINK}>
                        download
                      </a>
                    )
                  }
                />
              );
              if (showing === "list") {
                return rows(listed.entries);
              }
              const rest = others(listed.entries);
              return (
                <>
                  {rest.length > 0 && rows(rest)}
                  <Grid
                    key={`${asked.place}/${asked.path}`}
                    found={listed}
                    folder={folder}
                    reloaded={reloaded}
                    address={(entry) => fileAt(id, spot(entry))}
                    pressed={pressed}
                    onPreview={choose}
                  />
                </>
              );
            }}
          />
          {previewed !== null && (
            <Preview
              key={previewed.turn}
              job={id}
              spot={{ place: asked.place, path: previewed.path }}
              entry={previewed.entry}
              press={previewed.turn}
              asking={asking}
              onClose={() => {
                setPreviewed(null);
                opener.current?.focus();
              }}
            />
          )}
        </>
      )}
    </Card>
  );
}
