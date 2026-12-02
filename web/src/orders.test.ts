// The loop of live.ts under random orders of events, against a modelled
// server. The server holds the jobs and changes them; each of its streams
// listens before it says it is open, then tells each change late but in order,
// and pings 15 s after the last thing it told; a read is answered late,
// refused, answered with no JSON or not at all; streams break, go silent as
// over a tunnel that died, or never say they are open, and the tab is hidden
// and shown. After each step at most one stream is open, none while the tab is
// hidden, and none the page has heard nothing from for longer than its bound.
// Once things are quiet the page shows what the server holds under a live dot.
// Once the page stops, or a 401 lets the tab out, nothing more is asked or
// told and no timer is left. Each order is drawn from a seed fixed here; a
// problem names the ending and the seed, and `order` given those two draws the
// same order again.

import { isDeepStrictEqual } from "node:util";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { answer, FakeSource, hide, job, projects, serve, streams, tool } from "../test/server.ts";
import { LONG } from "./api.ts";
import { follow, type Following, HIDDEN, type Liveness, OPENING, SILENCE } from "./live.ts";
import { STATES, type Summary } from "./types.ts";

// Each ending is drawn from the seeds 1 to SEEDS: the three endings' orders
// run in about five seconds.
const SEEDS = 800;

// A random source that a seed fixes (mulberry32): the same seed draws the
// same numbers, each in [0, 1).
function drawn(seed: number): () => number {
  let state = seed;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 2 ** 32;
  };
}

// The server pings a stream 15 s after the last thing it told it.
const PING = 15_000;

// A stream the server holds: whether it listens yet, and when the last thing
// it tells reaches the page, so that what it tells comes in order; its next
// ping; when it was made, and when the page last heard from it.
type Wire = {
  source: FakeSource;
  listening: boolean;
  last: number;
  ping: ReturnType<typeof setTimeout> | undefined;
  made: number;
  heard: number | null;
};

type Server = {
  asked: URL[];
  // Every stream the page opened, in order.
  wires: Wire[];
  // Whether reads and streams fail at random.
  troubled: boolean;
  // Whether every read is answered 401 and every stream refused, as by a
  // server started again with another token.
  refusing: boolean;
  // The jobs, newest first, as a list of them answers.
  listed(): Summary[];
  // A job added, changed or deleted, and told by each stream that listens.
  change(): void;
  // Every stream that listens breaks.
  sever(): void;
  // Every stream that listens goes silent: nothing more reaches the page, not
  // even a break.
  mute(): void;
};

function modelled(draw: () => number): Server {
  const pick = (below: number) => Math.floor(draw() * below);
  const pause = (wait: number) => new Promise<void>((resolve) => setTimeout(resolve, wait));
  const store = new Map<string, Summary>();
  const wires: Wire[] = [];
  let made = 0;
  const launched = () => {
    const summary = job({ id: `20261119-14${String(made).padStart(4, "0")}-aaaa`, state: "queued" });
    made += 1;
    store.set(summary.id, summary);
    return summary;
  };
  for (let count = 0; count < 3; count += 1) {
    launched();
  }

  // What a stream says reaches the page, where the page still holds it.
  function say(wire: Wire, kind: string, data?: unknown): void {
    if (!wire.source.closed) {
      wire.heard = Date.now();
      wire.source.emit(kind, data);
    }
  }

  // The stream's next ping, 15 s from now. What it told before reaches the
  // page within 3 s, so the ping comes after it.
  function pinging(wire: Wire): void {
    clearTimeout(wire.ping);
    wire.ping = setTimeout(() => {
      say(wire, "ping", {});
      pinging(wire);
    }, PING);
  }

  // The stream tells nothing more and sends no more pings.
  function hush(wire: Wire): void {
    wire.listening = false;
    clearTimeout(wire.ping);
  }

  function tell(kind: string, data: unknown): void {
    for (const wire of wires) {
      if (wire.listening && !wire.source.closed) {
        wire.last = Math.max(Date.now() + pick(3_000), wire.last);
        setTimeout(() => say(wire, kind, data), wire.last - Date.now());
        pinging(wire);
      }
    }
  }

  const server: Server = {
    asked: [],
    wires,
    troubled: true,
    refusing: false,
    listed: () => [...store.values()].sort((a, b) => (a.id < b.id ? 1 : -1)),
    change() {
      const ids = [...store.keys()];
      const roll = draw();
      if (roll < 0.3 || ids.length === 0) {
        tell("job", launched());
        return;
      }
      const id = ids[pick(ids.length)];
      if (roll < 0.8) {
        const summary = {
          ...(store.get(id) as Summary),
          state: STATES[pick(STATES.length)],
          message: `m${pick(1_000)}`,
        };
        store.set(id, summary);
        tell("job", summary);
      } else {
        store.delete(id);
        tell("deleted", { id });
      }
    },
    sever() {
      for (const wire of wires) {
        if (wire.listening && !wire.source.closed) {
          hush(wire);
          wire.source.emit("error");
        }
      }
    },
    mute() {
      for (const wire of wires) {
        if (wire.listening && !wire.source.closed) {
          hush(wire);
        }
      }
    },
  };

  // A read is answered after a while; while the server is troubled, some are
  // refused, answered with no JSON, or not answered until the page gives up.
  async function reply(url: URL): Promise<Response> {
    await pause(pick(2_000));
    if (server.refusing) {
      return answer({ error: "not let in" }, 401);
    }
    const roll = server.troubled ? draw() : 1;
    if (roll < 0.05) {
      return answer({ error: "the server is stopping" }, 503);
    }
    if (roll < 0.08) {
      return new Response("Internal Server Error", { status: 500 });
    }
    if (roll < 0.11) {
      return new Promise<Response>(() => {});
    }
    const answered = answer(
      url.pathname === "/api/jobs"
        ? { jobs: server.listed() }
        : url.pathname === "/api/tools"
          ? { tools: [tool()] }
          : projects(),
    );
    await pause(pick(2_000));
    return answered;
  }

  server.asked = serve((url, init) =>
    Promise.race([
      reply(url),
      new Promise<Response>((_, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      }),
    ]),
  );

  // A stream listens after a while, then says it is open; while the server is
  // troubled, some break before they listen, and some never answer at all.
  // Closed by the page, it sends no more pings.
  class Wired extends FakeSource {
    private readonly wire: Wire;

    constructor(url: string) {
      super(url);
      const wire: Wire = { source: this, listening: false, last: 0, ping: undefined, made: Date.now(), heard: null };
      this.wire = wire;
      wires.push(wire);
      setTimeout(() => {
        if (this.closed) {
          return;
        }
        const roll = server.troubled ? draw() : 1;
        if (server.refusing || roll < 0.1) {
          this.emit("error");
          return;
        }
        if (roll < 0.15) {
          return;
        }
        wire.listening = true;
        wire.last = Date.now() + pick(300);
        setTimeout(() => say(wire, "open"), wire.last - Date.now());
        pinging(wire);
      }, pick(500));
    }

    close(): void {
      super.close();
      hush(this.wire);
    }
  }
  vi.stubGlobal("EventSource", Wired);
  return server;
}

type Ending = "quiet" | "stopped" | "out";

let following: Following | null = null;

function open(): number {
  return FakeSource.made.filter((source) => !source.closed).length;
}

// The order drawn from `seed`, ending as `ending` says: quiet, then stopped;
// stopped on the way; or let out by a 401 on the way. What went wrong, in
// words.
async function order(seed: number, ending: Ending): Promise<string[]> {
  const draw = drawn(seed);
  const pick = (below: number) => Math.floor(draw() * below);
  const problems: string[] = [];
  const wrong = (problem: string) => problems.push(`${ending} ${seed}: ${problem}`);
  vi.clearAllTimers();
  streams();
  const server = modelled(draw);
  // What had been asked and opened when the page stopped or the tab was let
  // out.
  const end: { asks: number; streams: number }[] = [];
  const ended = () => end.push({ asks: server.asked.length, streams: FakeSource.made.length });
  const told = (what: string) => {
    if (end.length > 0) {
      wrong(`${what} after the end`);
    }
  };
  let hidden = draw() < 0.3;
  hide(hidden);
  // The tab hidden or shown, as a browser tells it: only where that changes.
  const turn = (to: boolean) => {
    if (to !== hidden) {
      hidden = to;
      hide(to);
    }
  };
  const dots: Liveness[] = [];
  let shown: Summary[] | null = null;
  const begun = follow({
    liveness: (state) => {
      told(`the dot ${state}`);
      dots.push(state);
      if (state === "out") {
        ended();
      }
    },
    jobs: (list) => {
      told("the jobs");
      shown = list;
    },
    tools: () => told("the tools"),
    projects: () => told("the projects"),
    back: () => told("the server back"),
  });
  following = begun;
  const stopped = () => {
    begun.stop();
    ended();
  };

  const steps = 30 + pick(80);
  const stopAt = ending === "stopped" ? pick(steps) : -1;
  const refusedAt = ending === "out" ? pick(steps) : -1;
  for (let step = 0; step < steps; step += 1) {
    if (step === stopAt) {
      stopped();
    }
    if (step === refusedAt) {
      server.refusing = true;
      server.sever();
    }
    const roll = draw();
    if (roll < 0.45) {
      server.change();
    } else if (roll < 0.6) {
      turn(!hidden);
    } else if (roll < 0.7) {
      server.sever();
    } else if (roll < 0.75) {
      server.mute();
    }
    await vi.advanceTimersByTimeAsync(pick(4_000));
    if (open() > 1) {
      wrong(`step ${step}: ${open()} streams are open`);
    }
    if (hidden && open() > 0) {
      wrong(`step ${step}: a hidden tab holds a stream`);
    }
    for (const wire of server.wires) {
      const since = Date.now() - (wire.heard ?? wire.made);
      if (!wire.source.closed && since >= (wire.heard === null ? OPENING : SILENCE)) {
        wrong(`step ${step}: a stream the page heard nothing from for ${since} ms is open`);
      }
    }
  }

  if (ending === "quiet") {
    server.troubled = false;
    turn(false);
    // Longer than a read waits for a tool, and its next ask.
    await vi.advanceTimersByTimeAsync(2 * LONG);
    if (open() !== 1) {
      wrong(`quiet: ${open()} streams are open`);
    }
    if (!isDeepStrictEqual(shown, server.listed())) {
      wrong("quiet: the jobs shown are not the server's");
    }
    if (dots.at(-1) !== "live") {
      wrong(`quiet: the dot says ${dots.at(-1)}`);
    }
    // The page's bound on the stream's silence, and the server's next ping.
    if (vi.getTimerCount() !== 2) {
      wrong(`quiet: ${vi.getTimerCount()} timers wait`);
    }
    server.change();
    server.change();
    await vi.advanceTimersByTimeAsync(5_000);
    if (!isDeepStrictEqual(shown, server.listed())) {
      wrong("quiet: a change the stream told is not shown");
    }
    turn(true);
    server.change();
    await vi.advanceTimersByTimeAsync(HIDDEN + 5_000);
    if (!isDeepStrictEqual(shown, server.listed())) {
      wrong("hidden: the jobs read are not shown");
    }
    if (open() !== 0 || vi.getTimerCount() !== 1) {
      wrong(`hidden: ${open()} streams are open and ${vi.getTimerCount()} timers wait`);
    }
    stopped();
  }

  // After the end the tab is hidden and shown again, and still asks nothing.
  await vi.advanceTimersByTimeAsync(2 * LONG);
  turn(true);
  turn(false);
  await vi.advanceTimersByTimeAsync(2 * LONG);
  const [at] = end;
  if (at === undefined) {
    wrong(`the order does not end: the dot says ${dots.at(-1)}`);
  } else if (server.asked.length !== at.asks || FakeSource.made.length !== at.streams) {
    const asks = server.asked.length - at.asks;
    wrong(`${asks} asks and ${FakeSource.made.length - at.streams} streams after the end`);
  }
  if (open() !== 0 || vi.getTimerCount() !== 0) {
    wrong(`after the end: ${open()} streams are open and ${vi.getTimerCount()} timers wait`);
  }
  const outs = dots.filter((state) => state === "out").length;
  if (outs !== (ending === "out" ? 1 : 0)) {
    wrong(`the dot says out ${outs} times`);
  }
  following = null;
  return problems;
}

async function orders(ending: Ending): Promise<string[]> {
  const problems: string[] = [];
  for (let seed = 1; seed <= SEEDS; seed += 1) {
    problems.push(...(await order(seed, ending)));
  }
  return problems;
}

beforeEach(() => {
  vi.useFakeTimers();
  hide(false);
});

afterEach(() => {
  following?.stop();
  following = null;
  vi.useRealTimers();
  vi.unstubAllGlobals();
  hide(false);
});

test("in random orders one stream at most is open and none while hidden, and once quiet the server's jobs show under a live dot", async () => {
  expect(await orders("quiet")).toEqual([]);
}, 60_000);

test("random orders stopped on the way ask and tell nothing more", async () => {
  expect(await orders("stopped")).toEqual([]);
}, 60_000);

test("random orders that a 401 ends on the way ask and tell nothing more", async () => {
  expect(await orders("out")).toEqual([]);
}, 60_000);
