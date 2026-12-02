import { afterEach, expect, test, vi } from "vitest";
import { answer, serve } from "../test/server.ts";
import { act, get, LONG, post, put, text, WAIT } from "./api.ts";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test("an answer is the document it holds", async () => {
  const asked = serve(() => answer({ jobs: [] }));

  expect(await get("/api/jobs")).toEqual({ kind: "ok", value: { jobs: [] } });
  expect(asked.map((url) => url.pathname)).toEqual(["/api/jobs"]);
});

test("a 401 is a tab not let in, a 503 a server that does not answer", async () => {
  serve((url) => answer({ error: "no" }, url.pathname === "/a" ? 401 : 503));

  expect(await get("/a")).toEqual({ kind: "out" });
  expect(await get("/b")).toEqual({ kind: "silent" });
});

test("a refusal carries the server's sentence, or its status", async () => {
  serve((url) =>
    url.pathname === "/a" ? answer({ error: "no job is named 'x'" }, 404) : answer([1], 500),
  );

  expect(await get("/a")).toEqual({
    kind: "refused",
    status: 404,
    error: "no job is named 'x'",
  });
  expect(await get("/b")).toEqual({
    kind: "refused",
    status: 500,
    error: "the server answered 500",
  });
});

test("a refusal keeps the problems it lists, and one that lists none has none", async () => {
  const problems = [{ path: ["width"], kind: "greater_than_equal", message: "Input should be greater than or equal to 100" }];
  serve((url) =>
    url.pathname === "/a"
      ? answer({ error: "the tool refuses these settings", problems }, 422)
      : answer({ error: "no", problems: "none" }, 409),
  );

  const refused = await get("/a");
  const other = await get("/b");

  expect(refused).toEqual({ kind: "refused", status: 422, error: "the tool refuses these settings", problems });
  expect(other).toEqual({ kind: "refused", status: 409, error: "no" });
  expect("problems" in other).toBe(false);
});

test("a refusal keeps what a launch would replace, and one that lists none has none", async () => {
  const replaced = [{ kind: "file", setting: "out", path: "/data/out.png", said: "out: the file /data/out.png" }];
  serve((url) =>
    url.pathname === "/a"
      ? answer({ error: "the launch would replace what is there: out: the file /data/out.png", replaced }, 409)
      : answer({ error: "no", replaced: "none" }, 409),
  );

  const refused = await get("/a");
  const other = await get("/b");

  expect(refused).toEqual({
    kind: "refused",
    status: 409,
    error: "the launch would replace what is there: out: the file /data/out.png",
    replaced,
  });
  expect("replaced" in other).toBe(false);
});

test("no answer, or one that is no JSON, is a server that does not answer", async () => {
  serve((url) => {
    if (url.pathname === "/a") {
      throw new TypeError("Failed to fetch");
    }
    return new Response("<html>another program</html>", { status: 200 });
  });

  expect(await get("/a")).toEqual({ kind: "silent" });
  expect(await get("/b")).toEqual({ kind: "silent" });
});

test("a request is given up after its time", async () => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    (_path: string, init: RequestInit) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(new DOMException("aborted")));
      }),
  );

  const asked = get("/api/jobs", 50);
  await vi.advanceTimersByTimeAsync(50);

  expect(await asked).toEqual({ kind: "silent" });
});

test("a body is posted as written, typed as JSON", async () => {
  const sent: RequestInit[] = [];
  serve((_url, init) => {
    sent.push(init!);
    return answer({ ok: true, notices: [] });
  });

  expect(await post("/api/check", '{"given":{"width":1.0}}')).toEqual({
    kind: "ok",
    value: { ok: true, notices: [] },
  });
  expect(sent.map((init) => [init.method, new Headers(init.headers).get("content-type"), init.body])).toEqual([
    ["POST", "application/json", '{"given":{"width":1.0}}'],
  ]);
});

test("a body that replaces what the server holds is put as written, typed as JSON", async () => {
  const sent: RequestInit[] = [];
  serve((_url, init) => {
    sent.push(init!);
    return answer({ name: "holiday", project: {} });
  });

  expect(await put("/api/projects/holiday", '{"roots":[]}')).toEqual({
    kind: "ok",
    value: { name: "holiday", project: {} },
  });
  expect(sent.map((init) => [init.method, new Headers(init.headers).get("content-type"), init.body])).toEqual([
    ["PUT", "application/json", '{"roots":[]}'],
  ]);
});

test("a put waits 15 s, or as long as it is told", async () => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    (_path: string, init: RequestInit) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(new DOMException("aborted")));
      }),
  );
  const short = put("/api/projects/a", "{}");
  const long = put("/api/projects/b", "{}", LONG);
  let done = false;
  void long.then(() => {
    done = true;
  });

  await vi.advanceTimersByTimeAsync(WAIT);
  const first = await short;
  const waiting = !done;
  await vi.advanceTimersByTimeAsync(LONG - WAIT);

  expect([first, waiting, await long]).toEqual([{ kind: "silent" }, true, { kind: "silent" }]);
});

test("a request waits 15 s, and one that waits for a tool 75 s", async () => {
  vi.useFakeTimers();
  vi.stubGlobal(
    "fetch",
    (_path: string, init: RequestInit) =>
      new Promise((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(new DOMException("aborted")));
      }),
  );
  const read = get("/api/jobs");
  const checked = post("/api/check", "{}");

  await vi.advanceTimersByTimeAsync(WAIT);
  expect(await read).toEqual({ kind: "silent" });
  let done = false;
  void checked.then(() => {
    done = true;
  });
  await vi.advanceTimersByTimeAsync(LONG - WAIT - 1);
  expect(done).toBe(false);
  await vi.advanceTimersByTimeAsync(1);

  expect(await checked).toEqual({ kind: "silent" });
  expect([WAIT, LONG]).toEqual([15_000, 75_000]);
});

test("a stop or a delete is sent with its method and no body", async () => {
  const sent: RequestInit[] = [];
  serve((_url, init) => {
    sent.push(init!);
    return answer({ id: "x", left: [], note: null });
  });

  expect(await act("DELETE", "/api/jobs/x")).toEqual({ kind: "ok", value: { id: "x", left: [], note: null } });
  await act("POST", "/api/jobs/x/stop");
  expect(sent.map((init) => [init.method, init.body, init.headers])).toEqual([
    ["DELETE", undefined, undefined],
    ["POST", undefined, undefined],
  ]);
});

test("a file's text is read as text, whatever its type; a refusal and no answer as any other read", async () => {
  serve((url) => {
    if (url.pathname === "/a") {
      return new Response("<b>a</b>\n{not json", { status: 200, headers: { "content-type": "text/html" } });
    }
    return url.pathname === "/b" ? answer({ error: "a.txt cannot be read: Permission denied" }, 403) : answer({ error: "no" }, 503);
  });

  expect(await text("/a", 100)).toEqual({ kind: "ok", value: "<b>a</b>\n{not json" });
  expect(await text("/b", 100)).toEqual({ kind: "refused", status: 403, error: "a.txt cannot be read: Permission denied" });
  expect(await text("/c", 100)).toEqual({ kind: "silent" });
});

// A body of the pieces given, which counts the pieces read and whether the
// rest was let go.
function body(pieces: number[][]) {
  const held = { read: 0, cancelled: false };
  const stream = new ReadableStream<Uint8Array>(
    {
      pull(controller) {
        const piece = pieces[held.read];
        if (piece === undefined) {
          controller.close();
          return;
        }
        held.read += 1;
        controller.enqueue(new Uint8Array(piece));
      },
      cancel() {
        held.cancelled = true;
      },
    },
    { highWaterMark: 0 },
  );
  return { held, answer: new Response(stream, { status: 200 }) };
}

test("a file's text of the bytes asked or fewer is read whole, a character split between pieces included", async () => {
  const given = body([[0x61, 0xc3], [0xa9]]);
  serve(() => given.answer);

  expect(await text("/a", 3)).toEqual({ kind: "ok", value: "aé" });
  expect(given.held).toEqual({ read: 2, cancelled: false });
});

test("a file's text of more bytes than asked is no text, and its read stops once it took more", async () => {
  const given = body([[0x61, 0x62], [0x63, 0x64], [0x65, 0x66], [0x67]]);
  serve(() => given.answer);

  expect(await text("/a", 3)).toEqual({ kind: "ok", value: null });
  expect(given.held).toEqual({ read: 2, cancelled: true });
});

test("an answer without a body is an empty text", async () => {
  serve(() => new Response(null, { status: 200 }));

  expect(await text("/a", 3)).toEqual({ kind: "ok", value: "" });
});
