// The server behind the page in a test, faked at fetch and EventSource: a test
// answers the routes it knows and drives the stream of changes by hand.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { onTestFinished, vi } from "vitest";
import type { PageData, ProjectList, Row, Summary, Tooled } from "../src/types.ts";

export const PAGE: PageData = {
  name: "X",
  version: "0.4.0",
  group: "X.apps",
  machine: "login1.cluster.example",
  brand: null,
  mark: "data:image/svg+xml;base64,PHN2Zy8+",
  // jsdom's page is at port 3000, the server's own port here.
  port: 3000,
  ai_able: [
    "An AI program does what the server says it does.",
    "It does not do what the server says it may not.",
  ],
};

export function answer(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

// Stub fetch with `route`, which answers a path it knows, given the request;
// any other is a 404. Every address asked is recorded, in order.
export function serve(
  route: (url: URL, init?: RequestInit) => Response | undefined | Promise<Response | undefined>,
): URL[] {
  const asked: URL[] = [];
  vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
    const url = new URL(path, "http://127.0.0.1:8800");
    asked.push(url);
    return (await route(url, init)) ?? answer({ error: "Not Found" }, 404);
  });
  return asked;
}

// The browser's clipboard, which jsdom has none of. `write` stands for its
// writeText, and null leaves the browser without a clipboard. The texts it
// took are given back, in order; the stand-in goes once the test has finished.
export function clipboard(write: ((text: string) => Promise<void>) | null): string[] {
  const written: string[] = [];
  const held =
    write === null
      ? undefined
      : {
          writeText: async (text: string) => {
            await write(text);
            written.push(text);
          },
        };
  Object.defineProperty(navigator, "clipboard", { configurable: true, get: () => held });
  onTestFinished(() => {
    Reflect.deleteProperty(navigator, "clipboard");
  });
  return written;
}

// An EventSource that connects nowhere: a test opens it, sends it events and
// breaks it. Once closed it delivers nothing, as a browser's does.
export class FakeSource {
  static made: FakeSource[] = [];
  readonly url: string;
  closed = false;
  private readonly listeners = new Map<string, ((event: Event) => void)[]>();

  constructor(url: string) {
    this.url = url;
    FakeSource.made.push(this);
  }

  static last(): FakeSource {
    const found = FakeSource.made.at(-1);
    if (found === undefined) {
      throw new Error("no stream was opened");
    }
    return found;
  }

  addEventListener(kind: string, listener: (event: Event) => void): void {
    this.listeners.set(kind, [...(this.listeners.get(kind) ?? []), listener]);
  }

  close(): void {
    this.closed = true;
  }

  emit(kind: string, data?: unknown): void {
    if (this.closed) {
      return;
    }
    this.deliver(kind, data);
  }

  deliver(kind: string, data?: unknown): void {
    const event =
      data === undefined
        ? new Event(kind)
        : new MessageEvent(kind, { data: JSON.stringify(data) });
    for (const listener of this.listeners.get(kind) ?? []) {
      listener(event);
    }
  }
}

export function streams(): void {
  FakeSource.made = [];
  vi.stubGlobal("EventSource", FakeSource);
}

// Hide or show the tab, as the browser does.
export function hide(hidden: boolean): void {
  Object.defineProperty(document, "visibilityState", {
    configurable: true,
    get: () => (hidden ? "hidden" : "visible"),
  });
  document.dispatchEvent(new Event("visibilitychange"));
}

// The window under 640 px, or wider, as its answer to the page's narrow query
// says, which jsdom does not give: `cross` changes its width past 640 px and
// tells the page, as the browser does.
export function widths(narrow: boolean) {
  const listeners = new Set<() => void>();
  const list = {
    matches: narrow,
    addEventListener: (_: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
  };
  const asked: string[] = [];
  vi.stubGlobal("matchMedia", (query: string) => {
    asked.push(query);
    return list;
  });
  return {
    asked,
    listeners,
    cross(to: boolean) {
      list.matches = to;
      for (const listener of listeners) {
        listener();
      }
    },
  };
}

// A ResizeObserver, which jsdom has none of: it records what it watches, and
// measures when a test says so.
export class FakeObserver {
  static made: FakeObserver[] = [];
  readonly seen: Element[] = [];
  disconnected = false;
  private readonly told: () => void;

  constructor(told: () => void) {
    this.told = told;
    FakeObserver.made.push(this);
  }

  // The bar a page measures: the element the one observer not let go of
  // watched first.
  static watched(): Element {
    const live = FakeObserver.made.filter((each) => !each.disconnected).map((each) => each.seen[0]!);
    if (live.length !== 1) {
      throw new Error(`${live.length} observers watch`);
    }
    return live[0]!;
  }

  observe(element: Element): void {
    this.seen.push(element);
  }

  disconnect(): void {
    this.disconnected = true;
  }

  resize(): void {
    this.told();
  }
}

// Measure as a browser does: the page's ResizeObservers are FakeObservers.
export function measured(): void {
  FakeObserver.made = [];
  vi.stubGlobal("ResizeObserver", FakeObserver);
}

export function job(patch: Partial<Summary> = {}): Summary {
  return {
    id: "20261119-140212-8c97",
    run: 1,
    name: null,
    project: "default",
    app: "imgtool",
    words: ["resize"],
    marks: [],
    location: "here",
    kind: "local",
    scheduler_id: null,
    state: "running",
    message: "on login1 since 14:02",
    launched: "2026-11-19T14:02:12Z",
    by: null,
    ended: null,
    log_size: 0,
    stop_asked: false,
    ...patch,
  };
}

export function row(words: string[], patch: Partial<Row> = {}): Row {
  return { words, help: `${words.join(" ")} things.`, marks: [], ...patch };
}

export function tool(patch: Partial<Tooled> = {}): Tooled {
  return {
    name: "imgtool",
    distribution: "imgtool",
    program: "/home/ana/venv/bin/imgtool",
    version: "1.2",
    error: null,
    commands: [row(["resize"], { help: "Resize every image in a folder." })],
    ...patch,
  };
}

// The kinds of run location and their schemas, as the server answers them
// with its projects; a pytest holds the file to the server's answer.
export const KINDS = JSON.parse(
  readFileSync(fileURLToPath(import.meta.resolve("./kinds.json")), "utf-8"),
) as ProjectList["kinds"];

export function projects(patch: Partial<ProjectList> = {}): ProjectList {
  return {
    projects: {
      default: {
        format: 1,
        roots: ["/home/ana"],
        locations: { here: { kind: "local", setup: [] } },
        defaults: {},
        ai_destructive: false,
      },
    },
    refused: {},
    kinds: KINDS,
    ...patch,
  };
}
