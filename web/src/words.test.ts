import { expect, test } from "vitest";
import { PAGE } from "../test/server.ts";
import { named, title, utc } from "./words.ts";

test("a time the server writes is shown in UTC to the minute", () => {
  expect(utc("2026-11-19T14:07:51Z")).toBe("2026-11-19 14:07 UTC");
  expect(utc("yesterday")).toBe("yesterday");
});

test("the page goes by the brand's name, else the package's", () => {
  expect(named(PAGE)).toBe("X");
  expect(named({ ...PAGE, brand: { name: "Zeta", accent: null } })).toBe("Zeta");
});

test("the tab's title names the machine and counts the jobs that ended unseen", () => {
  const branded = { ...PAGE, brand: { name: "Zeta", accent: "#0F766E" } };

  expect(title(branded, 0)).toBe("Zeta · login1.cluster.example");
  expect(title(branded, 2)).toBe("(2) Zeta · login1.cluster.example");
  expect(title(PAGE, 0)).toBe("X · login1.cluster.example");
});
