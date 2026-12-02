import { cpSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";
import { freshGraphs, KUZU_SPEC, tempDir } from "./helpers.js";

const open = freshGraphs(KUZU_SPEC, "code_tables");
const dir = tempDir("sg-code-tables-");

it("maps tables and exact accesses with evidence and retires stale edges", async () => {
  const root = join(dir, "app");
  cpSync(fileURLToPath(new URL("../../tests/fixtures/code-tables", import.meta.url)), root, { recursive: true });
  const graph = open();
  await graph.code.index(root);
  const tables = (await graph.entities.list({ type: "Table" })).items;
  expect(tables.map((t) => t.name).sort()).toEqual([
    "Log",
    "accounts",
    "entries",
    "events",
    "items",
    "jobs",
    "notes",
    "records",
    "shadows",
  ]);
  const maps = (await graph.relations.list({ type: "MAPS" })).items;
  const reads = (await graph.relations.list({ type: "READS" })).items;
  const writes = (await graph.relations.list({ type: "WRITES" })).items;
  expect([maps.length, reads.length, writes.length]).toEqual([9, 6, 5]);
  expect(
    [...reads, ...writes].every(
      (r) =>
        r.from_entity.endsWith(":read") || r.from_entity.endsWith(":use") || r.from_entity.endsWith(":list_accounts"),
    ),
  ).toBe(true);
  expect((await graph.entities.list({ type: "Endpoint" })).items.map((e) => e.name)).toEqual(["GET /accounts"]);
  const [exposed] = (await graph.relations.list({ type: "EXPOSES" })).items;
  expect(exposed!.from_entity).toBe("function:models.py:list_accounts");
  const [request] = (await graph.relations.list({ type: "REQUESTS" })).items;
  expect(request!.from_entity).toBe("function:models.ts:use");
  expect(request!.to_entity).toBe(exposed!.to_entity);
  const entry = writes.find((r) => r.to_entity === "table:models.py:entry")!;
  expect(entry.properties.lines).toHaveLength(2);
  const evidence = (await graph.relations.evidence(entry.id)).items;
  expect(evidence).toHaveLength(2);
  for (const ev of evidence) {
    const text = [...readFileSync(join(root, ev.source_id!), "utf8")];
    expect(text.slice(ev.start_offset!, ev.end_offset!).join("")).toBe(ev.quote);
  }
  expect((await graph.code.index(root)).files.every((f) => f.status === "unchanged")).toBe(true);
  writeFileSync(join(root, "models.py"), "class Account: pass\nclass Entry: pass\nclass Plain: pass\n");
  const result = await graph.code.index(root);
  expect(result.files.filter((f) => f.status === "updated").map((f) => f.path)).toContain("use.py");
  expect(
    (await graph.relations.list({ type: "READS" })).items.some((r) => r.to_entity.startsWith("table:models.py:")),
  ).toBe(false);
});
