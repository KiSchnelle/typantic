import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { answer, FakeSource, hide, job, projects, serve, streams, tool } from "../test/server.ts";
import { LONG, WAIT } from "./api.ts";
import {
  AGAIN,
  follow as begin,
  type Following,
  HIDDEN,
  type Listener,
  type Liveness,
  OPENING,
  SILENCE,
} from "./live.ts";
import type { ProjectList, Summary, Tooled } from "./types.ts";

type Heard = {
  liveness: Liveness[];
  jobs: Summary[][];
  tools: Tooled[][];
  projects: ProjectList[];
  // How many times the page was told the server is back.
  back: number;
};

function listening(): [Listener, Heard] {
  const heard: Heard = { liveness: [], jobs: [], tools: [], projects: [], back: 0 };
  return [
    {
      liveness: (state) => heard.liveness.push(state),
      jobs: (list) => heard.jobs.push(list),
      tools: (list) => heard.tools.push(list),
      projects: (list) => heard.projects.push(list),
      back: () => {
        heard.back += 1;
      },
    },
    heard,
  ];
}

// The server answers each route with `status`, as the test sets it, and the
// jobs with `listed`; an answer of the jobs waits while `held` is set, until
// the test releases it.
let status = 200;
let listed: Summary[] = [];
let held: Promise<void> | null = null;
let asked: URL[] = [];
let begun: Following[] = [];

function holding(): () => Promise<void> {
  let release: () => void = () => {};
  held = new Promise<void>((resolve) => {
    release = resolve;
  });
  return async () => {
    release();
    held = null;
    await vi.advanceTimersByTimeAsync(0);
  };
}

function paths(): string[] {
  return asked.map((url) => url.pathname);
}

// How many times `path` was asked of the server that recorded `told`.
function asks(path: string, told: URL[] = asked): () => number {
  return () => told.filter((url) => url.pathname === path).length;
}

// What `count` says after each of `waits` in turn.
async function counted(waits: number[], count: () => number): Promise<number[]> {
  const counts: number[] = [];
  for (const wait of waits) {
    await vi.advanceTimersByTimeAsync(wait);
    counts.push(count());
  }
  return counts;
}

// The server pings an open stream every 15 s without a change.
const PING = 15_000;

// Wait `wait` while the server pings the stream opened last.
async function pinged(wait: number): Promise<void> {
  const pinging = setInterval(() => FakeSource.last().emit("ping", {}), PING);
  await vi.advanceTimersByTimeAsync(wait);
  clearInterval(pinging);
}

// Follow, stopped when the test ends, so that no loop of a test outlives it.
function follow(listener: Listener): Following {
  const following = begin(listener);
  begun.push(following);
  return following;
}

beforeEach(() => {
  vi.useFakeTimers();
  streams();
  hide(false);
  status = 200;
  listed = [job()];
  held = null;
  asked = serve(async (url) => {
    if (url.pathname === "/api/jobs") {
      const list = listed;
      await held;
      return answer({ jobs: list }, status);
    }
    if (url.pathname === "/api/tools") {
      return answer({ tools: [tool()] }, status);
    }
    if (url.pathname === "/api/projects") {
      return answer(projects(), status);
    }
    return undefined;
  });
});

afterEach(() => {
  for (const following of begun) {
    following.stop();
  }
  begun = [];
  vi.useRealTimers();
  vi.unstubAllGlobals();
  hide(false);
});

test("a visible tab opens the stream, reads the tools and the projects, and the jobs once it is open", async () => {
  const [listener, heard] = listening();
  follow(listener);
  const stream = FakeSource.last();
  await vi.advanceTimersByTimeAsync(0);
  const before = paths();

  stream.emit("open");
  await vi.advanceTimersByTimeAsync(0);

  expect(stream.url).toBe("/api/events");
  expect(before).toEqual(["/api/tools", "/api/projects"]);
  expect(paths()).toEqual(["/api/tools", "/api/projects", "/api/jobs"]);
  expect(heard.liveness).toEqual(["live"]);
  expect(heard.jobs).toEqual([[job()]]);
  expect(heard.tools).toEqual([[tool()]]);
  expect(heard.projects).toEqual([projects()]);
});

test("each change the open stream tells is applied to the jobs", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);
  const stream = FakeSource.last();
  stream.emit("open");
  await vi.advanceTimersByTimeAsync(0);

  stream.emit("job", job({ id: "20261119-150000-dddd", state: "queued" }));
  stream.emit("job", job({ state: "done" }));
  stream.emit("deleted", { id: "20261119-150000-dddd" });

  expect(heard.jobs.slice(1)).toEqual([
    [job({ id: "20261119-150000-dddd", state: "queued" }), job()],
    [job({ id: "20261119-150000-dddd", state: "queued" }), job({ state: "done" })],
    [job({ state: "done" })],
  ]);
  following.stop();
  expect(stream.closed).toBe(true);
});

test("the changes heard while the first list is on its way are applied on top of it", async () => {
  const [listener, heard] = listening();
  follow(listener);
  const stream = FakeSource.last();
  const release = holding();
  listed = [job({ message: "on login1 since 14:02" }), job({ id: "20261119-130000-bbbb" })];

  stream.emit("open");
  stream.emit("job", job({ state: "done", message: "exit status 0" }));
  stream.emit("deleted", { id: "20261119-130000-bbbb" });
  const early = heard.jobs.length;
  await release();

  expect(early).toBe(0);
  expect(heard.jobs).toEqual([[job({ state: "done", message: "exit status 0" })]]);
});

test("after the list is in, a change is applied at once, and kept while the next list is on its way", async () => {
  const [listener, heard] = listening();
  follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  FakeSource.last().emit("error");
  await vi.advanceTimersByTimeAsync(AGAIN);
  const reopened = FakeSource.last();
  const release = holding();

  reopened.emit("open");
  reopened.emit("job", job({ state: "done" }));
  const told = heard.jobs.at(-1);
  await release();

  expect(told).toEqual([job({ state: "done" })]);
  expect(heard.jobs.at(-1)).toEqual([job({ state: "done" })]);
});

test("a broken stream is closed, the jobs are asked for after 2 s, and it opens again and reads", async () => {
  const [listener, heard] = listening();
  follow(listener);
  const first = FakeSource.last();
  first.emit("open");
  await vi.advanceTimersByTimeAsync(0);
  asked.length = 0;

  first.emit("error");
  await vi.advanceTimersByTimeAsync(AGAIN - 1);
  const before = paths();
  await vi.advanceTimersByTimeAsync(1);
  const reopened = FakeSource.last();
  const asking = paths();
  reopened.emit("open");
  await vi.advanceTimersByTimeAsync(0);

  expect(first.closed).toBe(true);
  expect(before).toEqual([]);
  expect(asking).toEqual(["/api/jobs", "/api/tools", "/api/projects"]);
  expect(paths()).toEqual(["/api/jobs", "/api/tools", "/api/projects", "/api/jobs"]);
  expect(heard.liveness).toEqual(["live", "reconnecting", "live"]);
  expect(heard.tools).toHaveLength(2);
  expect(heard.projects).toHaveLength(2);
  expect(FakeSource.made).toHaveLength(2);
  expect(reopened.closed).toBe(false);
});

test("a stream broken and back tells the page it is back once, as the tools and the projects are read again", async () => {
  const [listener, heard] = listening();
  follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  const first = heard.back;

  FakeSource.last().emit("error");
  await vi.advanceTimersByTimeAsync(AGAIN - 1);
  const broken = heard.back;
  await vi.advanceTimersByTimeAsync(1);
  const back = heard.back;
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(AGAIN * 3);

  expect([first, broken, back, heard.back]).toEqual([0, 0, 1, 1]);
  expect(heard.tools).toHaveLength(2);
});

test("a hidden tab shown again tells the page it is back where a request went unanswered meanwhile, and not where none did", async () => {
  const [listener, heard] = listening();
  follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);

  hide(true);
  await vi.advanceTimersByTimeAsync(HIDDEN);
  hide(false);
  await vi.advanceTimersByTimeAsync(0);
  const quiet = [heard.back, heard.tools.length];
  hide(true);
  status = 503;
  await vi.advanceTimersByTimeAsync(HIDDEN);
  status = 200;
  await vi.advanceTimersByTimeAsync(HIDDEN);
  const hidden = heard.back;
  hide(false);
  await vi.advanceTimersByTimeAsync(0);

  expect(quiet).toEqual([0, 2]);
  expect(hidden).toBe(0);
  expect([heard.back, heard.tools.length]).toEqual([1, 3]);
});

test("a read of the open screen not answered tells the page it is back when the tools and the projects are read again", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);

  following.missed("ai programs", () => following.settled("ai programs"));
  await vi.advanceTimersByTimeAsync(AGAIN);
  const settled = [heard.back, heard.liveness.at(-1)];
  hide(true);
  hide(false);
  await vi.advanceTimersByTimeAsync(0);

  expect(settled).toEqual([0, "live"]);
  expect([heard.back, heard.tools.length]).toEqual([1, 2]);
});

test("a stream the page hears nothing from for 35 s is closed, and the jobs are asked for 2 s later", async () => {
  const [listener, heard] = listening();
  follow(listener);
  const first = FakeSource.last();
  first.emit("open");
  await vi.advanceTimersByTimeAsync(0);
  asked.length = 0;

  await vi.advanceTimersByTimeAsync(SILENCE - 1);
  const before = [first.closed, [...heard.liveness]];
  await vi.advanceTimersByTimeAsync(1);
  const closed = [first.closed, [...heard.liveness]];
  await vi.advanceTimersByTimeAsync(AGAIN - 1);
  const waiting = paths();
  await vi.advanceTimersByTimeAsync(1);

  expect(before).toEqual([false, ["live"]]);
  expect(closed).toEqual([true, ["live", "reconnecting"]]);
  expect(waiting).toEqual([]);
  expect(paths()).toEqual(["/api/jobs", "/api/tools", "/api/projects"]);
  expect(FakeSource.made).toHaveLength(2);
  expect(SILENCE).toBe(35_000);
});

test("a stream that has not said it is open within 15 s is closed, and the jobs are asked for 2 s later", async () => {
  const [listener, heard] = listening();
  follow(listener);
  const first = FakeSource.last();
  await vi.advanceTimersByTimeAsync(0);
  asked.length = 0;

  await vi.advanceTimersByTimeAsync(OPENING - 1);
  const before = [first.closed, [...heard.liveness]];
  await vi.advanceTimersByTimeAsync(1);
  const closed = [first.closed, [...heard.liveness]];
  await vi.advanceTimersByTimeAsync(AGAIN - 1);
  const waiting = paths();
  await vi.advanceTimersByTimeAsync(1);

  expect(before).toEqual([false, []]);
  expect(closed).toEqual([true, ["reconnecting"]]);
  expect(waiting).toEqual([]);
  expect(paths()).toEqual(["/api/jobs", "/api/tools", "/api/projects"]);
  expect(FakeSource.made).toHaveLength(2);
  expect(OPENING).toBe(15_000);
});

test("a stream that says it is open just before 15 s is kept 35 s from its open, and closed then", async () => {
  const [listener, heard] = listening();
  follow(listener);
  const stream = FakeSource.last();

  await vi.advanceTimersByTimeAsync(OPENING - 1);
  stream.emit("open");
  await vi.advanceTimersByTimeAsync(SILENCE - 1);
  const kept = stream.closed;
  await vi.advanceTimersByTimeAsync(1);

  expect(kept).toBe(false);
  expect(stream.closed).toBe(true);
  expect(heard.liveness).toEqual(["live", "reconnecting"]);
});

test("where the jobs asked for after a silent stream get no answer, the server is said not to answer once they are given up", async () => {
  const [listener, heard] = listening();
  follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  serve(
    (_url, init) =>
      new Promise<Response>((_, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      }),
  );

  await vi.advanceTimersByTimeAsync(SILENCE + AGAIN + WAIT - 1);
  const waiting = [...heard.liveness];
  await vi.advanceTimersByTimeAsync(1);

  expect(waiting).toEqual(["live", "reconnecting"]);
  expect(heard.liveness).toEqual(["live", "reconnecting", "silent"]);
  expect(FakeSource.made).toHaveLength(1);
});

test.each([
  ["ping", {}],
  ["job", job({ state: "done" })],
  ["deleted", { id: job().id }],
])("a %s heard within 35 s keeps the stream for 35 s more", async (kind, data) => {
  const [listener, heard] = listening();
  follow(listener);
  const stream = FakeSource.last();
  stream.emit("open");
  await vi.advanceTimersByTimeAsync(SILENCE - 1);

  stream.emit(kind, data);
  await vi.advanceTimersByTimeAsync(SILENCE - 1);
  const kept = stream.closed;
  await vi.advanceTimersByTimeAsync(1);

  expect(kept).toBe(false);
  expect(stream.closed).toBe(true);
  expect(heard.liveness).toEqual(["live", "reconnecting"]);
});

test("a quiet stream that pings every 15 s is kept, and nothing more is asked", async () => {
  const [listener, heard] = listening();
  follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  asked.length = 0;

  await pinged(8 * PING);

  expect(FakeSource.last().closed).toBe(false);
  expect(FakeSource.made).toHaveLength(1);
  expect(asked).toHaveLength(0);
  expect(heard.liveness).toEqual(["live"]);
});

// How a stream ends, and the timers the loop holds after it: its next ask,
// or none once the page stops following.
const ENDS: [string, (following: Following) => void, number][] = [
  ["breaks", () => FakeSource.last().emit("error"), 1],
  ["is let go by a hidden tab", () => hide(true), 1],
  ["is closed as the page stops following", (following) => following.stop(), 0],
  ["is closed as the tab is let out", (following) => following.out(), 0],
];

test.each(
  ENDS.flatMap(([how, end, left]) => [
    [how, "before it opens", false, end, left] as const,
    [how, "once it is open", true, end, left] as const,
  ]),
)("a stream's bound ends with it where it %s, %s", async (_how, _when, opened, end, left) => {
  const [listener] = listening();
  const following = follow(listener);
  if (opened) {
    FakeSource.last().emit("open");
  }
  await vi.advanceTimersByTimeAsync(0);
  const held = vi.getTimerCount();

  end(following);

  expect(held).toBe(1);
  expect(vi.getTimerCount()).toBe(left);
});

test("a job that ends while the stream is away is shown once the new stream is open", async () => {
  const [listener, heard] = listening();
  follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);

  FakeSource.last().emit("error");
  await vi.advanceTimersByTimeAsync(AGAIN);
  listed = [job({ state: "done" })];
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);

  expect(heard.jobs.at(-1)).toEqual([job({ state: "done" })]);
});

test("a server that does not answer is said so, and asked again every 2 s", async () => {
  const [listener, heard] = listening();
  follow(listener);
  status = 503;

  FakeSource.last().emit("error");
  const counts = await counted([AGAIN, AGAIN - 1, 1, AGAIN], asks("/api/jobs"));

  expect(counts).toEqual([1, 1, 2, 3]);
  expect(heard.liveness).toEqual(["reconnecting", "silent", "silent", "silent"]);
  expect(FakeSource.made).toHaveLength(1);
  status = 200;
  await vi.advanceTimersByTimeAsync(AGAIN);
  expect(heard.jobs).toHaveLength(1);
  expect(FakeSource.made).toHaveLength(2);
  expect(AGAIN).toBe(2_000);
});

test("a tab not let in asks nothing more by itself", async () => {
  const [listener, heard] = listening();
  follow(listener);
  await vi.advanceTimersByTimeAsync(0);
  asked.length = 0;
  status = 401;

  FakeSource.last().emit("error");
  await vi.advanceTimersByTimeAsync(AGAIN * 10);
  hide(true);
  hide(false);
  await vi.advanceTimersByTimeAsync(HIDDEN * 2);

  expect(paths()).toEqual(["/api/jobs"]);
  expect(heard.liveness).toEqual(["reconnecting", "out"]);
  expect(FakeSource.made).toHaveLength(1);
});

test.each(["/api/tools", "/api/projects", "/api/jobs"])(
  "%s answered 401 lets the tab out",
  async (path) => {
    serve((url) =>
      url.pathname === path ? answer({ error: "x" }, 401) : answer({ jobs: [], tools: [], ...projects() }),
    );
    const [listener, heard] = listening();
    follow(listener);
    FakeSource.last().emit("open");
    await vi.advanceTimersByTimeAsync(0);

    expect(heard.liveness).toEqual(["live", "out"]);
    expect(FakeSource.last().closed).toBe(true);
  },
);

// Answers `path` with `failing` while it is set, every other route at once.
function failing(path: string, refusal: () => Response): { asked: URL[]; answer: () => void } {
  let refusing = true;
  const told = serve((url) =>
    url.pathname === path && refusing
      ? refusal()
      : answer({ jobs: [job()], tools: [tool()], ...projects() }),
  );
  return {
    asked: told,
    answer: () => {
      refusing = false;
    },
  };
}

test.each([
  ["/api/tools", () => answer({ error: "the tools cannot be read" }, 500)],
  ["/api/projects", () => new Response("Internal Server Error", { status: 500 })],
  ["/api/jobs", () => answer({ error: "the server is stopping" }, 503)],
])(
  "%s not answered says the server does not answer, and is asked again every 2 s until it is",
  async (path, refusal) => {
    const server = failing(path, refusal);
    const [listener, heard] = listening();
    follow(listener);
    FakeSource.last().emit("open");

    const failed = await counted([AGAIN - 1, 1, AGAIN], asks(path, server.asked));
    const told = [heard.jobs.length, heard.tools.length, heard.projects.length];
    server.answer();
    await vi.advanceTimersByTimeAsync(AGAIN * 4);

    expect(failed).toEqual([1, 2, 3]);
    expect(told.filter((count) => count === 0)).toHaveLength(1);
    expect(server.asked.filter((url) => url.pathname === path)).toHaveLength(4);
    expect(heard.liveness).toEqual(["live", "silent", "silent", "silent", "live"]);
    expect([heard.jobs.length, heard.tools.length, heard.projects.length]).toEqual([1, 1, 1]);
  },
);

test("the changes heard while the jobs are asked again are applied on top of the list answered", async () => {
  let jobsCalls = 0;
  let release: (response: Response) => void = () => {};
  serve((url) => {
    if (url.pathname === "/api/jobs") {
      jobsCalls += 1;
      if (jobsCalls === 1) {
        return answer({ error: "the list cannot be read" }, 500);
      }
      return new Promise<Response>((resolve) => {
        release = resolve;
      });
    }
    return answer(url.pathname === "/api/tools" ? { tools: [tool()] } : projects());
  });
  const [listener, heard] = listening();
  follow(listener);
  const stream = FakeSource.last();
  stream.emit("open");
  await vi.advanceTimersByTimeAsync(0);

  await vi.advanceTimersByTimeAsync(AGAIN);
  stream.emit("job", job({ state: "done" }));
  const early = heard.jobs.length;
  release(answer({ jobs: [job({ state: "running" })] }));
  await vi.advanceTimersByTimeAsync(0);

  expect(early).toBe(0);
  expect(heard.jobs).toEqual([[job({ state: "done" })]]);
});

test("the tools are waited for 75 s, as a check is, and then asked again", async () => {
  const slow = new Map<string, number>();
  serve((url, init) => {
    if (url.pathname !== "/api/tools") {
      return answer({ jobs: [], ...projects() });
    }
    return new Promise<Response>((resolve, reject) => {
      const nth = (slow.get("tools") ?? 0) + 1;
      slow.set("tools", nth);
      if (nth === 2) {
        setTimeout(() => resolve(answer({ tools: [tool()] })), 60_000);
      }
      init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    });
  });
  const [listener, heard] = listening();
  follow(listener);
  FakeSource.last().emit("open");

  await pinged(LONG - 1);
  const waiting = [...heard.liveness];
  await pinged(1 + AGAIN + 60_000);

  expect(waiting).toEqual(["live"]);
  expect(slow.get("tools")).toBe(2);
  expect(heard.liveness).toEqual(["live", "silent", "live"]);
  expect(heard.tools).toEqual([[tool()]]);
  expect(FakeSource.made).toHaveLength(1);
});

test("the tools are asked again on request, not while they are on their way, and not once the page stopped following", async () => {
  let release: () => void = () => {};
  const answering = serve(async (url) => {
    if (url.pathname === "/api/tools") {
      await new Promise<void>((resolve) => {
        release = resolve;
      });
      return answer({ tools: [tool({ version: "1.3" })] });
    }
    return answer(url.pathname === "/api/jobs" ? { jobs: [] } : projects());
  });
  const [listener, heard] = listening();
  const following = follow(listener);
  FakeSource.last().emit("open");
  const tools = asks("/api/tools", answering);

  following.tools();
  const during = tools();
  release();
  await vi.advanceTimersByTimeAsync(0);
  following.tools();
  const again = tools();
  release();
  await vi.advanceTimersByTimeAsync(0);
  following.stop();
  following.tools();

  expect([during, again, tools()]).toEqual([1, 2, 2]);
  expect(heard.tools).toEqual([[tool({ version: "1.3" })], [tool({ version: "1.3" })]]);
});

test("a read asked again is not asked once more while it is on its way", async () => {
  // The tools are refused once, then answered after 10 s; the jobs are
  // refused each time, so the loop goes on every 2 s.
  let tools = 0;
  serve((url) => {
    if (url.pathname === "/api/tools") {
      tools += 1;
      return tools === 1
        ? answer({ error: "x" }, 503)
        : new Promise<Response>((resolve) => {
            setTimeout(() => resolve(answer({ tools: [tool()] })), 10_000);
          });
    }
    return url.pathname === "/api/jobs" ? answer({ error: "x" }, 500) : answer(projects());
  });
  const [listener, heard] = listening();
  follow(listener);
  FakeSource.last().emit("open");

  await vi.advanceTimersByTimeAsync(AGAIN + 9_000);
  const before = tools;
  await vi.advanceTimersByTimeAsync(AGAIN);

  expect(before).toBe(2);
  expect(tools).toBe(2);
  expect(heard.tools).toEqual([[tool()]]);
});

test("while a read is not answered the dot says so, through the stream's open and its break", async () => {
  const server = failing("/api/tools", () => answer({ error: "x" }, 503));
  const [listener, heard] = listening();
  follow(listener);
  await vi.advanceTimersByTimeAsync(0);

  FakeSource.last().emit("open");
  FakeSource.last().emit("error");
  server.answer();
  await vi.advanceTimersByTimeAsync(AGAIN);
  const back = [...heard.liveness];
  FakeSource.last().emit("open");

  expect(back).toEqual(["silent", "silent", "silent", "reconnecting"]);
  expect(heard.liveness.at(-1)).toBe("live");
});

test("a hidden tab asks a read not answered again every 15 s, and is live once it is answered", async () => {
  hide(true);
  const server = failing("/api/projects", () => answer({ error: "x" }, 503));
  const [listener, heard] = listening();
  follow(listener);

  const failed = await counted([HIDDEN - 1, 1, HIDDEN], asks("/api/projects", server.asked));
  server.answer();
  await vi.advanceTimersByTimeAsync(HIDDEN);

  expect(failed).toEqual([1, 2, 3]);
  expect(heard.liveness).toEqual(["silent", "silent", "silent", "live"]);
  expect(heard.projects).toHaveLength(1);
  expect(FakeSource.made).toHaveLength(0);
});

test("a read asked again and answered 401 ends all asking", async () => {
  let status = 503;
  const told = serve((url) =>
    url.pathname === "/api/projects" ? answer({ error: "x" }, status) : answer({ jobs: [], tools: [] }),
  );
  const [listener, heard] = listening();
  follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);

  status = 401;
  await vi.advanceTimersByTimeAsync(AGAIN);
  const asks = told.length;
  await vi.advanceTimersByTimeAsync(HIDDEN * 2);

  expect(told).toHaveLength(asks);
  expect(heard.liveness).toEqual(["live", "silent", "out"]);
  expect(FakeSource.last().closed).toBe(true);
});

test("a tab one read finds not let in asks nothing more, whatever the others answer", async () => {
  hide(true);
  const told = serve((url) =>
    url.pathname === "/api/tools" ? answer({ error: "x" }, 401) : answer({ jobs: [job()], ...projects() }),
  );
  const [listener, heard] = listening();
  follow(listener);

  await vi.advanceTimersByTimeAsync(HIDDEN * 2);
  hide(false);
  await vi.advanceTimersByTimeAsync(AGAIN * 2);

  expect(told.map((url) => url.pathname)).toEqual(["/api/jobs", "/api/tools", "/api/projects"]);
  expect(heard.liveness).toEqual(["out"]);
  expect(FakeSource.made).toHaveLength(0);
});

test("a tab the page finds not let in stops following at once", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);
  await vi.advanceTimersByTimeAsync(0);
  asked.length = 0;

  following.out();
  await vi.advanceTimersByTimeAsync(HIDDEN * 2);

  expect(FakeSource.last().closed).toBe(true);
  expect(heard.liveness).toEqual(["out"]);
  expect(asked).toHaveLength(0);
});

test("an answer that comes after the tab was found not let in changes nothing", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);
  const release = holding();
  FakeSource.last().emit("open");

  following.out();
  await release();

  expect(heard.jobs).toEqual([]);
  expect(heard.liveness).toEqual(["live", "out"]);
});

test("an ask that a newer one has overtaken changes nothing when it ends", async () => {
  const [listener, heard] = listening();
  follow(listener);
  await vi.advanceTimersByTimeAsync(0);
  let calls = 0;
  vi.stubGlobal("fetch", (path: string, init?: RequestInit) => {
    calls += 1;
    if (calls === 1) {
      return new Promise((_, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      });
    }
    if (path === "/api/jobs") {
      return Promise.resolve(answer({ jobs: [job()] }));
    }
    return Promise.resolve(answer(path === "/api/tools" ? { tools: [tool()] } : projects()));
  });

  FakeSource.last().emit("error");
  await vi.advanceTimersByTimeAsync(AGAIN + 3_000);
  hide(true);
  hide(false);
  await vi.advanceTimersByTimeAsync(0);
  const live = FakeSource.last();
  live.emit("open");
  await vi.advanceTimersByTimeAsync(HIDDEN);

  expect(heard.liveness).toEqual(["reconnecting", "live"]);
  expect(live.closed).toBe(false);
  expect(FakeSource.made).toHaveLength(2);
});

test("a read of the tools or the projects that a newer one has replaced changes nothing", async () => {
  // The first read of each is answered last, with what the server held first.
  const slow: (() => void)[] = [];
  const calls = new Map<string, number>();
  serve(async (url) => {
    const nth = (calls.get(url.pathname) ?? 0) + 1;
    calls.set(url.pathname, nth);
    if (url.pathname === "/api/jobs") {
      return answer({ jobs: [] });
    }
    const version = nth === 1 ? "1.2" : "1.3";
    if (nth === 1) {
      await new Promise<void>((resolve) => slow.push(resolve));
    }
    return url.pathname === "/api/tools"
      ? answer({ tools: [tool({ version })] })
      : answer(projects({ refused: { old: version } }));
  });
  const [listener, heard] = listening();
  follow(listener);

  FakeSource.last().emit("error");
  await vi.advanceTimersByTimeAsync(AGAIN);
  for (const resolve of slow) {
    resolve();
  }
  await vi.advanceTimersByTimeAsync(0);

  expect(heard.tools).toEqual([[tool({ version: "1.3" })]]);
  expect(heard.projects).toEqual([projects({ refused: { old: "1.3" } })]);
});

test("a hidden tab lets go of the stream and asks every 15 s; shown, it follows again", async () => {
  const [listener, heard] = listening();
  follow(listener);
  const first = FakeSource.last();
  first.emit("open");
  await vi.advanceTimersByTimeAsync(0);
  asked.length = 0;

  hide(true);
  const counts = await counted([HIDDEN - 1, 1, HIDDEN - 1, 1], () => paths().length);
  const hiddenAsks = paths();
  hide(false);
  await vi.advanceTimersByTimeAsync(0);

  expect(first.closed).toBe(true);
  expect(counts).toEqual([0, 1, 1, 2]);
  expect(HIDDEN).toBe(15_000);
  expect(hiddenAsks).toEqual(["/api/jobs", "/api/jobs"]);
  expect(paths().slice(2)).toEqual(["/api/jobs", "/api/tools", "/api/projects"]);
  expect(heard.jobs).toHaveLength(4);
  expect(FakeSource.made).toHaveLength(2);
});

test("the jobs asked for while a stream was open change nothing once it is let go", async () => {
  const [listener, heard] = listening();
  follow(listener);
  const release = holding();
  FakeSource.last().emit("open");

  hide(true);
  await release();

  expect(heard.jobs).toEqual([]);
});

test("a hidden tab whose server does not answer goes on asking every 15 s", async () => {
  const [listener, heard] = listening();
  follow(listener);
  status = 503;

  hide(true);
  const counts = await counted([HIDDEN - 1, 1, HIDDEN - 1, 1], asks("/api/jobs"));

  expect(counts).toEqual([0, 1, 1, 2]);
  expect(heard.liveness).toEqual(["silent", "silent"]);
});

test("a tab opened hidden reads the jobs at once and every 15 s, and opens no stream until shown", async () => {
  hide(true);
  const [listener, heard] = listening();
  follow(listener);

  await vi.advanceTimersByTimeAsync(0);
  const first = paths();
  const counts = await counted([HIDDEN - 1, 1], asks("/api/jobs"));

  expect(first).toEqual(["/api/jobs", "/api/tools", "/api/projects"]);
  expect(counts).toEqual([1, 2]);
  expect(FakeSource.made).toHaveLength(0);
  expect(heard.jobs).toHaveLength(2);
});

test("an answer that comes after the page stopped following changes nothing", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);

  hide(true);
  hide(false);
  following.stop();
  await vi.advanceTimersByTimeAsync(0);

  expect(heard.jobs).toHaveLength(0);
  expect(heard.tools).toHaveLength(0);
  expect(FakeSource.made).toHaveLength(1);
});

test("a read of the open screen not answered shows the band and is asked again at the loop's pace; once settled the dot is live", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  let again = 0;
  const ask = () => {
    again += 1;
  };

  following.missed("job", ask);
  const band = [...heard.liveness];
  await vi.advanceTimersByTimeAsync(AGAIN - 1);
  const waited = again;
  await vi.advanceTimersByTimeAsync(1);
  const once = again;
  following.missed("job", ask);
  await vi.advanceTimersByTimeAsync(AGAIN);
  following.settled("job");
  following.settled("job");
  await vi.advanceTimersByTimeAsync(AGAIN * 3);

  expect(band).toEqual(["live", "silent"]);
  expect([waited, once, again]).toEqual([0, 1, 2]);
  expect(heard.liveness).toEqual(["live", "silent", "silent", "live"]);
});

test("while a read of the open screen is not answered, the page is told the server does not answer through the stream's break and its open", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);
  following.missed("job", () => {});

  FakeSource.last().emit("error");
  await vi.advanceTimersByTimeAsync(AGAIN);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  following.settled("job");

  expect(heard.liveness).toEqual(["silent", "silent", "silent", "live"]);
});

test("the dot is live again only once every read is answered, the page's own and the screen's", async () => {
  let tools = 0;
  serve((url) => {
    if (url.pathname === "/api/tools") {
      tools += 1;
      return tools === 1 ? answer({ error: "x" }, 503) : answer({ tools: [tool()] });
    }
    return answer(url.pathname === "/api/jobs" ? { jobs: [] } : projects());
  });
  const [listener, heard] = listening();
  const following = follow(listener);
  FakeSource.last().emit("open");
  following.missed("job", () => {});
  following.missed("log", () => {});
  await vi.advanceTimersByTimeAsync(AGAIN);
  const toolsIn = [...heard.liveness];
  following.settled("job");
  const one = [...heard.liveness];
  following.settled("log");

  expect(tools).toBe(2);
  expect(toolsIn).toEqual(["live", "silent", "silent", "silent"]);
  expect(one).toEqual(toolsIn);
  expect(heard.liveness).toEqual([...toolsIn, "live"]);
});

test("a read of the open screen not answered is asked again once the tab, hidden and shown before its wait, follows the stream", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  // The screen's read, asked again, is not answered either.
  let again = 0;
  const ask = () => {
    again += 1;
    following.missed("job", ask);
  };
  following.missed("job", ask);

  await vi.advanceTimersByTimeAsync(500);
  hide(true);
  await vi.advanceTimersByTimeAsync(1_000);
  hide(false);
  await vi.advanceTimersByTimeAsync(0);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  const opened = again;
  FakeSource.last().emit("ping", {});
  await vi.advanceTimersByTimeAsync(AGAIN);
  const once = again;
  await pinged(AGAIN * 2);

  expect(FakeSource.made).toHaveLength(2);
  expect([opened, once]).toEqual([0, 1]);
  expect(again).toBe(3);
  expect(heard.liveness.at(-1)).toBe("silent");
});

test("a read of the open screen missed while the tab was hidden is asked again once the tab is shown and follows the stream", async () => {
  const [listener] = listening();
  const following = follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  hide(true);
  await vi.advanceTimersByTimeAsync(1_000);
  let again = 0;
  const ask = () => {
    again += 1;
    following.missed("job", ask);
  };
  following.missed("job", ask);

  await vi.advanceTimersByTimeAsync(HIDDEN - 5_000);
  hide(false);
  await vi.advanceTimersByTimeAsync(0);
  FakeSource.last().emit("open");
  await pinged(AGAIN);
  following.settled("job");
  const settled = again;
  await pinged(AGAIN * 3);

  expect(settled).toBe(1);
  expect(again).toBe(1);
});

test("a read of the open screen missed or settled once the page stopped following changes nothing", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);
  following.missed("job", () => {});
  following.stop();
  let again = 0;

  following.missed("log", () => {
    again += 1;
  });
  following.settled("job");
  await vi.advanceTimersByTimeAsync(AGAIN * 2);

  expect(heard.liveness).toEqual(["silent"]);
  expect(again).toBe(0);
});

test("projects the page read or wrote are the projects, and a read of them on its way changes nothing", async () => {
  let release: () => void = () => {};
  serve(async (url) => {
    if (url.pathname === "/api/projects") {
      await new Promise<void>((resolve) => {
        release = resolve;
      });
      return answer(projects({ refused: { old: "no JSON document" } }));
    }
    return answer(url.pathname === "/api/jobs" ? { jobs: [] } : { tools: [tool()] });
  });
  const [listener, heard] = listening();
  const following = follow(listener);
  FakeSource.last().emit("open");
  const written = projects({ refused: { broken: "no JSON document" } });

  following.projects(written);
  release();
  await vi.advanceTimersByTimeAsync(0);
  following.stop();
  following.projects(projects());

  expect(heard.projects).toEqual([written]);
});

test("projects the page read settle a read of them that was not answered, and it is not asked again", async () => {
  const server = failing("/api/projects", () => answer({ error: "x" }, 503));
  const [listener, heard] = listening();
  const following = follow(listener);
  FakeSource.last().emit("open");
  await vi.advanceTimersByTimeAsync(0);
  const before = heard.liveness.at(-1);
  const projected = asks("/api/projects", server.asked);
  const asked = projected();

  following.projects(projects());
  await vi.advanceTimersByTimeAsync(AGAIN * 2);

  expect([before, heard.liveness.at(-1)]).toEqual(["silent", "live"]);
  expect(projected()).toBe(asked);
  expect(heard.projects).toEqual([projects()]);
});

test("a stream event heard while an earlier jobs read failed does not overwrite a fresher jobs retry", async () => {
  let jobsCalls = 0;
  serve((url) => {
    if (url.pathname === "/api/jobs") {
      jobsCalls += 1;
      return jobsCalls === 1
        ? answer({ error: "busy" }, 503)
        : answer({ jobs: [job({ id: "j1", state: "running", log_size: 900 })] });
    }
    return answer(url.pathname === "/api/tools" ? { tools: [tool()] } : projects());
  });
  const [listener, heard] = listening();
  follow(listener);
  const stream = FakeSource.last();
  stream.emit("open");
  stream.emit("job", job({ id: "j1", state: "running", log_size: 100 }));
  await vi.advanceTimersByTimeAsync(0);
  stream.emit("job", job({ id: "j1", state: "running", log_size: 200 }));

  await vi.advanceTimersByTimeAsync(AGAIN);

  expect(jobsCalls).toBe(2);
  expect(heard.jobs.at(-1)).toEqual([job({ id: "j1", state: "running", log_size: 900 })]);
});

test("late events on a closed or stopped EventSource are ignored", async () => {
  const [listener, heard] = listening();
  const following = follow(listener);
  const first = FakeSource.last();
  first.emit("open");
  await vi.advanceTimersByTimeAsync(0);

  first.emit("error");
  const afterError = { liveness: heard.liveness.length, jobs: heard.jobs.length };
  first.deliver("open");
  first.deliver("job", job({ id: "late", state: "done" }));
  first.deliver("deleted", { id: job().id });
  first.deliver("ping", {});
  first.deliver("error");

  expect({ liveness: heard.liveness.length, jobs: heard.jobs.length }).toEqual(afterError);

  await vi.advanceTimersByTimeAsync(AGAIN);
  const second = FakeSource.last();
  second.emit("open");
  await vi.advanceTimersByTimeAsync(0);
  following.stop();
  const afterStop = { liveness: heard.liveness.length, jobs: heard.jobs.length };
  second.deliver("job", job({ id: "after-stop", state: "done" }));
  second.deliver("error");

  expect({ liveness: heard.liveness.length, jobs: heard.jobs.length }).toEqual(afterStop);
});
