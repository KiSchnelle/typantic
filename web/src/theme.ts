// The page's theme: the system's setting, light or dark, chosen in the side
// bar and kept in the browser's storage for this page. Under System the
// root holds no `data-theme`, and the style sheet follows the system's
// setting, and its changes, by itself; Light and Dark set it, and the style
// sheet's colours and `color-scheme` follow it, the browser's own parts and
// the marks drawn in an image included.

export type Theme = "system" | "light" | "dark";

export const THEMES: readonly [Theme, string][] = [
  ["system", "System"],
  ["light", "Light"],
  ["dark", "Dark"],
];

const KEPT = "theme";

// The browser's storage for this page, or null where it is refused.
export function browserStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

// The theme the browser keeps; System where it keeps none, keeps another
// word, or its storage is refused.
export function keptTheme(storage: Storage | null): Theme {
  try {
    const kept = storage?.getItem(KEPT);
    return kept === "light" || kept === "dark" ? kept : "system";
  } catch {
    return "system";
  }
}

export function keepTheme(storage: Storage | null, theme: Theme): void {
  try {
    storage?.setItem(KEPT, theme);
  } catch {
    // A browser whose storage is refused keeps no theme.
  }
}

// The theme set on the page's root: System as no `data-theme`.
export function applyTheme(root: HTMLElement, theme: Theme): void {
  if (theme === "system") {
    root.removeAttribute("data-theme");
  } else {
    root.setAttribute("data-theme", theme);
  }
}
