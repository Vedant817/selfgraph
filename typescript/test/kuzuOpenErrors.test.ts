import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, describe, expect, it } from "vitest";
import { KuzuStore, SelfGraph, StoreError } from "../src/index.js";
import { holdKuzuLock } from "./helpers.js";

const root = mkdtempSync(join(tmpdir(), "selfgraph-ts-open-"));
afterAll(() => rmSync(root, { recursive: true, force: true }));

async function failure(call: () => Promise<unknown>): Promise<StoreError> {
  try {
    await call();
  } catch (exc) {
    expect(exc).toBeInstanceOf(StoreError);
    return exc as StoreError;
  }
  throw new Error("the open succeeded");
}

describe("kuzu open failures", () => {
  it("reports a database another process holds as store_locked, and opens once it is freed", async () => {
    const path = join(root, "lock.kuzu");
    const release = await holdKuzuLock(path);
    try {
      const error = await failure(() => new SelfGraph(new KuzuStore(path)).initialize());
      expect([error.code, error.message]).toEqual([
        "store_locked",
        `could not open Kuzu database '${path}': another process (an MCP server or script) has this Kuzu database open; Kuzu allows one process at a time`,
      ]);
    } finally {
      await release();
    }
    const store = new KuzuStore(path);
    await store.initialize();
    await store.close();
  });

  it("reports a read-only open of a path with no database as query_failed, and opens read-write after", async () => {
    const path = join(root, "none.kuzu");
    const error = await failure(() => new SelfGraph(new KuzuStore(path, { read_only: true })).initialize());
    expect([error.code, error.message]).toEqual([
      "query_failed",
      `could not open Kuzu database '${path}': Cannot create an empty database under READ ONLY mode.`,
    ]);
    const store = new KuzuStore(path);
    await store.initialize();
    await store.close();
  });
});
