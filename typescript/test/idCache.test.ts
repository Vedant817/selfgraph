import { expect, it, vi } from "vitest";

import { entityId, normalizeRelType, relationId, ValidationError } from "../src/index.js";

const checks = vi.hoisted(() => ({ count: 0 }));

vi.mock("../src/validate.js", async (original) => {
  const real = await original<typeof import("../src/validate.js")>();
  const requireStr: typeof real.requireStr = (label, value) => {
    checks.count += 1;
    (real.requireStr as (label: string, value: unknown) => void)(label, value);
  };
  return { ...real, requireStr };
});

const ALPHABET = [
  "a",
  "B",
  " ",
  "-",
  ":",
  ".",
  "+",
  "#",
  "\u0130",
  "\ufb01",
  "\u00e9",
  "e\u0301",
  "\u2122",
  "\t",
  "",
  "1",
];

/**
 * Build a short random string from characters that stress id canonicalisation.
 *
 * @param next (() => number): a seeded source of numbers in [0, 1).
 * @return (string): the text.
 */
function randomText(next: () => number): string {
  const length = Math.floor(next() * 9);
  return Array.from({ length }, () => ALPHABET[Math.floor(next() * ALPHABET.length)]).join("");
}

/**
 * Run a derivation and report its id, or its error code, field and message.
 *
 * @param derive (() => string): the derivation.
 * @return (unknown): the id or the error details.
 */
function outcome(derive: () => string): unknown {
  try {
    return derive();
  } catch (err) {
    if (!(err instanceof ValidationError)) throw err;
    return ["error", err.code, err.field, err.message];
  }
}

it("derives each repeated id once and answers repeats with the same id or error", () => {
  let seed = 7;
  const next = () => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed / 2147483648;
  };
  for (let i = 0; i < 300; i++) {
    const [a, b, c] = [randomText(next), randomText(next), randomText(next)];
    const type = next() < 0.5 ? "Company" : a;
    for (const derive of [
      () => entityId(type, b),
      () => normalizeRelType(a),
      () => relationId(`x:${a}`, b, `y:${c}`),
    ]) {
      expect(outcome(derive)).toEqual(outcome(derive));
    }
  }
  expect(() => entityId("Person", ["x"] as unknown as string)).toThrow("entity name must be a string, got array");
  entityId("Company", "Repeat Once Holdings");
  relationId("a:x", "knows", "b:y");
  relationId("a:x", "KNOWS", "b:y");
  const before = checks.count;
  for (let i = 0; i < 50; i++) {
    expect(entityId("Company", "Repeat Once Holdings")).toBe("company:repeat-once");
    expect(relationId("a:x", "knows", "b:y")).toBe(relationId("a:x", "KNOWS", "b:y"));
  }
  expect(checks.count - before).toBeLessThanOrEqual(3);
});
