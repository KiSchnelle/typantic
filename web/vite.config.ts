import { existsSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

// The page is built into the package, beside the server that serves it: into
// the one folder under ../src that holds a server, named nowhere here.
const src = fileURLToPath(new URL("../src/", import.meta.url));
const found = readdirSync(src).filter((name) => existsSync(`${src}${name}/server`));
if (found.length !== 1) {
  throw new Error(`one package with a server is expected in ${src}: ${found}`);
}

// `npm run dev` serves index.html itself, so no server fills its slot: a
// stand-in names the development server instead.
const standIn: Plugin = {
  name: "stand-in data block",
  apply: "serve",
  transformIndexHtml: (html) =>
    html.replace(
      "<!-- server -->",
      '<script type="application/json" id="page">' +
        '{"name": "page", "version": "dev", "group": "page.apps", "machine": "npm run dev", "brand": null, "mark": "", "port": 8800, "ai_able": []}' +
        "</script>",
    ),
};

export default defineConfig({
  plugins: [react(), tailwindcss(), standIn],
  build: {
    outDir: `${src}${found[0]}/server/page`,
    emptyOutDir: true,
    // The browsers the page is made for preload modules themselves: Vite's
    // helper for it is not written into the script.
    modulePreload: { polyfill: false },
  },
  test: {
    environment: "jsdom",
    coverage: {
      provider: "v8",
      // The logic is held to every line and branch; the screens are tested
      // without a threshold.
      include: ["src/**/*.ts"],
      exclude: ["src/**/*.test.ts", "src/types.ts", "src/vite-env.d.ts"],
      thresholds: { lines: 100, branches: 100, functions: 100, statements: 100 },
    },
  },
  // `npm run dev` serves the page at 127.0.0.1, where the page's first address
  // points, and sends the routes and the AI programs' addresses to a server
  // started on 8800, with the browser's Host, which the server compares with
  // Origin.
  server: {
    host: "127.0.0.1",
    proxy: {
      "/api": "http://127.0.0.1:8800",
      "/login": "http://127.0.0.1:8800",
      "/mcp": "http://127.0.0.1:8800",
    },
  },
});
