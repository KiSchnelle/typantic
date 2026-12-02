// The page's requests to the server, each bounded in time: 15 s, and 75 s for
// a request that waits for a tool or for a job to end. The browser sends the
// cookie with each; the page adds no header but the type of a body it sends.
// Every answer is one of four: the document (JSON, or a file's text where
// that is asked, up to the bytes asked), not let in (401), no answer (none, a
// 503, or no JSON), or a refusal with the server's sentence, the problems it
// lists, and what a launch would replace where that is why.

import type { Problem, Refused, Replaced } from "./types.ts";

export const WAIT = 15_000;
export const LONG = 75_000;

export type Answer<T> =
  | { kind: "ok"; value: T }
  | { kind: "out" }
  | { kind: "silent" }
  | { kind: "refused"; status: number; error: string; problems?: Problem[]; replaced?: Replaced[] };

// `read` reads the document of an answer that is not a refusal; a refusal's is
// JSON.
async function asked<T>(
  path: string,
  init: RequestInit,
  wait: number,
  read: (answer: Response) => Promise<unknown> = (answer) => answer.json(),
): Promise<Answer<T>> {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), wait);
  try {
    const answer = await fetch(path, { ...init, signal: stop.signal });
    if (answer.status === 401) {
      return { kind: "out" };
    }
    if (answer.status === 503) {
      return { kind: "silent" };
    }
    if (answer.ok) {
      return { kind: "ok", value: (await read(answer)) as T };
    }
    const refusal = (await answer.json()) as Partial<Refused> | null;
    const error = refusal?.error;
    const problems = refusal?.problems;
    const replaced = refusal?.replaced;
    return {
      kind: "refused",
      status: answer.status,
      error: typeof error === "string" ? error : `the server answered ${answer.status}`,
      ...(Array.isArray(problems) ? { problems } : {}),
      ...(Array.isArray(replaced) ? { replaced } : {}),
    };
  } catch {
    return { kind: "silent" };
  } finally {
    clearTimeout(timer);
  }
}

export function get<T>(path: string, wait = WAIT): Promise<Answer<T>> {
  return asked(path, {}, wait);
}

// A file's bytes read as UTF-8 text, at most `most` of them: null where it
// holds more, its read stopped once it took more.
export function text(path: string, most: number, wait = WAIT): Promise<Answer<string | null>> {
  return asked(path, {}, wait, (answer) => bounded(answer, most));
}

// An answer's body read piece by piece as UTF-8 text, until it is read or
// more than `most` bytes are taken: then the rest is not read, and it is null.
async function bounded(answer: Response, most: number): Promise<string | null> {
  if (answer.body === null) {
    return "";
  }
  const reader = answer.body.getReader();
  const decoder = new TextDecoder();
  let taken = 0;
  let read = "";
  for (;;) {
    const piece = await reader.read();
    if (piece.done) {
      return read + decoder.decode();
    }
    taken += piece.value.byteLength;
    if (taken > most) {
      await reader.cancel();
      return null;
    }
    read += decoder.decode(piece.value, { stream: true });
  }
}

// A JSON body, sent as written.
export function post<T>(path: string, body: string, wait = LONG): Promise<Answer<T>> {
  return asked(path, { method: "POST", headers: { "content-type": "application/json" }, body }, wait);
}

// A JSON body that replaces what the server holds at a path, sent as written.
export function put<T>(path: string, body: string, wait = WAIT): Promise<Answer<T>> {
  return asked(path, { method: "PUT", headers: { "content-type": "application/json" }, body }, wait);
}

// A request that changes something and sends no body: a stop, a delete.
export function act<T>(method: "POST" | "DELETE", path: string, wait = WAIT): Promise<Answer<T>> {
  return asked(path, { method }, wait);
}

