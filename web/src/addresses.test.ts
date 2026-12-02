import { expect, test } from "vitest";
import { clipboard } from "../test/server.ts";
import { addresses, copy } from "./addresses.ts";

const PAGE = { port: 8800, machine: "login1.cluster.example" };
const KEY = "Hq3vR8mWbT2nYx0sPq4Lc7Ja";

test("at the server's own port a row has one address, always at 127.0.0.1, its key whole and its parts as shown", () => {
  expect(addresses("8800", PAGE, "helper", KEY)).toEqual([
    {
      label: "MCP server address",
      text: `http://127.0.0.1:8800/mcp/helper/${KEY}`,
      shown: { origin: "http://127.0.0.1:8800/", name: "helper/" },
      copy: "Copy helper's address",
      box: "helper's address",
    },
  ]);
});

test("at another port a row has two: the first at the browser's port, the second at the server's for its machine", () => {
  expect(addresses("9000", PAGE, "helper", KEY)).toEqual([
    {
      label: "MCP server address, for an AI program on this computer",
      text: `http://127.0.0.1:9000/mcp/helper/${KEY}`,
      shown: { origin: "http://127.0.0.1:9000/", name: "helper/" },
      copy: "Copy helper's address",
      box: "helper's address",
    },
    {
      label: "For one on login1.cluster.example",
      text: `http://127.0.0.1:8800/mcp/helper/${KEY}`,
      shown: { origin: "http://127.0.0.1:8800/", name: "helper/" },
      copy: "Copy helper's address for login1.cluster.example",
      box: "helper's address for login1.cluster.example",
    },
  ]);
});

test("a browser address without a port gives an address without one, which is at port 80", () => {
  const away = addresses("", PAGE, "helper", KEY);
  const home = addresses("", { ...PAGE, port: 80 }, "helper", KEY);

  expect(away.map((each) => each.text)).toEqual([
    `http://127.0.0.1/mcp/helper/${KEY}`,
    `http://127.0.0.1:8800/mcp/helper/${KEY}`,
  ]);
  expect(away[0]!.shown.origin).toBe("http://127.0.0.1/");
  expect(home.map((each) => [each.label, each.text])).toEqual([
    ["MCP server address", `http://127.0.0.1/mcp/helper/${KEY}`],
  ]);
});

test("a copy is taken where the browser writes it, and not where it has no clipboard or refuses the write", async () => {
  const written = clipboard(async () => {});
  const took = await copy("http://127.0.0.1:8800/mcp/helper/x");
  clipboard(null);
  const without = await copy("y");
  clipboard(async () => {
    throw new DOMException("Write permission denied.", "NotAllowedError");
  });
  const refused = await copy("z");

  expect([took, without, refused]).toEqual([true, false, false]);
  expect(written).toEqual(["http://127.0.0.1:8800/mcp/helper/x"]);
});

test("of an address's parts only its text holds the key: its words, its parts as shown and its names hold none", () => {
  const all = [...addresses("8800", PAGE, "helper", KEY), ...addresses("9000", PAGE, "helper", KEY)];

  expect(all.map((each) => each.text.endsWith(`/mcp/helper/${KEY}`))).toEqual([true, true, true]);
  expect(all.map(({ text: _, ...rest }) => JSON.stringify(rest).includes(KEY))).toEqual([false, false, false]);
});
