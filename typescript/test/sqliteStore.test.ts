import { createHash } from "node:crypto";
import { mkdirSync, realpathSync } from "node:fs";
import { join } from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { afterEach, describe, expect, it, vi } from "vitest";
import { main } from "../src/cli.js";
import { SelfGraph, SQLiteStore, TransientError } from "../src/index.js";
import { storePackage } from "../src/install.js";
import { buildStore, checkSettings, DEFAULT_SETTINGS } from "../src/runtime.js";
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
  it("is a store name with a per-project default file", async () => {
    const app = join(dir, "app");
    mkdirSync(join(app, ".git"), { recursive: true });
    vi.stubEnv("HOME", dir);
    vi.stubEnv("USERPROFILE", dir);
    const cwd = vi.spyOn(process, "cwd").mockReturnValue(app);
    const chunks: Record<"out" | "err", string[]> = { out: [], err: [] };
    const capture =
      (key: "out" | "err") =>
      (chunk: unknown, ...rest: unknown[]) => {
        chunks[key].push(String(chunk));
        (rest.find((r) => typeof r === "function") as (() => void) | undefined)?.();
        return true;
      };
    const out = vi.spyOn(process.stdout, "write").mockImplementation(capture("out"));
    const err = vi.spyOn(process.stderr, "write").mockImplementation(capture("err"));
    try {
      const store = buildStore(checkSettings({ ...DEFAULT_SETTINGS, store: "SQLite" })) as SQLiteStore;
      const digest = createHash("sha256").update(realpathSync(app)).digest("hex").slice(0, 12);
      expect([store instanceof SQLiteStore, store.path]).toEqual([
        true,
        join(dir, ".selfgraph", "projects", `app-${digest}.sqlite`),
      ]);
      await store.close();
      expect(storePackage({ SELFGRAPH_STORE: "sqlite" })).toBeNull();
      vi.stubEnv("SELFGRAPH_STORE", "sqlite");
      vi.stubEnv("SELFGRAPH_URI", join(dir, "cli.sqlite"));
      expect(await main(["--auth", "u:p", "entity", "create", "--name", "Ann", "--type", "Person"])).toBe(0);
      expect(chunks.err.join("")).toContain("warning: --auth is ignored by store sqlite");
      chunks.out.length = 0;
      expect(await main(["--store", "sqlite", "entity", "get", "person:ann"])).toBe(0);
      expect(JSON.parse(chunks.out.join("")).id).toBe("person:ann");
      expect(await main(["query", "MATCH (n) RETURN n"])).toBe(1);
      expect(chunks.err.join("")).toContain("error[unsupported_read]: the sqlite store cannot run Cypher");
    } finally {
      out.mockRestore();
      err.mockRestore();
      cwd.mockRestore();
      vi.unstubAllEnvs();
    }
  });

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
