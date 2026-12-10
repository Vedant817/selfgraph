import { expect, it } from "vitest";

import { ConflictError, type SelfGraph } from "../src/index.js";
import { L_WRITE_GENERATION } from "../src/labels.js";
import { forEachStore, freshGraphs, type StoreSpec } from "./helpers.js";

const [ACME, WIDGETS, ADA, GLOBEX] = ["company:acme", "company:acme-widgets", "person:ada", "company:globex"];
const WRITES = [
  "createEdge",
  "createEdges",
  "deleteEdges",
  "deleteEdgesTouchingByType",
  "deleteNode",
  "deleteNodes",
  "deleteNodesBy",
  "updateCurrentEdge",
  "upsertNode",
  "upsertNodes",
  "removeNodeLabel",
];
const OPS: Record<string, (g: SelfGraph) => Promise<unknown>> = {
  merge: (g) => g.entities.merge(ACME, WIDGETS),
  retype: (g) => g.entities.retype(WIDGETS, "Vendor"),
  rename_type: (g) => g.maintenance.renameType("PARTNER_OF", "ALLIED_WITH", { kind: "relation", dry_run: false }),
};

const sorted = <T>(items: T[]): T[] => items.sort((a, b) => (JSON.stringify(a) < JSON.stringify(b) ? -1 : 1));

/**
 * Read what a move changes, without timestamps: relations and whether each reads back by id, entities, merges, preferences, decisions with their step ends, and the statements behind each evidence record.
 *
 * @param g (SelfGraph): the graph.
 * @return (Promise<unknown>): the snapshot.
 */
async function state(g: SelfGraph): Promise<unknown> {
  const relations: unknown[] = [];
  for (const r of (await g.relations.list({ include_invalidated: true, limit: 1000 })).items) {
    const found = await g.relations.get(r.id);
    const evidence = sorted((await g.relations.evidence(r.id)).items.map((e) => [e.source_id, e.quote]));
    relations.push([r.id, r.from_entity, r.type, r.to_entity, r.revision, r.is_current, r.properties, evidence]);
    relations.push([r.id, found === null ? null : [found.from_entity, found.to_entity, found.revision]]);
  }
  const entities = (await g.entities.list({ limit: 1000 })).items.map((e) => [e.id, e.type, [...e.aliases].sort()]);
  const merges: unknown[] = [];
  for (const [id] of sorted(entities)) {
    for (const m of (await g.entities.merges(id as string)).items) {
      merges.push([m.id, m.rewrites.map((rw) => [rw.kind, rw.id, rw.existed, rw.dropped])]);
    }
  }
  const prefs = (await g.preferences.list({ limit: 1000 })).items.map((p) => [p.id, p.subject_entity, p.value_entity]);
  const decisions = (await g.decisions.list({ limit: 1000 })).items.map((d) => [
    d.id,
    d.actor_entity,
    d.outcome_entity,
    d.steps.map((s) => [s.relation_id, s.from_entity, s.to_entity]),
  ]);
  const evidence = await g.store.matchNodes(g.namespace, "Evidence", { limit: 1000 });
  const via = evidence.map((e) => [e.target_id, e.source_id, e.via ?? null]);
  return [sorted(relations), sorted(entities), merges, sorted(prefs), sorted(decisions), sorted(via)];
}

/**
 * Make the store fail its k-th write, counting every write.
 *
 * @param g (SelfGraph): the graph.
 * @param k (number): the write to fail, or 0 for none.
 * @return ({ count: number; restore: () => void }): the write count so far, and a way to put the store back.
 */
function cutAt(g: SelfGraph, k: number): { count: number; restore: () => void } {
  const store = g.store as unknown as Record<string, (...args: unknown[]) => Promise<unknown>>;
  const seen = { count: 0, restore: () => {} };
  const real = WRITES.map((name) => [name, store[name]!] as const);
  for (const [name, write] of real) {
    store[name] = async (...args: unknown[]) => {
      if (args[1] === L_WRITE_GENERATION) return write.apply(g.store, args);
      seen.count += 1;
      if (seen.count === k) throw new Error("connection lost");
      return write.apply(g.store, args);
    };
  }
  seen.restore = () => {
    for (const [name, write] of real) store[name] = write;
  };
  return seen;
}

function suite(spec: StoreSpec) {
  const open = freshGraphs(spec, "moves");
  const graph = async (): Promise<SelfGraph> => {
    const g = open();
    const entities = [
      { type: "Company", name: "Acme" },
      { type: "Company", name: "Acme Widgets" },
      { type: "Person", name: "Ada" },
      { type: "Company", name: "Globex" },
    ];
    const works = {
      from_entity: ADA,
      type: "WORKS_AT",
      to_entity: WIDGETS,
      evidence: [{ source_id: "s1", quote: "q" }],
    };
    const [wid] = (await g.insert.facts({ entities, relations: [works] }, { source_id: "s1" })).relations;
    const supply = { id: "relation:supply", from_entity: GLOBEX, type: "PARTNER_OF", to_entity: WIDGETS };
    const partner = { from_entity: WIDGETS, type: "PARTNER_OF", to_entity: GLOBEX, properties: { since: 2020 } };
    const facts = {
      relations: [supply, partner, { from_entity: WIDGETS, type: "OWNS", to_entity: ACME }],
      preferences: [{ subject_entity: ADA, key: "vendor", value_entity: WIDGETS }],
      decisions: [{ title: "pick", actor_entity: ADA, outcome_entity: WIDGETS, steps: [wid!.id, supply.id] }],
    };
    await g.insert.facts(facts, { source_id: "s2" });
    await g.insert.facts({ relations: [{ ...partner, properties: { since: 2021 } }] }, { source_id: "s3" });
    return g;
  };

  it.each(Object.keys(OPS).sort())(
    "finishes a %s cut off at any write when it runs again",
    async (op) => {
      const g = await graph();
      const writes = cutAt(g, 0);
      await OPS[op]!(g);
      writes.restore();
      const want = await state(g);
      for (let k = 1; k <= writes.count; k++) {
        const cut = await graph();
        const counted = cutAt(cut, k);
        await expect(OPS[op]!(cut)).rejects.toThrow("connection lost");
        counted.restore();
        await OPS[op]!(cut);
        expect([k, await state(cut)]).toEqual([k, want]);
      }
    },
    600_000,
  );

  it("finishes a cut off retype while an identical entity it did not write conflicts", async () => {
    const people = async (): Promise<SelfGraph> => {
      const g = open();
      const names: [string, string][] = [
        ["Person", "Ann"],
        ["Employee", "Ann"],
        ["Person", "Bo"],
      ];
      await g.insert.facts({ entities: names.map(([type, name]) => ({ type, name })) });
      return g;
    };
    const probe = await people();
    const writes = cutAt(probe, 0);
    await probe.entities.retype("person:bo", "Employee");
    writes.restore();
    if (writes.count < 3) return;
    const g = await people();
    const counted = cutAt(g, 3);
    await expect(g.entities.retype("person:bo", "Employee")).rejects.toThrow("connection lost");
    counted.restore();
    expect((await g.entities.retype("person:bo", "Employee")).old_id).toBe("person:bo");
    await expect(g.entities.retype("person:ann", "Employee")).rejects.toThrow(ConflictError);
    expect(await g.entities.get("person:ann")).not.toBeNull();
  });
}

await forEachStore("interrupted moves", suite);
