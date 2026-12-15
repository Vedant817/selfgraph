import { expect, it, vi } from "vitest";

import { Neo4jStore, StoreError } from "../src/index.js";

vi.mock("node:module", async (importOriginal) => {
  const original = await importOriginal<typeof import("node:module")>();
  return {
    ...original,
    createRequire: (url: Parameters<typeof original.createRequire>[0]) => {
      const require = original.createRequire(url);
      return Object.assign((name: string) => {
        if (name === "neo4j-driver")
          throw Object.assign(new Error(`Cannot find module '${name}'`), { code: "MODULE_NOT_FOUND" });
        return require(name);
      }, require);
    },
  };
});

it.each([
  ["without auth", null],
  ["with auth", ["neo4j", "x"] as const],
])("raises missing_package when neo4j-driver is not installed, %s", (_label, auth) => {
  let error: unknown;
  try {
    new Neo4jStore("bolt://127.0.0.1:1", { auth });
  } catch (exc) {
    error = exc;
  }
  expect(error).toBeInstanceOf(StoreError);
  expect(error).toMatchObject({
    code: "missing_package",
    message: "the 'neo4j-driver' Bolt driver is required; npm install neo4j-driver",
  });
});
