import { join } from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SelfGraph, SQLiteStore, TransientError } from "../src/index.js";
import { tempDir } from "./helpers.js";

const sqlite = process.getBuiltinModule?.("node:sqlite") as typeof import("node:sqlite") | undefined;
const dir = tempDir("selfgraph-sqlite-");

afterEach(() => {
  vi.unstubAllGlobals();
});

it("raises missing_package on a Node older than 22.13", () => {
  vi.stubGlobal("process", { ...process, versions: { ...process.versions, node: "22.12.0" } });
  expect(() => new SQLiteStore(":memory:")).toThrow(
    expect.objectContaining({
      code: "missing_package",
      message: "SQLiteStore needs node:sqlite, built into Node 22.13 and later; upgrade Node to use it",
    }),
  );
});

describe.skipIf(sqlite === undefined)("SQLiteStore", () => {
  it("persists a graph across reopen", async () => {
    const path = join(dir, "graph.sqlite");
    const g = new SelfGraph(new SQLiteStore(path), { namespace: "sq" });
    await g.initialize();
    await g.insert.facts({
      entities: [
        { name: "A", type: "T", id: "t:a" },
        { name: "B", type: "T", id: "t:b" },
      ],
      relations: [{ id: "relation:ab", from_entity: "t:a", type: "KNOWS", to_entity: "t:b" }],
    });
    await g.close();
    const again = new SelfGraph(new SQLiteStore(path), { namespace: "sq" });
    await again.initialize();
    expect((await again.entities.get("t:a"))?.name).toBe("A");
    expect((await again.relations.get("relation:ab"))?.to_entity).toBe("t:b");
    expect((await again.neighbors("t:a")).relations.map((r) => r.id)).toEqual(["relation:ab"]);
    await again.close();
  });

  it("rolls back a failed transaction and refuses Cypher and server URIs", async () => {
    const store = new SQLiteStore(":memory:");
    await store.initialize();
    await expect(
      store.transaction(async (tx) => {
        await tx.upsertNode("ns", "Entity", "x:y", { id: "x:y", ns: "ns" });
        throw new Error("boom");
      }),
    ).rejects.toThrow("boom");
    expect(await store.getNode("ns", "Entity", "x:y")).toBeNull();
    await expect(store.runCypher("RETURN 1")).rejects.toMatchObject({ code: "unsupported_read" });
    expect(() => new SQLiteStore("bolt://localhost:7687")).toThrow(
      expect.objectContaining({ code: "invalid_setting", field: "uri" }),
    );
    await store.close();
  });

  it("maps a locked database to a retryable write_conflict", async () => {
    const path = join(dir, "locked.sqlite");
    const store = new SQLiteStore(path);
    await store.initialize();
    (store as unknown as { db: DatabaseSync }).db.exec("PRAGMA busy_timeout = 0");
    const holder = new sqlite!.DatabaseSync(path);
    holder.exec("BEGIN IMMEDIATE");
    const exc = await store.upsertNode("ns", "Entity", "x:y", { id: "x:y", ns: "ns" }).catch((e: unknown) => e);
    expect(exc).toBeInstanceOf(TransientError);
    expect(exc).toMatchObject({
      code: "write_conflict",
      message: `SQLite database '${path}' is locked by another writer`,
    });
    expect((exc as TransientError).hint).toMatch(/^A concurrent write conflicted/);
    holder.exec("ROLLBACK");
    holder.close();
    await store.close();
  });
});
