import { afterEach, expect, test } from "vitest";
import { projects } from "../test/server.ts";
import { keepProject, keptProject, served } from "./project.ts";
import { tabStorage } from "./route.ts";

afterEach(() => {
  window.sessionStorage.clear();
});

test("the tab keeps its project, and a fresh tab's is default", () => {
  const storage = tabStorage();
  const fresh = keptProject(storage);

  keepProject(storage, "holiday");

  expect(fresh).toBe("default");
  expect(keptProject(storage)).toBe("holiday");
  expect(window.sessionStorage.getItem("address")).toBeNull();
});

test("a tab whose storage is refused, or that has none, keeps no project and reads default", () => {
  const refusing = {
    getItem: () => {
      throw new Error("refused");
    },
    setItem: () => {
      throw new Error("refused");
    },
  } as unknown as Storage;

  keepProject(refusing, "holiday");
  keepProject(null, "holiday");

  expect(keptProject(refusing)).toBe("default");
  expect(keptProject(null)).toBe("default");
});

test("a kept project is read as it is while the server serves it or the projects are on their way, else as default", () => {
  const listed = projects({
    projects: {
      ...projects().projects,
      holiday: { format: 1, roots: [], locations: { here: { kind: "local", setup: [] } }, defaults: {}, ai_destructive: false },
    },
    refused: { broken: "roots: Field required" },
  });

  expect(served("holiday", listed)).toBe("holiday");
  expect(served("holiday3", listed)).toBe("default");
  expect(served("broken", listed)).toBe("default");
  expect(served("holiday3", null)).toBe("holiday3");
});
