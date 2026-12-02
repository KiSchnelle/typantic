import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App.tsx";
import { readPage } from "./page.ts";
import { opening, tabStorage } from "./route.ts";
import { applyTheme, browserStorage, keptTheme } from "./theme.ts";
import "./index.css";

// The kept theme is set on the root before the page draws anything of its own.
applyTheme(document.documentElement, keptTheme(browserStorage()));

// Loaded with nothing after #, the page goes to the tab's last address.
const start = opening(window.location.hash, tabStorage());
if (start !== null) {
  window.history.replaceState(null, "", start);
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App page={readPage()} />
  </StrictMode>,
);
