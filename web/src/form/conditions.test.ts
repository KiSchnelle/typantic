import { expect, test } from "vitest";
import { described } from "../../test/described.ts";
import { counts, valueOf } from "./conditions.ts";
import { control, read, type Control, type Field } from "./read.ts";
import type { Draft } from "./state.ts";

const LIMIT = control({ anyOf: [{ type: "integer" }, { type: "null" }] }, {});

test.each([
  [{ kind: "select", values: ["a"] }, { kind: "select", value: "a" }, "a"],
  [{ kind: "check" }, { kind: "check", value: false }, false],
  [{ kind: "nothing" }, { kind: "nothing" }, null],
  [{ kind: "text", path: null, format: null }, { kind: "text", text: " a " }, " a "],
  [{ kind: "number" }, { kind: "text", text: " 2.5 " }, 2.5],
  [{ kind: "number" }, { kind: "text", text: "0,5" }, undefined],
  [{ kind: "json" }, { kind: "json", text: "[1]" }, [1]],
  [{ kind: "json" }, { kind: "json", text: "[1" }, undefined],
  [LIMIT, { kind: "choice", chosen: "a number", drafts: [["a number", { kind: "text", text: "3" }]] }, 3],
  [LIMIT, { kind: "choice", chosen: "nothing", drafts: [] }, undefined],
  [LIMIT, { kind: "choice", chosen: "text", drafts: [["text", { kind: "text", text: "a" }]] }, undefined],
  [{ kind: "number" }, { kind: "choice", chosen: "a", drafts: [] }, undefined],
  [{ kind: "list", items: { kind: "json" } }, { kind: "rows", rows: [] }, undefined],
])("a condition reads %j holding %j as %j", (where, draft, value) => {
  expect(valueOf(where as Control, draft as Draft)).toEqual(value);
});

const EXPORT = read(
  described(
    {
      format: { enum: ["png", "jpeg", "svg"], default: "png" },
      compress: { type: "boolean", default: true },
      level: { type: "integer", default: 6 },
      quality: { type: "integer", default: 90 },
      count: { type: "integer" },
      sized: { type: "boolean", default: false },
      gone: { type: "boolean", default: false },
      either: { type: "boolean", default: false },
      both: { type: "boolean", default: false },
      unread: { type: "boolean", default: false },
    },
    {
      compress: { applies_when: [{ format: ["png", "jpeg"] }] },
      level: { applies_when: [{ compress: [true] }] },
      quality: { applies_when: [{ format: ["jpeg"] }] },
      sized: { applies_when: [{ count: [1] }] },
      gone: { applies_when: [{ elsewhere: [true] }] },
      either: { applies_when: [{ format: ["jpeg"] }, { compress: [false] }, { level: [9] }] },
      both: { applies_when: [{ format: ["svg"], compress: [false] }, { format: ["jpeg"], compress: [true] }] },
      unread: { applies_when: [{ format: ["svg"] }, { count: [1] }] },
    },
  ),
).fields;

function counting(name: string, set: { [name: string]: Draft } = {}): boolean {
  const field = EXPORT.find((each) => each.name === name)!;
  return counts(field, EXPORT, (other) => (Object.hasOwn(set, other) ? set[other] : undefined));
}

const pick = (value: string): Draft => ({ kind: "select", value });

test("a setting counts while each setting it names has, set or by default, a value named", () => {
  expect(["format", "compress", "level", "quality"].map((name) => counting(name))).toEqual([true, true, true, false]);
  expect(["compress", "quality"].map((name) => counting(name, { format: pick("jpeg") }))).toEqual([true, true]);
  expect(counting("compress", { format: pick("svg") })).toBe(false);
});

test("a chained condition reads an inactive control as its default", () => {
  const off: Draft = { kind: "check", value: false };

  expect(counting("level", { format: pick("svg") })).toBe(true);
  expect(counting("level", { format: pick("svg"), compress: off })).toBe(true);
  expect(counting("level", { compress: off })).toBe(false);

  const cyclic = read(
    described(
      { a: { type: "boolean", default: true }, b: { type: "boolean", default: true } },
      { a: { applies_when: [{ b: [true] }] }, b: { applies_when: [{ a: [true] }] } },
    ),
  ).fields;
  expect(counts(cyclic[0]!, cyclic, () => off)).toBe(false);
  expect(counts(cyclic[0]!, cyclic, () => undefined)).toBe(true);
});

test("a setting named with no default and nothing set, or holding no value yet, decides nothing; a boolean is no number", () => {
  expect(counting("sized")).toBe(true);
  expect(counting("sized", { count: { kind: "text", text: "1,5" } })).toBe(true);
  expect(counting("sized", { count: { kind: "text", text: "2" } })).toBe(false);
  expect(counting("sized", { count: { kind: "text", text: "1.0" } })).toBe(true);
  expect(counting("sized", { count: { kind: "json", text: "true" } })).toBe(false);
  expect(counting("gone")).toBe(true);
  const plain: Field = EXPORT[0]!;
  expect(counts(plain, EXPORT, () => undefined)).toBe(true);
});

test("a setting with several alternatives counts while one of them holds", () => {
  const off: Draft = { kind: "check", value: false };

  expect(counting("either")).toBe(false);
  expect(counting("either", { format: pick("jpeg") })).toBe(true);
  expect(counting("either", { format: pick("png"), compress: off })).toBe(true);
  expect(counting("either", { format: pick("svg"), compress: off })).toBe(false);
  expect(counting("either", { level: { kind: "text", text: "9" } })).toBe(true);
  expect(counting("either", { format: pick("svg"), level: { kind: "text", text: "8" } })).toBe(false);
});

test("in an alternative every condition holds; a setting that decides nothing fails none", () => {
  const off: Draft = { kind: "check", value: false };

  expect(counting("both")).toBe(false);
  expect(counting("both", { format: pick("jpeg") })).toBe(true);
  expect(counting("both", { format: pick("svg") })).toBe(false);
  expect(counting("both", { format: pick("svg"), compress: off })).toBe(false);
  expect(counting("both", { format: pick("jpeg"), compress: off })).toBe(false);
  expect(counting("unread")).toBe(true);
  expect(counting("unread", { count: { kind: "text", text: "2" } })).toBe(false);
});

test("coercible JSON-boxed control values evaluate as pydantic coerces them; invalid ones decide nothing", () => {
  const form = read(
    described(
      {
        flag: { type: "boolean", default: false },
        on_flag: { type: "integer", default: 1 },
        off_flag: { type: "integer", default: 2 },
        level: { enum: [1, 2], default: 1 },
        at_one: { type: "integer", default: 3 },
        at_two: { type: "integer", default: 4 },
        exact: { enum: [true, false], default: false },
        when_true: { type: "integer", default: 5 },
        maybe: { anyOf: [{ type: "boolean" }, { type: "null" }], default: null },
        when_null: { type: "integer", default: 6 },
        when_yes: { type: "integer", default: 7 },
        mode: { enum: ["a", "b"], default: "a" },
        when_b: { type: "integer", default: 8 },
        bad_default: { type: "boolean", default: "typo" },
        from_bad_default: { type: "integer", default: 9 },
        str_default: { type: "boolean", default: "yes" },
        from_str_default: { type: "integer", default: 10 },
      },
      {
        on_flag: { applies_when: [{ flag: [true] }] },
        off_flag: { applies_when: [{ flag: [false] }] },
        at_one: { applies_when: [{ level: [1] }] },
        at_two: { applies_when: [{ level: [2] }] },
        when_true: { applies_when: [{ exact: [true] }] },
        when_null: { applies_when: [{ maybe: [null] }] },
        when_yes: { applies_when: [{ maybe: [true] }] },
        when_b: { applies_when: [{ mode: ["b"] }] },
        from_bad_default: { applies_when: [{ bad_default: [true] }] },
        from_str_default: { applies_when: [{ str_default: [true] }] },
      },
    ),
  ).fields;
  const check = (name: string, set: { [name: string]: Draft } = {}) =>
    counts(
      form.find((each) => each.name === name)!,
      form,
      (other) => (Object.hasOwn(set, other) ? set[other] : undefined),
    );
  const box = (text: string): Draft => ({ kind: "json", text });

  expect([check("on_flag", { flag: box('"true"') }), check("off_flag", { flag: box('"true"') })]).toEqual([true, false]);
  expect([check("on_flag", { flag: box('"NO"') }), check("off_flag", { flag: box('"NO"') })]).toEqual([false, true]);
  expect([check("on_flag", { flag: box("1") }), check("off_flag", { flag: box("0") })]).toEqual([true, true]);
  expect([check("on_flag", { flag: box('"typo"') }), check("off_flag", { flag: box('"typo"') })]).toEqual([true, true]);
  expect([check("on_flag", { flag: box("2") }), check("off_flag", { flag: box("2") })]).toEqual([true, true]);
  expect([check("at_one", { level: box('" 2 "') }), check("at_two", { level: box('" 2 "') })]).toEqual([true, true]);
  expect([check("at_one", { level: box('"1"') }), check("at_two", { level: box('"1"') })]).toEqual([true, true]);
  expect([check("at_one", { level: box("true") }), check("at_two", { level: box("true") })]).toEqual([true, false]);
  expect([check("at_one", { level: box("false") }), check("at_two", { level: box("false") })]).toEqual([true, true]);
  expect([check("at_one", { level: box('"typo"') }), check("at_two", { level: box('"typo"') })]).toEqual([true, true]);
  expect([check("at_one", { level: box('"99"') }), check("at_two", { level: box('"99"') })]).toEqual([true, true]);
  expect([check("at_one", { level: box("99") }), check("at_two", { level: box("99") })]).toEqual([true, true]);
  expect(check("when_true", { exact: box("1") })).toBe(true);
  expect(check("when_true", { exact: box("0") })).toBe(false);
  expect([check("when_null", { maybe: box('"yes"') }), check("when_yes", { maybe: box('"yes"') })]).toEqual([false, true]);
  expect([check("when_null", { maybe: box("null") }), check("when_yes", { maybe: box("null") })]).toEqual([true, false]);
  expect([check("when_null", { maybe: box('"typo"') }), check("when_yes", { maybe: box('"typo"') })]).toEqual([true, true]);
  expect(check("when_b", { mode: box("0") })).toBe(true);
  expect(check("when_b", { mode: box('"typo"') })).toBe(true);
  expect(check("from_bad_default")).toBe(true);
  expect(check("from_str_default")).toBe(true);
  expect(valueOf(null, box("true"))).toBe(true);
  expect(valueOf(LIMIT, box("3"))).toBe(3);
  expect(valueOf({ kind: "nothing" }, box("1"))).toBeUndefined();
});
