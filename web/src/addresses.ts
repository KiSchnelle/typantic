// An AI program's addresses as Tools shows them, and the copy of one.
//
// An address is http://127.0.0.1, then the browser's port, then
// /mcp/NAME/KEY: only the port is taken from the browser, and the host is
// always 127.0.0.1, since localhost may lead first to ::1, where another
// account may listen. Where the browser's port is the server's, one address
// serves both machines; otherwise a second, with the server's port, serves an
// AI program on the server's machine, where the browser's port would reach
// whoever holds it there.

import type { PageData } from "./types.ts";

// The parts of an address as Tools shows it: the origin, which never breaks,
// then `mcp/`, then the name and its slash, which breaks anywhere where it
// must; the key is shown as `key hidden`.
export type Shown = { origin: string; name: string };

// One address of a row: the words over it, its whole text, its parts as
// shown, and the names heard for its Copy and for the box that shows it.
export type Address = {
  label: string;
  text: string;
  shown: Shown;
  copy: string;
  box: string;
};

// The origin of an address at a port; a browser address without a port gives
// one without it.
function origin(port: string): string {
  return port === "" ? "http://127.0.0.1/" : `http://127.0.0.1:${port}/`;
}

function at(port: string, name: string, key: string): { text: string; shown: Shown } {
  const start = origin(port);
  return { text: `${start}mcp/${name}/${key}`, shown: { origin: start, name: `${name}/` } };
}

// The browser's port as a number: a browser address without one is at 80.
function numbered(port: string): number {
  return port === "" ? 80 : Number(port);
}

// A row's addresses, from the browser's port (`location.port`), the page's
// port and machine, and the AI program's name and key: one where the
// browser's port is the server's, else two, the second at the server's port.
export function addresses(browser: string, page: Pick<PageData, "port" | "machine">, name: string, key: string): Address[] {
  const here = at(browser, name, key);
  if (numbered(browser) === page.port) {
    return [{ label: "MCP server address", ...here, copy: `Copy ${name}'s address`, box: `${name}'s address` }];
  }
  const there = `for ${page.machine}`;
  return [
    {
      label: "MCP server address, for an AI program on this computer",
      ...here,
      copy: `Copy ${name}'s address`,
      box: `${name}'s address`,
    },
    {
      label: `For one on ${page.machine}`,
      ...at(String(page.port), name, key),
      copy: `Copy ${name}'s address ${there}`,
      box: `${name}'s address ${there}`,
    },
  ];
}

// Write a text into the clipboard: whether the browser took it. A browser
// without a clipboard, or one that refuses the write, takes nothing.
export async function copy(text: string): Promise<boolean> {
  const clipboard: Clipboard | undefined = navigator.clipboard;
  if (clipboard === undefined) {
    return false;
  }
  try {
    await clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}
